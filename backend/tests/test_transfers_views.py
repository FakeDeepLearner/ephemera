import re
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.hashers import check_password, make_password
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from transfers.models import FileDownload, FileTransfer, FileTransferRecipient, StoredFile

pytestmark = pytest.mark.django_db

# Well formed, so the routes match it, but never generated.
UNKNOWN_ID = uuid.UUID(int=0)

NEW_FILE = {"file_name": "new.pdf", "file_size": 10}


def call(client, method, url, data=None):
    """GET requests carry their input in the query string, all others as JSON."""
    if method == "get":
        return client.get(url, data)
    return getattr(client, method)(url, data, format="json")


def database_state():
    """Every row of the app, to prove that a refused request changed nothing."""
    models = (FileTransfer, StoredFile, FileTransferRecipient, FileDownload)
    return [list(model.objects.order_by("pk").values()) for model in models]


def code_in(email):
    return re.search(r"\b\d{6}\b", email.body).group()


@pytest.fixture
def recipient_with_code(locked_transfer_recipient):
    """Has just been emailed the code 123456, which is their first."""
    locked_transfer_recipient.code_hash = make_password("123456")
    locked_transfer_recipient.code_expires_at = timezone.now() + timedelta(minutes=5)
    locked_transfer_recipient.codes_sent = 1
    locked_transfer_recipient.save()
    return locked_transfer_recipient


# --- Who may use the sender's endpoints ---

# Everything that works on one object: method, URL name, which ID it takes, and valid input.
# With valid input, only the access rules can be the reason for a refusal.
OWNED_OBJECT_ENDPOINTS = [
    pytest.param(
        "post", "file-transfer-add-files", "transfer", {"files": [NEW_FILE]}, id="add-files"
    ),
    pytest.param("post", "file-transfer-complete", "transfer", {}, id="complete"),
    pytest.param("patch", "file-transfer-revoke", "transfer", {}, id="revoke-transfer"),
    pytest.param("delete", "file-transfer-delete", "transfer", {}, id="delete-transfer"),
    pytest.param("delete", "file-transfer-remove-file", "file", {}, id="remove-file"),
    pytest.param("patch", "file-recipient-revoke", "recipient", {}, id="revoke-recipient"),
    pytest.param("delete", "file-recipient-delete", "recipient", {}, id="delete-recipient"),
    pytest.param(
        "get", "file-recipient-usage-statistics", "recipient", {"timespan": "Last Hour"},
        id="statistics",
    ),
]


@pytest.fixture
def owned_ids(transfer, stored_file, pending_file, transfer_recipient, storage):
    """The IDs of a transfer on which every endpoint above would succeed for its sender."""
    # The upload has arrived, so "complete" has something to do.
    storage.sizes[str(pending_file.file_id)] = pending_file.file_size
    return {
        "transfer": transfer.transfer_id,
        "file": pending_file.file_id,
        "recipient": transfer_recipient.recipient_id,
    }


@pytest.mark.parametrize("method, url_name, id_of, data", OWNED_OBJECT_ENDPOINTS)
def test_sender_endpoint_works_for_the_sender(
    authenticated_client, owned_ids, method, url_name, id_of, data
):
    """The counterpart of the refusals below. It shows that those happen because of who is
    asking, and not because the request itself was wrong."""
    url = reverse(f"transfers:{url_name}", args=[owned_ids[id_of]])

    response = call(authenticated_client, method, url, data)

    assert status.is_success(response.status_code), response.data


@pytest.mark.parametrize("method, url_name, id_of, data", OWNED_OBJECT_ENDPOINTS)
def test_sender_endpoint_hides_objects_of_other_users(
    other_client, owned_ids, storage, django_capture_on_commit_callbacks,
    method, url_name, id_of, data,
):
    """Someone else's object looks exactly like one that doesn't exist, so nobody can find
    out which IDs are real."""
    before = database_state()

    with django_capture_on_commit_callbacks(execute=True):
        response = call(
            other_client, method, reverse(f"transfers:{url_name}", args=[owned_ids[id_of]]), data
        )
        unknown = call(
            other_client, method, reverse(f"transfers:{url_name}", args=[UNKNOWN_ID]), data
        )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert (unknown.status_code, unknown.data) == (response.status_code, response.data)
    assert database_state() == before
    assert storage.deleted == []


