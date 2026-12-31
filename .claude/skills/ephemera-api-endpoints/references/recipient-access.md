# Recipient links and passwords

The user has confirmed who gets in and how the password is issued. The same rules apply to
messages and transfers, and both apps implement them: `emailmessages/views/view_message.py`
and `transfers/views/open_transfer.py`, with the checks in each app's `helpers.py`.

## Who gets in

Anyone holding the recipient ID can open the link, without an account. This keeps working
after the sender deletes their account. Every recipient endpoint runs the same checks, so
they live in one helper per app (`get_message_recipient`, `get_transfer_recipient`) that
returns the recipient or raises `ApiError`:

1. The recipient exists, looked up by ID only: otherwise 404.
2. Neither the recipient nor its parent is revoked: otherwise 403.
3. The parent hasn't expired (`expires_at <= now` counts as expired): otherwise 403.
4. Transfers only: the transfer has been sent (`sent_at` is set): otherwise 403.

## Every recipient needs a password

There is no option to turn it off; `is_password_protected` no longer exists. The password
is the only way to the content.

| Step | Request | What happens |
|---|---|---|
| 1 | `GET recipients/<id>/` | 200 `{"password_requested": bool}`, and nothing else: no title, no file names. The page uses it to show either "request the password" or the password field. No side effects, because email scanners and link previews open links too. |
| 2 | `POST recipients/<id>/request-password/`, no body | Creates the password, stores only its hash, and emails it to `destination_email`. |
| 3 | `POST recipients/<id>/view/` with `{"password"}` | The content as JSON: `{title, content}` for a message, recording one `MessageView`. `{expires_at, files}` for a transfer. |
| - | Transfers: `POST recipients/<id>/files/<file_id>/download/` and `files/download/` with `{"password"}` | Download links, see [file-storage.md](file-storage.md). |

- **The password is created only when it's requested,** never when the message or transfer
  is created, and never by a GET.
- **It's issued once, ever.** When `password_hash` is already set, step 2 returns 403, and
  the message tells the recipient to ask the sender to send again if it's lost. There is no
  way to reset or resend it. Don't add one unless the user asks.
- **Only the stored address is used.** Never accept an email address in the request. Don't
  show the stored one in a response either, because the caller may not be its owner.
- **The password appears only in the email,** never in a response or a log.
- **The password comes with every request** that shows content or hands out links. Django
  remembers nothing in between, so there is no session or token that could leak or outlive a
  revocation.
- **A missing or empty password is a 400 naming the field** (the serializer requires it).
  A wrong password, or one that wasn't requested yet, is a 400 from the helper.

### Building it

- **Lock the recipient row** in step 2 with `select_for_update(of=('self',))` (the `lock=True`
  option of the lookup helper). Otherwise two requests at once can both pass the "not issued
  yet" check, and the first email would hold a password that no longer works.
- **Send the password email inside the transaction,** not with `on_commit`. If sending fails,
  `issue_recipient_password` turns the `OSError` into `ApiError(503)`, the hash is rolled
  back, and the recipient can ask again.
- **The first email** (sent through `on_commit` when a message is created or a transfer is
  completed) contains the link and says that the password has to be requested on that page.

## What they get

The link in the email opens a React page (`FRONTEND_URL/m/<id>` or `FRONTEND_URL/t/<id>`),
which calls these endpoints. So they return JSON with the header
`Cache-Control: no-store, private`, never an HTML page. The page shows Django's error
messages as they are, so write them for the recipient.

The email itself has to contain the link, not only the ID. See
[frontend-connection.md](frontend-connection.md).
