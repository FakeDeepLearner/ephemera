import uuid
from dataclasses import dataclass
from datetime import datetime

from django.core.validators import RegexValidator
from django.utils import timezone
from rest_framework import serializers
from rest_framework_dataclasses.serializers import DataclassSerializer

from utils.sent_items import FILTERS, ItemActivitySerializer, ListQuerySerializer

from .models import FileTransfer, FileTransferRecipient, StoredFile

# The most that S3 and S3-compatible services accept in a single upload.
MAX_FILE_SIZE = 5 * 1024 ** 3


class StoredFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = StoredFile
        fields = ['file_id', 'file_name', 'file_size', 'uploaded_at']


class FileTransferRecipientSerializer(serializers.ModelSerializer):
    class Meta:
        model = FileTransferRecipient
        # password_created_at tells the sender whether the recipient has asked for it yet.
        fields = ['recipient_id', 'destination_email', 'password_created_at', 'revoked']


class FileTransferSerializer(serializers.ModelSerializer):
    recipients = FileTransferRecipientSerializer(many=True, read_only=True)
    files = StoredFileSerializer(many=True, read_only=True)

    class Meta:
        model = FileTransfer
        fields = ['transfer_id', 'created_at', 'expires_at', 'sent_at', 'revoked',
                  'recipients', 'files']


class FileTransferListQuerySerializer(ListQuerySerializer):
    # Unlike messages, transfers can be waiting for their files.
    filter = serializers.ChoiceField(choices=(*FILTERS, 'unsent'), required=False)


class RecipientWithOpensSerializer(FileTransferRecipientSerializer):
    # Annotated by the details view. An open is a download here.
    open_count = serializers.IntegerField(read_only=True)
    last_opened_at = serializers.DateTimeField(read_only=True, allow_null=True)

    class Meta(FileTransferRecipientSerializer.Meta):
        fields = [*FileTransferRecipientSerializer.Meta.fields, 'open_count', 'last_opened_at']


class FileTransferWithOpensSerializer(FileTransferSerializer):
    recipients = RecipientWithOpensSerializer(many=True, read_only=True)


class FileTransferDetailSerializer(ItemActivitySerializer):
    transfer = FileTransferWithOpensSerializer()


class FileTransferRecipientCreateSerializer(serializers.Serializer):
    destination_email = serializers.EmailField()


class StoredFileCreateSerializer(serializers.Serializer):
    file_name = serializers.CharField(
        max_length=255,
        validators=[RegexValidator(
            r'^[^\x00-\x1f\x7f/\\]+\Z',
            message='A file name cannot contain slashes or control characters.',
        )],
    )
    # The exact size in bytes. Storage refuses an upload of any other size.
    file_size = serializers.IntegerField(
        min_value=1,
        max_value=MAX_FILE_SIZE,
        error_messages={
            'min_value': 'An empty file cannot be sent.',
            'max_value': 'A file can be at most 5 GB.',
        },
    )


class StoredFilesCreateSerializer(serializers.Serializer):
    files = StoredFileCreateSerializer(many=True, allow_empty=False)


class FileTransferCreateSerializer(StoredFilesCreateSerializer):
    expires_at = serializers.DateTimeField(required=False)
    recipients = FileTransferRecipientCreateSerializer(many=True, allow_empty=False)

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


class UploadCompleteSerializer(serializers.Serializer):
    # Only matters for files added later. The first time, recipients are always emailed.
    notify_recipients = serializers.BooleanField(default=False)


@dataclass(frozen=True)
class FileUpload:
    file_id: uuid.UUID
    upload_url: str


class FileUploadSerializer(DataclassSerializer):
    class Meta:
        dataclass = FileUpload


class TransferUploadSerializer(serializers.Serializer):
    transfer = FileTransferSerializer()
    # In the same order as the files in the request.
    uploads = FileUploadSerializer(many=True)


@dataclass(frozen=True)
class TransferUsageResponse:
    recipient_id: uuid.UUID
    transfer_id: uuid.UUID
    usage_count: int
    created_at: datetime
    revoked: bool


class TransferUsageResponseSerializer(DataclassSerializer):
    class Meta:
        dataclass = TransferUsageResponse


# Everything below is for recipients, who have no account.


class RecipientPasswordSerializer(serializers.Serializer):
    # Every recipient has a password, and it comes with every request that shows or
    # downloads files. Nothing is remembered in between.
    password = serializers.CharField()


@dataclass(frozen=True)
class RecipientLinkStatus:
    # All that opening the link reveals: whether to show "request the password" or the
    # password field.
    password_requested: bool


class RecipientLinkStatusSerializer(DataclassSerializer):
    class Meta:
        dataclass = RecipientLinkStatus


class AvailableFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = StoredFile
        fields = ['file_id', 'file_name', 'file_size']


class OpenedTransferSerializer(serializers.Serializer):
    expires_at = serializers.DateTimeField()
    files = AvailableFileSerializer(many=True)


@dataclass(frozen=True)
class DownloadLink:
    file_id: uuid.UUID
    file_name: str
    download_url: str


class DownloadLinkSerializer(DataclassSerializer):
    class Meta:
        dataclass = DownloadLink
