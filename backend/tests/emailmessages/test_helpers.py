import smtplib
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.hashers import check_password
from django.utils import timezone
from rest_framework import status

from emailmessages.helpers import (
    check_recipient_password,
    get_message_recipient,
    get_view_count_for_recipient,
    issue_recipient_password,
    send_message_link_email,
)
from emailmessages.models import MessageView
from tests.mail import password_in
from utils import ApiError

pytestmark = pytest.mark.django_db


# Emails


def test_message_link_email_tells_the_recipient_how_to_get_in(recipient, mailoutbox, settings):
    """The link leads to the React app, not to this API, and the ID in it is the recipient's
    only way in. They also need to know that the password is theirs to ask for."""
    # Neither is the default, so the test shows that the link follows FRONTEND_URL and the
    # sender follows DEFAULT_FROM_EMAIL. A hard-coded default would pass otherwise.
    settings.FRONTEND_URL = "https://ephemera.example.com"
    settings.DEFAULT_FROM_EMAIL = "sender@example.com"

    send_message_link_email(recipient.destination_email, recipient.recipient_id)

    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    assert sent.from_email == "sender@example.com"
    assert sent.subject == "You have received a message"
    assert f"https://ephemera.example.com/m/{recipient.recipient_id}\n" in sent.body
    assert "Ask for it on that page" in sent.body


# Passwords


def test_issue_recipient_password_stores_only_the_hash(recipient, mailoutbox):
    """A copy of the database must not reveal any working passwords."""
    issue_recipient_password(recipient)

    password = password_in(mailoutbox[0])
    recipient.refresh_from_db()
    assert recipient.password_hash != password
    assert check_password(password, recipient.password_hash)
    assert recipient.password_created_at is not None


def test_issue_recipient_password_sends_the_password_with_the_link(
    recipient, mailoutbox, settings
):
    """This email is the only place where the password exists, and it can't be sent again.
    So it has to be complete, and it goes to the address the sender entered."""
    # Not the default, so the test shows the link follows FRONTEND_URL. A link hard-coded to
    # http://localhost:5173 would pass with the default.
    settings.FRONTEND_URL = "https://ephemera.example.com"
    issue_recipient_password(recipient)

    [sent] = mailoutbox
    assert sent.to == ["recipient@example.com"]
    # The emailed password is the one that works, not merely a password-shaped line.
    recipient.refresh_from_db()
    assert check_password(password_in(sent), recipient.password_hash)
    assert f"https://ephemera.example.com/m/{recipient.recipient_id}\n" in sent.body


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(ConnectionRefusedError(), id="server-unreachable"),
        pytest.param(smtplib.SMTPException("refused"), id="smtp-error"),
    ],
)
def test_issue_recipient_password_reports_a_failed_email(recipient, failure):
    """An ApiError rolls the request back, so the recipient can ask again. Any other
    exception would be a 500 with no explanation. The view tests show the rollback."""
    with patch("emailmessages.helpers.send_mail", autospec=True, side_effect=failure):
        with pytest.raises(ApiError) as error:
            issue_recipient_password(recipient)

    assert error.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert "could not be sent" in str(error.value.detail)


def test_check_recipient_password_accepts_the_right_password(recipient_with_password):
    """The counterpart of the refusals below."""
    check_recipient_password(recipient_with_password, "correct-password")


@pytest.mark.parametrize(
    "password",
    [
        pytest.param("wrong", id="wrong"),
        pytest.param("", id="empty"),
        pytest.param("CORRECT-PASSWORD", id="different-case"),
    ],
)
def test_check_recipient_password_refuses_a_wrong_password(recipient_with_password, password):
    """The password is the only way in, so anything else is refused."""
    with pytest.raises(ApiError) as error:
        check_recipient_password(recipient_with_password, password)

    assert error.value.status_code == status.HTTP_400_BAD_REQUEST
    assert "password is incorrect" in str(error.value.detail)


def test_check_recipient_password_refuses_before_a_password_was_issued(recipient):
    """There is no password to compare with, and that must not let anyone in."""
    with pytest.raises(ApiError) as error:
        check_recipient_password(recipient, "anything")

    assert error.value.status_code == status.HTTP_400_BAD_REQUEST
    assert "not asked for it yet" in str(error.value.detail)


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
