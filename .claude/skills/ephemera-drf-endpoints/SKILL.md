---
name: ephemera-drf-endpoints
description: How to add or change REST API endpoints in the Ephemera Django backend (backend/src) - function-based DRF views, input and output serializers, owner-scoped lookups, ApiError responses, URL registration, and the pytest tests that go with them. Use this whenever the task touches an endpoint, view, route, serializer or API in emailmessages, transfers, users or any other Ephemera app - "build out transfers", "let users revoke/delete/list/update X", "expose X over the API", "add a stats endpoint" - even if the user never says DRF or endpoint. In this repo it takes precedence over the generic django and pytest skills wherever they disagree.
---

# Ephemera DRF endpoints

Ephemera's API is built with Django REST Framework. `emailmessages` is the reference
app: every new endpoint should look like it belongs there, because the frontend, the
tests and the next person to touch the code all rely on the same shapes (error format,
pagination keys, URL names, ownership rules).

Read `backend/src/emailmessages/` (views/, serializers.py, helpers.py, urls.py) before
writing a new endpoint. This skill explains the patterns in it and which parts of it
not to copy.

## How this fits with the django and pytest skills

The generic `django` and `pytest` skills also apply here, except on these points, where
this repo does it differently:

- **Business logic lives in views and `<app>/helpers.py`, not `services.py`.** Keep a
  view's own logic in the view. Move code to `helpers.py` when more than one view needs
  it (lookups with business rules, email sending, rendering).
- **API tests use DRF's `APIClient`** via the fixtures in `backend/tests/conftest.py`
  (`authenticated_client`, `unauthenticated_client`), not Django's `client` /
  `client_with_user`.
- **Email helpers are patched with `unittest.mock.patch`** in tests. There is no mock
  email client in this repo.

## Where things go

| What | Where |
|---|---|
| Views | `<app>/views/<topic>.py`, re-exported by `from .<topic> import *` in `<app>/views/__init__.py` |
| Serializers (input, output, dataclass responses) | `<app>/serializers.py` |
| Shared logic and side effects (lookups with rules, emails, rendering) | `<app>/helpers.py` |
| URL patterns | `<app>/urls.py` with `app_name = '<app>'`, included from `main/urls.py` as `api/<kebab-app-name>/` |
| Tests | `backend/tests/test_*.py`; shared fixtures in `backend/tests/conftest.py` |

`urls.py` does `from .views import *`, so a view that isn't re-exported from
`views/__init__.py` can't be routed. When an app still has a placeholder `views.py`
(`transfers` and `users` do), replace it with a `views/` package. Don't keep both,
because the package silently shadows the module.

## The shape of a view

```python
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def email_message_create(request: Request) -> Response:
    user = cast(User, request.user)
    input_serializer = EmailMessageCreateSerializer(data=request.data)
    input_serializer.is_valid(raise_exception=True)
    validated_data = input_serializer.validated_data

    with transaction.atomic():
        message = EmailMessage.objects.create(
            associated_user=user,
            title=validated_data['title'],
            content=validated_data['content'],
            expires_at=validated_data.get('expires_at') or timezone.now() + timedelta(hours=24),
        )
        recipients = EmailMessageRecipient.objects.bulk_create([...])

    # Side effects only after the transaction has committed.
    for recipient in recipients:
        send_recipient_id_email(recipient.destination_email, recipient.recipient_id)

    return Response(EmailMessageSerializer(message).data, status=status.HTTP_201_CREATED)
```

Each part is there for a reason:

- **Function-based views** with `@api_view([...])` and an explicit
  `@permission_classes([...])` on every view, even when it matches the default, so the
  access rule is visible where the view is defined. Use `IsAuthenticated` for anything a
  sender does with their own data. `AllowAny` is only for endpoints a recipient opens
  from an emailed link, and those enforce access through the recipient ID plus the
  revoked and expiry checks (see `get_message_recipient`).
