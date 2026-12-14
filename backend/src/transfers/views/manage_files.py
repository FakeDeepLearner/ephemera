import uuid
from functools import partial
from typing import cast

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from users.models import User
from utils import ApiError

from ..helpers import (
    create_uploads,
    delete_from_storage_on_commit,
    get_owned_transfer,
    has_arrived_in_storage,
    send_files_added_email,
    send_files_received_email
)
from ..models import FileTransfer, StoredFile
from ..serializers import (
    FileTransferSerializer,
    StoredFilesCreateSerializer,
    TransferUploadSerializer,
    UploadCompleteSerializer
)


def check_not_expired(transfer: FileTransfer) -> None:
    if transfer.expires_at <= timezone.now():
        raise ApiError(
            message='This transfer has expired, so nobody could download the files.',
            status_code=status.HTTP_403_FORBIDDEN,
        )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def file_transfer_add_files(request: Request, transfer_id: uuid.UUID) -> Response:
    """Recipients see the new files once file_transfer_complete has been called."""
    input_serializer = StoredFilesCreateSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)

    transfer = get_owned_transfer(transfer_id, cast(User, request.user))
    check_not_expired(transfer)
    uploads = create_uploads(transfer, input_serializer.validated_data['files'])

    output_serializer = TransferUploadSerializer({'transfer': transfer, 'uploads': uploads})
    return Response(output_serializer.data, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def file_transfer_complete(request: Request, transfer_id: uuid.UUID) -> Response:
    """
    The browser calls this after uploading, both for a new transfer and for files added later.
    The files become available to recipients only if all of them really are in storage.
    """
    input_serializer = UploadCompleteSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)

    transfer = get_owned_transfer(transfer_id, cast(User, request.user))
    check_not_expired(transfer)

    waiting = list(transfer.files.filter(uploaded_at__isnull=True))
    if not waiting:
        raise ApiError(
            message='There are no uploads left to complete.',
            status_code=status.HTTP_403_FORBIDDEN,
        )

    is_first_time = transfer.sent_at is None
    should_notify = is_first_time or input_serializer.validated_data['notify_recipients']
    if should_notify and transfer.revoked:
        raise ApiError(
            message='This transfer is revoked, so the link in the email would not work. '
                    'Restore the transfer first.',
            status_code=status.HTTP_403_FORBIDDEN,
        )

    missing = [file.file_name for file in waiting if not has_arrived_in_storage(file)]
    if missing:
        raise ApiError(
            message=f'These files have not been uploaded yet: {", ".join(missing)}',
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    now = timezone.now()
    StoredFile.objects.filter(file_id__in=[file.file_id for file in waiting]).update(uploaded_at=now)
    if is_first_time:
        transfer.sent_at = now
        transfer.save(update_fields=['sent_at'])

    if should_notify:
        send_email = send_files_received_email if is_first_time else send_files_added_email
        for recipient in transfer.recipients.filter(revoked=False):
            # robust: an address that doesn't work must not stop the emails to the others.
            transaction.on_commit(
                partial(send_email, recipient.destination_email, recipient.recipient_id),
                robust=True,
            )

    return Response(FileTransferSerializer(transfer).data, status=status.HTTP_200_OK)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def file_transfer_remove_file(request: Request, file_id: uuid.UUID) -> Response:
    user = cast(User, request.user)
    try:
        stored_file = StoredFile.objects.get(
            file_id=file_id,
            associated_transfer__associated_user=user,
        )
    except StoredFile.DoesNotExist:
        raise ApiError(
            message='This file either does not exist or '
                    'belongs to a transfer that was not created by you.',
            status_code=status.HTTP_404_NOT_FOUND,
        )

    # The lock stops two requests from each removing what the other one counts as the rest.
    transfer = get_owned_transfer(stored_file.associated_transfer_id, user)
    remaining = transfer.files.exclude(file_id=file_id)
    if stored_file.uploaded_at is not None:
        # Files that are still being uploaded don't count, because recipients can't see them.
        remaining = remaining.filter(uploaded_at__isnull=False)
    if not remaining.exists():
        raise ApiError(
            message='A transfer needs at least one file. Add another file first, '
                    'or delete the whole transfer.',
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    stored_file.delete()
    delete_from_storage_on_commit([file_id])
    return Response(status=status.HTTP_204_NO_CONTENT)
