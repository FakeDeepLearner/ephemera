import re
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.hashers import check_password
from django.db import connection
from django.db.models.signals import pre_save
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from emailmessages.models import EmailMessage, EmailMessageRecipient, MessageView
from tests.mail import password_in

pytestmark = pytest.mark.django_db

# Well formed, so the routes match it, but never generated.
UNKNOWN_ID = uuid.UUID(int=0)


def database_state():
    """Every row of the app, to prove that a refused request changed nothing."""
    models = (EmailMessage, EmailMessageRecipient, MessageView)
    return [list(model.objects.order_by("pk").values()) for model in models]


# --- Listing messages ---


def test_list_returns_only_own_messages(authenticated_client, other_user, message):
    """Another sender's message appears neither in the results nor in the count."""
    EmailMessage.objects.create(
        associated_user=other_user, title="Not yours", content="Hidden",
        expires_at=timezone.now() + timedelta(hours=1),
    )

    response = authenticated_client.get(reverse("emailmessages:email-message-list"))

    assert response.status_code == status.HTTP_200_OK
    assert response.data["count"] == 1
    assert [item["title"] for item in response.data["results"]] == ["A private message"]


@pytest.mark.parametrize(
    "method, url_name",
    [
        pytest.param("get", "email-message-list", id="list"),
        pytest.param("post", "email-message-create", id="create"),
        pytest.param("get", "email-message-overview", id="overview"),
        pytest.param("patch", "email-message-bulk-revoke", id="bulk-revoke"),
        pytest.param("post", "email-message-bulk-delete", id="bulk-delete"),
    ],
)
def test_endpoint_without_an_id_requires_login(unauthenticated_client, method, url_name):
    """These have no single object to protect, but they all need a sender."""
    response = getattr(unauthenticated_client, method)(reverse(f"emailmessages:{url_name}"))

    assert response.status_code == status.HTTP_403_FORBIDDEN


# --- Searching, filtering and sorting the list ---


def add_message(user, title, *, expires_in=timedelta(days=10), revoked=False, recipients=(False,),
                opened_ago=None):
    """`recipients` has one entry per recipient: whether they are revoked. The first one
    opened the message `opened_ago`, or never."""
    message = EmailMessage.objects.create(
        associated_user=user, title=title, content="Body", revoked=revoked,
        expires_at=timezone.now() + expires_in,
    )
    rows = [
        EmailMessageRecipient.objects.create(
            associated_message=message, destination_email=f"r{index}@example.com", revoked=is_revoked
        )
        for index, is_revoked in enumerate(recipients)
    ]
    if opened_ago is not None:
        view = MessageView.objects.create(recipient=rows[0])
        # auto_now_add ignores a value passed to create(), so it's set afterwards.
        view.viewed_at = timezone.now() - opened_ago
        view.save(update_fields=["viewed_at"])
    return message


def listed_titles(client, **query):
    response = client.get(reverse("emailmessages:email-message-list"), query)
    assert response.status_code == status.HTTP_200_OK, response.data
    return [item["title"] for item in response.data["results"]]


@pytest.fixture
def messages_in_every_state(user, other_user):
    add_message(user, "unopened")
    add_message(user, "ends soon", expires_in=timedelta(hours=47), opened_ago=timedelta(hours=1))
    # Opened longer ago than the 7 days that count as recent.
    add_message(user, "partly revoked", recipients=(True, False), opened_ago=timedelta(days=8))
    add_message(user, "revoked", revoked=True)
    add_message(user, "all recipients revoked", recipients=(True, True))
    add_message(user, "expired", expires_in=timedelta(hours=-1), opened_ago=timedelta(days=1))
    add_message(user, "expired and revoked", expires_in=timedelta(hours=-1), revoked=True)
    # Would match several filters, if it belonged to this user.
    add_message(other_user, "not yours", expires_in=timedelta(hours=1))


@pytest.mark.parametrize(
    "name, expected",
    [
        ("active", {"unopened", "ends soon", "partly revoked"}),
        ("expiring_soon", {"ends soon"}),
        ("never_opened", {"unopened"}),
        ("opened_recently", {"ends soon", "expired"}),
        ("revoked", {"revoked", "all recipients revoked"}),
        # Expired goes before revoked, as it does in the frontend.
        ("expired", {"expired", "expired and revoked"}),
    ],
)
def test_list_can_be_filtered(authenticated_client, messages_in_every_state, name, expected):
    """Each filter shows the state that the frontend shows for a message."""
    titles = listed_titles(authenticated_client, filter=name)

    # Compared as a sorted list, so that a message listed twice would fail.
    assert sorted(titles) == sorted(expected)


