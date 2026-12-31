from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.db.models import Exists, OuterRef, Q, QuerySet
from django.utils import timezone
from rest_framework import status

from users.models import User
from utils import ApiError
from utils.sent_items import get_filter_conditions
from .models import EmailMessage, EmailMessageRecipient, MessageView


# Lookups for the sender


def get_message_filters() -> dict[str, Q]:
    return get_filter_conditions(
        recipients=EmailMessageRecipient.objects.filter(associated_message=OuterRef('pk')),
        opens=MessageView.objects.filter(recipient__associated_message=OuterRef('pk')),
        opened_at='viewed_at',
    )


def search_messages(messages: QuerySet[EmailMessage], text: str) -> QuerySet[EmailMessage]:
    """Not in the content, which the sender can't see any more either."""
    # Exists rather than a join, which would list a message once per matching recipient.
    return messages.filter(Q(title__icontains=text) | Q(Exists(
        EmailMessageRecipient.objects.filter(
            associated_message=OuterRef('pk'), destination_email__icontains=text)
    )))


def get_owned_messages(message_ids: set[uuid.UUID], user: User) -> QuerySet[EmailMessage]:
    """All of them or none: one that isn't the user's refuses the whole request."""
    messages = EmailMessage.objects.filter(message_id__in=message_ids, associated_user=user)
    # Locked, so that none can disappear before the caller changes them. Always in the same
    # order, so that two requests can't wait for each other forever.
    locked = messages.select_for_update().order_by('pk').values_list('pk', flat=True)
    if len(locked) != len(message_ids):
        raise ApiError(
            message = 'At least one of these messages either does not exist or '
                      'was not created by you.',
            status_code = status.HTTP_404_NOT_FOUND
        )
    return messages


# Emails


def get_recipient_link(recipient_id: uuid.UUID) -> str:
    """The React page that recipients open. A bare ID would be of no use to them."""
    return f'{settings.FRONTEND_URL}/m/{recipient_id}'


def send_message_email(email: str, *, subject: str, message: str) -> None:
    send_mail(
        subject=subject,
        message=message,
        # None: DEFAULT_FROM_EMAIL. The sender and the mail server are settings, never
        # decided here.
        from_email=None,
        recipient_list=[email],
    )


def send_message_link_email(email: str, recipient_id: uuid.UUID) -> None:
    send_message_email(
        email,
        subject='You have received a message',
        message=(
            'Someone has sent you a message with Veilpost.\n\n'
            f'You can read it at: {get_recipient_link(recipient_id)}\n\n'
            'The message is protected by a password. Ask for it on that page, and it will be '
            'emailed to this address. It can only be sent once, so keep that email.'
        ),
    )


# Access for recipients


def get_message_recipient(recipient_id: uuid.UUID, *, lock: bool = False) -> EmailMessageRecipient:
    """
    Recipients have no account, so the ID from their email is all that identifies them.
    The messages below are shown to them as they are.
    """
    recipients = EmailMessageRecipient.objects.select_related('associated_message')
    if lock:
        # Only the recipient's own row: Postgres can't lock the nullable side of a join.
        recipients = recipients.select_for_update(of=('self',))
    try:
        recipient = recipients.get(recipient_id=recipient_id)
    except EmailMessageRecipient.DoesNotExist:
        raise ApiError(
            message = 'This link does not lead to a message. Check that you copied all of it.',
            status_code = status.HTTP_404_NOT_FOUND
        )

    if recipient.revoked or recipient.associated_message.revoked:
        raise ApiError(
            message = 'This message has been revoked and is not currently available.',
            status_code = status.HTTP_403_FORBIDDEN
        )

    if recipient.associated_message.expires_at <= timezone.now():
        raise ApiError(
            message = 'This message has expired and is no longer available.',
            status_code = status.HTTP_403_FORBIDDEN
        )

    return recipient


def check_recipient_password(recipient: EmailMessageRecipient, password: str) -> None:
    """The password is the only way to the message, for every recipient."""
    if recipient.password_hash is None or not check_password(password, recipient.password_hash):
        raise ApiError(
            message = 'The password is incorrect, or you have not asked for it yet.',
            status_code = status.HTTP_400_BAD_REQUEST
        )


def check_password_can_be_issued(recipient: EmailMessageRecipient) -> None:
    if recipient.password_hash is not None:
        raise ApiError(
            message = 'The password has already been sent to your email address, and it '
                      'cannot be sent again. If you no longer have it, ask the sender to send '
                      'the message again.',
            status_code = status.HTTP_403_FORBIDDEN
        )


def issue_recipient_password(recipient: EmailMessageRecipient) -> None:
    """
    Creates the password and emails it to the address the sender entered. It only ever
    exists in that email. The email is sent inside the transaction on purpose: if it fails,
    the hash is rolled back, and the recipient's only chance isn't used up.
    """
    password = secrets.token_urlsafe(24)
    recipient.password_hash = make_password(password)
    recipient.password_created_at = timezone.now()
    recipient.save(update_fields=['password_hash', 'password_created_at'])
    try:
        send_message_email(
            recipient.destination_email,
            subject='The password for the message you received',
            message=(
                f'The password is: {password}\n\n'
                f'You can read the message at: {get_recipient_link(recipient.recipient_id)}\n\n'
                'The password can only be sent once, so please keep it somewhere safe for your records.'
            ),
        )
    except OSError:
        # SMTP errors are OSErrors too. Raising rolls back the hash, so they can ask again.
        raise ApiError(
            message = 'The email with your password could not be sent. Please try again later.',
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        )


# Statistics for the sender


time_ranges = {
        'Last Hour': timedelta(hours=1),
        'Last 12 Hours': timedelta(hours=12),
        'Last 24 Hours': timedelta(hours=24),
}


def get_view_count_for_recipient(recipient: EmailMessageRecipient, timespan: str) -> int:
    cutoff_time = timezone.now() - time_ranges[timespan]
    return MessageView.objects.filter(recipient=recipient,
                                      viewed_at__gte=cutoff_time).count()
