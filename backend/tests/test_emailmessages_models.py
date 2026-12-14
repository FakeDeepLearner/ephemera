from datetime import timedelta

import pytest
from django.utils import timezone

from emailmessages.models import EmailMessage, EmailMessageRecipient, MessageView

pytestmark = pytest.mark.django_db


@pytest.mark.django_db
def test_user_and_message_models_have_expected_defaults(db, user, message, recipient):
    assert user.email == "owner@example.com"
    assert user.user_id is not None
    assert message.message_id is not None
    assert message.revoked is False
    assert message.created_at is not None
    assert recipient.recipient_id is not None
    assert recipient.revoked is False
    assert recipient.password_hash is None


@pytest.mark.django_db
def test_message_relationships_and_delete_cascade(db, user, message, recipient):
    MessageView.objects.create(recipient=recipient)
    user.delete()
    message.refresh_from_db()
    assert message.associated_user is None
    assert EmailMessageRecipient.objects.filter(pk=recipient.pk).exists()

    message.delete()
    assert not EmailMessageRecipient.objects.filter(pk=recipient.pk).exists()
    assert not MessageView.objects.filter(recipient=recipient).exists()


@pytest.mark.parametrize("expires_at", [None, timezone.now() + timedelta(hours=2)])
@pytest.mark.django_db
def test_email_message_fields_accept_future_expiry(db, user, expires_at):
    if expires_at is None:
        expires_at = timezone.now() + timedelta(hours=1)
    message = EmailMessage.objects.create(
        associated_user=user,
        title="Title",
        content="Content",
        expires_at=expires_at,
    )
    assert message.expires_at == expires_at