- **`user = cast(User, request.user)`** so the type checker knows it is the custom
  `users.models.User`.
- **Input goes through a serializer**: `request.data` for bodies, `request.query_params`
  for GET filters. `is_valid(raise_exception=True)` makes DRF return a 400 with field
  errors, so the view never formats validation errors itself. Read only from
  `validated_data`. **Optional fields (`required=False`) are absent from
  `validated_data` when not sent, so use `.get()`** for them. `validated_data['x']` on
  an optional field is a `KeyError` (a 500) the first time a client leaves it out.
- **Field-level rules go in the serializer** (`validate_<field>` or `validate`), not the
  view. Examples: "expires_at must be in the future", "timespan must be one of ...".
  They then come back as a normal 400 with the field name attached.
- **Output**: a `ModelSerializer` when returning model data. When the response is
  computed (counts, aggregates, mixed sources), define a `@dataclass(frozen=True)` and a
  `DataclassSerializer` for it, as `MessageUsageResponse` does. Don't return
  hand-built dicts of model data.
- **Status codes** come from `rest_framework.status`:
  - `201` plus the serialized object for creates
  - `200` plus the serialized object, or `{"message": "..."}`, for updates and toggles
  - `204` with no body for deletes: `Response(status=status.HTTP_204_NO_CONTENT)`.
    HTTP drops a 204's body anyway.
- **Annotate the return type** as `-> Response`, or `-> Response | HttpResponse` for
  views that render HTML.

### Lists

Paginate every list. Give each resource its own `PageNumberPagination` subclass with the
repo's query parameter names, so the frontend can page every list the same way:

```python
class FileTransferPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    page_query_param = 'page_number'
    max_page_size = 100
```

Filter by owner, order with `-created_at` first, then
`paginator.paginate_queryset(qs, request)` and
`paginator.get_paginated_response(serializer.data)`.

### Query efficiency

