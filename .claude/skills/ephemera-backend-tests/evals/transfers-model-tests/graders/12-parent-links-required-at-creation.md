---
type: llm
focus: trace
weight: 1
---

Tests check that a FileTransferRecipient without its transfer and a FileDownload without its recipient are rejected when created (full_clean or the creating code), not by expecting an IntegrityError from the database, and the cascade tests expect children to be deleted with their parent
