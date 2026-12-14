# Accounts

Accounts use allauth's headless API, at `/_allauth/browser/v1/`. The flow below was checked
against this project's account settings and user model. The backend has to route that API
first, with the settings in `ephemera-api-endpoints/references/frontend-connection.md`.

| Action | Request (after `/_allauth/browser/v1/`) | Body |
|---|---|---|
| Who is logged in | `GET auth/session` | |
| Sign up | `POST auth/signup` | `email`, `password` |
| Log in | `POST auth/login` | `email`, `password` |
| Confirm the emailed code | `POST auth/code/confirm` | `code` |
| Send another code | `POST auth/code/resend` | |
| Log out | `DELETE auth/session` | |
| Ask for a password reset | `POST auth/password/request` | `email` |
| Set the new password | `POST auth/password/reset` | `key`, `password` |

## What the answers mean

**A 401 here is a normal answer, not an error.** It means "not logged in yet" and says what
comes next, so pass `accept: [401]` to `api()`:

```json
{"status": 401, "data": {"flows": [{"id": "login"}, {"id": "login_by_code", "is_pending": true}]}, "meta": {"is_authenticated": false}}
```

- **Take the login state from `meta.is_authenticated`** and the next step from the flow with
  `is_pending`. Don't work it out from the status code.
- **Every login and every signup stops at `login_by_code`.** The password is right, and
  allauth has emailed a code. Show the code step, not an error.
- **A 409 means the pending login is gone.** That happens after three wrong codes, or when
  someone asks for another code too often. The answer has no message, so write one, such as
  "That code can't be used any more. Log in again to get a new one." Then reload the session
  query and go to `/login`. Do the same after a signup, because the account already exists.
- If another flow is pending, say that this kind of login isn't supported yet.
- **Logging out and setting a new password also answer 401** when they worked. After a
  reset, send the person to the login page.
- **A login code is eight letters, like `ABCD-EFGH`,** not six digits. Use a plain text
  field with `autoComplete="one-time-code"`. The six-digit field is for recipients.
- Wrong input is a 400, and `ApiError.fields` has it under `email`, `password` or `code`. A reset
  link that's used up or too old comes back under `key`, so show that one as a page message.

## In the app

- **One session query** holds the login state. Every answer above has the same shape, so put
  it in that query's cache. Clear everything else from the cache on login and logout, so one
  person's data never shows for the next.
- **Load the session before the login form.** That first request also sets the CSRF cookie,
  and without it the login is refused.
- **Pages for senders sit under one layout route** that waits for the session and sends
  people who aren't logged in to `/login`, then back to where they were going. Only follow a
  return address that is a path inside the app.
- **Django's own endpoints answer 403, not 401, when nobody is logged in.** When a sender's
  page gets a 403, reload the session query and let the layout route decide. Don't treat a
  403 as "logged out" by itself.
- **Recipient pages never use any of this.** Recipients have no account.
- **Before logging out, `await flushDelayedToggles()`.** A revoke that's still waiting can't
  be sent once the session is gone.
- After a reset request, always show the same message, whether or not the account exists.

## Check it on two addresses

`localhost` hides the mistake that matters most here. Cookies ignore the port, so the app
can read Django's CSRF cookie even when the setting that shares it is missing. Once
deployed, every login then fails with a 403.

So before calling login finished, either try it in a browser on two subdomains, or tell the
user that this is still unchecked.