def test_message_counts_as_expired_from_the_exact_moment(authenticated_client, message):
    """Recipients are refused from that moment on (`expires_at <= now`), so it can't be
    listed as active any more."""
    with patch("utils.sent_items.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = message.expires_at

        assert listed_titles(authenticated_client, filter="expired") == [message.title]
        assert listed_titles(authenticated_client, filter="active") == []


def test_overview_counts_what_its_filters_show(authenticated_client, messages_in_every_state):
    """Choosing a number shows the items it counted. Other senders' messages don't count."""
    response = authenticated_client.get(reverse("emailmessages:email-message-overview"))

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {
        "active": 3, "expiring_soon": 1, "never_opened": 1, "opened_recently": 2,
    }


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("lease", id="part-of-the-title"),
        pytest.param("LEASE", id="other-case"),
        pytest.param("anna@", id="part-of-an-address"),
    ],
)
def test_search_finds_titles_and_recipients(authenticated_client, user, other_user, text):
    """Only among the sender's own messages. One that matches several times is listed once."""
    for sender, title in ((user, "The lease"), (user, "Something else"), (other_user, "Lease")):
        message = add_message(sender, title)
        if title != "Something else":
            for address in ("anna@example.com", "anna@example.org"):
                EmailMessageRecipient.objects.create(
                    associated_message=message, destination_email=address
                )

    assert listed_titles(authenticated_client, search=text) == ["The lease"]


def test_search_does_not_look_into_the_content(authenticated_client, message):
    """The sender can't read the content again, so a result would be impossible to explain."""
    assert listed_titles(authenticated_client, search="message body") == []


def test_empty_search_shows_everything(authenticated_client, message):
    """The frontend sends an empty text when the search field was cleared."""
    assert listed_titles(authenticated_client, search="") == [message.title]


def test_search_and_filter_apply_together(authenticated_client, messages_in_every_state):
    """`revoked` alone also finds the message without that word in its title."""
    add_message(EmailMessage.objects.get(title="revoked").associated_user, "lease", revoked=True)

    assert listed_titles(authenticated_client, search="lease", filter="revoked") == ["lease"]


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
    for age, title, expires_in in (
        (3, "first", timedelta(days=5)), (2, "second", timedelta(days=-1)), (1, "third", timedelta(days=1)),
    ):
        message = add_message(user, title, expires_in=expires_in)
        message.created_at = now - timedelta(days=age)
        message.save(update_fields=["created_at"])

    assert listed_titles(authenticated_client, sort=sort) == expected


@pytest.mark.parametrize(
    "query, field",
    [
        pytest.param({"filter": "nonsense"}, "filter", id="unknown-filter"),
        # Only transfers can be waiting for their files.
        pytest.param({"filter": "unsent"}, "filter", id="filter-of-transfers"),
        pytest.param({"sort": "title"}, "sort", id="unknown-sort"),
        pytest.param({"search": "x" * 201}, "search", id="search-too-long"),
    ],
)
def test_list_refuses_unknown_options(authenticated_client, query, field):
    """Ignoring them would show a list that isn't what was asked for."""
    response = authenticated_client.get(reverse("emailmessages:email-message-list"), query)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {field}


# --- The details of a message ---


def get_detail(client, message, **query):
    return client.get(reverse("emailmessages:email-message-detail", args=[message.pk]), query)


def add_view(recipient, viewed_at):
    view = MessageView.objects.create(recipient=recipient)
    # auto_now_add ignores a value passed to create(), so it's set afterwards.
    view.viewed_at = viewed_at
    view.save(update_fields=["viewed_at"])


def test_detail_shows_who_opened_the_message(
    authenticated_client, message, recipient, recipient_with_password
):
    """Every view counts, not only those of a timespan."""
    last = timezone.now()
    add_view(recipient_with_password, last - timedelta(days=60))
    add_view(recipient_with_password, last)

    response = get_detail(authenticated_client, message)

    assert response.status_code == status.HTTP_200_OK
    assert response.data["message"]["title"] == "A private message"
    opens = {
        item["recipient_id"]: (item["open_count"], item["last_opened_at"])
        for item in response.data["message"]["recipients"]
    }
    assert opens[str(recipient.pk)] == (0, None)
    count, last_opened_at = opens[str(recipient_with_password.pk)]
    assert count == 2
    assert datetime.fromisoformat(last_opened_at) == last


def test_detail_never_returns_the_content(authenticated_client, message, recipient_with_password):
    """The sender can't read it again, and nobody needs a password hash."""
    response = get_detail(authenticated_client, message)

    assert "The message body" not in response.content.decode()
    assert "password_hash" not in response.content.decode()


def test_detail_lists_what_happened_newest_first(
    authenticated_client, message, recipient_with_password
):
    """Sent, password requested and opened, with who it was."""
    now = timezone.now()
    message.created_at = now - timedelta(hours=3)
    message.save(update_fields=["created_at"])
    recipient_with_password.password_created_at = now - timedelta(hours=2)
    recipient_with_password.save(update_fields=["password_created_at"])
    add_view(recipient_with_password, now - timedelta(hours=1))

    response = get_detail(authenticated_client, message)

    who = str(recipient_with_password.pk)
    assert [(event["kind"], event["recipient_id"]) for event in response.data["activity"]] == [
        ("opened", who), ("password_requested", who), ("sent", None),
    ]
    assert response.data["has_more_activity"] is False


