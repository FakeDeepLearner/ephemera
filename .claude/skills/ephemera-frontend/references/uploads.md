# Uploading a transfer

The steps below are built in `features/transfers/upload.ts` (`UploadSession`).

The browser sends each file straight to storage. Django only hands out the addresses. Its
side is in `ephemera-api-endpoints/references/file-storage.md`.

1. **Check.** Each file is between 1 byte and 5 GB. Say which one isn't before anything is
   sent.
2. **Create.** Send the recipients, and each file's `file_name` and `file_size`. Django returns the
   transfer and `uploads`, one URL per file **in the order you sent them**. Match them by
   position, because two files can have the same name.
3. **Send.** `PUT` each file to its URL with `XMLHttpRequest`, because `fetch` can't report
   upload progress. Send no cookies and no extra headers. These are the only requests that
   don't go through `api()`.
4. **Complete.** Once every file is there, tell Django. Only now are the recipients emailed,
   so only now say "Sent".

## While it runs

- Show a progress bar per file or one for all of them, and a way to cancel.
- Ask before the tab closes (`beforeunload`) until step 4 has finished, and remove that
  listener afterwards.
- **If one file fails,** offer to send that file again to the same URL. The others stay.
- **If storage answers 403,** the URL has expired after an hour. Add the file again to get a
  new one, then remove the one that's stuck. In that order, because a transfer can't lose its
  last file.
- **If step 4 fails with a 400,** the message names the files that haven't arrived. Send
  those again. After a lost connection, retry only step 4. A 403 then can mean that the first
  attempt worked, so reload the transfer to find out.

## Changing a transfer that was sent

- **Adding files** takes the same steps 2 to 4, with the "add files" endpoint as step 2.
  Before step 4, let the sender choose whether recipients get an email about it
  (`notify_recipients`). It's off unless they turn it on.
- **Removing a file** can't be undone, so ask first. Don't offer it for the last file. Offer
  to delete the transfer instead.

In tests, fake storage with `server.use(http.put(...))` as well.
