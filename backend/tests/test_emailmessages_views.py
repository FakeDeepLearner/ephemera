import uuid
from datetime import datetime, timedelta

import pytest
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from emailmessages.models import EmailMessage, EmailMessageRecipient, MessageView
from emailmessages.views.revoke_and_delete import (
    email_message_delete,
    email_message_recipient_delete,
)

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
    ],
)
def test_list_and_create_require_login(unauthenticated_client, method, url_name):
    """These two have no object to protect, but every message needs a sender."""
    response = getattr(unauthenticated_client, method)(reverse(f"emailmessages:{url_name}"))

    assert response.status_code == status.HTTP_403_FORBIDDEN


# --- Creating a message ---


@pytest.fixture
def new_message():
    """Valid input for creating a message."""
    return {
        "title": "Created",
        "content": "Body",
        "expires_at": (timezone.now() + timedelta(hours=2)).isoformat(),
        "recipients": [
            {"destination_email": "one@example.com", "is_password_protected": False},
            {"destination_email": "two@example.com", "is_password_protected": True},
        ],
    }


def create_message(client, data):
    return client.post(reverse("emailmessages:email-message-create"), data, format="json")


def test_create_stores_the_message_with_its_recipients(
    authenticated_client, user, email_sender, new_message
):
    """Everything is saved as entered, under the sender's account."""
    response = create_message(authenticated_client, new_message)

    assert response.status_code == status.HTTP_201_CREATED
    message = EmailMessage.objects.get(message_id=response.data["message_id"])
    assert message.associated_user == user
    assert (message.title, message.content) == ("Created", "Body")
    assert message.expires_at == datetime.fromisoformat(new_message["expires_at"])
    assert set(message.recipients.values_list("destination_email", "is_password_protected")) == {
        ("one@example.com", False), ("two@example.com", True),
    }


def test_create_emails_every_recipient_their_own_id(
    authenticated_client, email_sender, mailoutbox, new_message
):
    """Each ID belongs to one recipient. With someone else's, they would open the message in
    that person's name."""
    create_message(authenticated_client, new_message)

    assert len(mailoutbox) == 2
    emails = {email.to[0]: email for email in mailoutbox}
    for recipient in EmailMessageRecipient.objects.all():
        assert str(recipient.recipient_id) in emails[recipient.destination_email].body


def test_create_expires_after_a_day_by_default(authenticated_client, email_sender, new_message):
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
    authenticated_client, email_sender, mailoutbox, new_message, field, bad_value
):
    """The serializer tests cover every rule. This shows that the view applies them before it
    saves or sends anything."""
    response = create_message(authenticated_client, {**new_message, field: bad_value})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {field}
    assert not EmailMessage.objects.exists()
    assert mailoutbox == []


# --- Opening a message ---

# The URL name, and a recipient for whom it opens the message.
RECIPIENT_ENDPOINTS = [
    pytest.param("email-recipient-view", "recipient", id="view"),
    pytest.param("email-message-view", "protected_recipient", id="view-with-password"),
]


def open_message(client, url_name, recipient_id, password="correct-password"):
    """Only a protected message takes a password, and only in a POST."""
    url = reverse(f"emailmessages:{url_name}", args=[recipient_id])
    if url_name == "email-recipient-view":
        return client.get(url)
    return client.post(url, {"password": password}, format="json")


@pytest.mark.parametrize(
    "client_fixture",
    [
        pytest.param("authenticated_client", id="the-sender"),
        pytest.param("unauthenticated_client", id="not-logged-in"),
        pytest.param("other_client", id="logged-in-as-someone-else"),
    ],
)
@pytest.mark.parametrize("url_name, recipient_fixture", RECIPIENT_ENDPOINTS)
def test_message_opens_for_anyone_with_the_link(
    request, url_name, recipient_fixture, client_fixture
):
    """Recipients have no account, so the ID from their email is all they need. If they happen
    to be logged in, it makes no difference."""
    recipient = request.getfixturevalue(recipient_fixture)
    client = request.getfixturevalue(client_fixture)

    response = open_message(client, url_name, recipient.recipient_id)

    assert response.status_code == status.HTTP_200_OK
    body = response.content.decode()
    assert "A private message" in body
    assert "The message body" in body