@pytest.mark.parametrize(
    "view_count, has_more",
    [
        # Together with "sent", exactly the 100 that fit.
        pytest.param(99, False, id="all-fit"),
        pytest.param(100, True, id="one-too-many"),
        pytest.param(150, True, id="many-too-many"),
    ],
)
def test_detail_limits_the_activity(
    authenticated_client, message, recipient, view_count, has_more
):
    """A recipient can open a message any number of times. The response says when it left
    something out, so that the page doesn't pretend to show everything."""
    MessageView.objects.bulk_create([MessageView(recipient=recipient) for _ in range(view_count)])

    response = get_detail(authenticated_client, message)

    assert len(response.data["activity"]) == 100
    assert response.data["has_more_activity"] is has_more
    # The count of each recipient isn't limited.
    assert response.data["message"]["recipients"][0]["open_count"] == view_count


@pytest.mark.parametrize(
    "query, day",
    [
        # 22:30 in UTC is already half past midnight in Berlin in summer.
        pytest.param({"time_zone": "Europe/Berlin"}, "2026-06-15", id="berlin"),
        pytest.param({}, "2026-06-14", id="utc-by-default"),
    ],
)
def test_detail_counts_days_in_the_senders_time_zone(
    authenticated_client, message, recipient, recipient_with_password, query, day
):
    """Otherwise an evening's views would show up under the wrong day."""
    evening = datetime(2026, 6, 14, 22, 30, tzinfo=UTC)
    for viewer in (recipient, recipient, recipient_with_password):
        add_view(viewer, evening)

    with patch("utils.sent_items.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = datetime(2026, 6, 15, 12, tzinfo=UTC)
        response = get_detail(authenticated_client, message, **query)

    # Per recipient, so that the chart can also show only one of them.
    counts = {(row["date"], row["recipient_id"]): row["count"] for row in response.data["opens_per_day"]}
    assert counts == {(day, str(recipient.pk)): 2, (day, str(recipient_with_password.pk)): 1}


def test_detail_chart_covers_30_days(authenticated_client, message, recipient):
    """Today and the 29 days before it, from the first midnight in the sender's time zone."""
    # Midnight on May 17 in Berlin, which is two hours ahead of UTC.
    first_moment = datetime(2026, 5, 16, 22, tzinfo=UTC)
    add_view(recipient, first_moment)
    add_view(recipient, first_moment - timedelta(seconds=1))

    with patch("utils.sent_items.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = datetime(2026, 6, 15, 12, tzinfo=UTC)
        response = get_detail(authenticated_client, message, time_zone="Europe/Berlin")

    assert response.data["opens_since"] == "2026-05-17"
    assert [(row["date"], row["count"]) for row in response.data["opens_per_day"]] == [("2026-05-17", 1)]


@pytest.mark.parametrize("time_zone", ["Nowhere/Land", "../etc/passwd", ""])
def test_detail_refuses_an_unknown_time_zone(authenticated_client, message, time_zone):
    """The name comes from the browser, and it's used to look up a file."""
    response = get_detail(authenticated_client, message, time_zone=time_zone)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"time_zone"}


# --- Several messages at once ---

BULK_ENDPOINTS = [
    pytest.param("patch", "email-message-bulk-revoke", {"revoked": True}, id="revoke"),
    pytest.param("post", "email-message-bulk-delete", {}, id="delete"),
]


def call_bulk(client, method, url_name, ids, data):
    return getattr(client, method)(
        reverse(f"emailmessages:{url_name}"), {"ids": [str(id) for id in ids], **data}, format="json"
    )


@pytest.mark.parametrize("revoked", [True, False])
def test_bulk_revoke_sets_the_same_state_for_all(authenticated_client, user, revoked):
    """Whatever state each was in. Flipping them would restore some and revoke others."""
    chosen = [add_message(user, "one", revoked=True), add_message(user, "two", revoked=False)]
    untouched = add_message(user, "three", revoked=not revoked)

    response = call_bulk(
        authenticated_client, "patch", "email-message-bulk-revoke",
        [message.pk for message in chosen], {"revoked": revoked},
    )

    assert response.status_code == status.HTTP_200_OK
    for message in (*chosen, untouched):
        message.refresh_from_db()
    assert [message.revoked for message in chosen] == [revoked, revoked]
    assert untouched.revoked is not revoked


def test_bulk_restore_leaves_individually_revoked_recipients_alone(authenticated_client, user):
    """The sender revoked them for a reason of their own, as when restoring one message."""
    message = add_message(user, "one", revoked=True, recipients=(True, False))

    call_bulk(
        authenticated_client, "patch", "email-message-bulk-revoke", [message.pk], {"revoked": False}
    )

    states = message.recipients.order_by("destination_email").values_list("revoked", flat=True)
    assert list(states) == [True, False]


def test_bulk_delete_removes_only_the_chosen(authenticated_client, user):
    """Their recipients go with them."""
    chosen = [add_message(user, "one"), add_message(user, "two")]
    kept = add_message(user, "three")

    response = call_bulk(
        authenticated_client, "post", "email-message-bulk-delete",
        [message.pk for message in chosen], {},
    )

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert list(EmailMessage.objects.all()) == [kept]
    assert EmailMessageRecipient.objects.count() == 1


@pytest.mark.parametrize("method, url_name, data", BULK_ENDPOINTS)
def test_bulk_refuses_everything_if_one_is_not_yours(
    authenticated_client, other_user, message, method, url_name, data
):
    """Doing part of it would be hard to notice. Someone else's message looks exactly like
    one that doesn't exist."""
    foreign = add_message(other_user, "not yours")
    before = database_state()

    response = call_bulk(authenticated_client, method, url_name, [message.pk, foreign.pk], data)
    unknown = call_bulk(authenticated_client, method, url_name, [message.pk, UNKNOWN_ID], data)

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert (unknown.status_code, unknown.data) == (response.status_code, response.data)
    assert database_state() == before


@pytest.mark.parametrize("method, url_name, data", BULK_ENDPOINTS)
def test_bulk_accepts_the_same_id_twice(authenticated_client, message, method, url_name, data):
    """It's one message, and not one that exists and one that's missing."""
    response = call_bulk(authenticated_client, method, url_name, [message.pk, message.pk], data)

    assert status.is_success(response.status_code), response.data


@pytest.mark.parametrize("method, url_name, data", BULK_ENDPOINTS)
@pytest.mark.parametrize(
    "ids",
    [
        pytest.param([], id="none"),
        pytest.param(["not-an-id"], id="not-an-id"),
        # One more than the largest page of the list.
        pytest.param([uuid.UUID(int=number) for number in range(101)], id="too-many"),
    ],
)
def test_bulk_refuses_invalid_ids(authenticated_client, method, url_name, data, ids):
    """An empty selection is a mistake, and must never come to mean everything."""
    response = call_bulk(authenticated_client, method, url_name, ids, data)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"ids"}


