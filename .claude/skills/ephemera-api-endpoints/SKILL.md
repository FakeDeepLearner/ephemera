---
name: ephemera-api-endpoints
description: Add or change REST API endpoints in the Ephemera Django/DRF backend (backend/src) - views, serializers, URL routes, access rules, recipient links, the request-password flow, file upload and download. Use this whenever a task in this repo touches a view, route, serializer or API behaviour in emailmessages, transfers, users or a new app, even if the user never says DRF or endpoint - "build out transfers", "let people download the file", "users should be able to delete X", "hook up the password step", "add stats for transfers", "why does this return a 500". For work that only touches tests, use ephemera-backend-tests instead.
---

# Ephemera API endpoints

`backend/src/emailmessages/` and `backend/src/transfers/` are the finished apps. Read the
`views/`, `serializers.py`, `helpers.py` and `urls.py` of the one closest to your task
first, and make new endpoints look like they belong there. Where the two differ, follow
`transfers`: it was written with the rules below, and `emailmessages` still breaks some of
them. This file covers what you can't safely pick up from the code.

Read these only when the task needs them:

- [references/recipient-access.md](references/recipient-access.md): anything a recipient
  opens from an emailed link, and how they request and use their password
- [references/file-storage.md](references/file-storage.md): uploading or downloading
  transfer files, and deleting transfers
- [references/frontend-connection.md](references/frontend-connection.md): login, signup,
  CORS, cookies, and links in emails. It's also where to look when the browser gets a 403
  that tests don't

## Shape of an endpoint

```python
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def file_transfer_create(request: Request) -> Response:
    user = cast(User, request.user)
    input_serializer = FileTransferCreateSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)
    validated_data = input_serializer.validated_data

    transfer = FileTransfer.objects.create(
        associated_user=user,
        # expires_at is optional, so the key is missing when the client leaves it out.
        expires_at=validated_data.get('expires_at') or timezone.now() + timedelta(hours=24),
    )
    ...
    return Response(FileTransferSerializer(transfer).data, status=status.HTTP_201_CREATED)
```

- **Views** are functions, one per action, in `<app>/views/<topic>.py`, re-exported from
  `<app>/views/__init__.py`.
- **Logic** stays in the view. Move it to `<app>/helpers.py` once two views share it.
  Emails and storage calls always go in `helpers.py`, so tests have one name to patch.
- **Input** goes through a serializer, query parameters included. Field rules such as
  "must be in the future" belong in the serializer, so the client gets a 400 that names
  the field. Read optional fields with `.get()`.
- **Output** goes through a serializer: a `ModelSerializer`, or a frozen dataclass with a
  `DataclassSerializer` for computed data. List the fields by name, and never include
  `password_hash` or the password itself. The frontend checks each response
  against a Zod schema in `frontend/src/features/<app>/schemas.ts`. If you change a
  serializer that has one, update the schema too, or say that it needs updating.
- **Lists** are the owner's rows, newest first, with a `PageNumberPagination` subclass
  using the same settings as `EmailMessagePagination`. Use `prefetch_related` for nested
  children.
- **What messages and transfers share** is in `utils/sent_items.py`: the states and filters of
  the list, sorting, the overview, bulk input, and the activity in the details. The states have
  to match `frontend/src/lib/access/access-state.ts`, so change both together.
- **Bulk endpoints** take `ids`, at most 100. They set the state they are given instead of
  flipping it, and refuse the whole request with a 404 if one item isn't the user's.
- **URLs** put the action in the path: `list/`, `create/`, `<uuid:transfer_id>/revoke/`,
  `recipients/<uuid:recipient_id>/statistics/`. Names are kebab-case, such as
  `file-transfer-list`. A new app needs `app_name` and an `include()` in `main/urls.py`.
- **Revoke** is a `PATCH` with no body that flips `revoked`. Save with
  `update_fields=['revoked']`, so it can't overwrite a password issued at the same moment.

| Result | Response |
|---|---|
| Created | 201 and the object |
| Updated or toggled | 200 and `{"message": "..."}` |
| Deleted | 204, no body |
| Invalid input, missing or wrong password | 400 |
| Not logged in, revoked, expired, or a one-time step already used (such as a password that was already sent) | 403 |
| A one-time email that couldn't be sent (the request is rolled back) | 503 |
| Missing, or not yours | 404 |

Errors are `raise ApiError(message=..., status_code=...)` from `utils`, except where a
write has to survive (see "One request, one transaction").

## Two kinds of access

Decide which kind an endpoint is before writing its lookup. Mixing them up either leaks
private data or locks recipients out.

**Owner endpoints** manage something the user sent: list, create, revoke, delete,
statistics. They use `IsAuthenticated`, and the owner filter goes inside the query. The
user comes from the session that allauth logs in, the only authentication DRF accepts
here. Accounts themselves (signup, login, password reset) are allauth's, not views of
ours: see [references/frontend-connection.md](references/frontend-connection.md).

