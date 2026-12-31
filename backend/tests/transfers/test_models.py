from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from transfers.models import FileDownload, FileTransfer, FileTransferRecipient, StoredFile

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "model, missing_link",
    [
        pytest.param(FileTransfer, "associated_user", id="transfer-without-sender"),
        pytest.param(StoredFile, "associated_transfer", id="file-without-transfer"),
        pytest.param(FileTransferRecipient, "associated_transfer", id="recipient-without-transfer"),
        pytest.param(FileDownload, "recipient", id="download-without-recipient"),
        pytest.param(FileDownload, "stored_file", id="download-without-file"),
    ],
)
def test_parent_link_is_required_when_created(model, missing_link):
    """Every row starts out attached to its parent. Some of these columns allow NULL, but
    only because the parent can disappear later."""
    # The database wouldn't object to all of these. Model validation does, because the
    # fields are blank=False. Other empty fields are reported too, and don't matter here.
    with pytest.raises(ValidationError) as error:
        model().full_clean()

    assert missing_link in error.value.message_dict


def test_new_transfer_counts_as_not_sent(user):
    """A transfer stays closed to recipients until its files have arrived, so it must not
    start out as sent or revoked."""
    transfer = FileTransfer.objects.create(
        associated_user=user, expires_at=timezone.now() + timedelta(hours=1)
    )

    transfer.refresh_from_db()
    assert transfer.sent_at is None
    assert transfer.revoked is False


def test_new_file_counts_as_not_uploaded(transfer):
    """A row only means that an upload was planned. The file itself may never arrive."""
    stored_file = StoredFile.objects.create(
        associated_transfer=transfer, file_name="a.txt", file_size=1
    )

    stored_file.refresh_from_db()
    assert stored_file.uploaded_at is None


def test_deleting_sender_keeps_their_transfers(user, transfer):
    """Deleting an account keeps its transfers (SET_NULL), so recipients holding a link can
    still open them until they expire."""
    user.delete()

    transfer.refresh_from_db()
    assert transfer.associated_user is None


def test_deleting_transfer_deletes_everything_attached_to_it(
    transfer, stored_file, transfer_recipient
):
    """Files, recipients and downloads mean nothing without their transfer."""
    FileDownload.objects.create(recipient=transfer_recipient, stored_file=stored_file)

    transfer.delete()

    assert not StoredFile.objects.exists()
    assert not FileTransferRecipient.objects.exists()
    assert not FileDownload.objects.exists()


def test_deleting_file_keeps_its_downloads(stored_file, transfer_recipient):
    """A sender can remove a file later. It was still downloaded, so the download keeps
    counting in the statistics."""
    download = FileDownload.objects.create(recipient=transfer_recipient, stored_file=stored_file)

    stored_file.delete()

    download.refresh_from_db()
    assert download.stored_file is None
    assert download.recipient == transfer_recipient


def test_files_are_sorted_by_name(transfer):
    """Senders and recipients always see the files in the same order."""
    for name in ("b.txt", "c.txt", "a.txt"):
        StoredFile.objects.create(associated_transfer=transfer, file_name=name, file_size=1)

    assert [file.file_name for file in transfer.files.all()] == ["a.txt", "b.txt", "c.txt"]
