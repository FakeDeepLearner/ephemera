"""
What recipients do with the link from their email. They have no account, so these views are
open to anyone and never look at request.user. The recipient ID is what grants access.

Every recipient needs a password, and it is the only way to the message:
1. GET the link: shows only whether the password has been asked for yet.
2. POST request-password/: creates the password and emails it to the address on file. Once.
3. POST view/ with the password, as often as they like.
"""
import uuid

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from ..helpers import (
    check_password_can_be_issued,
    check_recipient_password,
    get_message_recipient,
    issue_recipient_password,
)
from ..models import MessageView
from ..serializers import (
    MessageContentSerializer,
    PasswordInputSerializer,
    RecipientLinkStatus,
    RecipientLinkStatusSerializer,
)

# The message must not stay behind in a cache.
PRIVATE_HEADERS = {'Cache-Control': 'no-store, private'}


@api_view(['GET'])
@permission_classes([AllowAny])
def email_message_view(request: Request, recipient_id: uuid.UUID) -> Response:
    """
    What the page asks first. It shows nothing of the message, only whether the recipient
    still has to ask for the password. A link that no longer works is refused here already.
    """
    recipient = get_message_recipient(recipient_id)
    link_status = RecipientLinkStatus(password_requested=recipient.password_hash is not None)
    return Response(RecipientLinkStatusSerializer(link_status).data, status=status.HTTP_200_OK,
                    headers=PRIVATE_HEADERS)


@api_view(['POST'])
@permission_classes([AllowAny])
def email_message_request_password(request: Request, recipient_id: uuid.UUID) -> Response:
    """
    Anyone with the link can ask, but the password only goes to the address the sender
    entered, so a forwarded link doesn't get anyone else in.
    """
    # The lock makes sure that two requests at the same time can't both create a password.
    recipient = get_message_recipient(recipient_id, lock=True)
    check_password_can_be_issued(recipient)
    issue_recipient_password(recipient)
    # The address isn't mentioned, because the person asking may not be its owner.
    return Response({'message': 'The password has been sent to the email address that '
                                'received the link.'},
                    status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([AllowAny])
def email_message_view_with_password(request: Request, recipient_id: uuid.UUID) -> Response:
    password_serializer = PasswordInputSerializer(data=request.data)
    password_serializer.is_valid(raise_exception=True)

    recipient = get_message_recipient(recipient_id)
    check_recipient_password(recipient, password_serializer.validated_data['password'])

    # Every time the message is shown counts towards the sender's statistics.
    MessageView.objects.create(recipient=recipient)
    message = recipient.associated_message
    output_serializer = MessageContentSerializer({'title': message.title, 'content': message.content})
    return Response(output_serializer.data, status=status.HTTP_200_OK, headers=PRIVATE_HEADERS)
