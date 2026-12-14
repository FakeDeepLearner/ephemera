# Uploading a transfer

The browser packs the files into one zip and sends it straight to storage. Django only
hands out the address. Its side is in `ephemera-api-endpoints/references/file-storage.md`.

1. **Pack.** `downloadZip(files).blob()` from `client-zip`. Nothing is compressed, so it's
   quick.
   - Check the 5 GB limit first with `predictLength(files)`, which needs only the sizes and
     returns a `bigint`.
   - Two files with the same name end up as two entries with one name, and unpacking can
     lose one. Rename the second, for example to `report (2).pdf`.
2. **Create.** Send the recipients, the zip's name and `blob.size`. The size has to be exact,
   because storage refuses anything else. Django returns the transfer and an upload URL.
3. **Send.** `PUT` the blob to that URL with `XMLHttpRequest`, because `fetch` can't report
   upload progress. Send no cookies and no extra headers. This is the one request that
   doesn't go through `api()`.
4. **Complete.** Tell Django it's done. Only now are the recipients emailed, so only now say
   "Sent".

## While it runs

- Show which step it's on, with a progress bar during step 3 and a way to cancel.
- Ask before the tab closes (`beforeunload`) until step 4 has finished, and remove that
  listener afterwards.
- **If step 3 fails,** offer to send again to the same URL. If storage answers 403, the URL
  has expired, and Django has to issue a new one. Check whether an endpoint for that exists,
  and report it if not.
- **If step 4 fails,** retry only step 4. The file is already there. Django refuses a second
  "complete", so a 403 after a lost connection can mean the first one worked: reload the
  transfer to find out.
- Building the zip keeps all of it in the browser until the upload ends. Try a file of
  several GB before calling this finished, or tell the user that you didn't.

In tests, fake storage with `server.use(http.put(...))` as well.
