from __future__ import annotations

import os
import secrets
import uuid
from collections.abc import Iterable
from datetime import timedelta
from functools import lru_cache, partial

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import ClientError
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.http import content_disposition_header
from rest_framework import status

from emailmessages.helpers import time_ranges
from users.models import User
from utils import ApiError

from .models import FileDownload, FileTransfer, FileTransferRecipient, StoredFile
from .serializers import DownloadLink, FileUpload


PRESIGNED_URL_LIFETIME = timedelta(minutes=10)

CODE_LIFETIME = timedelta(minutes=5)
MAX_CODE_ATTEMPTS = 3
MAX_CODES = 3

LOCKED_OUT_MESSAGE = (
    'No more codes can be sent for this link. If your last code no longer works, '
    'ask the sender to send the files again.'
)


# Lookups for the sender


def get_owned_transfer(transfer_id: uuid.UUID, user: User) -> FileTransfer:
    """Every caller changes the transfer or its files, so the row stays locked until then."""
    try:
        return FileTransfer.objects.select_for_update().get(
            transfer_id=transfer_id,
            associated_user=user,
        )
    except FileTransfer.DoesNotExist:
        raise ApiError(
            message='This transfer either does not exist or was not created by you.',
            status_code=status.HTTP_404_NOT_FOUND,
        )


def get_owned_recipient(recipient_id: uuid.UUID, user: User) -> FileTransferRecipient:
    try:
        return FileTransferRecipient.objects.select_related('associated_transfer').get(
            recipient_id=recipient_id,
            associated_transfer__associated_user=user,
        )
    except FileTransferRecipient.DoesNotExist:
        raise ApiError(
            message='This recipient either does not exist or '
                    'belongs to a transfer that was not created by you.',
            status_code=status.HTTP_404_NOT_FOUND,
        )


def get_download_count_for_recipient(recipient: FileTransferRecipient, timespan: str) -> int:
    cutoff_time = timezone.now() - time_ranges[timespan]
    return FileDownload.objects.filter(recipient=recipient,
                                       downloaded_at__gte=cutoff_time).count()


# Access for recipients


