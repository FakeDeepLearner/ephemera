import pytest
from django.utils import timezone

from emailmessages.models import EmailMessage, EmailMessageRecipient, MessageView

pytestmark = pytest.mark.django_db


def test_new_message_can_be_opened_right_away(message):
    """Unlike a transfer, a message has nothing to wait for, so it must not start out as
    revoked."""
    # Read it back, to see what was stored and not what the object was created with.
    message.refresh_from_db()

    assert message.revoked is False


def test_new_message_records_when_it_was_created(user):
    """The sender's list is sorted by this date."""
    before = timezone.now()
    message = EmailMessage.objects.create(
        associated_user=user, title="Title", content="Content", expires_at=before
    )

    assert before <= message.created_at <= timezone.now()


def test_new_recipient_has_no_password_yet(recipient):
    """The password is created later, and only once. A recipient who starts out with one
    could never be sent theirs."""
    recipient.refresh_from_db()

    assert recipient.password_hash is None
    assert recipient.password_created_at is None
    assert recipient.revoked is False


@pytest.mark.parametrize(
    "fixture, id_field", [("message", "message_id"), ("recipient", "recipient_id")]
)
def test_ids_are_random(request, fixture, id_field):
    """The recipient's ID is all it takes to open a message. An ID that counts up, or that is
    based on the time, could be guessed."""
    obj = request.getfixturevalue(fixture)

    # Version 4 is the random kind of UUID.
    assert getattr(obj, id_field).version == 4


def test_deleting_sender_keeps_their_messages(user, message, recipient):
    """Deleting an account keeps its messages (SET_NULL), so recipients holding a link can
    still open them until they expire."""
    user.delete()

    message.refresh_from_db()
    assert message.associated_user is None
    assert EmailMessageRecipient.objects.filter(pk=recipient.pk).exists()


def test_deleting_message_deletes_everything_attached_to_it(message, recipient):
    """Recipients and views mean nothing without their message."""
    MessageView.objects.create(recipient=recipient)

    message.delete()

    # Counting every row also finds one that was kept without its parent.
    assert not EmailMessageRecipient.objects.exists()
    assert not MessageView.objects.exists()