```python
try:
    recipient = FileTransferRecipient.objects.select_related('associated_transfer').get(
        pk=recipient_id, associated_transfer__associated_user=user)
except FileTransferRecipient.DoesNotExist:
    raise ApiError(
        message='This recipient either does not exist or does not belong to you.',
        status_code=status.HTTP_404_NOT_FOUND)
```

Missing and not-yours share one 404 and one message. A separate 403 would confirm that a
guessed ID is real.

**Recipient endpoints** are opened from an emailed link: open the link, request the
password, view, download. They use `AllowAny`. Recipients have no account, so the ID alone
identifies them. Look up by ID only and never use `request.user`. Then check revoked (the
recipient and its parent), expired, and password, in that order. The lookup helpers
`get_message_recipient` and `get_transfer_recipient` do all but the password.

## One request, one transaction

`ATOMIC_REQUESTS` is on, so the whole view is one transaction. That has consequences that
are easy to miss:

- **Raising `ApiError` rolls back everything the request wrote,** even inside a finished
  `transaction.atomic()` block. To refuse a request *and* keep a write, such as a count
  of wrong attempts, return the response instead:
  `return Response({'detail': '...'}, status=status.HTTP_400_BAD_REQUEST)`.
- **Announce new data with `transaction.on_commit(..., robust=True)`,** one call per
  recipient. A failed request then emails nobody, and one bad address doesn't stop the
  rest. Bind the loop variable with `functools.partial`. `robust` logs a failure instead of
  raising it, so a broken mail setup shows up only in the logs.
- **Send a one-time secret inside the transaction instead.** If that email fails, the
  rollback gives the recipient their one chance back.
- **Lock a row before a check-then-write that must happen only once.** Parent links are
  nullable, so Postgres rejects a plain `select_for_update()` combined with
  `select_related()`. Use `select_for_update(of=('self',))`.

## Email

App code never chooses a mail server or a sender. It calls `send_mail()` from a helper in
`helpers.py`, with `from_email=None`, so Django uses `DEFAULT_FROM_EMAIL`. `MAILERS` in
settings.py is built by `mail_settings(ENVIRONMENT)`, and is the only place that knows
where mail goes:

| `ENVIRONMENT` | Where mail goes | Variables |
|---|---|---|
| `local`, in compose | SMTP to Mailpit. Inbox at http://localhost:8025 | `EMAIL_HOST=mailpit`, `EMAIL_PORT=1025` in `.env.local` |
| `local`, outside compose | the console | none |
| `staging`, `production` | Resend's API, through anymail | `RESEND_API_KEY`, `DEFAULT_FROM_EMAIL` (on a domain verified with Resend) |

- **Staging and production never use SMTP, and local never uses Resend,** whatever else is
  set. Settings refuse to load in staging or production without `RESEND_API_KEY` or
  `DEFAULT_FROM_EMAIL`, and refuse any other `ENVIRONMENT` value.
- **Don't add a fallback that prints mail when deployed.** It would put recipients'
  passwords in the logs.
- **Sending failures are `OSError`s with either backend.** That's what
  `issue_recipient_password` turns into a 503. anymail's API errors come from
  `requests.HTTPError`, which is one.

## Model changes

Read the real field names before writing queries. `transfers` mirrors `emailmessages`, but
not exactly.

Every foreign key is required when a row is created, even though the columns allow NULL.

After changing a model, create the migration for that app only, from the repo root:

```
docker compose run --rm backend python src/manage.py makemigrations <app>
```

Read the generated file and mention it in your report. Don't run `migrate`; the user
applies migrations. If Docker isn't running, give the user the command instead. When you
first work on an app that has no migration at all, create it the same way, because its
tables don't exist yet.

## Existing bugs: report, don't fix

When you come across a bug in existing code, keep it out of your new code, leave the old
code alone, and report it with its `file:line`. Check that it's still there first, since
the user fixes these over time. If your task can't work until the bug is fixed, say so and
ask before changing it.

## Finishing up

1. Check that every new view is exported, routed, and included in `main/urls.py`.
2. If the endpoint sends email, check that it goes through a helper in `helpers.py` that
   calls `send_mail(..., from_email=None)` (see "Email").
3. Use the `ephemera-backend-tests` skill to write the tests. The endpoint and its tests
   ship together. Tell it which endpoints are for owners and which are for recipients.
4. Apart from `makemigrations`, run nothing but `python -m py_compile` on the files you
   changed. The user runs the suite.
5. Report briefly:
   - each endpoint: method, path, who can call it, and what it returns
   - migrations to apply, and new settings or environment variables
   - existing bugs you found
   - what wasn't run, with the commands
