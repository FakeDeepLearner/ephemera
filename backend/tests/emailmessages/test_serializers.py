from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from emailmessages.serializers import (
    EmailMessageCreateSerializer,
    EmailMessageRecipientCreateSerializer,
    EmailMessageRecipientSerializer,
    EmailMessageSerializer,
    PasswordInputSerializer,
    RecipientUsageStatisticsInputSerializer,
)

pytestmark = pytest.mark.django_db

VALID_RECIPIENT = {"destination_email": "a@example.com"}
VALID_MESSAGE = {"title": "Title", "content": "Content", "recipients": [VALID_RECIPIENT]}


# Input


def test_recipient_create_serializer_has_no_password_choice():
    """Every recipient needs a password. A client that still sends the old choice can't
    switch it off, because the field is dropped."""
    data = {**VALID_RECIPIENT, "is_password_protected": False}

    serializer = EmailMessageRecipientCreateSerializer(data=data)

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data == VALID_RECIPIENT


@pytest.mark.parametrize(
    "field, bad_value",
    [
        pytest.param("destination_email", "", id="empty-email"),
        pytest.param("destination_email", "nope", id="malformed-email"),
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


@pytest.mark.parametrize(
    "offset, is_valid",
    [
        pytest.param(timedelta(seconds=-1), False, id="one-second-ago"),
        pytest.param(timedelta(0), False, id="exactly-now"),
        pytest.param(timedelta(seconds=1), True, id="in-one-second"),
    ],
)
def test_message_expiry_date_must_be_in_the_future(offset, is_valid):
    """A message that has already expired could never be opened."""
    frozen_now = timezone.now()
    data = {**VALID_MESSAGE, "expires_at": (frozen_now + offset).isoformat()}
    serializer = EmailMessageCreateSerializer(data=data)

    # Without a frozen clock, the exactly-now case would pass even if the check were `<`.
    with patch("emailmessages.serializers.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        assert serializer.is_valid() is is_valid

    assert set(serializer.errors) == (set() if is_valid else {"expires_at"})


@pytest.mark.parametrize(
    "second_address",
    [
        pytest.param("a@example.com", id="same"),
        pytest.param("A@Example.com", id="different-case"),
    ],
)
def test_message_create_serializer_refuses_a_repeated_address(second_address):
    """The same inbox would get two links, each with its own password."""
    recipients = [VALID_RECIPIENT, {"destination_email": second_address}]
    serializer = EmailMessageCreateSerializer(data={**VALID_MESSAGE, "recipients": recipients})

    assert not serializer.is_valid()
    assert set(serializer.errors) == {"recipients"}
    assert "only be added once" in str(serializer.errors["recipients"])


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

    assert set(data) == {
        "message_id", "title", "created_at", "expires_at", "recipients", "revoked",
    }


def test_message_serializer_includes_the_recipients(message, recipient):
    """The sender sees who a message went to, and needs each recipient's ID to revoke it."""
    [listed] = EmailMessageSerializer(message).data["recipients"]

    assert listed["recipient_id"] == str(recipient.recipient_id)
    assert listed["destination_email"] == "recipient@example.com"
    # Tells the sender that this recipient hasn't asked for the password yet.
    assert listed["password_created_at"] is None


def test_recipient_serializer_does_not_expose_the_password_hash(recipient_with_password):
    """Nobody needs the hash outside the database, and whoever has it can try out passwords
    without any limit. The exact fields are pinned, so it can't come back by accident."""
    data = EmailMessageRecipientSerializer(recipient_with_password).data

    assert set(data) == {"recipient_id", "destination_email", "password_created_at", "revoked"}