def test_bulk_revoke_requires_the_wanted_state(authenticated_client, message):
    """Guessing would mean restoring access that nobody asked to restore."""
    message.revoked = True
    message.save(update_fields=["revoked"])

    response = call_bulk(
        authenticated_client, "patch", "email-message-bulk-revoke", [message.pk], {}
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"revoked"}
    message.refresh_from_db()
    assert message.revoked is True


# --- Creating a message ---


@pytest.fixture
def new_message():
    """Valid input for creating a message."""
    return {
        "title": "Created",
        "content": "Body",
        "expires_at": (timezone.now() + timedelta(hours=2)).isoformat(),
        "recipients": [
            {"destination_email": "one@example.com"},
            {"destination_email": "two@example.com"},
        ],
    }


def create_message(client, data):
    return client.post(reverse("emailmessages:email-message-create"), data, format="json")


def test_create_stores_the_message_with_its_recipients(
    authenticated_client, user, new_message
):
    """Everything is saved as entered, under the sender's account."""
    response = create_message(authenticated_client, new_message)

    assert response.status_code == status.HTTP_201_CREATED
    message = EmailMessage.objects.get(message_id=response.data["message_id"])
    assert message.associated_user == user
    assert (message.title, message.content) == ("Created", "Body")
    assert message.expires_at == datetime.fromisoformat(new_message["expires_at"])
    assert set(message.recipients.values_list("destination_email", flat=True)) == {
        "one@example.com", "two@example.com",
    }


def test_create_issues_no_password(authenticated_client, new_message):
    """A password only comes into existence when its recipient asks for it."""
    create_message(authenticated_client, new_message)

    assert list(EmailMessageRecipient.objects.values_list("password_hash", "password_created_at")) == [
        (None, None), (None, None),
    ]


def test_create_emails_every_recipient_their_own_link(
    authenticated_client, mailoutbox, new_message, settings,
    django_capture_on_commit_callbacks,
):
    """Each link belongs to one recipient. With someone else's, they would ask for a
    password that goes to that person's inbox."""
    # Not the default, so the test shows the link follows FRONTEND_URL. A link hard-coded to
    # http://localhost:5173 would pass with the default.
    settings.FRONTEND_URL = "https://ephemera.example.com"

    # The emails wait for the commit, which never happens inside a test on its own.
    with django_capture_on_commit_callbacks(execute=True):
        create_message(authenticated_client, new_message)

    assert len(mailoutbox) == 2
    emails = {email.to[0]: email for email in mailoutbox}
    for recipient in EmailMessageRecipient.objects.all():
        link = f"https://ephemera.example.com/m/{recipient.recipient_id}"
        assert link in emails[recipient.destination_email].body


