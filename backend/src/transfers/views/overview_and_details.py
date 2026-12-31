import uuid
from typing import cast

from django.db.models import Count, Max, Prefetch
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from users.models import User
from utils import ApiError
from utils.sent_items import (
    MAX_ACTIVITY_EVENTS,
    ActivityEvent,
    DetailQuerySerializer,
    OverviewSerializer,
    get_item_activity,
    get_overview,
    get_password_events,
)

from ..helpers import get_transfer_filters
from ..models import FileDownload, FileTransfer, FileTransferRecipient
from ..serializers import FileTransferDetailSerializer


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def file_transfer_overview(request: Request) -> Response:
    """The numbers above the list. They count all of the sender's transfers, not one page."""
    transfers = FileTransfer.objects.filter(associated_user=cast(User, request.user))
    overview = get_overview(transfers, get_transfer_filters())
    return Response(OverviewSerializer(overview).data, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def file_transfer_detail(request: Request, transfer_id: uuid.UUID) -> Response:
    """One transfer with its latest activity, and its downloads per day over the last 30 days."""
    input_serializer = DetailQuerySerializer(data=request.query_params)
    input_serializer.is_valid(raise_exception=True)

    recipients = FileTransferRecipient.objects.annotate(
        open_count=Count('downloads'), last_opened_at=Max('downloads__downloaded_at'),
    ).order_by('destination_email', 'pk')
    try:
        # Not get_owned_transfer, which locks the row. Nothing changes here.
        transfer = FileTransfer.objects.prefetch_related(
            Prefetch('recipients', recipients), 'files',
        ).get(transfer_id=transfer_id, associated_user=cast(User, request.user))
    except FileTransfer.DoesNotExist:
        raise ApiError(
            message='This transfer either does not exist or was not created by you.',
            status_code=status.HTTP_404_NOT_FOUND,
        )

    downloads = FileDownload.objects.filter(recipient__associated_transfer=transfer)
    events = [
        *get_password_events(transfer.recipients.all()),
        *(
            ActivityEvent(
                'opened', download.downloaded_at, download.recipient_id,
                # Removing a file keeps its downloads.
                download.stored_file.file_name if download.stored_file else None,
            )
            for download in downloads.select_related('stored_file')
            .order_by('-downloaded_at')[:MAX_ACTIVITY_EVENTS + 1]
        ),
    ]
    if transfer.sent_at is not None:
        events.append(ActivityEvent('sent', transfer.sent_at))

    output_serializer = FileTransferDetailSerializer({
        'transfer': transfer,
        **get_item_activity(downloads, 'downloaded_at', events,
                            input_serializer.validated_data['time_zone']),
    })
    return Response(output_serializer.data, status=status.HTTP_200_OK)
