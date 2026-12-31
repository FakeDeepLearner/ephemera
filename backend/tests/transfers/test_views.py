import re
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.hashers import check_password
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from tests.mail import password_in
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
    pytest.param("get", "file-transfer-detail", "transfer", {}, id="detail"),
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
        pytest.param("get", "file-transfer-overview", id="overview"),
        pytest.param("patch", "file-transfer-bulk-revoke", id="bulk-revoke"),
        pytest.param("post", "file-transfer-bulk-delete", id="bulk-delete"),
    ],
)
def test_endpoint_without_an_id_requires_login(unauthenticated_client, method, url_name):
    """These have no single object to protect, but they all need a sender."""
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


# --- Searching, filtering and sorting the list ---


def add_transfer(user, file_name, *, expires_in=timedelta(days=10), revoked=False, sent=True,
                 recipients=(False,), opened_ago=None):
    """`recipients` has one entry per recipient: whether they are revoked. The first one
    downloaded the file `opened_ago`, or never."""
    now = timezone.now()
    transfer = FileTransfer.objects.create(
        associated_user=user, revoked=revoked, expires_at=now + expires_in,
        sent_at=now if sent else None,
    )
    stored_file = StoredFile.objects.create(
        associated_transfer=transfer, file_name=file_name, file_size=1,
        uploaded_at=now if sent else None,
    )
    rows = [
        FileTransferRecipient.objects.create(
            associated_transfer=transfer, destination_email=f"r{index}@example.com", revoked=is_revoked
        )
        for index, is_revoked in enumerate(recipients)
    ]
    if opened_ago is not None:
        add_download(rows[0], stored_file, now - opened_ago)
    return transfer


def add_download(recipient, stored_file, downloaded_at):
    download = FileDownload.objects.create(recipient=recipient, stored_file=stored_file)
    # auto_now_add ignores a value passed to create(), so it's set afterwards.
    download.downloaded_at = downloaded_at
    download.save(update_fields=["downloaded_at"])


def listed_files(client, **query):
    """Every transfer here has one file, which stands for it."""
    response = client.get(reverse("transfers:file-transfer-list"), query)
    assert response.status_code == status.HTTP_200_OK, response.data
    return [item["files"][0]["file_name"] for item in response.data["results"]]


@pytest.fixture
def transfers_in_every_state(user, other_user):
    add_transfer(user, "unopened")
    add_transfer(user, "ends soon", expires_in=timedelta(hours=47), opened_ago=timedelta(hours=1))
    # Downloaded longer ago than the 7 days that count as recent.
    add_transfer(user, "partly revoked", recipients=(True, False), opened_ago=timedelta(days=8))
    add_transfer(user, "revoked", revoked=True)
    add_transfer(user, "all recipients revoked", recipients=(True, True))
    add_transfer(user, "expired", expires_in=timedelta(hours=-1), opened_ago=timedelta(days=1))
    add_transfer(user, "not sent", sent=False, expires_in=timedelta(hours=1))
    add_transfer(user, "not sent and revoked", sent=False, revoked=True)
    add_transfer(user, "not sent and expired", sent=False, expires_in=timedelta(hours=-1))
    # Would match several filters, if it belonged to this user.
    add_transfer(other_user, "not yours", expires_in=timedelta(hours=1))


@pytest.mark.parametrize(
    "name, expected",
    [
        # Nobody can open a transfer that wasn't sent, so it isn't active, ending or unopened.
        ("active", {"unopened", "ends soon", "partly revoked"}),
        ("expiring_soon", {"ends soon"}),
        ("never_opened", {"unopened"}),
        ("opened_recently", {"ends soon", "expired"}),
        ("revoked", {"revoked", "all recipients revoked", "not sent and revoked"}),
        ("expired", {"expired", "not sent and expired"}),
        ("unsent", {"not sent"}),
    ],
)
def test_list_can_be_filtered(authenticated_client, transfers_in_every_state, name, expected):
    """Each filter shows the state that the frontend shows for a transfer."""
    names = listed_files(authenticated_client, filter=name)

    # Compared as a sorted list, so that a transfer listed twice would fail.
    assert sorted(names) == sorted(expected)


