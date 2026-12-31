"""
What a sender does with their transfers as a whole: list them, create one, and see how often
each recipient has downloaded. Uploading the files is a separate step, in manage_files.py.
"""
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

# The same timespans as for messages, so that the frontend offers one set of choices.
from emailmessages.serializers import RecipientUsageStatisticsInputSerializer
from users.models import User
from utils.sent_items import sort_items

from ..helpers import (
    create_uploads,
    get_download_count_for_recipient,
    get_owned_recipient,
    get_transfer_filters,
    search_transfers,
)
from ..models import FileTransfer, FileTransferRecipient
from ..serializers import (
    FileTransferCreateSerializer,
    FileTransferListQuerySerializer,
    FileTransferSerializer,
    TransferUploadSerializer,
    TransferUsageResponse,
    TransferUsageResponseSerializer,
)


class FileTransferPagination(PageNumberPagination):
    # The same settings as EmailMessagePagination.
    page_size = 20
    page_size_query_param = 'page_size'
    page_query_param = 'page_number'
    max_page_size = 100


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def file_transfer_list(request: Request) -> Response:
    """
    Includes files whose upload hasn't been confirmed, so that the sender can see and remove
    an upload that failed. Recipients never see those.
    """
    user = cast(User, request.user)
    input_serializer = FileTransferListQuerySerializer(data=request.query_params)
    input_serializer.is_valid(raise_exception=True)
    query = input_serializer.validated_data

    transfers: QuerySet[FileTransfer] = (
        FileTransfer.objects.filter(associated_user=user)
        .prefetch_related('recipients', 'files')
    )
    if query.get('search'):
        transfers = search_transfers(transfers, query['search'])
    if 'filter' in query:
        transfers = transfers.filter(get_transfer_filters()[query['filter']])
    transfers = sort_items(transfers, query['sort'])

    paginator = FileTransferPagination()
    page = paginator.paginate_queryset(transfers, request)
    serializer = FileTransferSerializer(page, many=True)
    return paginator.get_paginated_response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def file_transfer_create(request: Request) -> Response:
    """
    The first of three steps. This saves the transfer and returns an upload link for each
    file, in the order of the request. The browser then uploads each file to its link, and
    calls file_transfer_complete. Nobody is emailed before that, because until then the
    files aren't there.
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
        )
        for recipient in validated_data['recipients']
    ])
    uploads = create_uploads(transfer, validated_data['files'])

    output_serializer = TransferUploadSerializer({'transfer': transfer, 'uploads': uploads})
    return Response(output_serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def file_recipient_usage_statistics(request: Request, recipient_id: uuid.UUID) -> Response:
    """
    How many download links this recipient was given in the timespan. Storage doesn't tell
    us whether a download finished, so each link counts as one download.
    """
    input_serializer = RecipientUsageStatisticsInputSerializer(data=request.query_params)
    input_serializer.is_valid(raise_exception=True)
    timespan = input_serializer.validated_data['timespan']

    recipient = get_owned_recipient(recipient_id, cast(User, request.user))
    transfer = recipient.associated_transfer
    response_model = TransferUsageResponse(
        recipient_id=recipient.recipient_id,
        transfer_id=transfer.transfer_id,
        usage_count=get_download_count_for_recipient(recipient, timespan),
        created_at=transfer.created_at,
        revoked=recipient.revoked,
    )
    output_serializer = TransferUsageResponseSerializer(response_model)
    return Response(output_serializer.data, status=status.HTTP_200_OK)
