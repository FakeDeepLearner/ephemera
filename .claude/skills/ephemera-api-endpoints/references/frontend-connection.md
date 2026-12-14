# Connecting the frontend

The React app and the API have separate addresses on one domain, such as `app.example.com`
and `api.example.com`, and share a session cookie. In development they're
`http://localhost:5173` and `http://localhost:8000`.

Both have to be subdomains of a domain the user owns. On the free addresses some hosts hand
out, browsers treat each one as a separate site, so login can't work between them. If the
host's domain is listed on publicsuffix.org, it's one of those.

## Settings

These were tried together in Chrome, on two subdomains, with this project's account settings
and user model. Check which of them are already there before adding any.

```python
INSTALLED_APPS = [..., 'corsheaders']   # package django-cors-headers, also in requirements.txt
MIDDLEWARE = ['corsheaders.middleware.CorsMiddleware', ...]   # first in the list

FRONTEND_URL = os.environ.get('FRONTEND_URL', 'http://localhost:5173')

CORS_ALLOWED_ORIGINS = [FRONTEND_URL]
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = [FRONTEND_URL]
# '.example.com' once deployed. Leave it unset on localhost.
CSRF_COOKIE_DOMAIN = os.environ.get('CSRF_COOKIE_DOMAIN') or None

ACCOUNT_USER_MODEL_USERNAME_FIELD = None
HEADLESS_ONLY = True
HEADLESS_FRONTEND_URLS = {
    'account_signup': f'{FRONTEND_URL}/signup',
    'account_confirm_email': f'{FRONTEND_URL}/verify-email/{{key}}',
    'account_reset_password': f'{FRONTEND_URL}/reset-password',
    'account_reset_password_from_key': f'{FRONTEND_URL}/reset-password/{{key}}',
}
```

And in `main/urls.py`: `path('_allauth/', include('allauth.headless.urls'))`.

What breaks without them:

| Missing | What happens |
|---|---|
| `CSRF_COOKIE_DOMAIN` | Every login and every change fails with a 403, but only once deployed. The page can't read a cookie that belongs to `api.` alone. On `localhost` it works anyway, because cookies ignore the port. |
| `ACCOUNT_USER_MODEL_USERNAME_FIELD` | Signup gives a 500. allauth looks for a `username` field, and `User` has none. |
| `HEADLESS_ONLY` and `HEADLESS_FRONTEND_URLS` | Signup and password reset give a 500, because allauth looks for pages that don't exist here. |

- **Share only the CSRF cookie.** Leave `SESSION_COOKIE_DOMAIN` unset, so the session stays
  with the API. Leave `SameSite` at `Lax`: two subdomains of one domain count as one site.
- **Once deployed, both addresses need HTTPS,** with `SESSION_COOKIE_SECURE` and
  `CSRF_COOKIE_SECURE` on, and the API's host in `ALLOWED_HOSTS`.
- **A new package isn't in the running container** until the image is rebuilt. Give the user
  the command: `docker compose build backend`.
- **Django's test client doesn't check CSRF or CORS.** Passing tests say nothing about these
  settings. They have to be tried in a browser.

## Links in emails

A recipient can't do anything with a bare ID, so build the link from `FRONTEND_URL`:

- a message: `f'{FRONTEND_URL}/m/{recipient_id}'`
- a transfer: `f'{FRONTEND_URL}/t/{recipient_id}'`

The bucket's CORS rule for uploads needs the same frontend address.
