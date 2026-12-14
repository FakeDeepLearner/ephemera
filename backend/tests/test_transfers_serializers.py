from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from transfers.serializers import (
    MAX_FILE_SIZE,
    FileTransferCreateSerializer,
    FileTransferSerializer,
    OpenedTransferSerializer,
    RecipientCodeSerializer,
    StoredFileCreateSerializer,
    UploadCompleteSerializer,
)

pytestmark = pytest.mark.django_db

VALID_TRANSFER = {
    "recipients": [{"destination_email": "a@example.com", "is_password_protected": False}],
    "files": [{"file_name": "report.pdf", "file_size": 1024}],
}


@pytest.mark.parametrize(
    "file_name",
    [
        pytest.param("report.pdf", id="plain"),
        pytest.param("my holiday (1).jpg", id="spaces-and-brackets"),
        pytest.param("résumé 履歴書.pdf", id="other-alphabets"),
        pytest.param("README", id="no-extension"),
        pytest.param("a" * 255, id="longest-allowed"),
    ],
)
def test_file_name_is_accepted(file_name):
    """Ordinary file names pass, whatever the alphabet, and come out unchanged."""
    serializer = StoredFileCreateSerializer(data={"file_name": file_name, "file_size": 1})

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["file_name"] == file_name


@pytest.mark.parametrize(
    "file_name",
    [
        pytest.param("", id="empty"),
        pytest.param("   ", id="only-spaces"),
        pytest.param(None, id="null"),
        pytest.param("../../etc/passwd", id="path-with-slashes"),
        pytest.param("..\\evil.exe", id="path-with-backslashes"),
        pytest.param("two\nlines.txt", id="line-break"),
        pytest.param("null\x00byte.txt", id="null-byte"),
        pytest.param("delete\x7f.txt", id="delete-character"),
        pytest.param("a" * 256, id="one-too-long"),
    ],
)
def test_file_name_is_rejected(file_name):
    """The name ends up in a download header and on the recipient's disk, so nothing that
    could point to another folder or break the header gets through."""
    serializer = StoredFileCreateSerializer(data={"file_name": file_name, "file_size": 1})

    assert not serializer.is_valid()
    assert set(serializer.errors) == {"file_name"}


@pytest.mark.parametrize(
    "file_size",
    [pytest.param(1, id="smallest"), pytest.param(MAX_FILE_SIZE, id="largest")],
)
def test_file_size_is_accepted(file_size):
    """Both limits are themselves allowed."""
    serializer = StoredFileCreateSerializer(data={"file_name": "a.txt", "file_size": file_size})

    assert serializer.is_valid(), serializer.errors


@pytest.mark.parametrize(
    "file_size",
    [
        pytest.param(0, id="empty-file"),
        pytest.param(-1, id="negative"),
        pytest.param(MAX_FILE_SIZE + 1, id="one-byte-too-large"),
        pytest.param("large", id="not-a-number"),
        pytest.param(None, id="null"),
    ],
)
def test_file_size_is_rejected(file_size):
    """The size becomes part of the upload link, and storage can't take more than 5 GB in
    one upload."""
    serializer = StoredFileCreateSerializer(data={"file_name": "a.txt", "file_size": file_size})

    assert not serializer.is_valid()
    assert set(serializer.errors) == {"file_size"}


@pytest.mark.parametrize(
    "field, bad_value",
    [
        pytest.param("files", [], id="no-files"),
        pytest.param("files", None, id="null-files"),
        pytest.param("files", [{"file_name": "a.txt"}], id="file-without-size"),
        pytest.param("recipients", [], id="no-recipients"),
        pytest.param(
            "recipients",
            [{"destination_email": "nope", "is_password_protected": False}],
            id="malformed-email",
        ),
        pytest.param(
            "recipients",
            [{"destination_email": "a@example.com"}],
            id="password-choice-missing",
        ),
        pytest.param("expires_at", "tomorrow", id="expiry-not-a-date"),
    ],
)
def test_transfer_create_serializer_rejects_invalid_field(field, bad_value):
    """The error names the field that is wrong, so the frontend can show it in the right
    place."""
    # Exactly one field of a valid transfer is broken, so any error comes from it.
    serializer = FileTransferCreateSerializer(data={**VALID_TRANSFER, field: bad_value})

    assert not serializer.is_valid()
    assert set(serializer.errors) == {field}


