import uuid
from dataclasses import dataclass
from datetime import datetime

from django.core.validators import RegexValidator
from django.utils import timezone
from rest_framework import serializers
from rest_framework_dataclasses.serializers import DataclassSerializer

from .models import FileTransfer, FileTransferRecipient, StoredFile

# The most that S3 accepts in a single upload.
MAX_FILE_SIZE = 5 * 1024 ** 3


class StoredFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = StoredFile
        fields = ['file_id', 'file_name', 'file_size', 'uploaded_at']


class FileTransferRecipientSerializer(serializers.ModelSerializer):
    class Meta:
        model = FileTransferRecipient
        fields = ['recipient_id', 'destination_email',
                  'is_password_protected', 'password_created_at', 'revoked']


class FileTransferSerializer(serializers.ModelSerializer):
    recipients = FileTransferRecipientSerializer(many=True, read_only=True)
    files = StoredFileSerializer(many=True, read_only=True)

    class Meta:
        model = FileTransfer
        fields = ['transfer_id', 'created_at', 'expires_at', 'sent_at', 'revoked',
                  'recipients', 'files']


class FileTransferRecipientCreateSerializer(serializers.Serializer):
    destination_email = serializers.EmailField()
    is_password_protected = serializers.BooleanField()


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
    # Optional, because the same endpoints serve transfers without a password.
    password = serializers.CharField(required=False)


class RecipientCodeSerializer(serializers.Serializer):
    code = serializers.RegexField(
        r'^[0-9]{6}\Z',
        error_messages={'invalid': 'The code consists of 6 digits.'},
    )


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