def test_overview_counts_what_its_filters_show(authenticated_client, transfers_in_every_state):
    """Choosing a number shows the items it counted. Other senders' transfers don't count."""
    response = authenticated_client.get(reverse("transfers:file-transfer-overview"))

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {
        "active": 3, "expiring_soon": 1, "never_opened": 1, "opened_recently": 2,
    }


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("lease", id="part-of-a-file-name"),
        pytest.param("LEASE", id="other-case"),
        pytest.param("anna@", id="part-of-an-address"),
    ],
)
def test_search_finds_file_names_and_recipients(authenticated_client, user, other_user, text):
    """Only among the sender's own transfers. One that matches several times is listed once."""
    for sender, name in ((user, "lease.pdf"), (user, "photo.jpg"), (other_user, "lease.pdf")):
        transfer = add_transfer(sender, name)
        if name == "lease.pdf":
            StoredFile.objects.create(
                associated_transfer=transfer, file_name="old lease.pdf", file_size=1
            )
            for address in ("anna@example.com", "anna@example.org"):
                FileTransferRecipient.objects.create(
                    associated_transfer=transfer, destination_email=address
                )

    assert listed_files(authenticated_client, search=text) == ["lease.pdf"]


@pytest.mark.parametrize(
    "sort, expected",
    [
        ("newest", ["third", "second", "first"]),
        ("oldest", ["first", "second", "third"]),
        # "second" ends first, but it's over, so it comes after what can still be acted on.
        ("expires_first", ["third", "first", "second"]),
    ],
)
def test_list_can_be_sorted(authenticated_client, user, sort, expected):
    """What needs attention soonest can come first."""
    now = timezone.now()
    for age, name, expires_in in (
        (3, "first", timedelta(days=5)), (2, "second", timedelta(days=-1)), (1, "third", timedelta(days=1)),
    ):
        transfer = add_transfer(user, name, expires_in=expires_in)
        transfer.created_at = now - timedelta(days=age)
        transfer.save(update_fields=["created_at"])

    assert listed_files(authenticated_client, sort=sort) == expected


@pytest.mark.parametrize("query", [{"filter": "nonsense"}, {"sort": "size"}])
def test_list_refuses_unknown_options(authenticated_client, query):
    """Ignoring them would show a list that isn't what was asked for."""
    response = authenticated_client.get(reverse("transfers:file-transfer-list"), query)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == set(query)


# --- The details of a transfer ---


def get_detail(client, transfer, **query):
    return client.get(reverse("transfers:file-transfer-detail", args=[transfer.pk]), query)


def test_detail_shows_who_downloaded(
    authenticated_client, transfer, stored_file, transfer_recipient, transfer_recipient_with_password
):
    """Every download counts, not only those of a timespan."""
    last = timezone.now()
    add_download(transfer_recipient_with_password, stored_file, last - timedelta(days=60))
    add_download(transfer_recipient_with_password, stored_file, last)

    response = get_detail(authenticated_client, transfer)

    assert response.status_code == status.HTTP_200_OK
    assert [file["file_name"] for file in response.data["transfer"]["files"]] == ["report.pdf"]
    opens = {
        item["recipient_id"]: (item["open_count"], item["last_opened_at"])
        for item in response.data["transfer"]["recipients"]
    }
    assert opens[str(transfer_recipient.pk)] == (0, None)
    count, last_opened_at = opens[str(transfer_recipient_with_password.pk)]
    assert count == 2
    assert datetime.fromisoformat(last_opened_at) == last
    assert "password_hash" not in response.content.decode()


def test_detail_lists_what_happened_newest_first(
    authenticated_client, transfer, stored_file, transfer_recipient_with_password
):
    """Sent, password requested and downloaded, with who it was and which file."""
    now = timezone.now()
    transfer.sent_at = now - timedelta(hours=3)
    transfer.save(update_fields=["sent_at"])
    transfer_recipient_with_password.password_created_at = now - timedelta(hours=2)
    transfer_recipient_with_password.save(update_fields=["password_created_at"])
    add_download(transfer_recipient_with_password, stored_file, now - timedelta(hours=1))

    response = get_detail(authenticated_client, transfer)

    who = str(transfer_recipient_with_password.pk)
    assert [
        (event["kind"], event["recipient_id"], event["file_name"])
        for event in response.data["activity"]
    ] == [
        ("opened", who, "report.pdf"), ("password_requested", who, None), ("sent", None, None),
    ]