@pytest.mark.parametrize("field", ["files", "recipients"])
def test_transfer_create_serializer_requires_field(field):
    """A transfer without files or recipients is useless."""
    data = {name: value for name, value in VALID_TRANSFER.items() if name != field}

    serializer = FileTransferCreateSerializer(data=data)

    assert not serializer.is_valid()
    assert set(serializer.errors) == {field}


@pytest.mark.parametrize(
    "offset, is_valid",
    [
        pytest.param(timedelta(seconds=1), True, id="one-second-ahead"),
        pytest.param(timedelta(0), False, id="exactly-now"),
        pytest.param(timedelta(days=-1), False, id="yesterday"),
    ],
)
def test_expiry_date_must_be_in_the_future(offset, is_valid):
    """A transfer that has already expired could never be opened."""
    frozen_now = timezone.now()
    data = {**VALID_TRANSFER, "expires_at": (frozen_now + offset).isoformat()}
    serializer = FileTransferCreateSerializer(data=data)

    # Without a frozen clock, the exactly-now case would pass even if the check were `<`.
    with patch("transfers.serializers.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        assert serializer.is_valid() is is_valid

    assert set(serializer.errors) == (set() if is_valid else {"expires_at"})


def test_notify_recipients_is_off_by_default():
    """Recipients are only emailed about added files when the sender asks for it."""
    serializer = UploadCompleteSerializer(data={})

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["notify_recipients"] is False


@pytest.mark.parametrize("code", ["000000", "012345", "999999"])
def test_code_of_six_digits_is_accepted(code):
    """Leading zeros belong to the code and must survive."""
    serializer = RecipientCodeSerializer(data={"code": code})

    assert serializer.is_valid(), serializer.errors
    assert serializer.validated_data["code"] == code


@pytest.mark.parametrize(
    "code",
    [
        pytest.param("", id="empty"),
        pytest.param(None, id="null"),
        pytest.param("12345", id="too-short"),
        pytest.param("1234567", id="too-long"),
        pytest.param("12a456", id="letter"),
        pytest.param("123 456", id="space-inside"),
        pytest.param("١٢٣٤٥٦", id="digits-of-another-alphabet"),
    ],
)
def test_malformed_code_is_rejected(code):
    """This is caught before the code is compared, so a typo like this doesn't use up one
    of the recipient's attempts."""
    serializer = RecipientCodeSerializer(data={"code": code})

    assert not serializer.is_valid()
    assert set(serializer.errors) == {"code"}


def test_transfer_serializer_exposes_exactly_the_sender_fields(
    transfer, stored_file, protected_transfer_recipient
):
    """What the sender sees. Pinning the exact fields means that a password hash, or
    anything about a code, can't slip in by accident."""
    data = FileTransferSerializer(transfer).data

    assert set(data) == {
        "transfer_id", "created_at", "expires_at", "sent_at", "revoked", "recipients", "files",
    }
    assert set(data["recipients"][0]) == {
        "recipient_id", "destination_email", "is_password_protected", "password_created_at",
        "revoked",
    }
    assert set(data["files"][0]) == {"file_id", "file_name", "file_size", "uploaded_at"}


def test_opened_transfer_serializer_exposes_exactly_the_recipient_fields(transfer, stored_file):
    """What a recipient sees. They must not learn about the other recipients or the sender's
    account."""
    data = OpenedTransferSerializer(
        {"expires_at": transfer.expires_at, "files": transfer.files.all()}
    ).data

    assert set(data) == {"expires_at", "files"}
    assert dict(data["files"][0]) == {
        "file_id": str(stored_file.file_id),
        "file_name": "report.pdf",
        "file_size": 1024,
    }