@pytest.mark.parametrize("method, url_name, id_of, data", OWNED_OBJECT_ENDPOINTS)
def test_sender_endpoint_requires_login(
    unauthenticated_client, owned_ids, method, url_name, id_of, data
):
    """Recipients know the recipient ID, and it must not let them manage the transfer."""
    before = database_state()

    response = call(
        unauthenticated_client, method,
        reverse(f"transfers:{url_name}", args=[owned_ids[id_of]]), data,
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert database_state() == before


@pytest.mark.parametrize(
    "method, url_name",
    [
        pytest.param("get", "file-transfer-list", id="list"),
        pytest.param("post", "file-transfer-create", id="create"),
    ],
)
def test_list_and_create_require_login(unauthenticated_client, method, url_name):
    """These two have no object to protect, but every transfer needs a sender."""
    response = call(unauthenticated_client, method, reverse(f"transfers:{url_name}"), {})

    assert response.status_code == status.HTTP_403_FORBIDDEN


# --- Listing transfers ---


def test_list_returns_only_own_transfers(authenticated_client, other_user, transfer):
    """Another sender's transfer appears neither in the results nor in the count."""
    FileTransfer.objects.create(
        associated_user=other_user, expires_at=timezone.now() + timedelta(hours=1)
    )

    response = authenticated_client.get(reverse("transfers:file-transfer-list"))

    assert response.status_code == status.HTTP_200_OK
    assert response.data["count"] == 1
    assert response.data["results"][0]["transfer_id"] == str(transfer.transfer_id)


def test_list_includes_files_and_recipients(
    authenticated_client, stored_file, pending_file, transfer_recipient
):
    """The sender also sees files that haven't finished uploading, so that they can remove
    an upload that failed."""
    response = authenticated_client.get(reverse("transfers:file-transfer-list"))

    [listed] = response.data["results"]
    assert [file["file_name"] for file in listed["files"]] == ["report.pdf", "still-uploading.pdf"]
    assert [item["destination_email"] for item in listed["recipients"]] == ["recipient@example.com"]


def test_list_shows_newest_first(authenticated_client, user):
    """The order follows created_at, whatever order the rows were created in."""
    now = timezone.now()
    ids_by_age = {}
    for hours_ago in (2, 1, 3):
        transfer = FileTransfer.objects.create(
            associated_user=user, expires_at=now + timedelta(hours=1)
        )
        # auto_now_add ignores a value passed to create(), so it's set afterwards.
        transfer.created_at = now - timedelta(hours=hours_ago)
        transfer.save(update_fields=["created_at"])
        ids_by_age[hours_ago] = str(transfer.transfer_id)

    response = authenticated_client.get(reverse("transfers:file-transfer-list"))

    listed = [item["transfer_id"] for item in response.data["results"]]
    assert listed == [ids_by_age[1], ids_by_age[2], ids_by_age[3]]


def test_list_is_split_into_pages(authenticated_client, user):
    """`next` leads to the following page, and the last page has none."""
    for _ in range(2):
        FileTransfer.objects.create(
            associated_user=user, expires_at=timezone.now() + timedelta(hours=1)
        )
    url = reverse("transfers:file-transfer-list")

    first = authenticated_client.get(url, {"page_size": 1})
    last = authenticated_client.get(url, {"page_size": 1, "page_number": 2})

    assert first.data["count"] == 2
    assert first.data["next"] is not None
    assert last.data["next"] is None
    assert first.data["results"][0]["transfer_id"] != last.data["results"][0]["transfer_id"]


def test_list_limits_the_page_size(authenticated_client, user):
    """Every transfer comes with its files and recipients, so nobody gets to ask for all of
    them in one request."""
    expires_at = timezone.now() + timedelta(hours=1)
    # One more than the limit of 100.
    FileTransfer.objects.bulk_create(
        [FileTransfer(associated_user=user, expires_at=expires_at) for _ in range(101)]
    )

    response = authenticated_client.get(
        reverse("transfers:file-transfer-list"), {"page_size": 101}
    )

    assert response.data["count"] == 101
    assert len(response.data["results"]) == 100


# --- Creating a transfer ---


@pytest.fixture
def new_transfer():
    """Valid input for creating a transfer."""
    return {
        "expires_at": (timezone.now() + timedelta(hours=2)).isoformat(),
        "recipients": [
            {"destination_email": "one@example.com", "is_password_protected": False},
            {"destination_email": "two@example.com", "is_password_protected": True},
        ],
        # Not in alphabetical order, so a test can tell the order of the request from the
        # order in which files are normally shown.
        "files": [{"file_name": "b.txt", "file_size": 2}, {"file_name": "a.txt", "file_size": 1}],
    }


def test_create_stores_the_transfer_as_not_sent(authenticated_client, user, storage, new_transfer):
    """Everything is saved under the sender's account, but nothing counts as uploaded or
    sent yet."""
    response = authenticated_client.post(
        reverse("transfers:file-transfer-create"), new_transfer, format="json"
    )

    assert response.status_code == status.HTTP_201_CREATED
    transfer = FileTransfer.objects.get(transfer_id=response.data["transfer"]["transfer_id"])
    assert transfer.associated_user == user
    assert transfer.expires_at == datetime.fromisoformat(new_transfer["expires_at"])
    assert transfer.sent_at is None
    assert list(transfer.files.values_list("file_name", "file_size", "uploaded_at")) == [
        ("a.txt", 1, None), ("b.txt", 2, None),
    ]
    assert set(transfer.recipients.values_list("destination_email", "is_password_protected")) == {
        ("one@example.com", False), ("two@example.com", True),
    }


def test_create_returns_an_upload_link_per_file_in_request_order(
    authenticated_client, storage, new_transfer
):
    """The browser matches links to files by their position. In any other order, two files
    would end up under each other's name."""
    response = authenticated_client.post(
        reverse("transfers:file-transfer-create"), new_transfer, format="json"
    )

    uploads = response.data["uploads"]
    names = [StoredFile.objects.get(file_id=upload["file_id"]).file_name for upload in uploads]
    assert names == ["b.txt", "a.txt"]
    for upload in uploads:
        assert f"/{upload['file_id']}?operation=put_object" in upload["upload_url"]


def test_create_emails_nobody(
    authenticated_client, storage, email_sender, mailoutbox, new_transfer,
    django_capture_on_commit_callbacks,
):
    """The files haven't been uploaded yet, so a recipient who got the link now would find
    nothing."""
    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.post(
            reverse("transfers:file-transfer-create"), new_transfer, format="json"
        )

    assert response.status_code == status.HTTP_201_CREATED
    assert mailoutbox == []


def test_create_expires_after_a_day_by_default(authenticated_client, storage, new_transfer):
    """The expiry date is optional."""
    del new_transfer["expires_at"]
    earliest = timezone.now() + timedelta(hours=24)

    response = authenticated_client.post(
        reverse("transfers:file-transfer-create"), new_transfer, format="json"
    )

    assert response.status_code == status.HTTP_201_CREATED
    # The view reads the clock a moment after this test does, so the two can't be equal.
    latest = timezone.now() + timedelta(hours=24)
    assert earliest <= FileTransfer.objects.get().expires_at <= latest


@pytest.mark.parametrize(
    "field, bad_value",
    [
        pytest.param("files", [], id="no-files"),
        pytest.param("recipients", [], id="no-recipients"),
        pytest.param("expires_at", "2020-01-01T00:00:00Z", id="expiry-in-the-past"),
    ],
)
def test_create_refuses_invalid_input(
    authenticated_client, storage, new_transfer, field, bad_value
):
    """The serializer tests cover every rule. This shows that the view applies them before
    it saves anything."""
    response = authenticated_client.post(
        reverse("transfers:file-transfer-create"),
        {**new_transfer, field: bad_value}, format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {field}
    assert not FileTransfer.objects.exists()


# --- Adding files and completing uploads ---


def test_add_files_keeps_the_existing_files(authenticated_client, transfer, stored_file, storage):
    """New files join the ones that were already sent. They wait for their upload to be
    confirmed, while the existing ones stay available."""
    response = authenticated_client.post(
        reverse("transfers:file-transfer-add-files", args=[transfer.transfer_id]),
        {"files": [NEW_FILE]}, format="json",
    )

    assert response.status_code == status.HTTP_201_CREATED
    assert list(transfer.files.values_list("file_name", "uploaded_at")) == [
        ("new.pdf", None), ("report.pdf", stored_file.uploaded_at),
    ]
    [upload] = response.data["uploads"]
    assert upload["file_id"] == str(StoredFile.objects.get(file_name="new.pdf").file_id)


def test_add_files_requires_a_file(authenticated_client, transfer, storage):
    """An empty list is a mistake, so it's reported instead of doing nothing."""
    response = authenticated_client.post(
        reverse("transfers:file-transfer-add-files", args=[transfer.transfer_id]),
        {"files": []}, format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"files"}


def test_add_files_works_on_a_revoked_transfer(authenticated_client, transfer, storage):
    """Revoking can be undone, so a sender may first correct the files and then restore the
    transfer."""
    transfer.revoked = True
    transfer.save(update_fields=["revoked"])

    response = authenticated_client.post(
        reverse("transfers:file-transfer-add-files", args=[transfer.transfer_id]),
        {"files": [NEW_FILE]}, format="json",
    )

    assert response.status_code == status.HTTP_201_CREATED


@pytest.mark.parametrize(
    "url_name, data",
    [
        pytest.param("file-transfer-add-files", {"files": [NEW_FILE]}, id="add-files"),
        pytest.param("file-transfer-complete", {}, id="complete"),
    ],
)
@pytest.mark.parametrize(
    "offset",
    [
        pytest.param(timedelta(0), id="expires-exactly-now"),
        pytest.param(timedelta(days=-1), id="expired-yesterday"),
    ],
)
def test_expired_transfer_takes_no_more_files(
    authenticated_client, transfer, pending_file, storage, url_name, data, offset
):
    """Nobody could ever download them."""
    storage.sizes[str(pending_file.file_id)] = pending_file.file_size
    frozen_now = timezone.now()
    transfer.expires_at = frozen_now + offset
    transfer.save(update_fields=["expires_at"])
    before = database_state()

    # Without a frozen clock, the exactly-now case would pass even if the check were `<`.
    with patch("transfers.views.manage_files.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        response = authenticated_client.post(
            reverse(f"transfers:{url_name}", args=[transfer.transfer_id]), data, format="json"
        )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert "expired" in response.data["detail"]
    assert database_state() == before


@pytest.fixture
def unsent_transfer(transfer, pending_file, transfer_recipient, storage):
    """A new transfer whose only file has just arrived in storage."""
    transfer.sent_at = None
    transfer.save(update_fields=["sent_at"])
    storage.sizes[str(pending_file.file_id)] = pending_file.file_size
    return transfer


def complete_url(transfer):
    return reverse("transfers:file-transfer-complete", args=[transfer.transfer_id])


def test_first_complete_makes_the_files_available(
    authenticated_client, unsent_transfer, pending_file
):
    """From here on, recipients can open the transfer and see the files."""
    response = authenticated_client.post(complete_url(unsent_transfer), {}, format="json")

    assert response.status_code == status.HTTP_200_OK
    unsent_transfer.refresh_from_db()
    pending_file.refresh_from_db()
    assert unsent_transfer.sent_at is not None
    assert pending_file.uploaded_at == unsent_transfer.sent_at
    # The response shows the new state, so the frontend doesn't have to ask again.
    assert response.data["sent_at"] is not None
    assert response.data["files"][0]["uploaded_at"] is not None


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({}, id="no-choice"),
        pytest.param({"notify_recipients": False}, id="notify-off"),
        pytest.param({"notify_recipients": True}, id="notify-on"),
    ],
)
def test_first_complete_emails_every_recipient_their_own_link(
    authenticated_client, unsent_transfer, transfer_recipient, locked_transfer_recipient,
    email_sender, mailoutbox, django_capture_on_commit_callbacks, data,
):
    """The link is the only way in, so the first email goes out whatever the sender chose.
    The choice is about files that are added later."""
    # The emails wait for the commit, which never happens inside a test on its own.
    with django_capture_on_commit_callbacks(execute=True):
        authenticated_client.post(complete_url(unsent_transfer), data, format="json")

    assert len(mailoutbox) == 2
    emails = {email.to[0]: email for email in mailoutbox}
    for recipient in (transfer_recipient, locked_transfer_recipient):
        email = emails[recipient.destination_email]
        assert email.subject == "You have received files"
        assert str(recipient.recipient_id) in email.body


