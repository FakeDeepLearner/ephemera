from datetime import datetime
from typing import cast

from django.db.models import Max, QuerySet
from django.db.models.functions import Lower
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from emailmessages.models import EmailMessageRecipient
from transfers.models import FileTransferRecipient

from ..models import User

MAX_ADDRESSES = 200


def get_latest_addresses(recipients: QuerySet, sent_at: str) -> dict[str, datetime]:
    """Each address once, with when it was last sent something."""
    rows = (
        # In lower case, because an address counts as the same whatever its case.
        recipients.annotate(address=Lower('destination_email'))
        .values('address')
        .annotate(last_sent_at=Max(sent_at))
        .order_by('-last_sent_at', 'address')[:MAX_ADDRESSES]
    )
    return {row['address']: row['last_sent_at'] for row in rows}


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def user_recipient_addresses(request: Request) -> Response:
    """
    The addresses this user sent to before, latest first, as suggestions for the next message
    or transfer. All at once instead of a search, so that the browser doesn't send what is
    being typed.
    """
    user = cast(User, request.user)
    addresses = get_latest_addresses(
        EmailMessageRecipient.objects.filter(associated_message__associated_user=user),
        'associated_message__created_at',
    )
    transfer_addresses = get_latest_addresses(
        FileTransferRecipient.objects.filter(
            associated_transfer__associated_user=user,
            # Nobody has been emailed about the others yet.
            associated_transfer__sent_at__isnull=False,
        ),
        'associated_transfer__sent_at',
    )
    for address, sent_at in transfer_addresses.items():
        addresses[address] = max(sent_at, addresses.get(address, sent_at))

    latest_first = sorted(addresses, key=lambda address: addresses[address], reverse=True)
    return Response({'addresses': latest_first[:MAX_ADDRESSES]}, status=status.HTTP_200_OK)
