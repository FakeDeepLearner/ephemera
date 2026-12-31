import uuid


from functools import partial
from typing import cast
from datetime import timedelta

from django.db import transaction
from django.db.models import QuerySet
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from django.utils import timezone

from users.models import User
from utils import ApiError
from utils.sent_items import ListQuerySerializer, sort_items

from ..models import EmailMessage, EmailMessageRecipient
from ..serializers import (
    EmailMessageCreateSerializer,
    EmailMessageSerializer,
    RecipientUsageStatisticsInputSerializer,
    MessageUsageResponse, MessageUsageResponseSerializer
)
from ..helpers import (
    get_message_filters, get_view_count_for_recipient, search_messages, send_message_link_email,
)


class EmailMessagePagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    page_query_param = 'page_number'
    max_page_size = 100


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def email_message_list(request: Request) -> Response:
    user = cast(User, request.user)
    input_serializer = ListQuerySerializer(data = request.query_params)
    input_serializer.is_valid(raise_exception = True)
    query = input_serializer.validated_data

    messages: QuerySet[EmailMessage] = (
        EmailMessage.objects.filter(associated_user = user)
        .prefetch_related('recipients')
    )
    if query.get('search'):
        messages = search_messages(messages, query['search'])
    if 'filter' in query:
        messages = messages.filter(get_message_filters()[query['filter']])
    messages = sort_items(messages, query['sort'])

    paginator = EmailMessagePagination()
    page = paginator.paginate_queryset(messages, request)
    serializer = EmailMessageSerializer(page, many = True)
    return paginator.get_paginated_response(serializer.data)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def email_message_create(request: Request) -> Response:
    user = cast(User, request.user)
    input_serializer = EmailMessageCreateSerializer(data = request.data)
    input_serializer.is_valid(raise_exception = True)

    validated_data = input_serializer.validated_data
    recipient_data = validated_data['recipients']
    recipients: list[EmailMessageRecipient]
    with transaction.atomic():
        message = EmailMessage.objects.create(
            associated_user=user,
            title=validated_data['title'],
            content=validated_data['content'],
            # The key is missing when the client leaves the expiry date out.
            expires_at=validated_data.get('expires_at') or timezone.now() + timedelta(hours = 24),
        )
        recipients: list[EmailMessageRecipient] = EmailMessageRecipient.objects.bulk_create([
                EmailMessageRecipient(
                    associated_message = message,
                    destination_email = recipient['destination_email'],
                )
                for recipient in recipient_data
            ])

    for recipient in recipients:
        # After the commit, so that a failed request emails nobody a link to nothing. robust,
        # so that one address that doesn't work doesn't stop the emails to the others.
        transaction.on_commit(
            partial(send_message_link_email, recipient.destination_email, recipient.recipient_id),
            robust=True,
        )

    output_serializer = EmailMessageSerializer(message)
    return Response(output_serializer.data, status = status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def email_recipient_usage_statistics(request: Request, recipient_id: uuid.UUID) -> Response:
    input_serializer = RecipientUsageStatisticsInputSerializer(data=request.query_params)
    input_serializer.is_valid(raise_exception = True)

    timespan = input_serializer.validated_data['timespan']


    user = cast(User, request.user)
    try:
        recipient: EmailMessageRecipient = (EmailMessageRecipient.objects.
        prefetch_related('associated_message').
        get(
            recipient_id=recipient_id,
            associated_message__associated_user=user,
        ))

        usage_count = get_view_count_for_recipient(recipient, timespan)
        response_model = MessageUsageResponse(
            message_id=recipient.associated_message.message_id,
            title=recipient.associated_message.title,
            usage_count=usage_count,
            created_at=recipient.associated_message.created_at,
            revoked=recipient.revoked
        )

        output_serializer = MessageUsageResponseSerializer(response_model)

        return Response(output_serializer.data, status = status.HTTP_200_OK)
    except EmailMessageRecipient.DoesNotExist:
        raise ApiError(
            message = 'This message recipient either does not exist or does not belong to you.',
            status_code = status.HTTP_404_NOT_FOUND
        )