@pytest.mark.parametrize(
    "data, subjects",
    [
        pytest.param({}, [], id="no-choice"),
        pytest.param({"notify_recipients": False}, [], id="notify-off"),
        pytest.param(
            {"notify_recipients": True}, ["New files have been added for you"], id="notify-on"
        ),
    ],
)
def test_later_complete_emails_recipients_only_on_request(
    authenticated_client, transfer, stored_file, pending_file, transfer_recipient, storage,
    email_sender, mailoutbox, django_capture_on_commit_callbacks, data, subjects,
):
    """The transfer was sent before, so the sender decides whether the added files are worth
    an email."""
    storage.sizes[str(pending_file.file_id)] = pending_file.file_size

    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.post(complete_url(transfer), data, format="json")

    assert response.status_code == status.HTTP_200_OK
    assert [email.subject for email in mailoutbox] == subjects
    # The files become available either way.
    pending_file.refresh_from_db()
    assert pending_file.uploaded_at is not None


def test_later_complete_keeps_the_original_sent_date(
    authenticated_client, transfer, pending_file, storage
):
    """`sent_at` is the moment the recipients got their link."""
    storage.sizes[str(pending_file.file_id)] = pending_file.file_size
    sent_at = transfer.sent_at

    authenticated_client.post(complete_url(transfer), {}, format="json")

    transfer.refresh_from_db()
    assert transfer.sent_at == sent_at


def test_later_complete_leaves_the_earlier_files_alone(
    authenticated_client, transfer, stored_file, pending_file, storage
):
    """The sender sees when each file arrived. Adding one file must not change that date for
    the others."""
    storage.sizes[str(pending_file.file_id)] = pending_file.file_size
    uploaded_at = stored_file.uploaded_at

    response = authenticated_client.post(complete_url(transfer), {}, format="json")

    # Without this, a refused request would pass as well, because it changes nothing.
    assert response.status_code == status.HTTP_200_OK
    stored_file.refresh_from_db()
    assert stored_file.uploaded_at == uploaded_at


def test_complete_skips_revoked_recipients(
    authenticated_client, unsent_transfer, transfer_recipient, locked_transfer_recipient,
    email_sender, mailoutbox, django_capture_on_commit_callbacks,
):
    """Their link wouldn't open anything."""
    transfer_recipient.revoked = True
    transfer_recipient.save(update_fields=["revoked"])

    with django_capture_on_commit_callbacks(execute=True):
        authenticated_client.post(complete_url(unsent_transfer), {}, format="json")

    assert [email.to for email in mailoutbox] == [[locked_transfer_recipient.destination_email]]


def test_complete_continues_after_a_failed_email(
    authenticated_client, unsent_transfer, locked_transfer_recipient, email_sender,
    django_capture_on_commit_callbacks,
):
    """One address that doesn't work must not keep the link from everyone else."""
    # The first call fails and the second one works.
    with patch("transfers.helpers.send_mail", autospec=True, side_effect=[OSError, 1]) as send_mail:
        with django_capture_on_commit_callbacks(execute=True):
            response = authenticated_client.post(complete_url(unsent_transfer), {}, format="json")

    assert response.status_code == status.HTTP_200_OK
    assert send_mail.call_count == 2


