# Testing Ephemera endpoints

How endpoint tests are written in `backend/tests/`. The generic `pytest` skill still
applies (AAA layout, parametrize, fixture placement). This file covers what is
specific to this repo.

## Fixtures that already exist (`backend/tests/conftest.py`)

| Fixture | Gives you |
|---|---|
| `api_client` | a bare DRF `APIClient` |
| `user` | the owner, `owner@example.com` |
| `authenticated_client` | `api_client` force-authenticated as `user` |
| `unauthenticated_client` | an `APIClient` with authentication cleared |
| `message` | an `EmailMessage` owned by `user`, expiring in 1 hour |
| `recipient` | an unprotected `EmailMessageRecipient` of `message` |
| `protected_recipient` | a password-protected recipient whose password is `correct-password` |

Reuse these before writing new ones. When a new model needs a fixture, such as a
`FileTransfer` or a `FileTransferRecipient`, add it to `conftest.py`, next to the
existing ones and in the same style. Don't add it to the test file: other test files
will need it too. Import models inside the fixture body, as the existing fixtures do.
`conftest.py` is loaded before Django is set up.

```python
@pytest.fixture
def transfer(db, user):
    from datetime import timedelta

    from django.utils import timezone
    from transfers.models import FileTransfer

    return FileTransfer.objects.create(
        associated_user=user,
        expires_at=timezone.now() + timedelta(hours=1),
    )
```

For the ownership test you need a second user. If more than one test needs it, add an
`other_user` fixture to `conftest.py`. Otherwise create it inline, as the existing
tests do: `type(user).objects.create(email="other@example.com", password="secret")`.

## Module setup

```python
import pytest
from django.urls import reverse
from rest_framework import status

pytestmark = pytest.mark.django_db
```

Call endpoints through their URL names (`reverse("<app>:<name>", args=[...])`). That
way the test also proves the view is routed. Send bodies with `format="json"`.
Use `rest_framework.status` constants or plain integers. The existing tests mix both,
so either is fine.

## The five tests every endpoint needs

```python
def test_recipient_revoke_toggles_revoked(authenticated_client, recipient):
    url = reverse("emailmessages:email-recipient-revoke", args=[recipient.recipient_id])

    response = authenticated_client.patch(url)

    assert response.status_code == status.HTTP_200_OK
    recipient.refresh_from_db()
    assert recipient.revoked is True


def test_recipient_revoke_requires_authentication(unauthenticated_client, recipient):
    url = reverse("emailmessages:email-recipient-revoke", args=[recipient.recipient_id])

    response = unauthenticated_client.patch(url)

    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_recipient_revoke_hides_other_users_recipients(api_client, user, recipient):
    other_user = type(user).objects.create(email="other@example.com", password="secret")
    api_client.force_authenticate(user=other_user)
    url = reverse("emailmessages:email-recipient-revoke", args=[recipient.recipient_id])

    response = api_client.patch(url)

    assert response.status_code == status.HTTP_404_NOT_FOUND
    recipient.refresh_from_db()
    assert recipient.revoked is False      # and nothing changed
```

What the remaining tests check:

- **Invalid input → 400.** Post a body that fails validation, such as an empty
  required field, a bad choice, or a date in the past. Assert 400. Where the field
  matters, also assert that the field name is in `response.data`.
- **Business rules.** Put the fixture into the state the rule forbids (revoked, or
  `expires_at` in the past), then assert the status the rule maps to. Save only the
  field you changed, with `save(update_fields=[...])`.
- **Unknown ID.** A random UUID such as `00000000-0000-0000-0000-000000000000` should
  get the same 404 as another user's object. One test can cover both.

The ownership test also asserts that **nothing changed**. A view that mutates the row
first and then raises would otherwise pass.

## Lists and pagination

Create an object for another user and assert it is missing:
`response.data["count"]` counts only the owner's rows, and `response.data["results"]`
is newest first. To test page size, pass `?page_size=1` and check that
`len(results) == 1` and that `next` is set.

## Patching email and other side effects

The helpers in `helpers.py` send real mail through `send_mail` and read
`os.environ['EMAIL_HOST_USER']`, so tests patch them. Patch the name **where the view
looks it up**, which is the view module, not `helpers`:

```python
from unittest.mock import patch

@patch("emailmessages.views.message_common.send_recipient_id_email")
def test_create_emails_each_recipient(send_email, authenticated_client):
    response = authenticated_client.post(
        reverse("emailmessages:email-message-create"),
        {"title": "T", "content": "C",
         "recipients": [{"destination_email": "a@example.com", "is_password_protected": False}]},
        format="json",
    )

    assert response.status_code == status.HTTP_201_CREATED
    send_email.assert_called_once()
```

That example leaves out the optional `expires_at`, which exercises the default-expiry
path. Write at least one create test that omits each optional field. The existing
create test always sends `expires_at`, which is why it never caught the `KeyError`
on that path.

## Running

From `backend/`: `python -m pytest`, or `python -m pytest tests/test_x.py -x` while
iterating. The run needs the PostgreSQL that `DATABASE_URL` in `.env.local` points to
(the docker-compose `postgres` service). If it can't connect (`failed to resolve host
'postgres'`), the database isn't up. Say that the tests were written but not run.
Don't present them as passing.
