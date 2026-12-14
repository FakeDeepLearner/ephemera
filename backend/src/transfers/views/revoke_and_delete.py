import uuid
from typing import cast

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from users.models import User

from ..helpers import delete_from_storage_on_commit, get_owned_recipient, get_owned_transfer


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def file_transfer_revoke(request: Request, transfer_id: uuid.UUID) -> Response:
    transfer = get_owned_transfer(transfer_id, cast(User, request.user))
    transfer.revoked = not transfer.revoked
    transfer.save(update_fields=['revoked'])
    return Response({'message': 'Transfer status changed successfully.'}, status=status.HTTP_200_OK)


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def file_recipient_revoke(request: Request, recipient_id: uuid.UUID) -> Response:
    recipient = get_owned_recipient(recipient_id, cast(User, request.user))
    recipient.revoked = not recipient.revoked
    # Only this field, so that a password issued at the same moment isn't overwritten.
    recipient.save(update_fields=['revoked'])
    return Response({'message': 'Recipient status changed successfully.'}, status=status.HTTP_200_OK)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def file_transfer_delete(request: Request, transfer_id: uuid.UUID) -> Response:
    transfer = get_owned_transfer(transfer_id, cast(User, request.user))
    # Deleting the transfer deletes these rows as well, so read them first.
    file_ids = list(transfer.files.values_list('file_id', flat=True))
    transfer.delete()
    delete_from_storage_on_commit(file_ids)
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def file_recipient_delete(request: Request, recipient_id: uuid.UUID) -> Response:
    recipient = get_owned_recipient(recipient_id, cast(User, request.user))
    recipient.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)