@pytest.mark.parametrize(
    "size_in_storage",
    [pytest.param(None, id="never-uploaded"), pytest.param(1, id="wrong-size")],
)
def test_complete_refuses_while_a_file_is_missing(
    authenticated_client, unsent_transfer, pending_file, storage, email_sender, mailoutbox,
    django_capture_on_commit_callbacks, size_in_storage,
):
    """All or nothing. Recipients shouldn't be told about files of which only some arrived."""
    missing = StoredFile.objects.create(
        associated_transfer=unsent_transfer, file_name="missing.txt", file_size=5
    )
    if size_in_storage is not None:
        storage.sizes[str(missing.file_id)] = size_in_storage
    before = database_state()

    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.post(complete_url(unsent_transfer), {}, format="json")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    # The sender learns which file to upload again, and only that one.
    assert "missing.txt" in response.data["detail"]
    assert pending_file.file_name not in response.data["detail"]
    assert database_state() == before
    assert mailoutbox == []


def test_complete_refuses_when_nothing_is_waiting(
    authenticated_client, transfer, stored_file, transfer_recipient, storage, email_sender,
    mailoutbox, django_capture_on_commit_callbacks,
):
    """Otherwise calling it again would email the recipients again, as often as someone
    likes."""
    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.post(
            complete_url(transfer), {"notify_recipients": True}, format="json"
        )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert "no uploads left" in response.data["detail"]
    assert mailoutbox == []


@pytest.mark.parametrize(
    "was_sent, data",
    [
        pytest.param(False, {}, id="first-time"),
        pytest.param(True, {"notify_recipients": True}, id="later-with-email"),
    ],
)
def test_complete_refuses_to_email_about_a_revoked_transfer(
    authenticated_client, unsent_transfer, email_sender, mailoutbox,
    django_capture_on_commit_callbacks, was_sent, data,
):
    """The link in the email wouldn't work."""
    unsent_transfer.sent_at = timezone.now() if was_sent else None
    unsent_transfer.revoked = True
    unsent_transfer.save(update_fields=["sent_at", "revoked"])
    before = database_state()

    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.post(complete_url(unsent_transfer), data, format="json")

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert "revoked" in response.data["detail"]
    assert database_state() == before
    assert mailoutbox == []


def test_complete_works_on_a_revoked_transfer_without_an_email(
    authenticated_client, transfer, pending_file, storage
):
    """A sender can correct the files of a revoked transfer before restoring it."""
    storage.sizes[str(pending_file.file_id)] = pending_file.file_size
    transfer.revoked = True
    transfer.save(update_fields=["revoked"])

    response = authenticated_client.post(complete_url(transfer), {}, format="json")

    assert response.status_code == status.HTTP_200_OK
    pending_file.refresh_from_db()
    assert pending_file.uploaded_at is not None


# --- Removing files ---


def remove_file_url(stored_file):
    return reverse("transfers:file-transfer-remove-file", args=[stored_file.file_id])


def test_remove_file_deletes_it_from_the_database_and_storage(
    authenticated_client, transfer, stored_file, storage, django_capture_on_commit_callbacks
):
    """The other files of the transfer stay."""
    kept = StoredFile.objects.create(
        associated_transfer=transfer, file_name="kept.txt", file_size=1, uploaded_at=timezone.now()
    )

    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.delete(remove_file_url(stored_file))

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert list(transfer.files.all()) == [kept]
    assert storage.deleted == [str(stored_file.file_id)]


def test_remove_file_waits_for_the_commit_before_touching_storage(
    authenticated_client, transfer, stored_file, storage, django_capture_on_commit_callbacks
):
    """Deleting from storage can't be undone. If the request fails at the very end, the row
    comes back, and then the file has to be there as well."""
    StoredFile.objects.create(
        associated_transfer=transfer, file_name="kept.txt", file_size=1, uploaded_at=timezone.now()
    )

    # The callbacks are collected here, but not run.
    with django_capture_on_commit_callbacks() as callbacks:
        authenticated_client.delete(remove_file_url(stored_file))

    assert len(callbacks) == 1
    assert storage.deleted == []


@pytest.mark.parametrize(
    "has_pending_file",
    [
        pytest.param(False, id="only-file"),
        # Recipients can't see a pending file, so for them the transfer would be empty.
        pytest.param(True, id="others-still-uploading"),
    ],
)
def test_remove_file_refuses_the_last_available_file(
    authenticated_client, transfer, stored_file, storage, django_capture_on_commit_callbacks,
    has_pending_file,
):
    """Recipients would open an empty transfer. To take everything back, the sender deletes
    or revokes it."""
    if has_pending_file:
        StoredFile.objects.create(associated_transfer=transfer, file_name="b.txt", file_size=1)
    before = database_state()

    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.delete(remove_file_url(stored_file))

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "at least one file" in response.data["detail"]
    assert database_state() == before
    assert storage.deleted == []


def test_remove_file_refuses_the_only_file_of_an_unsent_transfer(
    authenticated_client, unsent_transfer, pending_file
):
    """The same rule applies before anything has been uploaded."""
    response = authenticated_client.delete(remove_file_url(pending_file))

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert StoredFile.objects.filter(pk=pending_file.pk).exists()


def test_remove_file_can_cancel_a_failed_upload(
    authenticated_client, transfer, stored_file, pending_file, storage
):
    """A file that never arrives blocks "complete" for all the others, so the sender must be
    able to take it out."""
    response = authenticated_client.delete(remove_file_url(pending_file))

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert list(transfer.files.all()) == [stored_file]


def test_remove_file_can_replace_a_failed_upload_before_the_first_email(
    authenticated_client, unsent_transfer, pending_file
):
    """An upload link can't be renewed, so the sender adds the file again and then removes the
    one that's stuck. In a new transfer neither of them has arrived, and the replacement still
    has to count as the file that's left."""
    replacement = StoredFile.objects.create(
        associated_transfer=unsent_transfer, file_name="again.pdf", file_size=2048
    )

    response = authenticated_client.delete(remove_file_url(pending_file))

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert list(unsent_transfer.files.all()) == [replacement]


# --- Revoking and deleting ---


@pytest.mark.parametrize("target", ["transfer", "recipient"])
def test_revoke_switches_back_and_forth(
    authenticated_client, transfer, transfer_recipient, target
):
    """The same request revokes and restores, which is how the one button in the frontend
    works."""
    obj = {"transfer": transfer, "recipient": transfer_recipient}[target]
    url = reverse(f"transfers:file-{target}-revoke", args=[obj.pk])

    states = []
    for _ in range(2):
        response = authenticated_client.patch(url)
        assert response.status_code == status.HTTP_200_OK
        obj.refresh_from_db()
        states.append(obj.revoked)

    assert states == [True, False]