def test_create_emails_only_after_the_commit(
    authenticated_client, mailoutbox, new_message,
    django_capture_on_commit_callbacks,
):
    """If the request failed after all, nobody may get a link to a message that doesn't
    exist."""
    # Without execute, the callbacks are collected but not run.
    with django_capture_on_commit_callbacks() as callbacks:
        create_message(authenticated_client, new_message)

    assert len(callbacks) == 2
    assert mailoutbox == []


def test_create_continues_after_a_failed_email(
    authenticated_client, new_message, django_capture_on_commit_callbacks
):
    """One address that doesn't work must not keep the link from everyone else, or turn the
    created message into an error."""
    # The first call fails and the second one works.
    with patch(
        "emailmessages.helpers.send_mail", autospec=True, side_effect=[OSError, 1]
    ) as send_mail:
        with django_capture_on_commit_callbacks(execute=True):
            response = create_message(authenticated_client, new_message)

    assert response.status_code == status.HTTP_201_CREATED
    assert send_mail.call_count == 2


def test_create_expires_after_a_day_by_default(authenticated_client, new_message):
    """The expiry date is optional."""
    del new_message["expires_at"]
    earliest = timezone.now() + timedelta(hours=24)

    response = create_message(authenticated_client, new_message)

    assert response.status_code == status.HTTP_201_CREATED
    # The view reads the clock a moment after this test does, so the two can't be equal.
    latest = timezone.now() + timedelta(hours=24)
    assert earliest <= EmailMessage.objects.get().expires_at <= latest


@pytest.mark.parametrize(
    "field, bad_value",
    [
        pytest.param("title", "", id="empty-title"),
        pytest.param("content", "", id="empty-content"),
        pytest.param("recipients", [], id="no-recipients"),
    ],
)
def test_create_refuses_invalid_input(
    authenticated_client, mailoutbox, new_message,
    django_capture_on_commit_callbacks, field, bad_value,
):
    """The serializer tests cover every rule. This shows that the view applies them before it
    saves or sends anything."""
    # Running the commit callbacks, so that an email queued by mistake would show up.
    with django_capture_on_commit_callbacks(execute=True):
        response = create_message(authenticated_client, {**new_message, field: bad_value})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {field}
    assert not EmailMessage.objects.exists()
    assert mailoutbox == []


# --- What recipients do with the link ---


def recipient_url(url_name, recipient_id):
    return reverse(f"emailmessages:{url_name}", args=[recipient_id])


def call(client, method, url, data=None):
    """GET requests carry their input in the query string, all others as JSON."""
    if method == "get":
        return client.get(url, data)
    return getattr(client, method)(url, data, format="json")


def view_message(client, recipient, password="correct-password"):
    return client.post(
        recipient_url("email-message-view", recipient.recipient_id),
        {"password": password}, format="json",
    )


def request_password(client, recipient):
    return client.post(
        recipient_url("email-recipient-request-password", recipient.recipient_id), format="json"
    )


# Every recipient endpoint: method, URL name, a recipient for whom it succeeds, and valid
# input. With valid input, only the access rules can be the reason for a refusal.
RECIPIENT_ENDPOINTS = [
    pytest.param("get", "email-recipient-view", "recipient", {}, id="open-link"),
    pytest.param(
        "post", "email-recipient-request-password", "recipient", {}, id="request-password"
    ),
    pytest.param(
        "post", "email-message-view", "recipient_with_password",
        {"password": "correct-password"}, id="view",
    ),
]


@pytest.mark.parametrize(
    "client_fixture",
    [
        pytest.param("authenticated_client", id="the-sender"),
        pytest.param("unauthenticated_client", id="not-logged-in"),
        pytest.param("other_client", id="logged-in-as-someone-else"),
    ],
)
@pytest.mark.parametrize("method, url_name, recipient_fixture, data", RECIPIENT_ENDPOINTS)
def test_recipient_endpoint_is_open_to_anyone_with_the_link(
    request, method, url_name, recipient_fixture, data, client_fixture
):
    """Recipients have no account, so the ID from their email is all they need. If they happen
    to be logged in, it makes no difference."""
    recipient = request.getfixturevalue(recipient_fixture)
    client = request.getfixturevalue(client_fixture)

    response = call(client, method, recipient_url(url_name, recipient.recipient_id), data)

    assert response.status_code == status.HTTP_200_OK, response.data