def test_detail_keeps_downloads_of_a_removed_file(
    authenticated_client, transfer, stored_file, transfer_recipient
):
    """The download still happened. Only the name is gone, together with the file."""
    add_download(transfer_recipient, stored_file, timezone.now())
    stored_file.delete()

    response = get_detail(authenticated_client, transfer)

    downloads = [event for event in response.data["activity"] if event["kind"] == "opened"]
    assert [event["file_name"] for event in downloads] == [None]


def test_detail_of_an_unsent_transfer_does_not_say_sent(authenticated_client, user):
    """Nobody has been emailed yet, even though the transfer already exists."""
    response = get_detail(authenticated_client, add_transfer(user, "waiting", sent=False))

    assert response.data["activity"] == []


def test_detail_counts_downloads_per_day_and_recipient(
    authenticated_client, transfer, stored_file, transfer_recipient
):
    """In the sender's time zone. The message tests cover the days themselves."""
    # 22:30 in UTC is already half past midnight in Berlin in summer.
    add_download(transfer_recipient, stored_file, datetime(2026, 6, 14, 22, 30, tzinfo=UTC))

    with patch("utils.sent_items.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = datetime(2026, 6, 15, 12, tzinfo=UTC)
        response = get_detail(authenticated_client, transfer, time_zone="Europe/Berlin")

    assert [dict(row) for row in response.data["opens_per_day"]] == [
        {"date": "2026-06-15", "recipient_id": str(transfer_recipient.pk), "count": 1},
    ]


# --- Several transfers at once ---

BULK_ENDPOINTS = [
    pytest.param("patch", "file-transfer-bulk-revoke", {"revoked": True}, id="revoke"),
    pytest.param("post", "file-transfer-bulk-delete", {}, id="delete"),
]


def call_bulk(client, method, url_name, ids, data):
    return call(
        client, method, reverse(f"transfers:{url_name}"), {"ids": [str(id) for id in ids], **data}
    )


@pytest.mark.parametrize("revoked", [True, False])
def test_bulk_revoke_sets_the_same_state_for_all(authenticated_client, user, revoked):
    """Whatever state each was in. Flipping them would restore some and revoke others."""
    chosen = [add_transfer(user, "one", revoked=True), add_transfer(user, "two", revoked=False)]
    untouched = add_transfer(user, "three", revoked=not revoked)

    response = call_bulk(
        authenticated_client, "patch", "file-transfer-bulk-revoke",
        [transfer.pk for transfer in chosen], {"revoked": revoked},
    )

    assert response.status_code == status.HTTP_200_OK
    for transfer in (*chosen, untouched):
        transfer.refresh_from_db()
    assert [transfer.revoked for transfer in chosen] == [revoked, revoked]
    assert untouched.revoked is not revoked


def test_bulk_delete_removes_the_files_from_storage_too(
    authenticated_client, user, storage, django_capture_on_commit_callbacks
):
    """Of the chosen transfers only. Once the rows are gone, nobody knows which files to
    delete."""
    chosen = [add_transfer(user, "one"), add_transfer(user, "two", sent=False)]
    kept = add_transfer(user, "three")
    file_ids = set(
        StoredFile.objects.exclude(associated_transfer=kept).values_list("file_id", flat=True)
    )

    with django_capture_on_commit_callbacks(execute=True):
        response = call_bulk(
            authenticated_client, "post", "file-transfer-bulk-delete",
            [transfer.pk for transfer in chosen], {},
        )

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert list(FileTransfer.objects.all()) == [kept]
    assert sorted(storage.deleted) == sorted(str(file_id) for file_id in file_ids)


@pytest.mark.parametrize("method, url_name, data", BULK_ENDPOINTS)
def test_bulk_refuses_everything_if_one_is_not_yours(
    authenticated_client, other_user, transfer, stored_file, storage,
    django_capture_on_commit_callbacks, method, url_name, data,
):
    """Doing part of it would be hard to notice. Someone else's transfer looks exactly like
    one that doesn't exist."""
    foreign = add_transfer(other_user, "not yours")
    before = database_state()

    with django_capture_on_commit_callbacks(execute=True):
        response = call_bulk(authenticated_client, method, url_name, [transfer.pk, foreign.pk], data)
        unknown = call_bulk(authenticated_client, method, url_name, [transfer.pk, UNKNOWN_ID], data)

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert (unknown.status_code, unknown.data) == (response.status_code, response.data)
    assert database_state() == before
    assert storage.deleted == []


@pytest.mark.parametrize("method, url_name, data", BULK_ENDPOINTS)
def test_bulk_refuses_an_empty_selection(authenticated_client, transfer, method, url_name, data):
    """It must never come to mean everything."""
    before = database_state()

    response = call_bulk(authenticated_client, method, url_name, [], data)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"ids"}
    assert database_state() == before