def test_revoking_a_recipient_saves_nothing_else(authenticated_client, transfer_recipient):
    """The recipient may be getting their password at this very moment. Saving all fields
    would overwrite it with the old, empty value."""
    with patch.object(FileTransferRecipient, "save", autospec=True) as save:
        authenticated_client.patch(
            reverse("transfers:file-recipient-revoke", args=[transfer_recipient.recipient_id])
        )

    save.assert_called_once_with(transfer_recipient, update_fields=["revoked"])


def test_delete_transfer_removes_all_its_files_from_storage(
    authenticated_client, transfer, stored_file, pending_file, transfer_recipient, storage,
    django_capture_on_commit_callbacks,
):
    """That includes files that weren't confirmed, because they may have arrived anyway.
    Once the rows are gone, nobody knows which files to delete."""
    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.delete(
            reverse("transfers:file-transfer-delete", args=[transfer.transfer_id])
        )

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert not FileTransfer.objects.exists()
    assert not FileTransferRecipient.objects.exists()
    assert set(storage.deleted) == {str(stored_file.file_id), str(pending_file.file_id)}


def test_delete_transfer_continues_after_a_storage_error(
    authenticated_client, transfer, stored_file, pending_file, storage,
    django_capture_on_commit_callbacks,
):
    """The rows are gone by then, so nothing would remember the remaining files. One that
    can't be deleted must not leave the others in storage forever."""
    # The first call fails and the second one works.
    with patch.object(
        storage, "delete_object", autospec=True, side_effect=[OSError, None]
    ) as delete_object:
        with django_capture_on_commit_callbacks(execute=True):
            response = authenticated_client.delete(
                reverse("transfers:file-transfer-delete", args=[transfer.transfer_id])
            )

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert {attempt.kwargs["Key"] for attempt in delete_object.call_args_list} == {
        str(stored_file.file_id), str(pending_file.file_id),
    }


def test_delete_recipient_keeps_the_files_for_the_others(
    authenticated_client, stored_file, transfer_recipient, locked_transfer_recipient, storage,
    django_capture_on_commit_callbacks,
):
    """All recipients share the same files."""
    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.delete(
            reverse("transfers:file-recipient-delete", args=[transfer_recipient.recipient_id])
        )

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert list(FileTransferRecipient.objects.all()) == [locked_transfer_recipient]
    assert StoredFile.objects.filter(pk=stored_file.pk).exists()
    assert storage.deleted == []


# --- Statistics ---


def statistics_url(recipient):
    return reverse("transfers:file-recipient-usage-statistics", args=[recipient.recipient_id])


def test_statistics_count_only_this_recipients_downloads(
    authenticated_client, transfer, stored_file, transfer_recipient, locked_transfer_recipient
):
    """Downloads of the same files by others don't count. The helper tests cover the
    timespans."""
    for recipient in (transfer_recipient, transfer_recipient, locked_transfer_recipient):
        FileDownload.objects.create(recipient=recipient, stored_file=stored_file)

    response = authenticated_client.get(
        statistics_url(transfer_recipient), {"timespan": "Last Hour"}
    )

    assert response.status_code == status.HTTP_200_OK
    assert set(response.data) == {
        "recipient_id", "transfer_id", "usage_count", "created_at", "revoked",
    }
    assert response.data["recipient_id"] == str(transfer_recipient.recipient_id)
    assert response.data["transfer_id"] == str(transfer.transfer_id)
    assert response.data["usage_count"] == 2
    assert response.data["revoked"] is False


@pytest.mark.parametrize(
    "query",
    [pytest.param({}, id="missing"), pytest.param({"timespan": "Last Year"}, id="unknown")],
)
def test_statistics_require_a_known_timespan(authenticated_client, transfer_recipient, query):
    """There is no default, so the caller always knows what was counted."""
    response = authenticated_client.get(statistics_url(transfer_recipient), query)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"timespan"}


# --- Who may use the recipient's endpoints ---

VIEW = pytest.param("get", "file-transfer-view", {}, id="view")
# These take the password along with the request.
PASSWORD_ENDPOINTS = [
    pytest.param("post", "file-transfer-view-with-password", {}, id="view-with-password"),
    pytest.param("post", "file-download", {}, id="download"),
    pytest.param("post", "file-download-all", {}, id="download-all"),
]
CODE_ENDPOINTS = [
    pytest.param("post", "file-recipient-request-code", {}, id="request-code"),
    pytest.param("post", "file-recipient-verify-code", {"code": "123456"}, id="verify-code"),
]


def recipient_url(url_name, recipient_id, stored_file):
    """Only the single download also takes the ID of a file."""
    args = [recipient_id]
    if url_name == "file-download":
        args.append(stored_file.file_id)
    return reverse(f"transfers:{url_name}", args=args)


@pytest.mark.parametrize(
    "client_fixture",
    [
        pytest.param("unauthenticated_client", id="not-logged-in"),
        pytest.param("other_client", id="logged-in-as-someone-else"),
        pytest.param("authenticated_client", id="the-sender"),
    ],
)
@pytest.mark.parametrize("method, url_name, data", [VIEW, *PASSWORD_ENDPOINTS])
def test_recipient_endpoint_is_open_to_anyone_with_the_link(
    request, transfer_recipient, stored_file, storage, method, url_name, data, client_fixture
):
    """Recipients have no account. If they happen to be logged in, it makes no difference."""
    client = request.getfixturevalue(client_fixture)

    response = call(
        client, method, recipient_url(url_name, transfer_recipient.recipient_id, stored_file), data
    )

    assert response.status_code == status.HTTP_200_OK


@pytest.mark.parametrize(
    "target, field, get_value, message",
    [
        pytest.param("recipient", "revoked", lambda: True, "withdrawn", id="recipient-revoked"),
        pytest.param("transfer", "revoked", lambda: True, "withdrawn", id="transfer-revoked"),
        pytest.param("transfer", "sent_at", lambda: None, "not been sent", id="not-sent-yet"),
        # A function, because this list is built long before the test runs. The helper tests
        # cover the exact moment of expiry.
        pytest.param(
            "transfer", "expires_at", lambda: timezone.now() - timedelta(hours=1), "expired",
            id="expired",
        ),
    ],
)
@pytest.mark.parametrize("method, url_name, data", [VIEW, *PASSWORD_ENDPOINTS, *CODE_ENDPOINTS])
def test_recipient_endpoint_refuses_unavailable_transfer(
    unauthenticated_client, transfer, transfer_recipient, stored_file, storage, email_sender,
    mailoutbox, method, url_name, data, target, field, get_value, message,
):
    """No endpoint may be a way around these rules, and that includes getting a password."""
    obj = {"transfer": transfer, "recipient": transfer_recipient}[target]
    setattr(obj, field, get_value())
    obj.save(update_fields=[field])
    before = database_state()

    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, transfer_recipient.recipient_id, stored_file), data,
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    # All of these are 403, so the text shows which rule it was.
    assert message in response.data["detail"]
    assert database_state() == before
    assert mailoutbox == []


