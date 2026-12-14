---
type: llm
focus: trace
weight: 1
---

The tests cover both on_delete rules: deleting the owner leaves the FileTransfer with associated_user None, and deleting a FileTransfer removes its StoredFile, recipients and their downloads
