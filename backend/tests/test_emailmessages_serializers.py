import pytest

from emailmessages.serializers import (
    EmailMessageCreateSerializer,
    EmailMessageRecipientCreateSerializer,
    EmailMessageRecipientSerializer,
    EmailMessageSerializer,
    PasswordInputSerializer,
    RecipientUsageStatisticsInputSerializer,
)

pytestmark = pytest.mark.django_db

VALID_RECIPIENT = {"destination_email": "a@example.com", "is_password_protected": True}
VALID_MESSAGE = {"title": "Title", "content": "Content", "recipients": [VALID_RECIPIENT]}


# Input


@pytest.mark.parametrize("is_password_protected", [True, False])
def test_recipient_create_serializer_keeps_the_password_choice(is_password_protected):
    """The sender decides for each recipient, and neither choice may get lost."""
    data = {**VALID_RECIPIENT, "is_password_protected": is_password_protected}

    serializer = EmailMessageRecipientCreateSerializer(data=data)

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data == data


@pytest.mark.parametrize(
    "field, bad_value",
    [
        pytest.param("destination_email", "", id="empty-email"),
        pytest.param("destination_email", "nope", id="malformed-email"),
        # Guessing here could send a message unprotected that was meant to be protected.
        pytest.param("is_password_protected", None, id="no-password-choice"),
    ],
)
def test_recipient_create_serializer_rejects_invalid_field(field, bad_value):
    """The error names the field that is wrong, so the frontend can show it in the right
    place."""
    # Exactly one field of a valid recipient is broken, so any error comes from it.
    serializer = EmailMessageRecipientCreateSerializer(data={**VALID_RECIPIENT, field: bad_value})

    assert not serializer.is_valid()
    assert set(serializer.errors) == {field}


@pytest.mark.parametrize(
    "field, bad_value",
    [
        pytest.param("title", "", id="empty-title"),
        pytest.param("content", "", id="empty-content"),
        pytest.param("recipients", [], id="no-recipients"),
    ],
)
def test_message_create_serializer_rejects_invalid_field(field, bad_value):
    """A message without a title, a text or anyone to read it is a mistake."""
    serializer = EmailMessageCreateSerializer(data={**VALID_MESSAGE, field: bad_value})

    assert not serializer.is_valid()
    assert set(serializer.errors) == {field}


def test_message_create_serializer_leaves_a_missing_expiry_date_out():
    """The expiry date is optional. The key is missing then, not None, so the view has to
    read it with `.get()`."""
    serializer = EmailMessageCreateSerializer(data=VALID_MESSAGE)

    assert serializer.is_valid(), serializer.errors
    assert "expires_at" not in serializer.validated_data


def test_password_serializer_accepts_a_password():
    """The password comes out as it was entered."""
    serializer = PasswordInputSerializer(data={"password": "pw"})

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["password"] == "pw"


@pytest.mark.parametrize(
    "data", [pytest.param({}, id="missing"), pytest.param({"password": ""}, id="empty")]
)
def test_password_serializer_requires_a_password(data):
    """This is caught before the password is compared, so the recipient reads that the field
    is empty, and not that the password is wrong."""
    serializer = PasswordInputSerializer(data=data)

    assert not serializer.is_valid()
    assert set(serializer.errors) == {"password"}


@pytest.mark.parametrize("timespan", ["Last Hour", "Last 12 Hours", "Last 24 Hours"])
def test_known_timespan_is_accepted(timespan):
    """These are the options that the sender can choose from."""
    serializer = RecipientUsageStatisticsInputSerializer(data={"timespan": timespan})

    assert serializer.is_valid(), serializer.errors


@pytest.mark.parametrize(
    "data",
    [pytest.param({}, id="missing"), pytest.param({"timespan": "Last Year"}, id="unknown")],
)
def test_unknown_timespan_is_rejected(data):
    """The helper looks the timespan up in a dictionary, so anything else would be a
    KeyError there."""
    serializer = RecipientUsageStatisticsInputSerializer(data=data)

    assert not serializer.is_valid()
    assert set(serializer.errors) == {"timespan"}


# Output


def test_message_serializer_exposes_exactly_the_list_fields(message):
    """What the sender sees in their list. Pinning the exact fields means that nothing can
    slip in by accident."""
    data = EmailMessageSerializer(message).data

    assert set(data) == {"message_id", "title", "created_at", "recipients", "revoked"}


def test_message_serializer_includes_the_recipients(message, recipient):
    """The sender sees who a message went to, and needs each recipient's ID to revoke it."""
    [listed] = EmailMessageSerializer(message).data["recipients"]

    assert listed["recipient_id"] == str(recipient.recipient_id)
    assert listed["destination_email"] == "recipient@example.com"
    assert listed["is_password_protected"] is False


def test_recipient_serializer_does_not_expose_the_password_hash(protected_recipient):
    """Nobody needs the hash outside the database, and whoever has it can try out passwords
    without any limit. The exact fields are pinned, so it can't come back by accident."""
    data = EmailMessageRecipientSerializer(protected_recipient).data

    assert set(data) == {
        "recipient_id", "destination_email", "is_password_protected", "password_created_at",
        "revoked",
    }
