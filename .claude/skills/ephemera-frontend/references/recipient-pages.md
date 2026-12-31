# Pages for recipients

A recipient opens `/m/<recipient_id>` or `/t/<recipient_id>` from an email. They have no
account, so these pages sit outside the sender layout and never ask who is logged in. The
rules on the Django side are in `ephemera-api-endpoints/references/recipient-access.md`.

## Every recipient needs a password

There's no unprotected message or transfer. The recipient asks for the password on this
page, it's emailed to the address the sender entered, and it's sent **once, ever**. The
password is never shown on the page.

## The steps

| Step | Request | Then |
|---|---|---|
| Load the page | `GET recipients/<id>/` | `{"password_requested": false}`: show "Request the password". `true`: show the password field. Or 404/403 if the link doesn't work. |
| Request the password | `POST recipients/<id>/request-password/` | 200: it's on its way to the same inbox, so show the password field. 403: it was already sent. 503: the email failed, offer another try. |
| Enter the password | `POST recipients/<id>/view/` `{"password"}` | message: `{title, content}`. Transfer: `{expires_at, files}`. 400: wrong or empty password. |
| Transfers: download | `POST recipients/<id>/files/<file_id>/download/` or `files/download/` `{"password"}` | download links, see below |

- **Loading the status is a query.** It has no side effects, so it can run when the page
  opens.
- **Requesting the password, viewing and downloading are mutations.** Viewing a message is
  recorded as a view, and each download URL as a download. A query would repeat by itself
  when the window gets focus or a request fails. Set `gcTime: 0`, so the content doesn't stay
  in memory after the page is left.
- Email scanners open links too, and some run JavaScript. So nothing beyond the status may
  happen without a click. In development React runs effects twice, so an effect that
  requested the password would send two requests.

On the "request the password" step, also offer "I already have my password", which goes
straight to the password field. The status can say `false` while the email is still on its
way, and the recipient may be on another device.

**Say what the limit is before it bites.** The password is sent once. If it's lost, the
sender has to send everything again. Say so next to the button, and disable the button while
the request runs.

## When it's refused

- **404, 403, or 400:** show Django's message. It says whether the link was revoked, has
  expired, or whether the password was already sent. A 403 ends the flow, so remove the form instead of inviting another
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