# --- Creating a transfer ---


@pytest.fixture
def new_transfer():
    """Valid input for creating a transfer."""
    return {
        "expires_at": (timezone.now() + timedelta(hours=2)).isoformat(),
        "recipients": [
            {"destination_email": "one@example.com"},
            {"destination_email": "two@example.com"},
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
    assert set(transfer.recipients.values_list("destination_email", flat=True)) == {
        "one@example.com", "two@example.com",
    }
    # A password only comes into existence when its recipient asks for it.
    assert not transfer.recipients.filter(password_hash__isnull=False).exists()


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
    authenticated_client, storage, mailoutbox, new_transfer,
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
        pytest.param(
            "recipients",
            [
                {"destination_email": "one@example.com"},
                {"destination_email": "ONE@example.com"},
            ],
            id="same-address-twice",
        ),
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
    # Both views use the check in helpers.py, so that is where the clock is frozen.
    with patch("transfers.helpers.timezone", autospec=True) as frozen_timezone:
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
    authenticated_client, unsent_transfer, transfer_recipient, transfer_recipient_with_password,
    mailoutbox, django_capture_on_commit_callbacks, data,
):
    """The link is the only way in, so the first email goes out whatever the sender chose.
    The choice is about files that are added later."""
    # The emails wait for the commit, which never happens inside a test on its own.
    with django_capture_on_commit_callbacks(execute=True):
        authenticated_client.post(complete_url(unsent_transfer), data, format="json")

    assert len(mailoutbox) == 2
    emails = {email.to[0]: email for email in mailoutbox}
    for recipient in (transfer_recipient, transfer_recipient_with_password):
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
    mailoutbox, django_capture_on_commit_callbacks, data, subjects,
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
    authenticated_client, unsent_transfer, transfer_recipient, transfer_recipient_with_password,
    mailoutbox, django_capture_on_commit_callbacks,
):
    """Their link wouldn't open anything."""
    transfer_recipient.revoked = True
    transfer_recipient.save(update_fields=["revoked"])

    with django_capture_on_commit_callbacks(execute=True):
        authenticated_client.post(complete_url(unsent_transfer), {}, format="json")

    assert [email.to for email in mailoutbox] == [[transfer_recipient_with_password.destination_email]]


def test_complete_continues_after_a_failed_email(
    authenticated_client, unsent_transfer, transfer_recipient_with_password,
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
    authenticated_client, unsent_transfer, pending_file, storage, mailoutbox,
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
    authenticated_client, transfer, stored_file, transfer_recipient, storage,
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
    authenticated_client, unsent_transfer, mailoutbox,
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
    with CaptureQueriesContext(connection) as queries:
        authenticated_client.patch(
            reverse("transfers:file-recipient-revoke", args=[transfer_recipient.recipient_id])
        )

    table = FileTransferRecipient._meta.db_table
    [update] = [query["sql"] for query in queries if query["sql"].startswith(f'UPDATE "{table}"')]
    # Saving every field would list them all after SET, separated by commas.
    assert re.search(r'SET "revoked" = [^,]+ WHERE', update), update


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
    authenticated_client, stored_file, transfer_recipient, transfer_recipient_with_password, storage,
    django_capture_on_commit_callbacks,
):
    """All recipients share the same files."""
    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.delete(
            reverse("transfers:file-recipient-delete", args=[transfer_recipient.recipient_id])
        )

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert list(FileTransferRecipient.objects.all()) == [transfer_recipient_with_password]
    assert StoredFile.objects.filter(pk=stored_file.pk).exists()
    assert storage.deleted == []


# --- Statistics ---


