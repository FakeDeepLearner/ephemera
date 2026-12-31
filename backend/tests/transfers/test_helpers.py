import os
import smtplib
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from botocore.exceptions import ClientError
from django.contrib.auth.hashers import check_password
from django.utils import timezone
from rest_framework import status

from tests.mail import password_in
from transfers.helpers import (
    create_download_links,
    create_uploads,
    delete_from_storage,
    get_download_count_for_recipient,
    get_transfer_recipient,
    has_arrived_in_storage,
    issue_recipient_password,
    send_files_added_email,
    send_files_received_email,
)
from transfers.models import FileDownload
from utils import ApiError

pytestmark = pytest.mark.django_db


# Access for recipients


@pytest.mark.parametrize(
    "offset",
    [
        pytest.param(timedelta(0), id="expires-exactly-now"),
        pytest.param(timedelta(seconds=-1), id="expired-one-second-ago"),
    ],
)
def test_get_transfer_recipient_refuses_expired_transfer(transfer, transfer_recipient, offset):
    """The moment of expiry itself already counts as expired."""
    frozen_now = timezone.now()
    transfer.expires_at = frozen_now + offset
    transfer.save(update_fields=["expires_at"])

    # Only the clock in helpers.py stands still. Otherwise the exactly-now case would pass
    # even if the check were `<`.
    with patch("transfers.helpers.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        with pytest.raises(ApiError) as error:
            get_transfer_recipient(transfer_recipient.recipient_id)

    assert error.value.status_code == status.HTTP_403_FORBIDDEN
    assert "expired" in str(error.value.detail)


# Passwords


def test_issue_recipient_password_stores_only_the_hash(transfer_recipient, mailoutbox):
    """A copy of the database must not reveal any working passwords."""
    issue_recipient_password(transfer_recipient)

    password = password_in(mailoutbox[0])
    transfer_recipient.refresh_from_db()
    assert transfer_recipient.password_hash != password
    assert check_password(password, transfer_recipient.password_hash)
    assert transfer_recipient.password_created_at is not None


def test_issue_recipient_password_sends_the_password_with_the_link(
    transfer_recipient, mailoutbox, settings
):
    """This email is the only place where the password exists, and it can't be sent again.
    So it has to be complete, and it goes to the address the sender entered."""
    # Not the default, so the test shows the link follows FRONTEND_URL. A link hard-coded to
    # http://localhost:5173 would pass with the default.
    settings.FRONTEND_URL = "https://ephemera.example.com"
    issue_recipient_password(transfer_recipient)

    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    # The emailed password is the one that works, not merely a password-shaped line.
    transfer_recipient.refresh_from_db()
    assert check_password(password_in(sent), transfer_recipient.password_hash)
    assert f"https://ephemera.example.com/t/{transfer_recipient.recipient_id}\n" in sent.body


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(ConnectionRefusedError(), id="server-unreachable"),
        pytest.param(smtplib.SMTPException("refused"), id="smtp-error"),
    ],
)
def test_issue_recipient_password_reports_a_failed_email(transfer_recipient, failure):
    """An ApiError rolls the request back, so the recipient can ask again. Any other
    exception would be a 500 with no explanation. The view tests show the rollback."""
    with patch("transfers.helpers.send_mail", autospec=True, side_effect=failure):
        with pytest.raises(ApiError) as error:
            issue_recipient_password(transfer_recipient)

    assert error.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert "could not be sent" in str(error.value.detail)


# Emails


@pytest.mark.parametrize(
    "send_email, subject",
    [
        pytest.param(send_files_received_email, "You have received files", id="new-transfer"),
        pytest.param(send_files_added_email, "New files have been added for you", id="files-added"),
    ],
)
def test_transfer_email_links_to_the_recipient_page(
    transfer_recipient, mailoutbox, settings, send_email, subject
):
    """The link leads to the React app, not to this API. The ID in it is the recipient's
    only way in."""
    # Neither is the default, so the test shows that the link follows FRONTEND_URL and the
    # sender follows DEFAULT_FROM_EMAIL. A hard-coded default would pass otherwise.
    settings.FRONTEND_URL = "https://ephemera.example.com"
    settings.DEFAULT_FROM_EMAIL = "sender@example.com"

    send_email(transfer_recipient.destination_email, transfer_recipient.recipient_id)

    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    assert sent.from_email == "sender@example.com"
    assert sent.subject == subject
    # A whole word of its own, so no punctuation sticks to it when a mail program links it.
    assert f"https://ephemera.example.com/t/{transfer_recipient.recipient_id}" in sent.body.split()


def test_files_received_email_says_how_to_get_the_password(transfer_recipient, mailoutbox):
    """This is the recipient's first email, and the password is theirs to ask for. Without
    this, they would be stuck at the password field."""
    send_files_received_email(transfer_recipient.destination_email, transfer_recipient.recipient_id)

    assert "Ask for it on that page" in mailoutbox[0].body


# Statistics


