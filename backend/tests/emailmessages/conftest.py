import pytest


@pytest.fixture
def message(db, user):
    from datetime import timedelta

    from django.utils import timezone
    from emailmessages.models import EmailMessage

    return EmailMessage.objects.create(
        associated_user=user,
        title="A private message",
        content="The message body",
        expires_at=timezone.now() + timedelta(hours=1),
    )


@pytest.fixture
def recipient(db, message):
    """Hasn't asked for their password yet, so it doesn't exist."""
    from emailmessages.models import EmailMessageRecipient

    return EmailMessageRecipient.objects.create(
        associated_message=message,
        destination_email="recipient@example.com",
    )


@pytest.fixture
def recipient_with_password(db, message):
    """Has already received their password, which is `correct-password`."""
    from django.contrib.auth.hashers import make_password
    from django.utils import timezone
    from emailmessages.models import EmailMessageRecipient

    return EmailMessageRecipient.objects.create(
        associated_message=message,
        destination_email="with-password@example.com",
        password_hash=make_password("correct-password"),
        password_created_at=timezone.now(),
    )
