from typing import cast

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from users.models import User
from utils.sent_items import BulkRevokeSerializer, BulkSerializer

from ..helpers import delete_from_storage_on_commit, get_owned_transfers
from ..models import StoredFile


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def file_transfer_bulk_revoke(request: Request) -> Response:
    """
    Revokes or restores whole transfers. Unlike file_transfer_revoke, it sets the state that
    was asked for, so repeating it is harmless. Recipients who were revoked individually stay
    revoked, as they do when a single transfer is restored.
    """
    input_serializer = BulkRevokeSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)
    validated_data = input_serializer.validated_data

    transfers = get_owned_transfers(validated_data['ids'], cast(User, request.user))
    transfers.update(revoked=validated_data['revoked'])
    return Response({'message': 'Transfer statuses changed successfully.'}, status=status.HTTP_200_OK)


# A POST, because the body of a DELETE request can get lost on the way.
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def file_transfer_bulk_delete(request: Request) -> Response:
    input_serializer = BulkSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)

    transfer_ids = input_serializer.validated_data['ids']
    transfers = get_owned_transfers(transfer_ids, cast(User, request.user))
    # Deleting the transfers deletes these rows as well, so read them first.
    file_ids = list(
        StoredFile.objects.filter(associated_transfer__in=transfer_ids).values_list('file_id', flat=True)
    )
    transfers.delete()
    delete_from_storage_on_commit(file_ids)
    return Response(status=status.HTTP_204_NO_CONTENT)