Use `select_related` for forward FKs you read (a recipient's `associated_message`) and
`prefetch_related` for reverse relations you serialize (a message's `recipients`).
Nested serializers without them turn a list page into N+1 queries.

## Ownership and errors

This is the part that matters most. Ephemera holds private messages and files, and the
IDs travel in emails. Getting ownership wrong leaks data.

**Scope the lookup by owner inside the query.** Don't fetch first and compare after:

```python
try:
    recipient = EmailMessageRecipient.objects.select_related('associated_message').get(
        recipient_id=recipient_id,
        associated_message__associated_user=user,   # child rows: filter through the parent
    )
except EmailMessageRecipient.DoesNotExist:
    raise ApiError(
        message='This message recipient either does not exist or '
                'belongs to a message that has not been created by you.',
        status_code=status.HTTP_404_NOT_FOUND,
    )
```

- **Not found and not yours are the same 404 with the same message.** A 403 for
  "exists but isn't yours" would let someone confirm that a guessed or leaked ID is
  real. Keep the "either does not exist or ..." wording.
- **Signal every failure by raising `utils.ApiError(message, status_code)`.**
  DRF's exception handler turns it into `{"detail": "..."}` with that status, the same
  shape as DRF's own errors. Don't build error `Response`s by hand.
- Status codes already in use for business rules:
  - `404`: missing or not owned
  - `403`: revoked or expired
  - `401`: password required
  - `400`: wrong password or invalid input

  Reuse them so the frontend can handle them uniformly.
- **When two or more views need the same lookup plus rules, put it in `helpers.py`**
  as a function that returns the object or raises `ApiError`. `get_message_recipient`
  (owner scope, then revoked, then expired) is the model to follow.

## Writes and side effects

- When one request writes several rows, wrap the writes in `transaction.atomic()`. Use
  `bulk_create` for child rows.
- **Send emails and make other external calls after the atomic block**, through a
  `send_*` function in `helpers.py`. If the transaction rolls back, nobody gets an email
  for data that doesn't exist. It also gives tests one function to patch.
- Revoke endpoints are `PATCH` and toggle: `obj.revoked = not obj.revoked`. Save
  changed fields with `save(update_fields=[...])`.
- Compute defaults in the view from `validated_data.get(...)`. For example, expiry
  defaults to 24 hours from now.

## URLs

```python
app_name = 'emailmessages'

urlpatterns = [
    path('list/', email_message_list, name='email-message-list'),
    path('recipients/<uuid:recipient_id>/revoke/', email_recipient_revoke, name='email-recipient-revoke'),
]
```

- Every primary key is a UUID, so use the `<uuid:...>` converter and name the
  parameter after the model's pk field.
- Path segments: the resource as a plural noun, then the ID, then an action verb, with
  a trailing slash.
- URL names are kebab-case: `<domain>-<resource>-<action>`, e.g.
  `email-recipient-revoke`. For transfers, something like `file-transfer-list` or
  `file-recipient-revoke`.
- **Route every view you write, and check `urls.py` before you finish.** A new app's
  `urls.py` also needs an `include()` in `main/urls.py`.

## Known problems in the existing code: don't copy these

`emailmessages` is the template, but it has some mistakes. Leave them out of new
code, and mention them to the user if you're working nearby. Don't fix them unasked
unless the task requires it.

- `email_message_create` reads `validated_data['expires_at']` although the field is
  optional, so a request without `expires_at` gets a 500. Use `.get()`.
- `email_message_delete` and `email_message_recipient_delete` aren't in
  `emailmessages/urls.py`. They're only reachable from tests that call them directly.
- The delete views send a body with a 204.
- `email_recipient_usage_statistics` uses `prefetch_related` for a forward FK, where
  `select_related` belongs.
- `transfers` models mirror `emailmessages`, but the names don't match one for one:
  - `FileTransferRecipient`'s primary key is `file_id`.
  - Its FK to the transfer is `associated_message`.
  - `FileTransfer.associated_user` uses `related_name='emails'`, the same as
    `EmailMessage.associated_user`. Django rejects that clash (fields.E304), and CI
    runs `manage.py check --fail-level WARNING`, so any transfers work fails CI until
    it's renamed (e.g. `file_transfers`), which needs a migration. Raise it with the
    user.
  - Read `transfers/models.py` for the real field names before writing queries.

If you add or change a model, run `makemigrations`. CI fails when a migration is
missing.

## Tests

Every endpoint gets tests in `backend/tests/`. Each endpoint needs at least:

1. **Happy path.** Assert the status, the key response fields, and the resulting
   database state through the ORM.
2. **Unauthenticated → 403.** DRF returns 403, not 401, here. Skip this for `AllowAny`
   endpoints.
3. **Another user's object → 404.** This is the ownership test. Never skip it.
4. **Invalid input → 400**, if the endpoint takes input.
5. **Each business rule** (revoked or expired → 403, and so on) that the endpoint
   enforces.

Read `references/testing.md` for the fixtures, the patching and the test patterns that
go with each of these. The suite needs PostgreSQL: `DATABASE_URL` in
`backend/.env.local` points at the docker-compose `postgres` service. If the database
isn't reachable, tell the user the tests weren't run. Don't report them as passing. At
minimum, check that the new modules import cleanly.

## Before you finish

- [ ] Every new view has `@api_view`, `@permission_classes`, and a return annotation
- [ ] Every lookup of user-owned data filters by owner in the query; a miss raises a 404 `ApiError` with the "either does not exist or ..." wording
- [ ] Optional serializer fields are read with `.get()`
- [ ] Emails and external calls happen after `transaction.atomic()` blocks, via helpers
- [ ] The view is exported from `views/__init__.py` and routed in `urls.py` (and the app is included in `main/urls.py`)
- [ ] Tests cover happy path, unauthenticated, other user's object → 404, invalid input, and business rules
- [ ] Model changes have a migration
