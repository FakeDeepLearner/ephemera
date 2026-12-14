# Recipient links, passwords and one-time codes

The user has confirmed who gets in, how the password is issued, and the limits on codes.
The same rules apply to messages and transfers.

`transfers` has all of this, in `helpers.py` and `views/open_transfer.py`. `emailmessages`
has no code steps yet, so copy the approach from there.

## Who gets in

Anyone holding the recipient ID can open the link, without an account. This keeps working
after the sender deletes their account. Every recipient endpoint runs the same checks, so
put them in one helper in `<app>/helpers.py` that returns the recipient or raises
`ApiError`:

1. The recipient exists, looked up by ID only: otherwise 404.
2. Neither the recipient nor its parent is revoked: otherwise 403.
3. The parent hasn't expired (`expires_at <= now` counts as expired): otherwise 403.

Then the password: if `is_password_protected`, opening the link returns 401 and does
nothing else. It reveals only that a password is needed, not even a title or file names.
The content is served by a separate `POST` that carries the password.

**The password comes with every request** that needs it, such as each download. Django
remembers nothing in between, so there is no session or token that could leak or outlive a
revocation.

## What they get

The link in the email opens a React page, which calls these endpoints. So they return JSON,
for example the title and content of a message, with the header
`Cache-Control: no-store, private`. They never return an HTML page. The page shows
Django's error messages as they are, so write them for the recipient.

The existing message views still render `templates/emailmessages/message.html`. They have to
return JSON before the React page can work. Keep recording the `MessageView`.

The email itself has to contain the link, not only the ID. See
[frontend-connection.md](frontend-connection.md).

## Getting the password

A recipient gets the password once, after proving they can read the inbox the sender
addressed. The ID alone isn't proof, because links get forwarded.

| Step | Request | What happens |
|---|---|---|
| 1 | `GET recipients/<id>` | 401, with no side effects. Email scanners and link previews open links too, so a GET must never send a code. |
| 2 | `POST recipients/<id>/request-code/` | Emails a code to `destination_email`. |
| 3 | `POST recipients/<id>/verify-code/` with the code | Correct: creates the password, stores its hash, and emails the password to `destination_email`. |
| 4 | `POST recipients/<id>/view/` with the password | Returns the content as JSON. |

In `emailmessages`, steps 1 and 4 are existing views, and both use the owner-filtered
`get_message_recipient`. Until that helper is fixed, a recipient can get a password but
can't open the message with it. If that's still the case, tell the user the flow won't work
end to end, and ask before changing the helper.

- **Only the stored address is used.** Never accept an email address in the request. Don't
  show the stored one in a response either, because the caller may not be its owner.
- **The password appears only in the email,** never in a response or a log.
- **It's issued once.** When `password_hash` is already set, steps 2 and 3 both return 403.
- **A recipient that isn't password protected** gets a 400 from steps 2 and 3.

### Limits on the code

Anyone with the link can trigger emails and guess codes, so the limits are strict:

- 6 digits, from `secrets`, stored hashed with `make_password`
- valid for 5 minutes
- 3 wrong tries per code, after which that code is dead
- 3 codes per recipient in total, and a new code replaces the previous one

When the third code fails or expires, the recipient is locked out for good with a 403. The
way back in is for the sender to send a new message or transfer, so say that in the error
message. Anyone with a forwarded link can cause this lockout. The user knows that and chose
it, so don't add a way to reset the codes unless they ask.

### Building it

- **Keep the state in the database:** the code's hash, its expiry, the wrong tries so far,
  and the number of codes sent. No cache is configured, and these counts have to hold
  across server processes. For `emailmessages` that's a model change, so it needs a
  migration.
- **Return on a wrong code, don't raise.** Raising `ApiError` rolls back the increased
  count, which would allow unlimited guesses.
- **Lock the recipient row** in both steps with `select_for_update(of=('self',))`.
  Otherwise two requests at once can both pass the "not issued yet" check.
- **Send both emails inside the transaction,** not with `on_commit`. If sending fails, the
  code doesn't count towards the limit, and the password isn't used up.
- **`emailmessages.helpers.issue_recipient_password` already does the last part of step 3:**
  it creates, hashes, saves and emails the password. It raises `ValueError` when the
  password was already issued or the recipient is revoked, so check both first and answer
  with `ApiError`. It works on messages only. Transfers have their own version.
- **Don't use allauth's login codes.** They only work for user accounts.