def statistics_url(recipient):
    return reverse("transfers:file-recipient-usage-statistics", args=[recipient.recipient_id])


def test_statistics_count_only_this_recipients_downloads(
    authenticated_client, transfer, stored_file, transfer_recipient, transfer_recipient_with_password
):
    """Downloads of the same files by others don't count. The helper tests cover the
    timespans."""
    for recipient in (transfer_recipient, transfer_recipient, transfer_recipient_with_password):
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

WITH_PASSWORD = {"password": "correct-password"}

# Every recipient endpoint: method, URL name, a recipient for whom it succeeds, and valid
# input. With valid input, only the access rules can be the reason for a refusal.
RECIPIENT_ENDPOINTS = [
    pytest.param("get", "file-transfer-view", "transfer_recipient", {}, id="open-link"),
    pytest.param(
        "post", "file-recipient-request-password", "transfer_recipient", {},
        id="request-password",
    ),
    pytest.param(
        "post", "file-transfer-view-with-password", "transfer_recipient_with_password",
        WITH_PASSWORD, id="view",
    ),
    pytest.param(
        "post", "file-download", "transfer_recipient_with_password", WITH_PASSWORD,
        id="download",
    ),
    pytest.param(
        "post", "file-download-all", "transfer_recipient_with_password", WITH_PASSWORD,
        id="download-all",
    ),
]
# The ones that show files or hand out links. Each needs the password.
PASSWORD_ENDPOINTS = [
    pytest.param("post", "file-transfer-view-with-password", id="view"),
    pytest.param("post", "file-download", id="download"),
    pytest.param("post", "file-download-all", id="download-all"),
]


def recipient_url(url_name, recipient_id, stored_file):
    """Only the single download also takes the ID of a file."""
    args = [recipient_id]
    if url_name == "file-download":
        args.append(stored_file.file_id)
    return reverse(f"transfers:{url_name}", args=args)


def request_password(client, recipient):
    return client.post(
        recipient_url("file-recipient-request-password", recipient.recipient_id, None),
        format="json",
    )


def view_files(client, recipient, password="correct-password"):
    return client.post(
        recipient_url("file-transfer-view-with-password", recipient.recipient_id, None),
        {"password": password}, format="json",
    )


@pytest.mark.parametrize(
    "client_fixture",
    [
        pytest.param("unauthenticated_client", id="not-logged-in"),
        pytest.param("other_client", id="logged-in-as-someone-else"),
        pytest.param("authenticated_client", id="the-sender"),
    ],
)
@pytest.mark.parametrize("method, url_name, recipient_fixture, data", RECIPIENT_ENDPOINTS)
def test_recipient_endpoint_is_open_to_anyone_with_the_link(
    request, stored_file, storage, method, url_name, recipient_fixture, data,
    client_fixture,
):
    """Recipients have no account. If they happen to be logged in, it makes no difference."""
    recipient = request.getfixturevalue(recipient_fixture)
    client = request.getfixturevalue(client_fixture)

    response = call(
        client, method, recipient_url(url_name, recipient.recipient_id, stored_file), data
    )

    assert response.status_code == status.HTTP_200_OK, response.data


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
@pytest.mark.parametrize("method, url_name, recipient_fixture, data", RECIPIENT_ENDPOINTS)
def test_recipient_endpoint_refuses_unavailable_transfer(
    request, unauthenticated_client, transfer, stored_file, storage, mailoutbox,
    method, url_name, recipient_fixture, data, target, field, get_value, message,
):
    """No endpoint may be a way around these rules: not with the right password, and not by
    getting a password."""
    recipient = request.getfixturevalue(recipient_fixture)
    # Only one thing is wrong at a time, so no other rule can be the one that refuses.
    obj = {"transfer": transfer, "recipient": recipient}[target]
    setattr(obj, field, get_value())
    obj.save(update_fields=[field])
    before = database_state()

    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, recipient.recipient_id, stored_file), data,
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    # All of these are 403, so the text shows which rule it was.
    assert message in response.data["detail"]
    assert database_state() == before
    assert mailoutbox == []