@pytest.mark.parametrize("method, url_name, data", [VIEW, *PASSWORD_ENDPOINTS, *CODE_ENDPOINTS])
def test_recipient_endpoint_refuses_unknown_link(
    unauthenticated_client, stored_file, storage, method, url_name, data
):
    """The usual cause is a link that was copied incompletely, so the text says so."""
    response = call(
        unauthenticated_client, method, recipient_url(url_name, UNKNOWN_ID, stored_file), data
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert "does not lead to any files" in response.data["detail"]


@pytest.mark.parametrize("method, url_name, data", [VIEW, *PASSWORD_ENDPOINTS])
def test_protected_transfer_shows_nothing_without_the_password(
    unauthenticated_client, protected_transfer_recipient, stored_file, storage,
    method, url_name, data,
):
    """Not even file names. They can give away a lot, and the link may have been forwarded."""
    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, protected_transfer_recipient.recipient_id, stored_file), data,
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert set(response.data) == {"detail"}
    assert stored_file.file_name not in response.content.decode()
    assert not FileDownload.objects.exists()


@pytest.mark.parametrize("method, url_name, data", PASSWORD_ENDPOINTS)
def test_protected_transfer_opens_with_the_password(
    unauthenticated_client, protected_transfer_recipient, stored_file, storage,
    method, url_name, data,
):
    """Nothing is remembered between requests, so each of them accepts the password."""
    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, protected_transfer_recipient.recipient_id, stored_file),
        {**data, "password": "correct-password"},
    )

    assert response.status_code == status.HTTP_200_OK
    assert stored_file.file_name in response.content.decode()


@pytest.mark.parametrize(
    "recipient_fixture",
    [
        pytest.param("protected_transfer_recipient", id="wrong-password"),
        # There is no password to compare with, and that must not let anyone in.
        pytest.param("locked_transfer_recipient", id="no-password-issued-yet"),
    ],
)
@pytest.mark.parametrize("method, url_name, data", PASSWORD_ENDPOINTS)
def test_protected_transfer_refuses_a_wrong_password(
    request, unauthenticated_client, stored_file, storage, method, url_name, data,
    recipient_fixture,
):
    """A refusal reveals as little as no password at all."""
    recipient = request.getfixturevalue(recipient_fixture)

    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, recipient.recipient_id, stored_file),
        {**data, "password": "wrong"},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "password is incorrect" in response.data["detail"]
    assert stored_file.file_name not in response.content.decode()
    assert not FileDownload.objects.exists()


@pytest.mark.parametrize("method, url_name, data", PASSWORD_ENDPOINTS)
def test_protected_transfer_reports_an_empty_password(
    unauthenticated_client, protected_transfer_recipient, stored_file, storage,
    method, url_name, data,
):
    """The recipient forgot to fill it in. The error names the field, so the page can say so
    instead of calling the password wrong."""
    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, protected_transfer_recipient.recipient_id, stored_file),
        {**data, "password": ""},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"password"}
    assert not FileDownload.objects.exists()


@pytest.mark.parametrize("method, url_name, data", [VIEW, *PASSWORD_ENDPOINTS])
def test_recipient_responses_are_not_cached(
    unauthenticated_client, transfer_recipient, stored_file, storage, method, url_name, data
):
    """File names and working download links must not stay behind on a shared computer or in
    a proxy."""
    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, transfer_recipient.recipient_id, stored_file), data,
    )

    assert response["Cache-Control"] == "no-store, private"


# --- Opening and downloading ---


def view_url(recipient):
    return reverse("transfers:file-transfer-view", args=[recipient.recipient_id])


def test_view_lists_only_uploaded_files(
    unauthenticated_client, transfer_recipient, stored_file, pending_file
):
    """A file that is still being uploaded can't be downloaded, so it isn't shown."""
    response = unauthenticated_client.get(view_url(transfer_recipient))

    assert set(response.data) == {"expires_at", "files"}
    assert [file["file_id"] for file in response.data["files"]] == [str(stored_file.file_id)]


def test_view_still_works_after_the_sender_deletes_their_account(
    unauthenticated_client, user, transfer_recipient, stored_file
):
    """The files stay available until they expire, so a transfer without a sender has to open
    like any other."""
    user.delete()

    response = unauthenticated_client.get(view_url(transfer_recipient))

    assert response.status_code == status.HTTP_200_OK
    assert [file["file_id"] for file in response.data["files"]] == [str(stored_file.file_id)]


def test_view_does_not_count_as_a_download(
    unauthenticated_client, transfer_recipient, stored_file
):
    """Email programs often open links by themselves to scan them. That must not show up in
    the sender's statistics."""
    unauthenticated_client.get(view_url(transfer_recipient))

    assert not FileDownload.objects.exists()


