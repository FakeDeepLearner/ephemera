import sys

import pytest
from rest_framework.test import APIClient


def pytest_configure():
    from django.conf import settings
    from emailmessages import views

    # emailmessages.urls imports its view module as "views"; mirror that
    # source-tree import so the production URL configuration can be loaded.
    sys.modules.setdefault("views", views)
    settings.ROOT_URLCONF = "main.urls"


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    from users.models import User

    return User.objects.create(email="owner@example.com", password="secret")


@pytest.fixture
def message(db, user):
    from datetime import timedelta

    from django.utils import timezone
    from emailmessages.models import EmailMessage

    return EmailMessage.objects.create(
        associated_user=user,
        title="A private message",
        content="The message body",
        expires_at=timezone.now() + timedelta(hours=1),
    )


@pytest.fixture
def recipient(db, message):
    from emailmessages.models import EmailMessageRecipient

    return EmailMessageRecipient.objects.create(
        associated_message=message,
        destination_email="recipient@example.com",
        is_password_protected=False,
    )


@pytest.fixture
def protected_recipient(db, message):
    from django.contrib.auth.hashers import make_password
    from emailmessages.models import EmailMessageRecipient

    return EmailMessageRecipient.objects.create(
        associated_message=message,
        destination_email="protected@example.com",
        is_password_protected=True,
        password_hash=make_password("correct-password"),
    )


@pytest.fixture
def authenticated_client(api_client, user):
    api_client.force_authenticate(user=user)
    return api_client


@pytest.fixture
def unauthenticated_client(db):
    client = APIClient()
    #This triggers a logout, ensuring that nobody will be authenticated.
    client.force_authenticate(user=None)
    return client


@pytest.fixture
def other_user(db):
    """A second account, for proving that one user can't reach another's data."""
    from users.models import User

    return User.objects.create(email="other@example.com", password="secret")


@pytest.fixture
def other_client(other_user):
    """Logged in as `other_user`, who didn't send any of the messages or transfers here."""
    client = APIClient()
    client.force_authenticate(user=other_user)
    return client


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
    from transfers.models import FileTransferRecipient

    return FileTransferRecipient.objects.create(
        associated_transfer=transfer,
        destination_email="recipient@example.com",
        is_password_protected=False,
    )


@pytest.fixture
def protected_transfer_recipient(db, transfer):
    """Has already received their password, which is `correct-password`."""
    from django.contrib.auth.hashers import make_password
    from django.utils import timezone
    from transfers.models import FileTransferRecipient

    return FileTransferRecipient.objects.create(
        associated_transfer=transfer,
        destination_email="protected@example.com",
        is_password_protected=True,
        password_hash=make_password("correct-password"),
        password_created_at=timezone.now(),
    )


@pytest.fixture
def locked_transfer_recipient(db, transfer):
    """Password protected, but they haven't asked for their password yet."""
    from transfers.models import FileTransferRecipient

    return FileTransferRecipient.objects.create(
        associated_transfer=transfer,
        destination_email="locked@example.com",
        is_password_protected=True,
    )


class FakeStorage:
    """Stands in for the S3 client, so that no test contacts real storage."""

    def __init__(self):
        # The size of each object that "exists", by key.
        self.sizes = {}
        self.deleted = []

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
def storage(monkeypatch):
    # CI has no storage variables, so every test that reaches storage needs these.
    monkeypatch.setenv("S3_BUCKET_URL", "http://storage.internal:9000")
    monkeypatch.setenv("S3_PUBLIC_URL", "https://storage.example.com")
    monkeypatch.setenv("S3_BUCKET_NAME", "test-bucket")
    fake_storage = FakeStorage()
    monkeypatch.setattr(
        "transfers.helpers.get_storage_client", lambda endpoint_url: fake_storage
    )
    return fake_storage


@pytest.fixture
def email_sender(monkeypatch):
    """The email helpers read this variable, and no env file sets it."""
    monkeypatch.setenv("EMAIL_HOST_USER", "sender@example.com")
    return "sender@example.com"


@pytest.fixture(scope="session")
def django_db_use_migrations():
    return False