@pytest.mark.parametrize(
    "target, field, get_value, reason",
    [
        pytest.param("recipient", "revoked", lambda: True, "revoked", id="recipient-revoked"),
        pytest.param("message", "revoked", lambda: True, "revoked", id="message-revoked"),
        # A function, because this list is built long before the test runs. The helper tests
        # cover the exact moment of expiry.
        pytest.param(
            "message", "expires_at", lambda: timezone.now() - timedelta(hours=1), "expired",
            id="expired",
        ),
    ],
)
@pytest.mark.parametrize("method, url_name, recipient_fixture, data", RECIPIENT_ENDPOINTS)
def test_recipient_endpoint_refuses_unavailable_message(
    request, unauthenticated_client, message, mailoutbox,
    method, url_name, recipient_fixture, data, target, field, get_value, reason,
):
    """The right link isn't enough here, and neither is the right password. No password is
    sent and no view is counted."""
    recipient = request.getfixturevalue(recipient_fixture)
    # Only one thing is wrong at a time, so no other rule can be the one that refuses.
    obj = {"message": message, "recipient": recipient}[target]
    setattr(obj, field, get_value())
    obj.save(update_fields=[field])
    before = database_state()

    response = call(
        unauthenticated_client, method, recipient_url(url_name, recipient.recipient_id), data
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert reason in response.data["detail"]
    assert database_state() == before
    assert mailoutbox == []


@pytest.mark.parametrize("method, url_name, recipient_fixture, data", RECIPIENT_ENDPOINTS)
def test_recipient_endpoint_refuses_unknown_link(
    unauthenticated_client, mailoutbox, method, url_name, recipient_fixture, data
):
    """The usual cause is a link that was copied incompletely, so the text says so."""
    response = call(unauthenticated_client, method, recipient_url(url_name, UNKNOWN_ID), data)

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert "does not lead to a message" in response.data["detail"]
    assert mailoutbox == []


@pytest.mark.parametrize(
    "recipient_fixture, password_requested",
    [
        pytest.param("recipient", False, id="not-yet"),
        pytest.param("recipient_with_password", True, id="already"),
    ],
)
def test_open_link_shows_only_whether_the_password_was_requested(
    request, unauthenticated_client, recipient_fixture, password_requested
):
    """The page needs this to choose between "request the password" and the password field.
    Nothing else is revealed, not even the title, because the link may have been
    forwarded."""
    recipient = request.getfixturevalue(recipient_fixture)

    response = unauthenticated_client.get(recipient_url("email-recipient-view", recipient.recipient_id))

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"password_requested": password_requested}


def test_open_link_changes_nothing(unauthenticated_client, recipient, mailoutbox):
    """Email scanners and link previews open links too. Opening must neither create the
    password nor count as a view."""
    before = database_state()

    unauthenticated_client.get(recipient_url("email-recipient-view", recipient.recipient_id))

    assert database_state() == before
    assert mailoutbox == []


def test_request_password_emails_it_to_the_address_on_file(
    unauthenticated_client, recipient, mailoutbox
):
    """The password is created now, and only its hash is kept. It goes to the address the
    sender entered, so a forwarded link doesn't let anyone else in."""
    response = request_password(unauthenticated_client, recipient)

    assert response.status_code == status.HTTP_200_OK
    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    recipient.refresh_from_db()
    assert check_password(password_in(sent), recipient.password_hash)
    assert recipient.password_created_at is not None


def test_request_password_reveals_neither_the_address_nor_the_password(
    unauthenticated_client, recipient, mailoutbox
):
    """Whoever asks may not own the inbox. The password only ever exists in the email."""
    response = request_password(unauthenticated_client, recipient)

    body = response.content.decode()
    assert "recipient@example.com" not in body
    assert password_in(mailoutbox[0]) not in body


def test_password_can_only_be_requested_once(unauthenticated_client, recipient, mailoutbox):
    """A second password would replace the one in the recipient's inbox. Once sent, it can
    never be created or sent again, by anyone."""
    first = request_password(unauthenticated_client, recipient)
    recipient.refresh_from_db()
    issued = (recipient.password_hash, recipient.password_created_at)

    second = request_password(unauthenticated_client, recipient)

    assert first.status_code == status.HTTP_200_OK
    assert second.status_code == status.HTTP_403_FORBIDDEN
    assert "cannot be sent again" in second.data["detail"]
    assert len(mailoutbox) == 1
    recipient.refresh_from_db()
    assert (recipient.password_hash, recipient.password_created_at) == issued


def test_request_password_can_be_repeated_after_a_failed_email(
    unauthenticated_client, recipient
):
    """The password only exists in the email. If that never arrived, the request is rolled
    back, so the recipient's only chance isn't used up."""
    # The first call fails and the second one works.
    with patch("emailmessages.helpers.send_mail", autospec=True, side_effect=[OSError, 1]):
        failed = request_password(unauthenticated_client, recipient)
        recipient.refresh_from_db()
        hash_after_failure = recipient.password_hash
        retried = request_password(unauthenticated_client, recipient)

    assert failed.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert hash_after_failure is None
    assert retried.status_code == status.HTTP_200_OK
    recipient.refresh_from_db()
    assert recipient.password_hash is not None


