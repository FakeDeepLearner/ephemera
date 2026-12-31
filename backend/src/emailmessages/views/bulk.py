from typing import cast

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from users.models import User
from utils.sent_items import BulkRevokeSerializer, BulkSerializer

from ..helpers import get_owned_messages


@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def email_message_bulk_revoke(request: Request) -> Response:
    """
    Revokes or restores whole messages. Unlike email_message_revoke, it sets the state that
    was asked for, so repeating it is harmless. Recipients who were revoked individually stay
    revoked, as they do when a single message is restored.
    """
    input_serializer = BulkRevokeSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)
    validated_data = input_serializer.validated_data

    messages = get_owned_messages(validated_data['ids'], cast(User, request.user))
    messages.update(revoked=validated_data['revoked'])
    return Response({'message': 'Message statuses changed successfully.'}, status=status.HTTP_200_OK)


# A POST, because the body of a DELETE request can get lost on the way.
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def email_message_bulk_delete(request: Request) -> Response:
    input_serializer = BulkSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)

    get_owned_messages(input_serializer.validated_data['ids'], cast(User, request.user)).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)