def test_download_returns_a_short_lived_link(
    unauthenticated_client, transfer_recipient, stored_file, storage
):
    """The link works for anyone who has it and can't be withdrawn, so it stops working after
    10 minutes."""
    response = unauthenticated_client.post(
        recipient_url("file-download", transfer_recipient.recipient_id, stored_file)
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {
        "file_id": str(stored_file.file_id),
        "file_name": "report.pdf",
        "download_url": (
            f"https://storage.example.com/{stored_file.file_id}?operation=get_object&expires=600"
        ),
    }


def test_download_is_recorded_every_time(
    unauthenticated_client, transfer_recipient, stored_file, storage
):
    """There is no limit, so the second download works as well, and the sender sees both."""
    url = recipient_url("file-download", transfer_recipient.recipient_id, stored_file)

    responses = [unauthenticated_client.post(url) for _ in range(2)]

    assert [response.status_code for response in responses] == [status.HTTP_200_OK] * 2
    assert list(FileDownload.objects.values_list("recipient", "stored_file")) == [
        (transfer_recipient.pk, stored_file.pk)
    ] * 2


@pytest.mark.parametrize("which_file", ["of-another-transfer", "still-uploading", "unknown"])
def test_download_refuses_files_outside_the_transfer(
    unauthenticated_client, other_user, transfer_recipient, stored_file, pending_file, storage,
    which_file,
):
    """A link to one transfer must never open a file of another one, even if someone gets
    hold of its ID. All of these look the same from outside."""
    other_transfer = FileTransfer.objects.create(
        associated_user=other_user,
        expires_at=timezone.now() + timedelta(hours=1),
        sent_at=timezone.now(),
    )
    other_file = StoredFile.objects.create(
        associated_transfer=other_transfer, file_name="secret.pdf", file_size=1,
        uploaded_at=timezone.now(),
    )
    file_id = {
        "of-another-transfer": other_file.file_id,
        "still-uploading": pending_file.file_id,
        "unknown": UNKNOWN_ID,
    }[which_file]

    response = unauthenticated_client.post(
        reverse("transfers:file-download", args=[transfer_recipient.recipient_id, file_id])
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert "not available" in response.data["detail"]
    assert not FileDownload.objects.exists()


def test_download_all_returns_a_link_for_each_uploaded_file(
    unauthenticated_client, transfer, transfer_recipient, stored_file, pending_file, storage
):
    """Browsers fetch only a few files at a time, so these links last 10 minutes and the last
    file in the queue still gets its turn."""
    second = StoredFile.objects.create(
        associated_transfer=transfer, file_name="second.txt", file_size=1,
        uploaded_at=timezone.now(),
    )

    response = unauthenticated_client.post(
        recipient_url("file-download-all", transfer_recipient.recipient_id, None)
    )

    assert response.status_code == status.HTTP_200_OK
    assert [link["file_name"] for link in response.data] == ["report.pdf", "second.txt"]
    assert all(link["download_url"].endswith("expires=600") for link in response.data)
    # Each file counts, the same as if it had been downloaded by itself.
    assert set(FileDownload.objects.values_list("recipient", "stored_file")) == {
        (transfer_recipient.pk, stored_file.pk), (transfer_recipient.pk, second.pk),
    }


# --- Getting the password: asking for a code ---


def request_code(client, recipient):
    return client.post(
        reverse("transfers:file-recipient-request-code", args=[recipient.recipient_id])
    )


def verify_code(client, recipient, code):
    return client.post(
        reverse("transfers:file-recipient-verify-code", args=[recipient.recipient_id]),
        {"code": code}, format="json",
    )


def test_request_code_emails_a_code_to_the_address_on_record(
    unauthenticated_client, locked_transfer_recipient, email_sender, mailoutbox
):
    """Only the intended recipient can read that inbox, which is what the code proves."""
    response = request_code(unauthenticated_client, locked_transfer_recipient)

    assert response.status_code == status.HTTP_200_OK
    [sent] = mailoutbox
    assert sent.to == ["locked@example.com"]
    locked_transfer_recipient.refresh_from_db()
    # Only the hash is stored, so the database never reveals a working code.
    assert check_password(code_in(sent), locked_transfer_recipient.code_hash)
    assert locked_transfer_recipient.codes_sent == 1


def test_request_code_does_not_reveal_the_address_or_the_code(
    unauthenticated_client, locked_transfer_recipient, email_sender, mailoutbox
):
    """Whoever is asking has the link, but may not be the recipient."""
    response = request_code(unauthenticated_client, locked_transfer_recipient)

    body = response.content.decode()
    assert "locked@example.com" not in body
    assert code_in(mailoutbox[0]) not in body


def test_request_code_replaces_the_earlier_code(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox
):
    """Only one code works at a time. Otherwise each request would add to the number of
    codes that someone could guess."""
    recipient_with_code.code_failed_attempts = 2
    recipient_with_code.save(update_fields=["code_failed_attempts"])

    # A fixed number, because a random code could happen to be 123456 again.
    with patch("transfers.helpers.secrets.randbelow", autospec=True, return_value=654321):
        request_code(unauthenticated_client, recipient_with_code)

    recipient_with_code.refresh_from_db()
    assert check_password("654321", recipient_with_code.code_hash)
    assert not check_password("123456", recipient_with_code.code_hash)
    # The new code comes with its own attempts.
    assert recipient_with_code.code_failed_attempts == 0


def test_request_code_stops_after_three_codes(
    unauthenticated_client, locked_transfer_recipient, email_sender, mailoutbox
):
    """Without a limit, someone with the link could keep guessing, or flood the recipient
    with emails."""
    responses = [request_code(unauthenticated_client, locked_transfer_recipient) for _ in range(4)]

    assert [response.status_code for response in responses] == [
        status.HTTP_200_OK, status.HTTP_200_OK, status.HTTP_200_OK, status.HTTP_403_FORBIDDEN,
    ]
    assert "No more codes" in responses[-1].data["detail"]
    assert len(mailoutbox) == 3


def test_request_code_does_not_count_a_failed_email(
    unauthenticated_client, locked_transfer_recipient, email_sender
):
    """The recipient never got that code, so it must not use up one of their three."""
    before = database_state()

    # The test client passes on an unexpected error. A real client would get a 500.
    with patch("transfers.helpers.send_mail", autospec=True, side_effect=OSError):
        with pytest.raises(OSError):
            request_code(unauthenticated_client, locked_transfer_recipient)

    assert database_state() == before


@pytest.mark.parametrize("method, url_name, data", CODE_ENDPOINTS)
def test_code_endpoint_refuses_once_the_password_was_sent(
    unauthenticated_client, protected_transfer_recipient, stored_file, email_sender, mailoutbox,
    method, url_name, data,
):
    """The password is sent once and never again."""
    before = database_state()

    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, protected_transfer_recipient.recipient_id, stored_file), data,
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert "only be sent once" in response.data["detail"]
    assert database_state() == before
    assert mailoutbox == []


@pytest.mark.parametrize("method, url_name, data", CODE_ENDPOINTS)
def test_code_endpoint_refuses_unprotected_transfer(
    unauthenticated_client, transfer_recipient, stored_file, email_sender, mailoutbox,
    method, url_name, data,
):
    """There is no password to ask for."""
    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, transfer_recipient.recipient_id, stored_file), data,
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "not password protected" in response.data["detail"]
    assert mailoutbox == []


# --- Getting the password: entering the code ---


def test_verify_code_emails_the_password(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox
):
    """The password goes to the inbox and nowhere else, not even into the response."""
    with patch("transfers.helpers.secrets.token_urlsafe", autospec=True, return_value="generated"):
        response = verify_code(unauthenticated_client, recipient_with_code, "123456")

    assert response.status_code == status.HTTP_200_OK
    assert "generated" not in response.content.decode()
    [sent] = mailoutbox
    assert sent.to == ["locked@example.com"]
    assert "generated" in sent.body
    recipient_with_code.refresh_from_db()
    assert check_password("generated", recipient_with_code.password_hash)
    assert recipient_with_code.password_created_at is not None


