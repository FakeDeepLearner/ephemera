"""
What recipients do with the link from their email. They have no account, so these views are
open to anyone and never look at request.user. The recipient ID is what grants access.
"""
import uuid

from django.contrib.auth.hashers import check_password
from django.db.models import QuerySet
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from utils import ApiError

from ..helpers import (
    LOCKED_OUT_MESSAGE,
    MAX_CODE_ATTEMPTS,
    MAX_CODES,
    check_password_can_be_issued,
    check_recipient_password,
    create_download_links,
    get_transfer_recipient,
    issue_recipient_code,
    issue_recipient_password, PRESIGNED_URL_LIFETIME
)
from ..models import FileTransferRecipient, StoredFile
from ..serializers import (
    DownloadLinkSerializer,
    OpenedTransferSerializer,
    RecipientCodeSerializer,
    RecipientPasswordSerializer
)

# File names and download links must not stay behind in a cache.
PRIVATE_HEADERS = {'Cache-Control': 'no-store, private'}


def get_recipient_with_password(request: Request, recipient_id: uuid.UUID) -> FileTransferRecipient:
    """The password is sent along with every request. Nothing is remembered in between."""
    input_serializer = RecipientPasswordSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)
    recipient = get_transfer_recipient(recipient_id)
    check_recipient_password(recipient, input_serializer.validated_data.get('password'))
    return recipient


def get_available_files(recipient: FileTransferRecipient) -> QuerySet[StoredFile]:
    return recipient.associated_transfer.files.filter(uploaded_at__isnull=False)


def show_files(recipient: FileTransferRecipient) -> Response:
    output_serializer = OpenedTransferSerializer({
        'expires_at': recipient.associated_transfer.expires_at,
        'files': get_available_files(recipient),
    })
    return Response(output_serializer.data, status=status.HTTP_200_OK, headers=PRIVATE_HEADERS)


@api_view(['GET'])
@permission_classes([AllowAny])
def file_transfer_view(request: Request, recipient_id: uuid.UUID) -> Response:
    recipient = get_transfer_recipient(recipient_id)
    # Without a password this answers 401 for a protected transfer, and reveals nothing else.
    check_recipient_password(recipient, None)
    return show_files(recipient)


@api_view(['POST'])
@permission_classes([AllowAny])
def file_transfer_view_with_password(request: Request, recipient_id: uuid.UUID) -> Response:
    return show_files(get_recipient_with_password(request, recipient_id))


@api_view(['POST'])
@permission_classes([AllowAny])
def file_download(request: Request, recipient_id: uuid.UUID, file_id: uuid.UUID) -> Response:
    recipient = get_recipient_with_password(request, recipient_id)
    try:
        # Only within this recipient's transfer. Otherwise any file could be downloaded by its ID.
        stored_file = get_available_files(recipient).get(file_id=file_id)
    except StoredFile.DoesNotExist:
        raise ApiError(
            message='This file is not available. The sender may have removed it.',
            status_code=status.HTTP_404_NOT_FOUND,
        )
    [link] = create_download_links(recipient, [stored_file], PRESIGNED_URL_LIFETIME)
    return Response(DownloadLinkSerializer(link).data, status=status.HTTP_200_OK,
                    headers=PRIVATE_HEADERS)


@api_view(['POST'])
@permission_classes([AllowAny])
def file_download_all(request: Request, recipient_id: uuid.UUID) -> Response:
    recipient = get_recipient_with_password(request, recipient_id)
    links = create_download_links(recipient, get_available_files(recipient),
                                  PRESIGNED_URL_LIFETIME)
    return Response(DownloadLinkSerializer(links, many=True).data, status=status.HTTP_200_OK,
                    headers=PRIVATE_HEADERS)


@api_view(['POST'])
@permission_classes([AllowAny])
def file_recipient_request_code(request: Request, recipient_id: uuid.UUID) -> Response:
    # The lock makes sure that requests sent at the same time can't get around the limit.
    recipient = get_transfer_recipient(recipient_id, lock=True)
    check_password_can_be_issued(recipient)
    if recipient.codes_sent >= MAX_CODES:
        raise ApiError(message=LOCKED_OUT_MESSAGE, status_code=status.HTTP_403_FORBIDDEN)

    issue_recipient_code(recipient)
    # The address isn't mentioned, because the person asking may not be its owner.
    return Response({'message': 'A code has been sent to the email address that received the link.'},
                    status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([AllowAny])
def file_recipient_verify_code(request: Request, recipient_id: uuid.UUID) -> Response:
    input_serializer = RecipientCodeSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)

    recipient = get_transfer_recipient(recipient_id, lock=True)
    check_password_can_be_issued(recipient)
    has_codes_left = recipient.codes_sent < MAX_CODES

    if (recipient.code_hash is None
            or recipient.code_expires_at <= timezone.now()
            or recipient.code_failed_attempts >= MAX_CODE_ATTEMPTS):
        if not has_codes_left:
            raise ApiError(message=LOCKED_OUT_MESSAGE, status_code=status.HTTP_403_FORBIDDEN)
        raise ApiError(
            message='This code no longer works. Please ask for a new one.',
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    if not check_password(input_serializer.validated_data['code'], recipient.code_hash):
        recipient.code_failed_attempts += 1
        recipient.save(update_fields=['code_failed_attempts'])
        # These are returned and not raised. Raising an ApiError would roll back the count,
        # and then anyone could keep guessing.
        if recipient.code_failed_attempts < MAX_CODE_ATTEMPTS:
            return Response({'detail': 'The code is incorrect.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if has_codes_left:
            return Response({'detail': 'The code is incorrect and no longer works. '
                                       'Please ask for a new one.'},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({'detail': LOCKED_OUT_MESSAGE}, status=status.HTTP_403_FORBIDDEN)

    issue_recipient_password(recipient)
    return Response({'message': 'The password has been sent to the same email address.'},
                    status=status.HTTP_200_OK)