@pytest.mark.parametrize("method, url_name, recipient_fixture, data", RECIPIENT_ENDPOINTS)
def test_recipient_endpoint_refuses_unknown_link(
    unauthenticated_client, stored_file, storage, mailoutbox,
    method, url_name, recipient_fixture, data,
):
    """The usual cause is a link that was copied incompletely, so the text says so."""
    response = call(
        unauthenticated_client, method, recipient_url(url_name, UNKNOWN_ID, stored_file), data
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert "does not lead to any files" in response.data["detail"]
    assert mailoutbox == []


@pytest.mark.parametrize(
    "recipient_fixture, password",
    [
        pytest.param("transfer_recipient_with_password", "wrong", id="wrong-password"),
        pytest.param("transfer_recipient_with_password", "CORRECT-PASSWORD", id="wrong-case"),
        # There is no password to compare with, and that must not let anyone in.
        pytest.param("transfer_recipient", "anything", id="password-not-requested-yet"),
    ],
)
@pytest.mark.parametrize("method, url_name", PASSWORD_ENDPOINTS)
def test_password_endpoint_refuses_a_wrong_password(
    request, unauthenticated_client, stored_file, storage, method, url_name,
    recipient_fixture, password,
):
    """The password is the only way to the files. A refusal shows no file names and hands
    out no links."""
    recipient = request.getfixturevalue(recipient_fixture)

    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, recipient.recipient_id, stored_file), {"password": password},
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "password is incorrect" in response.data["detail"]
    assert stored_file.file_name not in response.content.decode()
    assert not FileDownload.objects.exists()


@pytest.mark.parametrize(
    "data", [pytest.param({}, id="missing"), pytest.param({"password": ""}, id="empty")]
)
@pytest.mark.parametrize("method, url_name", PASSWORD_ENDPOINTS)
def test_password_endpoint_reports_a_missing_password(
    unauthenticated_client, transfer_recipient_with_password, stored_file, storage,
    method, url_name, data,
):
    """The recipient forgot to fill it in. The error names the field, so the page can say so
    instead of calling the password wrong."""
    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, transfer_recipient_with_password.recipient_id, stored_file),
        data,
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"password"}
    assert not FileDownload.objects.exists()


@pytest.mark.parametrize(
    "method, url_name, recipient_fixture, data",
    # Asking for the password returns nothing that could be cached.
    [endpoint for endpoint in RECIPIENT_ENDPOINTS if endpoint.id != "request-password"],
)
def test_recipient_responses_are_not_cached(
    request, unauthenticated_client, stored_file, storage, method, url_name, recipient_fixture,
    data,
):
    """File names and working download links must not stay behind on a shared computer or in
    a proxy."""
    recipient = request.getfixturevalue(recipient_fixture)

    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, recipient.recipient_id, stored_file), data,
    )

    assert response["Cache-Control"] == "no-store, private"


# --- Opening the link ---


@pytest.mark.parametrize(
    "recipient_fixture, password_requested",
    [
        pytest.param("transfer_recipient", False, id="not-yet"),
        pytest.param("transfer_recipient_with_password", True, id="already"),
    ],
)
def test_open_link_shows_only_whether_the_password_was_requested(
    request, unauthenticated_client, stored_file, recipient_fixture, password_requested
):
    """The page needs this to choose between "request the password" and the password field.
    Not even file names are revealed. They can give away a lot, and the link may have been
    forwarded."""
    recipient = request.getfixturevalue(recipient_fixture)

    response = unauthenticated_client.get(
        recipient_url("file-transfer-view", recipient.recipient_id, None)
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"password_requested": password_requested}


def test_open_link_changes_nothing(
    unauthenticated_client, transfer_recipient, stored_file, mailoutbox
):
    """Email programs often open links by themselves to scan them. That must neither create
    the password nor show up in the sender's statistics."""
    before = database_state()

    unauthenticated_client.get(
        recipient_url("file-transfer-view", transfer_recipient.recipient_id, None)
    )

    assert database_state() == before
    assert mailoutbox == []


# --- Getting the password ---


def test_request_password_emails_it_to_the_address_on_file(
    unauthenticated_client, transfer_recipient, mailoutbox
):
    """The password is created now, and only its hash is kept. It goes to the address the
    sender entered, so a forwarded link doesn't let anyone else in."""
    response = request_password(unauthenticated_client, transfer_recipient)

    assert response.status_code == status.HTTP_200_OK
    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    transfer_recipient.refresh_from_db()
    assert check_password(password_in(sent), transfer_recipient.password_hash)
    assert transfer_recipient.password_created_at is not None