def get_transfer_recipient(recipient_id: uuid.UUID, *, lock: bool = False) -> FileTransferRecipient:
    """
    Recipients have no account, so the ID from their email is all that identifies them.
    The messages below are shown to them as they are.
    """
    recipients = FileTransferRecipient.objects.select_related('associated_transfer')
    if lock:
        # Only the recipient's own row: Postgres can't lock the nullable side of a join.
        recipients = recipients.select_for_update(of=('self',))
    try:
        recipient = recipients.get(recipient_id=recipient_id)
    except FileTransferRecipient.DoesNotExist:
        raise ApiError(
            message='This link does not lead to any files. Check that you copied all of it.',
            status_code=status.HTTP_404_NOT_FOUND,
        )

    transfer = recipient.associated_transfer
    if recipient.revoked or transfer.revoked:
        raise ApiError(
            message='The sender has withdrawn these files.',
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if transfer.expires_at <= timezone.now():
        raise ApiError(
            message='These files have expired and are no longer available.',
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if transfer.sent_at is None:
        raise ApiError(
            message='These files have not been sent yet.',
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return recipient


def check_recipient_password(recipient: FileTransferRecipient, password: str | None) -> None:
    if not recipient.is_password_protected:
        return
    if password is None:
        raise ApiError(
            message='These files are password protected. Please provide the password to see them.',
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    if not recipient.password_hash or not check_password(password, recipient.password_hash):
        raise ApiError(
            message='The password is incorrect, or no password has been sent to you yet.',
            status_code=status.HTTP_400_BAD_REQUEST,
        )


def check_password_can_be_issued(recipient: FileTransferRecipient) -> None:
    if not recipient.is_password_protected:
        raise ApiError(
            message='These files are not password protected.',
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if recipient.password_hash is not None:
        raise ApiError(
            message='The password has already been sent, and it can only be sent once.',
            status_code=status.HTTP_403_FORBIDDEN,
        )


def issue_recipient_code(recipient: FileTransferRecipient) -> None:
    """
    Replaces any earlier code. The email is sent inside the transaction on purpose: if it
    fails, everything is rolled back and the code doesn't count towards the limit.
    """
    code = f'{secrets.randbelow(10 ** 6):06d}'
    recipient.code_hash = make_password(code)
    recipient.code_expires_at = timezone.now() + CODE_LIFETIME
    recipient.code_failed_attempts = 0
    recipient.codes_sent += 1
    recipient.save(update_fields=['code_hash', 'code_expires_at',
                                  'code_failed_attempts', 'codes_sent'])
    send_transfer_email(
        recipient.destination_email,
        subject='Your code for the files you received',
        message=(
            f'Your code is: {code}\n\n'
            'Enter it on the page where you asked for it, and we will email you the password. '
            'The code works for 5 minutes.\n\n'
            'If you did not ask for a code, you can ignore this email.'
        ),
    )


def issue_recipient_password(recipient: FileTransferRecipient) -> None:
    """
    The password only ever exists in this email. Like the code, it is sent inside the
    transaction, so a failed email doesn't use up the recipient's only chance.
    """
    password = secrets.token_urlsafe(24)
    recipient.password_hash = make_password(password)
    recipient.password_created_at = timezone.now()
    # The code has done its job.
    recipient.code_hash = None
    recipient.save(update_fields=['password_hash', 'password_created_at', 'code_hash'])
    send_transfer_email(
        recipient.destination_email,
        subject='The password for the files you received',
        message=(
            f'The password is: {password}\n\n'
            f'You can open the files at: {get_recipient_link(recipient.recipient_id)}\n\n'
            'Keep this email. The password cannot be sent again.'
        ),
    )


# Emails


def get_recipient_link(recipient_id: uuid.UUID) -> str:
    return f'{settings.FRONTEND_URL}/t/{recipient_id}'


def send_transfer_email(email: str, *, subject: str, message: str) -> None:
    send_mail(
        subject=subject,
        message=message,
        from_email=os.environ['EMAIL_HOST_USER'],
        recipient_list=[email],
        fail_silently=False,
    )


def send_files_received_email(email: str, recipient_id: uuid.UUID) -> None:
    send_transfer_email(
        email,
        subject='You have received files',
        message=(
            'Someone has sent you files with Ephemera.\n\n'
            f'You can open them at: {get_recipient_link(recipient_id)}'
        ),
    )


def send_files_added_email(email: str, recipient_id: uuid.UUID) -> None:
    send_transfer_email(
        email,
        subject='New files have been added for you',
        message=(
            'The sender has added files to a transfer that you received earlier.\n\n'
            f'You can open them at: {get_recipient_link(recipient_id)}'
        ),
    )


# Storage. The variables are read when they are needed, so that the app also starts
# where storage isn't set up, such as in CI.


@lru_cache
def get_storage_client(endpoint_url: str) -> BaseClient:
    return boto3.session.Session().client(
        's3',
        endpoint_url=endpoint_url,
        region_name=os.environ['S3_REGION_NAME'],
        # Without this, the older signature is used, which doesn't enforce the file size.
        config=Config(signature_version='s3v4'),
    )


def create_storage_url(operation: str, stored_file: StoredFile,
                       lifetime: timedelta, **params: str | int) -> str:
    # The address is part of the signature, so this has to be the one that browsers use.
    # S3_BUCKET_URL can be an address that only works between our own servers.
    return get_storage_client(os.environ['S3_PUBLIC_URL']).generate_presigned_url(
        operation,
        Params={'Bucket': os.environ['S3_BUCKET_NAME'], 'Key': str(stored_file.file_id), **params},
        ExpiresIn=int(lifetime.total_seconds()),
    )


def create_uploads(transfer: FileTransfer, files: Iterable[dict]) -> list[FileUpload]:
    """Adds the files to the transfer and returns where the browser has to upload them."""
    stored_files = StoredFile.objects.bulk_create([
        StoredFile(
            associated_transfer=transfer,
            file_name=file['file_name'],
            file_size=file['file_size'],
        )
        for file in files
    ])
    return [
        FileUpload(
            file_id=stored_file.file_id,
            upload_url=create_storage_url('put_object', stored_file, PRESIGNED_URL_LIFETIME,
                                          ContentLength=stored_file.file_size),
        )
        for stored_file in stored_files
    ]


def has_arrived_in_storage(stored_file: StoredFile) -> bool:
    try:
        stored_object = get_storage_client(os.environ['S3_BUCKET_URL']).head_object(
            Bucket=os.environ['S3_BUCKET_NAME'],
            Key=str(stored_file.file_id),
        )
    except ClientError as error:
        if error.response['Error']['Code'] == '404':
            return False
        raise
    return stored_object['ContentLength'] == stored_file.file_size


def delete_from_storage(file_id: uuid.UUID) -> None:
    get_storage_client(os.environ['S3_BUCKET_URL']).delete_object(
        Bucket=os.environ['S3_BUCKET_NAME'],
        Key=str(file_id),
    )


def delete_from_storage_on_commit(file_ids: Iterable[uuid.UUID]) -> None:
    """If the request fails after all, the files must still be there."""
    for file_id in file_ids:
        transaction.on_commit(partial(delete_from_storage, file_id), robust=True)


def create_download_links(recipient: FileTransferRecipient, stored_files: Iterable[StoredFile],
                          lifetime: timedelta) -> list[DownloadLink]:
    """Records a download for each file, because we can't see what happens in storage."""
    stored_files = list(stored_files)
    FileDownload.objects.bulk_create([
        FileDownload(recipient=recipient, stored_file=stored_file)
        for stored_file in stored_files
    ])
    return [
        DownloadLink(
            file_id=stored_file.file_id,
            file_name=stored_file.file_name,
            download_url=create_storage_url(
                'get_object', stored_file, lifetime,
                # The uploader decides which type storage remembers. Without these, a web page
                # would open and run in the recipient's browser instead of being saved.
                ResponseContentType='application/octet-stream',
                ResponseContentDisposition=content_disposition_header(True, stored_file.file_name),
                ResponseCacheControl='no-store',
            ),
        )
        for stored_file in stored_files
    ]
