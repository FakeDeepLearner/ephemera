# Pages for recipients

A recipient opens `/m/<recipient_id>` or `/t/<recipient_id>` from an email. They have no
account, so these pages sit outside the sender layout and never ask who is logged in. The
rules on the Django side are in `ephemera-api-endpoints/references/recipient-access.md`.

## Nothing happens until someone clicks

Opening the page sends no request. It says that someone sent a message or files, and offers
one button, such as "Open message".

- Opening a message is recorded as a view, and a download URL as a download.
- A recipient gets three codes in total, ever. In development React runs effects twice, so
  an effect that requests a code would use up two of them.
- Email scanners open links too, and some run JavaScript.

For the same reason, **opening, downloading and requesting a code are mutations, not
queries**, even where the request is a `GET`. A query would repeat by itself when the window
gets focus or a request fails. Set `gcTime: 0`, so the content doesn't stay in memory after
the page is left.

## The steps

| Step | Request | Then |
|---|---|---|
| Open | `GET recipients/<id>` | content, or 401: a password is needed |
| Enter the password | `POST recipients/<id>/view/` | content, or 400: wrong password |
| Ask for a code | `POST recipients/<id>/request-code/` | a code is emailed |
| Enter the code | `POST recipients/<id>/verify-code/` | the password is emailed: back to the password step |

At the password step, offer both ways on: entering the password, and "I don't have a
password yet", which leads to the code. The code is six digits, so use shadcn's `InputOTP`.
Once it's accepted, say that the password is on its way to the same inbox. It's never shown
on the page.

**Say what the limits are before they bite.** None of these can be undone by the recipient:

- A code lasts 5 minutes and allows 3 tries. There are 3 codes in total.
- The password is sent once. If it's lost, the sender has to send everything again.
- Before sending another code, say that it replaces the last one and that only three are
  ever sent. The button is disabled while the request runs.

## When it's refused

- **404, 403, or 400:** show Django's message. It says whether the link was revoked, has
  expired or is locked. A 403 ends the flow, so remove the form instead of inviting another
  try.
- **A 403 here never means "log in".** Don't send a recipient to the login page.
- **No connection or a 500:** keep what was typed and offer another try.

## Showing a message

- Show the content as plain text with `whitespace-pre-wrap`, which keeps its line breaks.
- Empty the password field once the content is open. Nothing needs the password after that.
  A transfer is different, see below.
- Keep the title out of `document.title`, where it would stay in the browser's history.

## Downloading

Opening a transfer gives a list of files. Offer a button for each one, and "Download all"
when there are several.

| Button | Request | Then |
|---|---|---|
| One file | `POST recipients/<id>/files/<file_id>/download/` | one `download_url` |
| Download all | `POST recipients/<id>/files/download/` | a list, with a `download_url` per file |

- **Send the password along with each of these** if the transfer has one. Keep it in the
  page's state while the page is open, and nowhere else: not in browser storage, the address
  or the query cache. After a reload the recipient enters it again.
- **Ask for the URL when the button is clicked,** and don't keep it. It works for 60 seconds.
- **For one file,** go to it with `window.location.assign(url)`. The page stays open.
- **For all files, add a hidden `<iframe>` per URL.** Calling `location.assign` or clicking
  links in a loop cancels all but the last download (checked in Chrome and Edge with 8
  files). Browsers may ask once whether the site may download several files, so say
  beforehand how many are coming.
- **The page can't see whether a download worked.** Say "Download started", not
  "Downloaded", and leave the buttons usable.
- **404 on a file** means that the sender has removed it. Open the transfer again to show
  the current list.
