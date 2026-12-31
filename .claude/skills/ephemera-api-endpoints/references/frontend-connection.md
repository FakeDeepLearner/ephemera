# Connecting the frontend

The React app and the API have separate addresses on one domain, such as `app.example.com`
and `api.example.com`, and share a session cookie. In development they're
`http://localhost:5173` and `http://localhost:8000`.

Both have to be subdomains of a domain the user owns. On the free addresses some hosts hand
out, browsers treat each one as a separate site, so login can't work between them. If the
host's domain is listed on publicsuffix.org, it's one of those.

## What's in place

The account settings are in `main/settings.py` under "Authentication". Read them there
before changing anything. The user decided on the simplest setup:

- **Email and password only,** through allauth headless, browser client only, at
  `/_allauth/browser/v1/` (`HEADLESS_ONLY`, `HEADLESS_CLIENTS = ('browser',)`).
- **The address is verified once,** by a code emailed at signup
  (`ACCOUNT_EMAIL_VERIFICATION = 'mandatory'`, by code). It can be sent again twice
  (`ACCOUNT_EMAIL_VERIFICATION_SUPPORTS_RESEND`). Later logins are email and password
  with no code.
- **A forgotten password is reset by email:** a link to `FRONTEND_URL/reset-password/<key>`
  (`HEADLESS_FRONTEND_URLS`), valid for 3 days and once.
- **No social logins and no MFA.** `allauth.socialaccount` and `allauth.mfa` aren't installed.
  Don't add them back, or providers, login codes or passkeys, unless the user asks.
- **The API accepts only the session.** `REST_FRAMEWORK` has `SessionAuthentication` only.
  Don't add Basic or token authentication: Basic would take a password from a header and
  skip verification.
- **CORS and CSRF:**
  - `corsheaders`, with its middleware first
  - `CORS_ALLOWED_ORIGINS = CSRF_TRUSTED_ORIGINS = [FRONTEND_URL]`
  - `CORS_ALLOW_CREDENTIALS`
  - `CORS_ALLOW_HEADERS`, the defaults plus `x-password-reset-key`, which the password reset
    page sends
  - `CSRF_COOKIE_DOMAIN` from the environment

`main/urls.py` routes `_allauth/` (`allauth.headless.urls`), and nothing else of allauth's.

What breaks without them:

| Missing | What happens |
|---|---|
| `CSRF_COOKIE_DOMAIN` | Every login and every change fails with a 403, but only once deployed. The page can't read a cookie that belongs to `api.` alone. On `localhost` it works anyway, because cookies ignore the port. |
| `FRONTEND_URL` in `CSRF_TRUSTED_ORIGINS` | Every login and every change from the React app fails with a 403. |
| `ACCOUNT_USER_MODEL_USERNAME_FIELD = None` | Signup gives a 500. allauth looks for a `username` field, and `User` has none. |
| `HEADLESS_ONLY` and `HEADLESS_FRONTEND_URLS` | Signup and password reset give a 500, because allauth looks for pages that don't exist here. |

- **Share only the CSRF cookie.** Leave `SESSION_COOKIE_DOMAIN` unset, so the session stays
  with the API. Leave `SameSite` at `Lax`: two subdomains of one domain count as one site.
- **Once deployed, both addresses need HTTPS,** and the API's host goes in
  `DJANGO_ALLOWED_HOSTS` (comma-separated).
  - `DEBUG` follows `ENVIRONMENT`: on for `local` and `staging`, off for `production`.
  - `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` are on whenever `DEBUG` is off. A
    deployment with `DEBUG` off over plain HTTP can't keep anyone logged in, because the
    browser never sends those cookies back.
- **A new package isn't in the running container** until the image is rebuilt. Give the user
  the command: `docker compose build backend`.
- **Django's test client doesn't check CSRF or CORS.** Passing tests say nothing about these
  settings. They have to be tried in a browser.

## Links in emails

A recipient can't do anything with a bare ID, so build the link from `FRONTEND_URL`:

- a message: `f'{FRONTEND_URL}/m/{recipient_id}'`
- a transfer: `f'{FRONTEND_URL}/t/{recipient_id}'`

allauth builds its own links (the password reset) from `HEADLESS_FRONTEND_URLS`, which are
also based on `FRONTEND_URL`.

The bucket's CORS rule for uploads needs the same frontend address.
