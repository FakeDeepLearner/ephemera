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

from ..helpers import get_message_filters
from ..models import EmailMessage, EmailMessageRecipient, MessageView
from ..serializers import EmailMessageDetailSerializer


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def email_message_overview(request: Request) -> Response:
    """The numbers above the list. They count all of the sender's messages, not one page."""
    messages = EmailMessage.objects.filter(associated_user=cast(User, request.user))
    overview = get_overview(messages, get_message_filters())
    return Response(OverviewSerializer(overview).data, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def email_message_detail(request: Request, message_id: uuid.UUID) -> Response:
    """One message with its latest activity, and its views per day over the last 30 days."""
    input_serializer = DetailQuerySerializer(data=request.query_params)
    input_serializer.is_valid(raise_exception=True)

    recipients = EmailMessageRecipient.objects.annotate(
        open_count=Count('views'), last_opened_at=Max('views__viewed_at'),
    ).order_by('destination_email', 'pk')
    try:
        message = EmailMessage.objects.prefetch_related(Prefetch('recipients', recipients)).get(
            message_id=message_id,
            associated_user=cast(User, request.user),
        )
    except EmailMessage.DoesNotExist:
        raise ApiError(
            message='This message either does not exist or was not created by you.',
            status_code=status.HTTP_404_NOT_FOUND,
        )

    views = MessageView.objects.filter(recipient__associated_message=message)
    events = [
        ActivityEvent('sent', message.created_at),
        *get_password_events(message.recipients.all()),
        *(
            ActivityEvent('opened', view.viewed_at, view.recipient_id)
            for view in views.order_by('-viewed_at')[:MAX_ACTIVITY_EVENTS + 1]
        ),
    ]
    output_serializer = EmailMessageDetailSerializer({
        'message': message,
        **get_item_activity(views, 'viewed_at', events, input_serializer.validated_data['time_zone']),
    })
    return Response(output_serializer.data, status=status.HTTP_200_OK)