def test_message_still_opens_after_the_sender_deletes_their_account(
    unauthenticated_client, user, recipient
):
    """The message stays available until it expires, so one without a sender has to open like
    any other."""
    user.delete()

    response = open_message(
        unauthenticated_client, "email-recipient-view", recipient.recipient_id
    )

    assert response.status_code == status.HTTP_200_OK
    assert "The message body" in response.content.decode()


@pytest.mark.parametrize("url_name, recipient_fixture", RECIPIENT_ENDPOINTS)
def test_opening_a_message_is_recorded_once(
    request, unauthenticated_client, url_name, recipient_fixture
):
    """The sender's statistics count these rows."""
    recipient = request.getfixturevalue(recipient_fixture)

    open_message(unauthenticated_client, url_name, recipient.recipient_id)

    assert list(MessageView.objects.values_list("recipient", flat=True)) == [recipient.pk]


@pytest.mark.parametrize("url_name, recipient_fixture", RECIPIENT_ENDPOINTS)
def test_opened_message_leaves_no_traces(
    request, unauthenticated_client, url_name, recipient_fixture
):
    """The message must not stay behind in a cache. Its address contains the recipient's ID,
    so that must not be passed on to other sites either."""
    recipient = request.getfixturevalue(recipient_fixture)

    response = open_message(unauthenticated_client, url_name, recipient.recipient_id)

    assert response["Cache-Control"] == "max-age=0, no-cache, no-store, must-revalidate, private"
    assert response["Referrer-Policy"] == "no-referrer"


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
@pytest.mark.parametrize("url_name, recipient_fixture", RECIPIENT_ENDPOINTS)
def test_unavailable_message_does_not_open(
    request, unauthenticated_client, message, url_name, recipient_fixture,
    target, field, get_value, reason,
):
    """The right link isn't enough here, and neither is the right password."""
    recipient = request.getfixturevalue(recipient_fixture)
    # Only one thing is wrong at a time, so no other rule can be the one that refuses.
    obj = {"message": message, "recipient": recipient}[target]
    setattr(obj, field, get_value())
    obj.save(update_fields=[field])

    response = open_message(unauthenticated_client, url_name, recipient.recipient_id)

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert reason in response.data["detail"]
    assert not MessageView.objects.exists()


@pytest.mark.parametrize(
    "url_name",
    [
        pytest.param("email-recipient-view", id="view"),
        pytest.param("email-message-view", id="view-with-password"),
    ],
)
def test_unknown_link_is_not_found(unauthenticated_client, url_name):
    """The usual cause is a link that was copied incompletely, so the text says so."""
    response = open_message(unauthenticated_client, url_name, UNKNOWN_ID)

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert "does not lead to a message" in response.data["detail"]


