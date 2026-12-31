import uuid
from dataclasses import dataclass
from datetime import datetime

from django.utils import timezone
from rest_framework import serializers
from rest_framework_dataclasses.serializers import DataclassSerializer

from utils.sent_items import ItemActivitySerializer

from .models import EmailMessage, EmailMessageRecipient


class EmailMessageRecipientSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailMessageRecipient
        # password_created_at tells the sender whether the recipient has asked for it yet.
        fields = ['recipient_id', 'destination_email', 'password_created_at', 'revoked']


class EmailMessageSerializer(serializers.ModelSerializer):
    recipients = EmailMessageRecipientSerializer(many=True, read_only=True)

    class Meta:
        model = EmailMessage
        fields = ['message_id', 'title',
                 'created_at', 'expires_at', 'recipients', 'revoked']
        ordering = ['-created_at']


class RecipientWithOpensSerializer(EmailMessageRecipientSerializer):
    # Annotated by the details view.
    open_count = serializers.IntegerField(read_only=True)
    last_opened_at = serializers.DateTimeField(read_only=True, allow_null=True)

    class Meta(EmailMessageRecipientSerializer.Meta):
        fields = [*EmailMessageRecipientSerializer.Meta.fields, 'open_count', 'last_opened_at']


class EmailMessageWithOpensSerializer(EmailMessageSerializer):
    recipients = RecipientWithOpensSerializer(many=True, read_only=True)


class EmailMessageDetailSerializer(ItemActivitySerializer):
    # Like the list, this leaves out the content.
    message = EmailMessageWithOpensSerializer()


class EmailMessageRecipientCreateSerializer(serializers.Serializer):
    destination_email = serializers.EmailField(allow_null = False, allow_blank = False)


class EmailMessageCreateSerializer(serializers.Serializer):
    title = serializers.CharField(allow_null = False, allow_blank = False)
    content = serializers.CharField(allow_null = False, allow_blank = False)
    expires_at = serializers.DateTimeField(required = False)
    recipients = EmailMessageRecipientCreateSerializer(
        many = True,
        allow_empty = False,
    )

    def validate_expires_at(self, value: datetime) -> datetime:
        if value <= timezone.now():
            raise serializers.ValidationError('The expiry date must be in the future.')
        return value

    def validate_recipients(self, value: list[dict]) -> list[dict]:
        # Otherwise the same inbox would get two emails, each with its own link and password.
        # Mail providers treat addresses case-insensitively, so this does too.
        addresses = [recipient['destination_email'].casefold() for recipient in value]
        if len(set(addresses)) != len(addresses):
            raise serializers.ValidationError('Each email address can only be added once.')
        return value

class PasswordInputSerializer(serializers.Serializer):
    password = serializers.CharField(allow_null = False, allow_blank = False)


# Output for recipients, who have no account.

class MessageContentSerializer(serializers.Serializer):
    title = serializers.CharField()
    content = serializers.CharField()


@dataclass(frozen=True)
class RecipientLinkStatus:
    # All that opening the link reveals: whether to show "request the password" or the
    # password field.
    password_requested: bool


class RecipientLinkStatusSerializer(DataclassSerializer):
    class Meta:
        dataclass = RecipientLinkStatus


class RecipientUsageStatisticsInputSerializer(serializers.Serializer):
    timespan = serializers.ChoiceField(
        choices=('Last Hour', 'Last 12 Hours', 'Last 24 Hours'),
        allow_null=False,
    )

@dataclass(frozen=True)
class MessageUsageResponse:
    message_id: uuid.UUID
    title: str
    usage_count: int
    created_at: datetime
    revoked: bool


class MessageUsageResponseSerializer(DataclassSerializer):
    class Meta:
        dataclass = MessageUsageResponse