def test_request_password_reveals_neither_the_address_nor_the_password(
    unauthenticated_client, transfer_recipient, mailoutbox
):
    """Whoever asks may not own the inbox. The password only ever exists in the email."""
    response = request_password(unauthenticated_client, transfer_recipient)

    body = response.content.decode()
    assert "recipient@example.com" not in body
    assert password_in(mailoutbox[0]) not in body


def test_password_can_only_be_requested_once(
    unauthenticated_client, transfer_recipient, mailoutbox
):
    """A second password would replace the one in the recipient's inbox. Once sent, it can
    never be created or sent again, by anyone."""
    first = request_password(unauthenticated_client, transfer_recipient)
    transfer_recipient.refresh_from_db()
    issued = (transfer_recipient.password_hash, transfer_recipient.password_created_at)

    second = request_password(unauthenticated_client, transfer_recipient)

    assert first.status_code == status.HTTP_200_OK
    assert second.status_code == status.HTTP_403_FORBIDDEN
    assert "cannot be sent again" in second.data["detail"]
    assert len(mailoutbox) == 1
    transfer_recipient.refresh_from_db()
    assert (transfer_recipient.password_hash, transfer_recipient.password_created_at) == issued


def test_request_password_can_be_repeated_after_a_failed_email(
    unauthenticated_client, transfer_recipient
):
    """The password only exists in the email. If that never arrived, the request is rolled
    back, so the recipient's only chance isn't used up."""
    # The first call fails and the second one works.
    with patch("transfers.helpers.send_mail", autospec=True, side_effect=[OSError, 1]):
        failed = request_password(unauthenticated_client, transfer_recipient)
        transfer_recipient.refresh_from_db()
        hash_after_failure = transfer_recipient.password_hash
        retried = request_password(unauthenticated_client, transfer_recipient)

    assert failed.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert hash_after_failure is None
    assert retried.status_code == status.HTTP_200_OK
    transfer_recipient.refresh_from_db()
    assert transfer_recipient.password_hash is not None


# --- Viewing and downloading ---


def test_view_lists_only_uploaded_files(
    unauthenticated_client, transfer_recipient_with_password, stored_file, pending_file
):
    """A file that is still being uploaded can't be downloaded, so it isn't shown."""
    response = view_files(unauthenticated_client, transfer_recipient_with_password)

    assert set(response.data) == {"expires_at", "files"}
    assert [file["file_id"] for file in response.data["files"]] == [str(stored_file.file_id)]


def test_view_still_works_after_the_sender_deletes_their_account(
    unauthenticated_client, user, transfer_recipient_with_password, stored_file
):
    """The files stay available until they expire, so a transfer without a sender has to open
    like any other."""
    user.delete()

    response = view_files(unauthenticated_client, transfer_recipient_with_password)

    assert response.status_code == status.HTTP_200_OK
    assert [file["file_id"] for file in response.data["files"]] == [str(stored_file.file_id)]


def test_view_does_not_count_as_a_download(
    unauthenticated_client, transfer_recipient_with_password, stored_file
):
    """Seeing the list hands out no links, so the sender's statistics don't change."""
    view_files(unauthenticated_client, transfer_recipient_with_password)

    assert not FileDownload.objects.exists()


