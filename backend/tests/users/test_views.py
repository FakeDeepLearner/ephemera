from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from emailmessages.models import EmailMessage, EmailMessageRecipient
from transfers.models import FileTransfer, FileTransferRecipient

pytestmark = pytest.mark.django_db

URL = "users:user-recipient-addresses"


def send_message(user, address, sent_ago=timedelta(0)):
    now = timezone.now()
    message = EmailMessage.objects.create(
        associated_user=user, title="Title", content="Body", expires_at=now + timedelta(hours=1)
    )
    # auto_now_add ignores a value passed to create(), so it's set afterwards.
    message.created_at = now - sent_ago
    message.save(update_fields=["created_at"])
    EmailMessageRecipient.objects.create(associated_message=message, destination_email=address)


def send_transfer(user, address, sent_at):
    transfer = FileTransfer.objects.create(
        associated_user=user, expires_at=timezone.now() + timedelta(hours=1), sent_at=sent_at
    )
    FileTransferRecipient.objects.create(associated_transfer=transfer, destination_email=address)


def test_addresses_come_from_messages_and_transfers_latest_first(authenticated_client, user):
    """The people someone writes to most recently are the likeliest ones for the next time."""
    send_message(user, "old@example.com", sent_ago=timedelta(days=3))
    send_transfer(user, "middle@example.com", timezone.now() - timedelta(days=2))
    send_message(user, "new@example.com", sent_ago=timedelta(days=1))

    response = authenticated_client.get(reverse(URL))

    assert response.status_code == status.HTTP_200_OK
    assert response.data == {
        "addresses": ["new@example.com", "middle@example.com", "old@example.com"]
    }


def test_each_address_is_suggested_once(authenticated_client, user):
    """Whatever its case, and whether it was used for messages, transfers or both. Its place
    follows the last time, which is a transfer here."""
    send_message(user, "Anna@example.com", sent_ago=timedelta(days=5))
    send_message(user, "anna@example.com", sent_ago=timedelta(days=4))
    send_message(user, "bo@example.com", sent_ago=timedelta(days=2))
    send_transfer(user, "ANNA@example.com", timezone.now() - timedelta(days=1))

    response = authenticated_client.get(reverse(URL))

    assert response.data["addresses"] == ["anna@example.com", "bo@example.com"]


def test_addresses_of_other_senders_are_not_suggested(authenticated_client, other_user):
    """Who someone else writes to is private."""
    send_message(other_user, "secret@example.com")
    send_transfer(other_user, "also-secret@example.com", timezone.now())

    assert authenticated_client.get(reverse(URL)).data == {"addresses": []}


def test_address_of_an_unsent_transfer_is_not_suggested(authenticated_client, user):
    """Nobody has been emailed yet, so the address may well be a typing mistake."""
    send_transfer(user, "typo@example.com", None)

    assert authenticated_client.get(reverse(URL)).data == {"addresses": []}


def test_only_the_latest_200_addresses_are_suggested(authenticated_client, user):
    """The browser gets them all at once, so there has to be an end."""
    message = EmailMessage.objects.create(
        associated_user=user, title="Title", content="Body",
        expires_at=timezone.now() + timedelta(hours=1),
    )
    message.created_at = timezone.now() - timedelta(days=1)
    message.save(update_fields=["created_at"])
    EmailMessageRecipient.objects.bulk_create([
        EmailMessageRecipient(associated_message=message, destination_email=f"r{number}@example.com")
        for number in range(200)
    ])
    send_transfer(user, "latest@example.com", timezone.now())

    addresses = authenticated_client.get(reverse(URL)).data["addresses"]

    assert len(addresses) == 200
    assert addresses[0] == "latest@example.com"


def test_addresses_require_login(unauthenticated_client):
    """They belong to an account."""
    response = unauthenticated_client.get(reverse(URL))

    assert response.status_code == status.HTTP_403_FORBIDDEN
