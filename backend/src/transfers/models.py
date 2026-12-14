from django.db import models
import uuid
from users.models import User
# Create your models here.

class FileTransfer(models.Model):
    transfer_id = models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True)
    # Set the value to the current timestamp when the object is first created.
    created_at = models.DateTimeField(auto_now_add=True)
    # Whenever a user is deleted, their file transfers should still
    # be available for its intended recipient to view.
    associated_user = models.ForeignKey(User, on_delete=models.SET_NULL,
                                        null=True,
                                        related_name='file_transfers')
    revoked = models.BooleanField(default=False)
    expires_at = models.DateTimeField(null=False, blank=False)
    # Null until the first files have arrived in storage. That is when the recipients get
    # their email, and before that they can't open the transfer.
    sent_at = models.DateTimeField(null=True, default=None)

    class Meta:
        db_table = 'file_transfers'
        indexes = [models.Index(fields=['associated_user', 'created_at'])]

# Files are stored individually, and per transfer rather than per recipient, so that the same
# file is never stored twice for one transfer. The file_id is also the file's key in storage.
class StoredFile(models.Model):
    file_id = models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True)
    file_name = models.TextField()
    file_size = models.BigIntegerField()
    # The browser uploads straight to storage. This stays null until we have checked that the
    # file really arrived there, and until then recipients don't see the file.
    uploaded_at = models.DateTimeField(null=True, default=None)

    associated_transfer = models.ForeignKey(FileTransfer, on_delete=models.CASCADE,
                                            related_name='files')

    class Meta:
        db_table = 'stored_files'
        ordering = ['file_name', 'file_id']

class FileTransferRecipient(models.Model):
    recipient_id = models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True)
    destination_email = models.EmailField(blank=False, null=False)

    # These fields are used to store the password hash and the timestamp when the password was created.
    # The password hash is null when the recipient is first created.
    # The password will be created when the secret is viewed for the first time.
    # When the message is first reviewed by the recipient,
    # the password_created_at will be set to the current timestamp.
    # After that, the password will not be viewable/obtainable again by anyone.
    password_hash = models.CharField(null=True, default=None)
    password_created_at = models.DateTimeField(null=True, default=None)

    is_password_protected = models.BooleanField()

    # Before the password is sent, the recipient has to enter a code that we email to them.
    # These fields belong to the latest code. codes_sent counts all of them, because a
    # recipient only ever gets a few.
    code_hash = models.CharField(null=True, default=None)
    code_expires_at = models.DateTimeField(null=True, default=None)
    code_failed_attempts = models.PositiveSmallIntegerField(default=0)
    codes_sent = models.PositiveSmallIntegerField(default=0)

    associated_transfer = models.ForeignKey(FileTransfer, on_delete=models.CASCADE,
                                            null=True,
                                            related_name='recipients')

    revoked = models.BooleanField(default=False)

    class Meta:
        db_table = 'file_recipients'


class FileDownload(models.Model):
    download_id = models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True)
    recipient = models.ForeignKey(FileTransferRecipient, on_delete=models.CASCADE,
                                  null=True,
                                  related_name='downloads')
    # The sender can remove a file later. The download still happened, so it keeps counting.
    stored_file = models.ForeignKey(StoredFile, on_delete=models.SET_NULL,
                                    null=True,
                                    related_name='downloads')
    downloaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'file_downloads'
        indexes = [models.Index(fields=['recipient', 'downloaded_at'])]
