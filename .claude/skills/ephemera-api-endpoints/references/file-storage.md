# Uploading and downloading transfer files

File bytes never pass through Django. Django checks access and hands out a short-lived
presigned URL, and the browser talks to storage itself. Transfers can be several GB, and
streaming them through a worker would block it for the whole time. The user has confirmed
this flow.

Each transfer is one zip archive, which the browser creates before uploading.

## Upload

1. **Create** (owner). The client sends the recipients, the file name and the exact size in
   bytes. Create the transfer, its recipients and its `StoredFile`, and return the transfer
   with an upload URL.
2. **The browser uploads** the zip to that URL with a `PUT`.
3. **Complete** (owner). The client says it's done. Check it with `head_object`: the object
   must exist and its size must match `file_size`. Then mark the file as uploaded and email
   the recipients. Emailing at step 1 would send links to a file that isn't there yet. Lock
   the row and refuse a second call, so a retry doesn't email everyone again.

`StoredFile` has no field that says whether the upload finished, so step 3 needs one, for
example a nullable `uploaded_at`. Until it's set, recipient endpoints treat the file as
not available.

## Download

Run every check in [recipient-access.md](recipient-access.md) first, then create the URL.
Once issued, a URL can't be revoked, so it must be the last step and must expire within a
few minutes. Record a `FileDownload` for each URL issued. A protected transfer takes the
password in a `POST`, as messages do.

## Delete

Deleting a transfer removes its rows but not the zip in storage. Delete the object too,
with `transaction.on_commit`, so a failed request can't leave a transfer without its file.

## Presigned URLs

- **Sign with the address the browser uses.** `S3_BUCKET_URL` is `http://silo:9000` in
  local development, and `silo` only resolves inside Docker. The host is part of the
  signature, so replacing it afterwards makes the URL invalid.
  - Use two clients in `helpers.py`: one on `S3_BUCKET_URL` for Django's own calls such as
    `head_object`, and one on a separate public address, only for signing.
  - That needs a new environment variable, for example `S3_PUBLIC_URL=http://localhost:9000`.
- **Set `Config(signature_version='s3v4')` and include `ContentLength`** in the upload
  parameters. Storage then refuses a file of any other size. Without that setting boto3
  signs in an older format that ignores the size, and an upload of any size is accepted.
- **Use `file_id` as the object key,** never the user's file name. Put the real name back
  on download with `ResponseContentDisposition`, built by
  `django.utils.http.content_disposition_header(True, file_name)`, which escapes it.
- **One `PUT` is limited to 5 GB** on S3. Reject anything larger in the serializer, and
  tell the user if they need more, because that takes multipart uploads.

## Setup to tell the user about

No code uses storage yet, so the first storage endpoint also needs the following. List
whatever is missing in your report:

- a bucket, and an environment variable for its name
- a CORS rule on the bucket that allows `PUT` and `GET` from the frontend's address, with
  `AllowedHeaders: ['content-type']`. The browser sends that header with the zip, and without
  the entry storage refuses every upload. A bucket with no rule at all works on local silo,
  which then allows everyone, but not on S3. So set the same rule locally to test it.
- the S3 variables in `.env.staging` and `.env.prod`, which have none
- the same variables in CI if tests read them, though tests should patch the storage
  helpers instead