def test_verify_code_counts_a_wrong_attempt(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox
):
    """Raising an error would roll the count back, and then anyone could try all million
    codes. So the count has to survive the refusal."""
    response = verify_code(unauthenticated_client, recipient_with_code, "000000")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.data["detail"] == "The code is incorrect."
    recipient_with_code.refresh_from_db()
    assert recipient_with_code.code_failed_attempts == 1
    assert recipient_with_code.password_hash is None
    assert mailoutbox == []


def test_verify_code_still_works_on_the_third_attempt(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox
):
    """Two typing mistakes are allowed."""
    for _ in range(2):
        verify_code(unauthenticated_client, recipient_with_code, "000000")

    response = verify_code(unauthenticated_client, recipient_with_code, "123456")

    assert response.status_code == status.HTTP_200_OK


def test_verify_code_gives_up_on_a_code_after_three_wrong_attempts(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox
):
    """After that, not even the right code helps, and the recipient has to ask for a new
    one."""
    for _ in range(3):
        third_wrong = verify_code(unauthenticated_client, recipient_with_code, "000000")

    response = verify_code(unauthenticated_client, recipient_with_code, "123456")

    assert third_wrong.status_code == status.HTTP_400_BAD_REQUEST
    assert "ask for a new one" in third_wrong.data["detail"]
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "no longer works" in response.data["detail"]
    assert mailoutbox == []


def test_verify_code_locks_the_link_after_the_last_code(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox
):
    """Three wrong attempts on the third code end it for good. Only the sender can help now,
    by sending the files again."""
    recipient_with_code.codes_sent = 3
    recipient_with_code.save(update_fields=["codes_sent"])

    for _ in range(3):
        third_wrong = verify_code(unauthenticated_client, recipient_with_code, "000000")
    right_code = verify_code(unauthenticated_client, recipient_with_code, "123456")
    new_code = request_code(unauthenticated_client, recipient_with_code)

    for response in (third_wrong, right_code, new_code):
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "ask the sender" in response.data["detail"]
    assert mailoutbox == []


def test_verify_code_accepts_the_last_code(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox
):
    """Having used up all codes only means that no new one can be sent."""
    recipient_with_code.codes_sent = 3
    recipient_with_code.save(update_fields=["codes_sent"])

    response = verify_code(unauthenticated_client, recipient_with_code, "123456")

    assert response.status_code == status.HTTP_200_OK


@pytest.mark.parametrize(
    "offset, expected_status, emails_sent",
    [
        pytest.param(timedelta(seconds=1), status.HTTP_200_OK, 1, id="one-second-left"),
        pytest.param(timedelta(0), status.HTTP_400_BAD_REQUEST, 0, id="expires-exactly-now"),
        pytest.param(timedelta(seconds=-1), status.HTTP_400_BAD_REQUEST, 0, id="expired"),
    ],
)
def test_verify_code_checks_whether_the_code_expired(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox,
    offset, expected_status, emails_sent,
):
    """The moment of expiry itself already counts as expired."""
    frozen_now = timezone.now()
    recipient_with_code.code_expires_at = frozen_now + offset
    recipient_with_code.save(update_fields=["code_expires_at"])

    # Without a frozen clock, the exactly-now case would pass even if the check were `<`.
    with patch("transfers.views.open_transfer.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        response = verify_code(unauthenticated_client, recipient_with_code, "123456")

    assert response.status_code == expected_status
    assert len(mailoutbox) == emails_sent


def test_verify_code_refuses_when_no_code_was_requested(
    unauthenticated_client, locked_transfer_recipient, email_sender, mailoutbox
):
    """Without a stored code there is nothing to compare with, and that must not count as a
    match."""
    response = verify_code(unauthenticated_client, locked_transfer_recipient, "123456")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "ask for a new one" in response.data["detail"]
    assert mailoutbox == []


def test_verify_code_does_not_count_a_malformed_code(unauthenticated_client, recipient_with_code):
    """Five digits can only be a typing mistake, so it doesn't cost an attempt."""
    response = verify_code(unauthenticated_client, recipient_with_code, "12345")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"code"}
    recipient_with_code.refresh_from_db()
    assert recipient_with_code.code_failed_attempts == 0


def test_verify_code_can_be_repeated_after_a_failed_email(
    unauthenticated_client, recipient_with_code, email_sender, mailoutbox
):
    """The password is sent only once. If that email fails, the recipient must get their
    chance back, or they could never open the files."""
    # The test client passes on an unexpected error. A real client would get a 500.
    with patch("transfers.helpers.send_mail", autospec=True, side_effect=OSError):
        with pytest.raises(OSError):
            verify_code(unauthenticated_client, recipient_with_code, "123456")

    response = verify_code(unauthenticated_client, recipient_with_code, "123456")

    assert response.status_code == status.HTTP_200_OK
    assert len(mailoutbox) == 1


def test_recipient_can_get_the_password_and_open_the_transfer(
    unauthenticated_client, locked_transfer_recipient, stored_file, email_sender, mailoutbox
):
    """The whole way, using only what arrives in the recipient's inbox."""
    request_code(unauthenticated_client, locked_transfer_recipient)
    verify_code(unauthenticated_client, locked_transfer_recipient, code_in(mailoutbox[0]))
    password = re.search(r"The password is: (\S+)", mailoutbox[1].body).group(1)

    response = unauthenticated_client.post(
        recipient_url(
            "file-transfer-view-with-password", locked_transfer_recipient.recipient_id, None
        ),
        {"password": password}, format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data["files"][0]["file_name"] == "report.pdf"


# --- Requests at the same time ---


@pytest.mark.parametrize(
    "table, send_request",
    [
        pytest.param(
            "file_recipients",
            lambda client, recipient, file: request_code(client, recipient),
            id="request-code",
        ),
        pytest.param(
            "file_recipients",
            lambda client, recipient, file: verify_code(client, recipient, "123456"),
            id="verify-code",
        ),
        pytest.param(
            "file_transfers",
            lambda client, recipient, file: client.delete(remove_file_url(file)),
            id="remove-file",
        ),
        pytest.param(
            "file_transfers",
            lambda client, recipient, file: client.post(
                complete_url(file.associated_transfer), {}, format="json"
            ),
            id="complete",
        ),
    ],
)
def test_limits_hold_when_requests_arrive_together(
    authenticated_client, recipient_with_code, stored_file, storage, email_sender,
    table, send_request,
):
    """These views check a limit and then write. Without a lock, two requests at the same
    time would both pass the check: a fourth code, extra guesses, a transfer without files,
    or every email twice. A test has only one database connection, so it can't run two
    requests at once. It checks for the lock instead."""
    with CaptureQueriesContext(connection) as queries:
        send_request(authenticated_client, recipient_with_code, stored_file)

    locking = [query["sql"] for query in queries if "FOR UPDATE" in query["sql"]]
    assert len(locking) == 1
    assert f'FROM "{table}"' in locking[0]