def test_protected_message_asks_for_the_password(unauthenticated_client, protected_recipient):
    """Nothing else is revealed, not even the title, because the link may have been
    forwarded."""
    response = open_message(
        unauthenticated_client, "email-recipient-view", protected_recipient.recipient_id
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert "password protected" in response.data["detail"]
    assert "A private message" not in response.content.decode()
    assert not MessageView.objects.exists()


def test_protected_message_refuses_a_wrong_password(unauthenticated_client, protected_recipient):
    """A refusal reveals as little as no password at all."""
    response = open_message(
        unauthenticated_client, "email-message-view", protected_recipient.recipient_id,
        password="wrong",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "password is incorrect" in response.data["detail"]
    assert "A private message" not in response.content.decode()
    assert not MessageView.objects.exists()


def test_protected_message_reports_a_missing_password(unauthenticated_client, protected_recipient):
    """The error names the field, so the page can say that it's empty instead of calling the
    password wrong."""
    response = unauthenticated_client.post(
        reverse("emailmessages:email-message-view", args=[protected_recipient.recipient_id]),
        {}, format="json",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert set(response.data) == {"password"}


# --- Who may use the sender's endpoints ---

# Everything that works on one object: method, URL name and which ID it takes.
OWNED_OBJECT_ENDPOINTS = [
    pytest.param("patch", "email-message-revoke", "message", id="revoke-message"),
    pytest.param("patch", "email-recipient-revoke", "recipient", id="revoke-recipient"),
    pytest.param("get", "email-recipient-usage-statistics", "recipient", id="statistics"),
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


# --- Statistics ---


def statistics_url(recipient):
    return reverse("emailmessages:email-recipient-usage-statistics", args=[recipient.recipient_id])


def test_statistics_count_only_this_recipients_views(
    authenticated_client, recipient, protected_recipient
):
    """Views of the same message by others don't count. The helper tests cover the
    timespans."""
    for viewer in (recipient, recipient, protected_recipient):
        MessageView.objects.create(recipient=viewer)

    response = authenticated_client.get(statistics_url(recipient), {"timespan": "Last Hour"})

    assert response.status_code == status.HTTP_200_OK
    assert set(response.data) == {"message_id", "title", "usage_count", "created_at", "revoked"}
    assert response.data["usage_count"] == 2
    assert response.data["title"] == "A private message"
    assert response.data["revoked"] is False


def test_statistics_return_the_recipient_id_as_message_id(authenticated_client, recipient):
    """Despite its name, this field holds the recipient's ID. The test is separate so that it
    is the only one to change if the field gets a new name or value."""
    response = authenticated_client.get(statistics_url(recipient), {"timespan": "Last Hour"})

    assert response.data["message_id"] == str(recipient.recipient_id)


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

# urls.py has no routes for these two views, so the tests call them directly.
DELETE_VIEWS = [
    pytest.param(email_message_delete, "message", id="message"),
    pytest.param(email_message_recipient_delete, "recipient", id="recipient"),
]


def call_delete_view(view, user, object_id):
    """Calls the view the way the router would.

    Through the test client, Django gives every request its own savepoint. A direct call has
    none, so on a refusal DRF would mark the test's own transaction for rollback, and every
    query after that would fail. The atomic() block stands in for that savepoint.
    """
    request = APIRequestFactory().delete("/")
    if user is not None:
        force_authenticate(request, user=user)
    with transaction.atomic():
        return view(request, object_id)


@pytest.mark.parametrize("view, target", DELETE_VIEWS)
def test_delete_removes_own_object(request, user, view, target):
    """A deleted message or recipient is gone for good, unlike a revoked one."""
    obj = request.getfixturevalue(target)

    response = call_delete_view(view, user, obj.pk)

    assert response.status_code == status.HTTP_204_NO_CONTENT
    # `type(obj)` is the model, so this works for both.
    assert not type(obj).objects.filter(pk=obj.pk).exists()


@pytest.mark.parametrize("view, target", DELETE_VIEWS)
def test_delete_hides_objects_of_other_users(request, other_user, view, target):
    """Someone else's object looks exactly like one that doesn't exist, and it survives."""
    obj = request.getfixturevalue(target)
    before = database_state()

    response = call_delete_view(view, other_user, obj.pk)
    unknown = call_delete_view(view, other_user, UNKNOWN_ID)

    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert "does not exist" in response.data["detail"]
    assert (unknown.status_code, unknown.data) == (response.status_code, response.data)
    assert database_state() == before


@pytest.mark.parametrize("view, target", DELETE_VIEWS)
def test_delete_requires_login(request, view, target):
    """Recipients know the recipient ID, and it must not let them delete anything."""
    obj = request.getfixturevalue(target)
    before = database_state()

    response = call_delete_view(view, None, obj.pk)

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert database_state() == before
