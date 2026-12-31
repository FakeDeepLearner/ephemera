from unittest.mock import patch

import pytest


@pytest.fixture
def transfer(db, user):
    """A transfer that was already sent: its first files arrived and recipients were emailed."""
    from datetime import timedelta

    from django.utils import timezone
    from transfers.models import FileTransfer

    return FileTransfer.objects.create(
        associated_user=user,
        expires_at=timezone.now() + timedelta(hours=1),
        sent_at=timezone.now(),
    )


@pytest.fixture
def stored_file(db, transfer):
    """A file of `transfer` that recipients can download."""
    from django.utils import timezone
    from transfers.models import StoredFile

    return StoredFile.objects.create(
        associated_transfer=transfer,
        file_name="report.pdf",
        file_size=1024,
        uploaded_at=timezone.now(),
    )


@pytest.fixture
def pending_file(db, transfer):
    """A file of `transfer` whose upload hasn't been confirmed, so recipients can't see it."""
    from transfers.models import StoredFile

    return StoredFile.objects.create(
        associated_transfer=transfer,
        file_name="still-uploading.pdf",
        file_size=2048,
    )


@pytest.fixture
def transfer_recipient(db, transfer):
    """Hasn't asked for their password yet, so it doesn't exist."""
    from transfers.models import FileTransferRecipient

    return FileTransferRecipient.objects.create(
        associated_transfer=transfer,
        destination_email="recipient@example.com",
    )


@pytest.fixture
def transfer_recipient_with_password(db, transfer):
    """Has already received their password, which is `correct-password`."""
    from django.contrib.auth.hashers import make_password
    from django.utils import timezone
    from transfers.models import FileTransferRecipient

    return FileTransferRecipient.objects.create(
        associated_transfer=transfer,
        destination_email="with-password@example.com",
        password_hash=make_password("correct-password"),
        password_created_at=timezone.now(),
    )


class FakeStorage:
    """Stands in for the S3 client, so that no test contacts real storage."""

    def __init__(self):
        # The size of each object that "exists", by key.
        self.sizes = {}
        self.deleted = []
        # The address each client was asked for, in order.
        self.addresses = []

    def client_for(self, endpoint_url):
        """Stands in for get_storage_client: one fake, whatever the address."""
        self.addresses.append(endpoint_url)
        return self

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        return f"https://storage.example.com/{Params['Key']}?operation={operation}&expires={ExpiresIn}"

    def head_object(self, Bucket, Key):
        from botocore.exceptions import ClientError

        if Key not in self.sizes:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
        return {"ContentLength": self.sizes[Key]}

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)


@pytest.fixture
def storage():
    """Every storage call in transfers.helpers gets this fake instead of an S3 client. The
    bucket name and addresses still come from the environment, as in the app, and
    `storage.addresses` records which address each call asked for."""
    fake_storage = FakeStorage()
    with patch(
        "transfers.helpers.get_storage_client", autospec=True, side_effect=fake_storage.client_for
    ):
        yield fake_storage
