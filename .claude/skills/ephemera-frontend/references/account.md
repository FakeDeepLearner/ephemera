# Accounts

Accounts use allauth's headless API, at `/_allauth/browser/v1/`. The backend settings are in
`ephemera-api-endpoints/references/frontend-connection.md`.

Accounts are kept to email and password:
- The address is verified once, with a code emailed at signup.
- A forgotten password is reset through an emailed link.
- There are no social logins and no MFA, so don't build buttons or steps for them.

| Action | Request (after `/_allauth/browser/v1/`) | Body |
|---|---|---|
| Who is logged in | `GET auth/session` | |
| Sign up | `POST auth/signup` | `email`, `password` |
| Log in | `POST auth/login` | `email`, `password` |
| Confirm the address | `POST auth/email/verify` | `key` (the emailed code) |
| Send another code | `POST auth/email/verify/resend` | |
| Log out | `DELETE auth/session` | |
| Ask for a password reset | `POST auth/password/request` | `email` |
| Check a reset link | `GET auth/password/reset`, header `X-Password-Reset-Key: <key>` | |
| Set the new password | `POST auth/password/reset` | `key`, `password` |

## What the answers mean

**A 401 here is a normal answer, not an error.** It means "not logged in yet" and says what
comes next, so pass `accept: [401]` to `api()`:

```json
{"status": 401, "data": {"flows": [{"id": "login"}, {"id": "signup"}, {"id": "verify_email", "is_pending": true}]}, "meta": {"is_authenticated": false}}
```

- **Take the login state from `meta.is_authenticated`** and the next step from the flow with
  `is_pending`. Don't work it out from the status code.
- **`verify_email` is the only pending flow.** It comes after every signup, and after a
  login whose address was never verified. allauth has emailed a code, so show the code step,
  not an error. If anything else is pending, say that this kind of login isn't supported.
- **A verified login goes straight in,** with a 200 and no code step.
- **The code is eight letters, like `BCDF-GHJK`.** Use a plain text field with
  `autoComplete="one-time-code"`.
- **A 409 means the pending step is gone,** for example after too many wrong codes. The
  answer has no message, so write one, such as "That code can't be used any more. Log in
  again to get a new one." Then reload the session query and go to `/login`.
- **Logging out and setting a new password also answer 401** when they worked.
- **A 429 means too many attempts.** It has no message either. `api()` supplies one.
- Wrong input is a 400, and `ApiError.fields` has it under `email`, `password` or `key`. A
  wrong password comes back under `password`.
- **The password rules are Django's:** at least 8 characters, not only digits, not a common
  password, not too close to the email. Show the 400's message as it is.

## Resetting a password

Two pages:
- **`/reset-password` asks for the address.** After `POST auth/password/request`, always show
  the same message, such as "If there's an account for that address, we've emailed a link."
  The answer is the same whether or not the account exists, and the page must not hint
  either way.
- **`/reset-password/:key` is where the emailed link leads.**
  - **On load,** check the key with `GET auth/password/reset` and the `X-Password-Reset-Key`
    header. A 400 means the link is used up, too old or wrong. Say so, link back to
    `/reset-password`, and don't show the form.
  - **On submit,** `POST auth/password/reset` with `key` and `password`. A 400 under `key`
    means the same as above. A 400 under `password` means the rules weren't met, so keep the
    form.
  - **On success,** the answer is a 401 (not logged in). Clear the field, say the password
    was changed, and send the person to `/login`.

A link works once and for 3 days. Keep the key out of anything logged or sent elsewhere,
and out of `document.title`.

## In the app

- **One session query** holds the login state. Every answer above has the same shape, so put
  it in that query's cache. Clear everything else from the cache on login and logout, so one
  person's data never shows for the next.
- **Load the session before any account form.** That first request also sets the CSRF
  cookie, and without it the form is refused.
- **Pages for senders sit under one layout route** that waits for the session and sends
  people who aren't logged in to `/login`, then back to where they were going. Only follow a
  return address that is a path inside the app. The signup, login and reset pages sit
  outside it.
- **Django's own endpoints answer 403, not 401, when nobody is logged in.** When a sender's
  page gets a 403, reload the session query and let the layout route decide. Don't treat a
  403 as "logged out" by itself.
- **Recipient pages never use any of this.** Recipients have no account.
- **Before logging out, `await flushDelayedToggles()`.** A revoke that's still waiting can't
  be sent once the session is gone.

## Check it on two addresses

`localhost` hides the mistake that matters most here. Cookies ignore the port, so the app
can read Django's CSRF cookie even when the setting that shares it is missing. Once
deployed, every login then fails with a 403.

So before calling login finished, either try it in a browser on two subdomains, or tell the
user that this is still unchecked.