@pytest.mark.parametrize(
    "timespan, hours",
    [
        pytest.param("Last Hour", 1, id="last-hour"),
        pytest.param("Last 12 Hours", 12, id="last-12-hours"),
        pytest.param("Last 24 Hours", 24, id="last-24-hours"),
    ],
)
def test_download_count_only_includes_the_timespan(
    transfer_recipient, stored_file, timespan, hours
):
    """A download exactly at the start of the timespan still counts. One just before it
    doesn't."""
    frozen_now = timezone.now()
    start = frozen_now - timedelta(hours=hours)
    for downloaded_at in (frozen_now, start, start - timedelta(seconds=1)):
        download = FileDownload.objects.create(
            recipient=transfer_recipient, stored_file=stored_file
        )
        # auto_now_add ignores a value passed to create(), so it's set afterwards.
        download.downloaded_at = downloaded_at
        download.save(update_fields=["downloaded_at"])

    with patch("transfers.helpers.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        count = get_download_count_for_recipient(transfer_recipient, timespan)

    assert count == 2


# Storage
# Signing a link happens locally, so these use the real S3 client, set up from the
# environment. Only the tests that request `storage` would reach storage itself, and they
# get the fake instead.


def test_create_uploads_signs_the_size_into_the_link(transfer):
    """Because the size is signed, storage refuses a file of any other size. Otherwise
    someone could announce 1 KB and upload 5 GB."""
    [upload] = create_uploads(transfer, [{"file_name": "a.txt", "file_size": 1024}])

    query = parse_qs(urlsplit(upload.upload_url).query)
    assert "content-length" in query["X-Amz-SignedHeaders"][0].split(";")


def test_create_uploads_link_lasts_an_hour(transfer):
    """Storage checks the expiry when an upload starts. Browsers upload a few files at a time
    and queue the rest, so the last link of a large transfer is used long after it was
    handed out, and it can't be renewed."""
    [upload] = create_uploads(transfer, [{"file_name": "a.txt", "file_size": 1024}])

    # The number itself, not the constant, so that shortening it has to change this test too.
    assert parse_qs(urlsplit(upload.upload_url).query)["X-Amz-Expires"] == ["3600"]


def test_storage_links_use_the_address_that_browsers_can_reach(transfer):
    """The address is part of the signature, so a link signed for the internal one can't be
    repaired afterwards."""
    [upload] = create_uploads(transfer, [{"file_name": "a.txt", "file_size": 1024}])

    public_url = os.environ["S3_PUBLIC_URL"].rstrip("/")
    bucket = os.environ["S3_BUCKET_NAME"]
    assert upload.upload_url.startswith(f"{public_url}/{bucket}/{upload.file_id}?")


@pytest.mark.parametrize(
    "file_name, disposition",
    [
        pytest.param("page.html", 'attachment; filename="page.html"', id="web-page"),
        pytest.param('a"b.txt', 'attachment; filename="a\\"b.txt"', id="quote-is-escaped"),
        pytest.param(
            "résumé.pdf", "attachment; filename*=utf-8''r%C3%A9sum%C3%A9.pdf", id="accents"
        ),
    ],
)
def test_download_link_makes_the_browser_save_the_file(
    transfer_recipient, stored_file, file_name, disposition
):
    """The uploader decides which type storage remembers. If the link didn't override it, an
    uploaded web page would open and run in the recipient's browser."""
    stored_file.file_name = file_name
    stored_file.save(update_fields=["file_name"])

    [link] = create_download_links(transfer_recipient, [stored_file], timedelta(seconds=60))

    query = parse_qs(urlsplit(link.download_url).query)
    assert query["response-content-disposition"] == [disposition]
    assert query["response-content-type"] == ["application/octet-stream"]
    assert query["response-cache-control"] == ["no-store"]


def test_download_link_expires_after_the_given_lifetime(transfer_recipient, stored_file):
    """Anyone who has the link can use it, so its lifetime is the only limit on it."""
    [link] = create_download_links(transfer_recipient, [stored_file], timedelta(seconds=60))

    assert parse_qs(urlsplit(link.download_url).query)["X-Amz-Expires"] == ["60"]


@pytest.mark.parametrize(
    "size_in_storage, has_arrived",
    [
        pytest.param(2048, True, id="complete"),
        pytest.param(2047, False, id="wrong-size"),
        pytest.param(None, False, id="not-there"),
    ],
)
def test_has_arrived_in_storage_compares_the_size(
    pending_file, storage, size_in_storage, has_arrived
):
    """A file only counts as uploaded when storage has exactly the announced size."""
    if size_in_storage is not None:
        storage.sizes[str(pending_file.file_id)] = size_in_storage

    assert has_arrived_in_storage(pending_file) is has_arrived


def test_has_arrived_in_storage_reports_other_storage_errors(pending_file, storage):
    """If storage refuses our own request, the sender's upload isn't to blame. Saying that
    the file is missing would send them looking in the wrong place."""
    refused = ClientError({"Error": {"Code": "403", "Message": "Forbidden"}}, "HeadObject")
    with patch.object(storage, "head_object", autospec=True, side_effect=refused):
        with pytest.raises(ClientError):
            has_arrived_in_storage(pending_file)


@pytest.mark.parametrize(
    "call_storage",
    [
        pytest.param(has_arrived_in_storage, id="check-upload"),
        pytest.param(lambda file: delete_from_storage(file.file_id), id="delete"),
    ],
)
def test_our_own_storage_calls_use_the_internal_address(pending_file, storage, call_storage):
    """The address for browsers may lead nowhere from our own servers. In Docker it's
    `localhost`, which inside the backend container is the backend itself."""
    call_storage(pending_file)

    assert storage.addresses == [os.environ["S3_BUCKET_URL"]]


def test_delete_from_storage_uses_the_file_id_as_key(stored_file, storage):
    """The database and storage only share this ID. With any other key, the file would stay
    in storage forever."""
    delete_from_storage(stored_file.file_id)

    assert storage.deleted == [str(stored_file.file_id)]