def test_request_password_locks_the_recipient(unauthenticated_client, recipient):
    """Without a lock, two requests at the same time would both find no password and both
    create one, and the first email would hold a password that no longer works. A test has
    only one database connection, so it can't send two requests at once. It checks for the
    lock instead."""
    with CaptureQueriesContext(connection) as queries:
        request_password(unauthenticated_client, recipient)

    locking = [query["sql"] for query in queries if "FOR UPDATE" in query["sql"]]
    assert len(locking) == 1
    assert 'FROM "email_message_recipients"' in locking[0]


def test_view_returns_the_message(unauthenticated_client, recipient_with_password):
    """With the password, the recipient reads the message as the sender wrote it."""
    response = view_message(unauthenticated_client, recipient_with_password)

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {"title": "A private message", "content": "The message body"}


def test_view_is_counted_every_time(unauthenticated_client, recipient_with_password):
    """The sender's statistics count these rows, one for each time the message was shown."""
    for _ in range(2):
        view_message(unauthenticated_client, recipient_with_password)

    assert list(MessageView.objects.values_list("recipient", flat=True)) == [
        recipient_with_password.pk, recipient_with_password.pk,
    ]


@pytest.mark.parametrize(
    "method, url_name, data",
    [
        pytest.param("get", "email-recipient-view", {}, id="open-link"),
        pytest.param("post", "email-message-view", {"password": "correct-password"}, id="view"),
    ],
)
def test_recipient_responses_are_not_cached(
    unauthenticated_client, recipient_with_password, method, url_name, data
):
    """The message must not stay behind in a browser or proxy cache."""
    response = call(
        unauthenticated_client, method,
        recipient_url(url_name, recipient_with_password.recipient_id), data,
    )

    assert response["Cache-Control"] == "no-store, private"


@pytest.mark.parametrize(
    "recipient_fixture, password",
    [
        pytest.param("recipient_with_password", "wrong", id="wrong-password"),
        pytest.param("recipient", "anything", id="password-not-requested-yet"),
    ],
)
def test_view_refuses_a_wrong_password(
    request, unauthenticated_client, recipient_fixture, password
):
    """The password is the only way in. A refusal shows nothing and counts nothing."""
    recipient = request.getfixturevalue(recipient_fixture)

    response = view_message(unauthenticated_client, recipient, password=password)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "password is incorrect" in response.data["detail"]
    assert "A private message" not in response.content.decode()
    assert not MessageView.objects.exists()


@pytest.mark.parametrize(
    "data", [pytest.param({}, id="missing"), pytest.param({"password": ""}, id="empty")]
)
def test_view_reports_a_missing_password(unauthenticated_client, recipient_with_password, data):
    """The error names the field, so the page can say that it's empty instead of calling the
    password wrong."""
    response = unauthenticated_client.post(
        recipient_url("email-message-view", recipient_with_password.recipient_id),
        data, format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"password"}
    assert not MessageView.objects.exists()


def test_view_still_works_after_the_sender_deletes_their_account(
    unauthenticated_client, user, recipient_with_password
):
    """The message stays available until it expires, so one without a sender has to open like
    any other."""
    user.delete()

    response = view_message(unauthenticated_client, recipient_with_password)

    assert response.status_code == status.HTTP_200_OK
    assert response.data["content"] == "The message body"


def test_recipient_can_get_the_password_and_read_the_message(
    unauthenticated_client, recipient, mailoutbox
):
    """The whole way, using only the link and what arrives in the recipient's inbox."""
    status_url = recipient_url("email-recipient-view", recipient.recipient_id)

    before = unauthenticated_client.get(status_url)
    request_password(unauthenticated_client, recipient)
    password = re.search(r"The password is: (\S+)", mailoutbox[0].body).group(1)
    after = unauthenticated_client.get(status_url)
    response = view_message(unauthenticated_client, recipient, password=password)

    assert before.data == {"password_requested": False}
    assert after.data == {"password_requested": True}
    assert response.status_code == status.HTTP_200_OK
    assert response.data["content"] == "The message body"


# --- Who may use the sender's endpoints ---

# Everything that works on one object: method, URL name and which ID it takes.
OWNED_OBJECT_ENDPOINTS = [
    pytest.param("patch", "email-message-revoke", "message", id="revoke-message"),
    pytest.param("patch", "email-recipient-revoke", "recipient", id="revoke-recipient"),
    pytest.param("delete", "email-message-delete", "message", id="delete-message"),
    pytest.param("delete", "email-recipient-delete", "recipient", id="delete-recipient"),
    pytest.param("get", "email-recipient-usage-statistics", "recipient", id="statistics"),
    pytest.param("get", "email-message-detail", "message", id="detail"),
]


def call_owned(client, method, url_name, object_id):
    """The statistics need a timespan, and the other views ignore it. With valid input, only
    the access rules can be the reason for a refusal."""
    url = reverse(f"emailmessages:{url_name}", args=[object_id])
    return getattr(client, method)(f"{url}?timespan=Last+Hour")


