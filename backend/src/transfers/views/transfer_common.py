import uuid
from datetime import timedelta
from typing import cast

from django.db.models import QuerySet
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from emailmessages.serializers import RecipientUsageStatisticsInputSerializer
from users.models import User

from ..helpers import create_uploads, get_download_count_for_recipient, get_owned_recipient
from ..models import FileTransfer, FileTransferRecipient
from ..serializers import (
    FileTransferCreateSerializer,
    FileTransferSerializer,
    TransferUploadSerializer,
    TransferUsageResponse, TransferUsageResponseSerializer
)


class FileTransferPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    page_query_param = 'page_number'
    max_page_size = 100


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def file_transfer_list(request: Request) -> Response:
    user = cast(User, request.user)
    transfers: QuerySet[FileTransfer] = (
        FileTransfer.objects.filter(associated_user=user)
        .prefetch_related('recipients', 'files')
        .order_by('-created_at')
    )
    paginator = FileTransferPagination()
    page = paginator.paginate_queryset(transfers, request)
    serializer = FileTransferSerializer(page, many=True)
    return paginator.get_paginated_response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def file_transfer_create(request: Request) -> Response:
    """
    Nobody is emailed yet, because the files still have to be uploaded. That happens in
    file_transfer_complete, which the browser calls once the uploads are done.
    """
    user = cast(User, request.user)
    input_serializer = FileTransferCreateSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)
    validated_data = input_serializer.validated_data

    transfer = FileTransfer.objects.create(
        associated_user=user,
        # The key is missing when the client leaves the expiry date out.
        expires_at=validated_data.get('expires_at') or timezone.now() + timedelta(hours=24),
    )
    FileTransferRecipient.objects.bulk_create([
        FileTransferRecipient(
            associated_transfer=transfer,
            destination_email=recipient['destination_email'],
            is_password_protected=recipient['is_password_protected'],
        )
        for recipient in validated_data['recipients']
    ])
    uploads = create_uploads(transfer, validated_data['files'])

    output_serializer = TransferUploadSerializer({'transfer': transfer, 'uploads': uploads})
    return Response(output_serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def file_recipient_usage_statistics(request: Request, recipient_id: uuid.UUID) -> Response:
    input_serializer = RecipientUsageStatisticsInputSerializer(data=request.query_params)
    input_serializer.is_valid(raise_exception=True)
    timespan = input_serializer.validated_data['timespan']

    recipient = get_owned_recipient(recipient_id, cast(User, request.user))
    response_model = TransferUsageResponse(
        recipient_id=recipient.recipient_id,
        transfer_id=recipient.associated_transfer.transfer_id,
        usage_count=get_download_count_for_recipient(recipient, timespan),
        created_at=recipient.associated_transfer.created_at,
        revoked=recipient.revoked,
    )
    return Response(TransferUsageResponseSerializer(response_model).data, status=status.HTTP_200_OK)
