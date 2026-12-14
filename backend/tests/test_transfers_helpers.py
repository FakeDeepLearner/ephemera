from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from botocore.exceptions import ClientError
from django.contrib.auth.hashers import check_password
from django.utils import timezone
from rest_framework import status

from transfers.helpers import (
    PRESIGNED_URL_LIFETIME,
    create_download_links,
    create_uploads,
    delete_from_storage,
    get_download_count_for_recipient,
    get_storage_client,
    get_transfer_recipient,
    has_arrived_in_storage,
    issue_recipient_code,
    issue_recipient_password,
    send_files_added_email,
    send_files_received_email,
)
from transfers.models import FileDownload
from utils import ApiError

pytestmark = pytest.mark.django_db


@pytest.fixture
def signing_storage(monkeypatch):
    """The real S3 client. Signing a link happens locally, so nothing is contacted."""
    for name, value in {
        "S3_BUCKET_URL": "http://storage.internal:9000",
        "S3_PUBLIC_URL": "https://files.example.com",
        "S3_BUCKET_NAME": "test-bucket",
        "S3_REGION_NAME": "us-east-1",
        "AWS_ACCESS_KEY_ID": "test-key",
        "AWS_SECRET_ACCESS_KEY": "test-secret",
    }.items():
        monkeypatch.setenv(name, value)
    # Clients are kept between calls. One made with other variables must not leak in or out.
    get_storage_client.cache_clear()
    yield
    get_storage_client.cache_clear()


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


# Codes and passwords


@pytest.mark.parametrize(
    "number, code",
    [
        pytest.param(0, "000000", id="lowest"),
        pytest.param(42, "000042", id="leading-zeros"),
        pytest.param(999_999, "999999", id="highest"),
    ],
)
def test_issue_recipient_code_always_sends_six_digits(
    locked_transfer_recipient, email_sender, mailoutbox, number, code
):
    """A small number is padded with zeros. Without them, the code would be refused as
    malformed when the recipient types it in."""
    with patch("transfers.helpers.secrets.randbelow", autospec=True, return_value=number) as randbelow:
        issue_recipient_code(locked_transfer_recipient)

    # A smaller range would make the code easier to guess.
    randbelow.assert_called_once_with(1_000_000)
    assert f"Your code is: {code}\n" in mailoutbox[0].body
    locked_transfer_recipient.refresh_from_db()
    assert check_password(code, locked_transfer_recipient.code_hash)


def test_issue_recipient_code_expires_after_five_minutes(
    locked_transfer_recipient, email_sender, mailoutbox
):
    """The lifetime has to match what the email says."""
    frozen_now = timezone.now()
    with patch("transfers.helpers.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        issue_recipient_code(locked_transfer_recipient)

    locked_transfer_recipient.refresh_from_db()
    assert locked_transfer_recipient.code_expires_at == frozen_now + timedelta(minutes=5)
    assert "5 minutes" in mailoutbox[0].body


def test_issue_recipient_password_sends_the_password_with_the_link(
    locked_transfer_recipient, email_sender, mailoutbox, settings
):
    """This email is the only place where the password exists, and it can't be sent again.
    So it has to be complete."""
    settings.FRONTEND_URL = "https://ephemera.example.com"
    with patch("transfers.helpers.secrets.token_urlsafe", autospec=True, return_value="generated"):
        issue_recipient_password(locked_transfer_recipient)

    [sent] = mailoutbox
    assert sent.to == ["locked@example.com"]
    assert "The password is: generated\n" in sent.body
    assert f"https://ephemera.example.com/t/{locked_transfer_recipient.recipient_id}\n" in sent.body


# Emails


@pytest.mark.parametrize(
    "send_email, subject",
    [
        pytest.param(send_files_received_email, "You have received files", id="new-transfer"),
        pytest.param(send_files_added_email, "New files have been added for you", id="files-added"),
    ],
)
def test_transfer_email_links_to_the_recipient_page(
    transfer_recipient, email_sender, mailoutbox, settings, send_email, subject
):
    """The link leads to the React app, not to this API. The ID in it is the recipient's
    only way in."""
    settings.FRONTEND_URL = "https://ephemera.example.com"

    send_email(transfer_recipient.destination_email, transfer_recipient.recipient_id)

    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    assert sent.from_email == email_sender
    assert sent.subject == subject
    assert sent.body.endswith(f"https://ephemera.example.com/t/{transfer_recipient.recipient_id}")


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


def test_create_uploads_signs_the_size_into_the_link(transfer, signing_storage):
    """Because the size is signed, storage refuses a file of any other size. Otherwise
    someone could announce 1 KB and upload 5 GB."""
    [upload] = create_uploads(transfer, [{"file_name": "a.txt", "file_size": 1024}])

    query = parse_qs(urlsplit(upload.upload_url).query)
    assert "content-length" in query["X-Amz-SignedHeaders"][0].split(";")
    assert query["X-Amz-Expires"] == [str(int(PRESIGNED_URL_LIFETIME.total_seconds()))]


def test_storage_links_use_the_address_that_browsers_can_reach(transfer, signing_storage):
    """The address is part of the signature, so a link signed for the internal one can't be
    repaired afterwards."""
    [upload] = create_uploads(transfer, [{"file_name": "a.txt", "file_size": 1024}])

    url = urlsplit(upload.upload_url)
    assert (url.scheme, url.netloc) == ("https", "files.example.com")
    assert url.path == f"/test-bucket/{upload.file_id}"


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
    transfer_recipient, stored_file, signing_storage, file_name, disposition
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


def test_download_link_expires_after_the_given_lifetime(
    transfer_recipient, stored_file, signing_storage
):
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
    # The `storage` fixture accepts any address, so this records which one was asked for.
    with patch(
        "transfers.helpers.get_storage_client", autospec=True, return_value=storage
    ) as get_client:
        call_storage(pending_file)

    get_client.assert_called_once_with("http://storage.internal:9000")


def test_delete_from_storage_uses_the_file_id_as_key(stored_file, storage):
    """The database and storage only share this ID. With any other key, the file would stay
    in storage forever."""
    delete_from_storage(stored_file.file_id)

    assert storage.deleted == [str(stored_file.file_id)]