@pytest.mark.parametrize("method, url_name, target", OWNED_OBJECT_ENDPOINTS)
def test_sender_endpoint_hides_objects_of_other_users(
    request, other_client, method, url_name, target
):
    """Someone else's object looks exactly like one that doesn't exist, so nobody can find
    out which IDs are real."""
    obj = request.getfixturevalue(target)
    before = database_state()

    response = call_owned(other_client, method, url_name, obj.pk)
    unknown = call_owned(other_client, method, url_name, UNKNOWN_ID)

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert (unknown.status_code, unknown.data) == (response.status_code, response.data)
    assert database_state() == before


@pytest.mark.parametrize("method, url_name, target", OWNED_OBJECT_ENDPOINTS)
def test_sender_endpoint_requires_login(
    request, unauthenticated_client, method, url_name, target
):
    """Recipients know the recipient ID, and it must not let them manage the message."""
    obj = request.getfixturevalue(target)
    before = database_state()

    response = call_owned(unauthenticated_client, method, url_name, obj.pk)

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert database_state() == before


# --- Revoking ---


@pytest.mark.parametrize("target", ["message", "recipient"])
def test_revoke_switches_back_and_forth(request, authenticated_client, target):
    """The same request revokes and restores, which is how the one button in the frontend
    works."""
    obj = request.getfixturevalue(target)
    url = reverse(f"emailmessages:email-{target}-revoke", args=[obj.pk])

    states = []
    for _ in range(2):
        response = authenticated_client.patch(url)
        assert response.status_code == status.HTTP_200_OK
        obj.refresh_from_db()
        states.append(obj.revoked)

    assert states == [True, False]


def test_revoking_recipient_keeps_password_issued_at_the_same_moment(
    authenticated_client, recipient
):
    """The view reads the recipient and then saves it. A password issued in between has to
    survive, because it is emailed only once and could never work otherwise."""

    def issue_password(sender, instance, **kwargs):
        # Straight to the row, as another request would. The view's own copy stays outdated.
        EmailMessageRecipient.objects.filter(pk=instance.pk).update(
            password_hash="just issued", password_created_at=timezone.now()
        )

    # Runs right before the view's save. Disconnected again afterwards, so other tests
    # aren't affected.
    pre_save.connect(issue_password, sender=EmailMessageRecipient)
    try:
        response = authenticated_client.patch(
            reverse("emailmessages:email-recipient-revoke", args=[recipient.recipient_id])
        )
    finally:
        pre_save.disconnect(issue_password, sender=EmailMessageRecipient)

    assert response.status_code == status.HTTP_200_OK
    recipient.refresh_from_db()
    assert recipient.revoked is True
    assert recipient.password_hash == "just issued"
    assert recipient.password_created_at is not None


# --- Statistics ---


def statistics_url(recipient):
    return reverse("emailmessages:email-recipient-usage-statistics", args=[recipient.recipient_id])


def test_statistics_count_only_this_recipients_views(
    authenticated_client, recipient, recipient_with_password
):
    """Views of the same message by others don't count. The helper tests cover the
    timespans."""
    for viewer in (recipient, recipient, recipient_with_password):
        MessageView.objects.create(recipient=viewer)

    response = authenticated_client.get(statistics_url(recipient), {"timespan": "Last Hour"})

    assert response.status_code == status.HTTP_200_OK
    assert set(response.data) == {"message_id", "title", "usage_count", "created_at", "revoked"}
    assert response.data["usage_count"] == 2
    assert response.data["title"] == "A private message"
    assert response.data["revoked"] is False


def test_statistics_name_the_message(authenticated_client, message, recipient):
    """The ID is the message's own, not the recipient's from the address."""
    response = authenticated_client.get(statistics_url(recipient), {"timespan": "Last Hour"})

    assert response.data["message_id"] == str(message.message_id)


@pytest.mark.parametrize(
    "query",
    [pytest.param({}, id="missing"), pytest.param({"timespan": "Last Year"}, id="unknown")],
)
def test_statistics_require_a_known_timespan(authenticated_client, recipient, query):
    """There is no default, so the caller always knows what was counted."""
    response = authenticated_client.get(statistics_url(recipient), query)

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"timespan"}


# --- Deleting ---


@pytest.mark.parametrize("target", ["message", "recipient"])
def test_delete_removes_own_object(request, authenticated_client, target):
    """A deleted message or recipient is gone for good, unlike a revoked one."""
    obj = request.getfixturevalue(target)

    response = authenticated_client.delete(
        reverse(f"emailmessages:email-{target}-delete", args=[obj.pk])
    )

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert response.content == b""
    # `type(obj)` is the model, so this works for both.
    assert not type(obj).objects.filter(pk=obj.pk).exists()


def test_delete_recipient_keeps_the_message_and_the_others(
    authenticated_client, message, recipient, recipient_with_password
):
    """Only the one recipient loses access."""
    authenticated_client.delete(
        reverse("emailmessages:email-recipient-delete", args=[recipient.pk])
    )

    assert list(message.recipients.all()) == [recipient_with_password]
