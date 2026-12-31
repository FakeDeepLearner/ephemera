"""
What recipients do with the link from their email. They have no account, so these views are
open to anyone and never look at request.user. The recipient ID is what grants access.

Every recipient needs a password, and it is the only way to the files:
1. GET the link: shows only whether the password has been asked for yet.
2. POST request-password/: creates the password and emails it to the address on file. Once.
3. POST view/ or a download, with the password, as often as they like.
"""
import uuid

from django.db.models import QuerySet
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from utils import ApiError

from ..helpers import (
    ALL_DOWNLOADS_URL_LIFETIME,
    SINGLE_DOWNLOAD_URL_LIFETIME,
    check_password_can_be_issued,
    check_recipient_password,
    create_download_links,
    get_transfer_recipient,
    issue_recipient_password,
)
from ..models import FileTransferRecipient, StoredFile
from ..serializers import (
    DownloadLinkSerializer,
    OpenedTransferSerializer,
    RecipientLinkStatus,
    RecipientLinkStatusSerializer,
    RecipientPasswordSerializer,
)

# File names and download links must not stay behind in a cache.
PRIVATE_HEADERS = {'Cache-Control': 'no-store, private'}


def get_recipient_with_password(request: Request, recipient_id: uuid.UUID) -> FileTransferRecipient:
    """The password is sent along with every request. Nothing is remembered in between."""
    input_serializer = RecipientPasswordSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)
    recipient = get_transfer_recipient(recipient_id)
    check_recipient_password(recipient, input_serializer.validated_data['password'])
    return recipient


def get_available_files(recipient: FileTransferRecipient) -> QuerySet[StoredFile]:
    return recipient.associated_transfer.files.filter(uploaded_at__isnull=False)


@api_view(['GET'])
@permission_classes([AllowAny])
def file_transfer_view(request: Request, recipient_id: uuid.UUID) -> Response:
    """
    What the page asks first. It shows no files, only whether the recipient still has to ask
    for the password. A link that no longer works is refused here already.
    """
    recipient = get_transfer_recipient(recipient_id)
    link_status = RecipientLinkStatus(password_requested=recipient.password_hash is not None)
    return Response(RecipientLinkStatusSerializer(link_status).data, status=status.HTTP_200_OK,
                    headers=PRIVATE_HEADERS)


@api_view(['POST'])
@permission_classes([AllowAny])
def file_recipient_request_password(request: Request, recipient_id: uuid.UUID) -> Response:
    """
    Anyone with the link can ask, but the password only goes to the address the sender
    entered, so a forwarded link doesn't get anyone else in.
    """
    # The lock makes sure that two requests at the same time can't both create a password.
    recipient = get_transfer_recipient(recipient_id, lock=True)
    check_password_can_be_issued(recipient)
    issue_recipient_password(recipient)
    # The address isn't mentioned, because the person asking may not be its owner.
    return Response({'message': 'The password has been sent to the email address that '
                                'received the link.'},
                    status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([AllowAny])
def file_transfer_view_with_password(request: Request, recipient_id: uuid.UUID) -> Response:
    recipient = get_recipient_with_password(request, recipient_id)
    output_serializer = OpenedTransferSerializer({
        'expires_at': recipient.associated_transfer.expires_at,
        'files': get_available_files(recipient),
    })
    return Response(output_serializer.data, status=status.HTTP_200_OK, headers=PRIVATE_HEADERS)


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
    [link] = create_download_links(recipient, [stored_file], SINGLE_DOWNLOAD_URL_LIFETIME)
    return Response(DownloadLinkSerializer(link).data, status=status.HTTP_200_OK,
                    headers=PRIVATE_HEADERS)


@api_view(['POST'])
@permission_classes([AllowAny])
def file_download_all(request: Request, recipient_id: uuid.UUID) -> Response:
    recipient = get_recipient_with_password(request, recipient_id)
    links = create_download_links(recipient, get_available_files(recipient),
                                  ALL_DOWNLOADS_URL_LIFETIME)
    return Response(DownloadLinkSerializer(links, many=True).data, status=status.HTTP_200_OK,
                    headers=PRIVATE_HEADERS)
