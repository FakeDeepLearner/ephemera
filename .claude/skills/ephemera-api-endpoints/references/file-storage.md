# Uploading and downloading transfer files

File bytes never pass through Django. Django checks access and hands out a short-lived
presigned URL, and the browser talks to storage itself. Transfers can be several GB, and
streaming them through a worker would block it for the whole time. The user has confirmed
this flow.

Each file is stored individually, once per transfer, so all recipients share it. There are
no zip archives.

This is built in `transfers/helpers.py`, `views/manage_files.py` and
`views/open_transfer.py`. Reuse those helpers, and keep the rules below when you change them.

## Upload

The same three steps apply to a new transfer and to files added later:

1. **Create or add** (owner). The client sends each file's name and exact size in bytes.
   Django saves a `StoredFile` per file and returns an upload URL for each, in the order of
   the request.
2. **The browser uploads** each file to its URL with a `PUT`.
3. **Complete** (owner). Django checks every waiting file with `head_object`: the object must
   exist, and its size must match `file_size`. If one is missing, nothing changes. Otherwise
   it sets `uploaded_at`.

**`uploaded_at` decides what recipients see.** While it's empty, every recipient endpoint
treats the file as if it didn't exist.

**`sent_at` on the transfer is the first completed upload.** That's when all recipients get
their link, and no one can open the transfer before it. For files added later, the sender
chooses with `notify_recipients`. Emailing at step 1 would send links to files that aren't
there yet.

## Removing files

- **Delete from storage with `transaction.on_commit`,** after the row. A failed request
  can't be allowed to leave a row without its file. Collect the IDs first when a whole
  transfer is deleted, because the rows disappear with it.
- **A transfer keeps at least one available file.** Removing the last one is refused, and the
  sender deletes the transfer instead. Lock the transfer row for the check.
- **An upload that failed** is replaced by adding the file again and then removing the one
  that's stuck. An upload URL can't be renewed.
- **Its downloads stay** (`SET_NULL`), so the statistics don't change afterwards.

## Download

Run every check in [recipient-access.md](recipient-access.md) first, then create the URL.
Anyone who has the URL can use it as often as they like until it expires, and it can't be
revoked. So it's the last step, and it's short-lived:

- **One file:** 60 seconds. A download that has started continues after that.
- **All files at once:** 10 minutes. Browsers fetch about 6 files at a time, and the links of
  the others have to outlast the queue.

Four rules, each of which closes a real hole:

- **Look the file up within the recipient's transfer.** With a lookup by `file_id` alone, any
  recipient could download any file whose ID they know.
- **Always set `ResponseContentType='application/octet-stream'` and a
  `ResponseContentDisposition` of `attachment`.** The uploader decides which type storage
  remembers. Without the override, an uploaded HTML page opens and runs in the recipient's
  browser.
- **Issue URLs only in response to a `POST`.** Email scanners open links, and every `GET`
  would count as a download.
- **Record one `FileDownload` per URL.** Django can't see what happens in storage, so this
  counts links that were handed out, not finished downloads. There is no limit on them.

## Presigned URLs

- **Sign with the address the browser uses.** `S3_BUCKET_URL` is `http://silo:9000` in
  local development, and `silo` only resolves inside Docker. The host is part of the
  signature, so replacing it afterwards makes the URL invalid. So there are two clients: one
  on `S3_BUCKET_URL` for Django's own calls such as `head_object`, and one on
  `S3_PUBLIC_URL`, only for signing.
- **Set `Config(signature_version='s3v4')` and include `ContentLength`** in the upload
  parameters. Storage then refuses a file of any other size. Without that setting boto3
  signs in an older format that ignores the size, and an upload of any size is accepted.
- **Use `file_id` as the object key,** never the user's file name. Put the real name back
  on download with `django.utils.http.content_disposition_header(True, file_name)`, which
  escapes it.
- **One `PUT` is limited to 5 GB** on S3. The serializer rejects anything larger. If the
  user needs more, that takes multipart uploads.
- **Read the environment when a client is needed,** not at import. CI has no storage
  variables, and the app has to start there.

## Setup to tell the user about

Locally, `.env.local` has `S3_PUBLIC_URL` (`http://localhost:9000`) and `S3_BUCKET_NAME`
(`veilpost`). The compose service `silo-setup` creates that bucket each time the stack
starts, with its CORS rule. If you change the rule, change it there.

The rule allows `PUT` and `GET` from the frontend's address, with
`AllowedHeaders: ['content-type']`. The browser sends that header with each file, and
without the entry storage refuses every upload. A bucket with no rule at all works on local
silo, which then allows everyone, but not on S3.

Check which of these are still missing for staging and production, and list them in your
report:

- the S3 variables in `.env.staging` and `.env.prod`, which have none
- the bucket itself, and the same CORS rule with the deployed frontend's address

Tests need none of this. They use the `storage` fixture.
