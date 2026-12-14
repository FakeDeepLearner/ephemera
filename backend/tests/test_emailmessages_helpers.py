import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.hashers import check_password
from django.utils import timezone
from rest_framework import status

from emailmessages.helpers import (
    get_message_recipient,
    get_view_count_for_recipient,
    issue_recipient_password,
    render_message_with_password,
    send_recipient_id_email,
)
from emailmessages.models import EmailMessageRecipient, MessageView
from utils import ApiError

pytestmark = pytest.mark.django_db


# Emails


def test_recipient_id_email_contains_the_id(recipient, email_sender, mailoutbox):
    """Recipients learn their ID from this email and nowhere else."""
    send_recipient_id_email(recipient.destination_email, recipient.recipient_id)

    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    assert sent.from_email == email_sender
    assert str(recipient.recipient_id) in sent.body


# Passwords


def test_issue_recipient_password_stores_only_the_hash(recipient, email_sender):
    """A copy of the database must not reveal any working passwords."""
    password = issue_recipient_password(recipient.destination_email, recipient.recipient_id)

    recipient.refresh_from_db()
    assert recipient.password_hash != password
    assert check_password(password, recipient.password_hash)
    assert recipient.password_created_at is not None


def test_issue_recipient_password_emails_the_password(recipient, email_sender, mailoutbox):
    """This email is the only place where the password can be read, and it's sent once."""
    # A fixed password, so the test knows what to look for.
    with patch(
        "emailmessages.helpers.secrets.token_urlsafe", autospec=True, return_value="generated"
    ):
        password = issue_recipient_password(recipient.destination_email, recipient.recipient_id)

    assert password == "generated"
    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    assert "Password: generated\n" in sent.body


@pytest.mark.parametrize(
    "field, value, reason",
    [
        pytest.param("password_hash", "already-set", "already been issued", id="already-issued"),
        pytest.param("revoked", True, "revoked", id="revoked"),
    ],
)
def test_issue_recipient_password_refuses_recipient_in_wrong_state(
    recipient, email_sender, mailoutbox, field, value, reason
):
    """A password is issued once, and never for a revoked recipient. A second one would
    replace the password that the recipient already has."""
    setattr(recipient, field, value)
    recipient.save(update_fields=[field])
    hash_before = recipient.password_hash

    with pytest.raises(ValueError, match=reason):
        issue_recipient_password(recipient.destination_email, recipient.recipient_id)

    recipient.refresh_from_db()
    assert recipient.password_hash == hash_before
    assert recipient.password_created_at is None
    assert mailoutbox == []


def test_issue_recipient_password_refuses_unknown_recipient(email_sender, mailoutbox):
    """Without a recipient there is nothing the password could open."""
    with pytest.raises(EmailMessageRecipient.DoesNotExist):
        # Well formed, but never generated.
        issue_recipient_password("recipient@example.com", uuid.UUID(int=0))

    assert mailoutbox == []


@pytest.mark.parametrize(
    "password", [pytest.param("wrong", id="wrong"), pytest.param("", id="empty")]
)
def test_render_message_with_password_refuses_a_wrong_password(rf, protected_recipient, password):
    """Nothing is shown, so it doesn't count as a view either."""
    with pytest.raises(ApiError) as error:
        render_message_with_password(rf.get("/"), protected_recipient, password)

    assert error.value.status_code == status.HTTP_400_BAD_REQUEST
    assert "password is incorrect" in str(error.value.detail)
    assert not MessageView.objects.exists()


def test_render_message_with_password_refuses_before_a_password_was_issued(
    rf, protected_recipient
):
    """There is no password to compare with, and that must not let anyone in."""
    protected_recipient.password_hash = None
    protected_recipient.save(update_fields=["password_hash"])

    with pytest.raises(ApiError) as error:
        render_message_with_password(rf.get("/"), protected_recipient, "anything")

    assert error.value.status_code == status.HTTP_400_BAD_REQUEST
    assert not MessageView.objects.exists()


# Access


@pytest.mark.parametrize(
    "offset",
    [
        pytest.param(timedelta(0), id="expires-exactly-now"),
        pytest.param(timedelta(seconds=-1), id="expired-one-second-ago"),
    ],
)
def test_get_message_recipient_refuses_expired_message(message, recipient, offset):
    """The moment of expiry itself already counts as expired. The view tests cover the other
    reasons for a refusal."""
    frozen_now = timezone.now()
    message.expires_at = frozen_now + offset
    message.save(update_fields=["expires_at"])

    # Only the clock in helpers.py stands still. Otherwise the exactly-now case would pass
    # even if the check were `<`.
    with patch("emailmessages.helpers.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        with pytest.raises(ApiError) as error:
            get_message_recipient(recipient.recipient_id)

    assert error.value.status_code == status.HTTP_403_FORBIDDEN
    # A revoked message is a 403 too, so the text shows which rule it was.
    assert "expired" in str(error.value.detail)


# Statistics


@pytest.mark.parametrize(
    "timespan, hours",
    [
        pytest.param("Last Hour", 1, id="last-hour"),
        pytest.param("Last 12 Hours", 12, id="last-12-hours"),
        pytest.param("Last 24 Hours", 24, id="last-24-hours"),
    ],
)
def test_view_count_only_includes_the_timespan(recipient, timespan, hours):
    """A view exactly at the start of the timespan still counts. One just before it
    doesn't."""
    frozen_now = timezone.now()
    start = frozen_now - timedelta(hours=hours)
    for viewed_at in (frozen_now, start, start - timedelta(seconds=1)):
        view = MessageView.objects.create(recipient=recipient)
        # auto_now_add ignores a value passed to create(), so it's set afterwards.
        view.viewed_at = viewed_at
        view.save(update_fields=["viewed_at"])

    with patch("emailmessages.helpers.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        count = get_view_count_for_recipient(recipient, timespan)

    assert count == 2