def test_download_returns_a_short_lived_link(
    unauthenticated_client, transfer_recipient_with_password, stored_file, storage
):
    """The link works for anyone who has it and can't be withdrawn, so it stops working after
    60 seconds. A download that has started continues after that."""
    response = unauthenticated_client.post(
        recipient_url("file-download", transfer_recipient_with_password.recipient_id, stored_file),
        WITH_PASSWORD, format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {
        "file_id": str(stored_file.file_id),
        "file_name": "report.pdf",
        "download_url": (
            f"https://storage.example.com/{stored_file.file_id}?operation=get_object&expires=60"
        ),
    }


def test_download_is_recorded_every_time(
    unauthenticated_client, transfer_recipient_with_password, stored_file, storage
):
    """There is no limit, so the second download works as well, and the sender sees both."""
    url = recipient_url("file-download", transfer_recipient_with_password.recipient_id, stored_file)

    responses = [
        unauthenticated_client.post(url, WITH_PASSWORD, format="json") for _ in range(2)
    ]

    assert [response.status_code for response in responses] == [status.HTTP_200_OK] * 2
    assert list(FileDownload.objects.values_list("recipient", "stored_file")) == [
        (transfer_recipient_with_password.pk, stored_file.pk)
    ] * 2


@pytest.mark.parametrize("which_file", ["of-another-transfer", "still-uploading", "unknown"])
def test_download_refuses_files_outside_the_transfer(
    unauthenticated_client, other_user, transfer_recipient_with_password, stored_file,
    pending_file, storage, which_file,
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
        reverse(
            "transfers:file-download",
            args=[transfer_recipient_with_password.recipient_id, file_id],
        ),
        WITH_PASSWORD, format="json",
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert "not available" in response.data["detail"]
    assert not FileDownload.objects.exists()


def test_download_all_returns_a_link_for_each_uploaded_file(
    unauthenticated_client, transfer, transfer_recipient_with_password, stored_file,
    pending_file, storage,
):
    """Browsers fetch only a few files at a time, so these links last 10 minutes and the last
    file in the queue still gets its turn."""
    second = StoredFile.objects.create(
        associated_transfer=transfer, file_name="second.txt", file_size=1,
        uploaded_at=timezone.now(),
    )

    response = unauthenticated_client.post(
        recipient_url("file-download-all", transfer_recipient_with_password.recipient_id, None),
        WITH_PASSWORD, format="json",
    )

    assert response.status_code == status.HTTP_200_OK
    assert [link["file_name"] for link in response.data] == ["report.pdf", "second.txt"]
    assert all(link["download_url"].endswith("expires=600") for link in response.data)
    # Each file counts, the same as if it had been downloaded by itself.
    assert set(FileDownload.objects.values_list("recipient", "stored_file")) == {
        (transfer_recipient_with_password.pk, stored_file.pk),
        (transfer_recipient_with_password.pk, second.pk),
    }


def test_recipient_can_get_the_password_and_download_the_files(
    unauthenticated_client, transfer_recipient, stored_file, storage, mailoutbox
):
    """The whole way, using only the link and what arrives in the recipient's inbox."""
    status_url = recipient_url("file-transfer-view", transfer_recipient.recipient_id, None)

    before = unauthenticated_client.get(status_url)
    request_password(unauthenticated_client, transfer_recipient)
    password = re.search(r"The password is: (\S+)", mailoutbox[0].body).group(1)
    after = unauthenticated_client.get(status_url)
    listed = view_files(unauthenticated_client, transfer_recipient, password=password)
    downloaded = unauthenticated_client.post(
        recipient_url("file-download", transfer_recipient.recipient_id, stored_file),
        {"password": password}, format="json",
    )

    assert before.data == {"password_requested": False}
    assert after.data == {"password_requested": True}
    assert listed.data["files"][0]["file_name"] == "report.pdf"
    assert downloaded.status_code == status.HTTP_200_OK
    assert downloaded.data["file_id"] == str(stored_file.file_id)


# --- Requests at the same time ---


@pytest.mark.parametrize(
    "table, send_request",
    [
        pytest.param(
            "file_recipients",
            lambda client, recipient, file: request_password(client, recipient),
            id="request-password",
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
        pytest.param(
            "file_transfers",
            lambda client, recipient, file: call_bulk(
                client, "post", "file-transfer-bulk-delete", [file.associated_transfer_id], {}
            ),
            id="bulk-delete",
        ),
    ],
)
def test_limits_hold_when_requests_arrive_together(
    authenticated_client, transfer_recipient, stored_file, storage,
    table, send_request,
):
    """These views check a limit and then write. Without a lock, two requests at the same
    time would both pass the check: two passwords, a transfer without files, every email
    twice, or a file added during the deletion that stays in storage forever. A test has only one database connection, so it can't run two requests at once.
    It checks for the lock instead."""
    with CaptureQueriesContext(connection) as queries:
        send_request(authenticated_client, transfer_recipient, stored_file)

    locking = [query["sql"] for query in queries if "FOR UPDATE" in query["sql"]]
    assert len(locking) == 1
    assert f'FROM "{table}"' in locking[0]
