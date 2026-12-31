---
name: ephemera-backend-tests
description: Write, extend, review and clean up the pytest tests of the Ephemera Django/DRF backend (backend/tests). Use this whenever a task in this repo involves backend tests - writing tests for new or changed views, helpers, serializers or models in emailmessages, transfers, users or any other app; finding what isn't tested and covering it; reviewing or tidying existing tests, conftest.py fixtures or the test file layout; or changing backend code that needs tests to go with it. Use it even when the user only says "cover this", "is this tested?", "add tests", "the tests are a mess" or never says pytest. Tests are written to run in the docker-compose stack; this skill never runs them.
---

# Ephemera backend tests

This skill covers three jobs on `backend/tests/`:

1. **Tests for new or changed code.** These go with a view, helper, serializer or model
   that was just written or changed.
2. **Coverage gaps.** Find behaviour in existing code that no test checks, then cover it.
3. **Review and clean-up.** Fix weak, misleading or badly organised tests without losing
   coverage.

## Write the tests, don't run them

The user runs the suite themselves, inside the docker-compose stack. Don't run it, or any
part of it, in any form:

- no `pytest` or `docker compose run`
- no `manage.py test`
- no `--collect-only`
- no SQLite or native-PostgreSQL fallback

The real database is the compose `postgres` service. Running against anything else gives
misleading results. It can also create databases the user has said they don't want on
this machine.

You can check syntax only, with `python -m py_compile <file>` on each file you touched. The
local Python (3.14) matches the image, and this doesn't import Django or run anything.

At the end, tell the user that the tests were **not run**. Give them the exact commands
(see "Finishing up").

## How the suite runs

Every test has to work in this environment, so it's worth knowing what it is.

- **Where tests run.** They run in the compose `backend` service. The container's
  `/ephemera` is the repo's `backend/`. The config is `backend/pytest.toml`
  (`testpaths = ["tests"]`, `DJANGO_SETTINGS_MODULE = "main.settings"`).
- **Environment variables.** Every variable the app needs is there when tests run. Compose
  loads the repo-root `.env.local` into the container (`ENVIRONMENT=local`, Mailpit, S3),
  and CI writes the same names, with stand-in values, into its own env file in
  `.github/workflows/tests.yml`.
  - **Never set or delete an environment variable in a test.** No `monkeypatch.setenv` or
    `delenv`. Code that reads a variable is tested with the value the environment has.
    When an assertion needs that value, read it with `os.environ[...]`, as
    `tests/transfers/test_helpers.py` does for the storage addresses.
  - A behaviour that only shows with other values, such as another `ENVIRONMENT` or a
    missing variable, isn't tested. List it under "Gaps left" instead of faking the
    environment.
  - When the app starts needing a new variable, the user adds it to `.env.local`, and CI's
    env file gets it with a stand-in value. Say both in the report.
  - Locally, `backend/.env.local` doesn't exist and isn't needed. Don't create it.
  - The email helpers send without a sender, so Django uses `DEFAULT_FROM_EMAIL`. To check
    the sender, set it through the `settings` fixture and compare (see "Patching").
- **Test database.** It's PostgreSQL, created fresh for each run.
  - `conftest.py` overrides `django_db_use_migrations` to return `False`, so tables are
    built straight from the current models and migrations never run. A model change with
    no migration still passes every test, and data migrations are never exercised.
  - When models changed, point the user at `makemigrations --check` (CI runs it).
  - Don't add `--reuse-db`.
- **Email.** `settings.py` builds `MAILERS` from the environment (SMTP to Mailpit in
  compose). Django 6.1's test setup replaces every `MAILERS` alias with the locmem backend,
  so nothing is sent and the `mailoutbox` fixture collects whatever `send_mail` sent.
- **Requests run in a transaction.** `ATOMIC_REQUESTS = True`.
  - When a request goes through the test client, Django wraps the view in its own savepoint.
    When DRF turns an exception such as `ApiError` into a response, it marks that savepoint
    for rollback, and the test's connection is unaffected.
  - When a test **calls a view function directly**, there's no savepoint, so the
    transaction DRF marks for rollback is the test's own. Every query after that fails with
    `TransactionManagementError`.
  - So wrap direct view calls in `transaction.atomic()` (see "Testing views").
- **allauth.** Account tests call its headless API by path (`/_allauth/browser/v1/...`),
  as the frontend does, with the plain `client` fixture and `content_type="application/json"`.
  Its rate limits live in the cache and carry over between tests, so turn them off with
  `settings.ACCOUNT_RATE_LIMITS = False` (see `tests/users/test_auth.py`). Emailed codes and reset
  links are read back out of `mailoutbox`, as the helpers there do.
- **Other services.** Never contact silo/S3 or mailpit from a test. Storage goes through
  the `storage` fixture. Mail never leaves the locmem backend.
- **Dependencies.** Don't add test dependencies such as freezegun or factory-boy without
  asking. A change to `requirements.txt` means rebuilding the image.

## Layout: one package per app under `backend/tests/`

```
backend/tests/
├── __init__.py
├── conftest.py              # fixtures more than one app uses: users and API clients
├── mail.py                  # password_in(): the password out of a sent email
├── emailmessages/
│   ├── __init__.py
│   ├── conftest.py          # message, recipient, recipient_with_password
│   ├── test_models.py
│   ├── test_serializers.py
│   ├── test_helpers.py
│   └── test_views.py
├── transfers/               # the same files; its conftest.py also has `storage`
├── users/                   # test_models.py, test_views.py, test_auth.py (allauth's endpoints)
└── main/                    # test_settings.py
```

- **Packages.** One per app, named after it, each with an `__init__.py`. Without it, the
  `test_views.py` of two apps collide when pytest imports them. A new app gets a new
  package.
- **File names.** `test_<layer>.py`, where the layer is `models`, `serializers`, `helpers`
  or `views`. Add others, such as `admin` or `auth`, when an app grows them.
- **Placement.** A test goes in the file for the code it exercises. A view test belongs in
  `test_views.py` even if it also touches a model.
- **Fixtures.** An app's fixtures go in its package's `conftest.py`. Only fixtures that
  more than one app uses go in `tests/conftest.py`.
- **Helpers that aren't fixtures,** such as `password_in`, go in a module directly in
  `tests/` and are imported as `from tests.mail import password_in`. Don't import from a
  `conftest.py`.

**Files in an older layout.** If a test file sits directly in `backend/tests/`, move its
tests into the packages first, then do the task. The user wants the whole suite in this
layout.

- **Mapping.**
  - `test_<app>_<layer>.py` → `<app>/test_<layer>.py`
  - `test_views.py` → `emailmessages/test_views.py`
  - `test_helpers.py` → `emailmessages/test_helpers.py`
  - `test_serializers_and_models.py` → `emailmessages/test_serializers.py` and
    `emailmessages/test_models.py`. A test whose main subject is the user model goes to
    `users/test_models.py`.
- **Moving.** Use `git mv` when a file maps 1:1, so history follows. Bring the imports a
  moved test needs, move the fixtures only its app uses into that app's `conftest.py`,
  and delete the old file once it's empty. No test should end up in two places.
- **Unless the task is a clean-up, the move is only a move.** Don't rewrite the moved tests
  as you go. That keeps the diff easy to review. Say in your final message that you did it.

## How a test should look

```python
pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "offset",
    [
        pytest.param(timedelta(0), id="expires-exactly-now"),
        pytest.param(timedelta(seconds=-1), id="expired-one-second-ago"),
        pytest.param(timedelta(days=-30), id="expired-long-ago"),
    ],
)
def test_get_message_recipient_refuses_expired_message(user, message, recipient, offset):
    """An expired message is refused with 403, even to its owner.

    The check is `expires_at <= now`, so the boundary itself (expiring this
    instant) counts as expired.
    """
    frozen_now = timezone.now()
    # The offset is applied here instead of in the parametrize list: that list is
    # built once at collection time, so a "now" stored there would be stale.
    message.expires_at = frozen_now + offset
    # Save only the changed column so other fields in the fixture stay as they were.
    message.save(update_fields=["expires_at"])

    # Freeze "now" inside helpers.py only. Without this, the helper's clock has moved on
    # by the time it runs, and the exactly-now case would pass even if the check were `<`.
    with patch("emailmessages.helpers.timezone", autospec=True) as frozen_timezone:
        frozen_timezone.now.return_value = frozen_now
        with pytest.raises(ApiError) as error:
            get_message_recipient(recipient.recipient_id)

    assert error.value.status_code == status.HTTP_403_FORBIDDEN
    # The message text proves the expiry check refused it, not the revoked check.
    assert "expired" in str(error.value.detail)
```

The rules behind it:

- **One behaviour per test.**
  - A behaviour is one rule or outcome of the code: a branch, a `raise`, a default, a side
    effect, a permission check.
  - Name it `test_<subject>_<what happens>`. If the name needs "and", it's two tests.
  - A revoked recipient (403) and someone else's recipient (404) are different behaviours,
    so they get different tests.
- **Every edge case of that behaviour.**
  - When cases share the same setup and the same expected outcome, use `parametrize`, with
    `pytest.param(..., id="...")` so a failure names its case.
  - Work through the list in [references/edge-cases.md](references/edge-cases.md), and keep
    only the cases that apply to this code. Padding with cases that can't fail adds noise.
- **Comments.**
  - Open each test with a docstring saying which behaviour it checks and, where it isn't
    obvious, why it matters.
  - Comment any line whose purpose a reader might miss, for example:
    - why `refresh_from_db()`
    - why the patch target is the view module
    - why a zero UUID
    - why a time offset
  - Don't comment the obvious, and don't use Arrange/Act/Assert labels.
- **Assert outcomes, not only status codes.**
  - Check the response body fields that matter, and the database state through the ORM
    after `refresh_from_db()`.
  - For a refusal, also assert that **nothing changed**: the row is untouched and no email
    went out. Otherwise a view that changes data and then raises would still pass.
- **Precise assertions.**
  - Use exact status codes as `rest_framework.status` constants, never `in (403, 405)`.
  - Write `assert serializer.is_valid(), serializer.errors` so that a failure shows why.
  - To check that a field is rejected, assert the field name is in `serializer.errors` or
    `response.data`.
- **Module conventions.**
  - Use `pytestmark = pytest.mark.django_db` once per module, with no per-test
    `@pytest.mark.django_db` on top of it.
  - Use plain functions, not classes.
  - Don't request `db` in a test that already has it through the marker or a fixture.
- **Time.**
  - Build times from `timezone.now()` inside the test, never at import or collection time.
  - For an exact boundary (`<` against `<=`), freeze the clock by patching the `timezone`
    name in the module under test, as in the example. Don't patch
    `django.utils.timezone.now` globally, because that also changes `auto_now_add`.
  - Don't sleep. To place a row in the past, save it, then set an `auto_now_add` field
    with `save(update_fields=[...])`, because `auto_now_add` ignores values passed to
    `create()`.
- **Prove which check refused.** When several checks give the same status, such as revoked
  and expired both giving 403, also assert a key phrase of the error message. Otherwise
  the test can pass because a different check fired.
- **Database errors.** For a constraint such as `null=False` or `unique`/`OneToOne`,
  wrap the failing statement in `transaction.atomic()` inside
  `pytest.raises(IntegrityError)`. Each test runs inside one transaction, and without the
  savepoint a database error breaks every query that follows in the test.
- **Isolation.** Each test sets up what it needs. Don't depend on test order or on rows
  another test created.

## Fixtures

`backend/tests/conftest.py` has the fixtures every app uses:

| Fixture | Gives you |
|---|---|
| `api_client` | a bare DRF `APIClient` |
| `user` | `owner@example.com` |
| `authenticated_client` | `api_client`, force-authenticated as `user` |
| `unauthenticated_client` | an `APIClient` with no authentication |
| `other_user` | a second account, for ownership tests |
| `other_client` | an `APIClient` logged in as `other_user` |

`emailmessages/conftest.py`:

| Fixture | Gives you |
|---|---|
| `message` | an `EmailMessage` owned by `user` that expires in 1 hour |
| `recipient` | a recipient of `message` who hasn't asked for their password yet |
| `recipient_with_password` | one who has received their password, `correct-password` |

`transfers/conftest.py`:

| Fixture | Gives you |
|---|---|
| `transfer` | a `FileTransfer` owned by `user` that was sent and expires in 1 hour |
| `stored_file`, `pending_file` | a file of `transfer` that was uploaded, and one that wasn't |
| `transfer_recipient` | a recipient of `transfer` who hasn't asked for their password yet |
| `transfer_recipient_with_password` | one who has received their password, `correct-password` |
| `storage` | a stand-in for S3: set `storage.sizes[key]`, read `storage.deleted` and `storage.addresses` (the address each call asked for) |

- **Reuse before adding.**
  - Put a new fixture in the `conftest.py` of the app whose tests use it, next to the
    existing ones and in the same style. Only one that several apps use goes in
    `tests/conftest.py`.
  - Request `db`, and import models **inside the fixture body**, as the existing fixtures
    do.
  - Name the fixture after the thing it returns.
- **The second user.** Other-user (ownership) tests are everywhere. Use `other_user`
  rather than creating `other@example.com` inline over and over.
- **Passwords.** `user` is created with `objects.create(password="secret")`, which stores
  that text unhashed, so a password login can't work. Authenticate with
  `force_authenticate`, which is what the client fixtures do. Use
  `User.objects.create_user(...)` only when the test is about passwords.
- **Signing links needs no fixture.** The real S3 client signs locally from the
  environment's settings, so tests of link contents call the helpers without `storage`.
  Anything that would reach storage itself, such as checking or deleting a file, needs
  `storage`.
- **Leave `pytest_configure` and the `django_db_use_migrations` override alone** unless the
  user asks. Both change how every test in the suite is set up.

## Testing views

- **Call views through their URL names.** Use `reverse("<app>:<url-name>", args=[...])`
  with the client fixtures, and send bodies with `format="json"`. That also proves the
  view is routed.
- **Views with no route.** If a view isn't routed in `urls.py`, call the view function
  with an `APIRequestFactory` request and `force_authenticate`, then assert on the
  `Response`. Tell the user the view has no route.
  - Wrap the call in `with transaction.atomic():`. Because of `ATOMIC_REQUESTS`, a refusal
    would otherwise mark the test's own transaction for rollback (see "How the suite
    runs").
  - Don't use `.cls().get(...)`. It skips DRF's exception handling, so the test no longer
    sees what a client would.
- **`ApiError`.** It becomes a response with its status code and `{"detail": "<message>"}`.
  When the message matters, assert the status and a key phrase of `response.data["detail"]`.
- **What a typical owner endpoint needs**, each as its own behaviour:
  - success: status, response fields and database state
  - unauthenticated: 403
  - another user's object: 404, and nothing changed
  - unknown ID: 404
  - invalid input: 400, with the field named
  - each business rule, such as revoked or expired: 403
- **`AllowAny` endpoints** that recipients open from an emailed link: show that an
  anonymous client gets through, and that the revoked, expiry and password rules still
  hold. The recipient ID alone grants access, so a logged-in user who isn't the sender gets
  through too. The "another user's object: 404" case applies only to owner endpoints.
- **List endpoints.** The response has `count`, `next` and `results`. Show that another
  user's rows are absent and that results are newest first.

[references/examples.md](references/examples.md) has complete examples for each layer:
model, serializer, helper with patching, and view.

## Patching

**Patch as little as possible.** Don't use `monkeypatch` at all. `unittest.mock.patch` is
only for what a test can't control any other way:
- the clock, at an exact boundary (see "Time")
- a failure, such as `send_mail` raising to test the 503
- storage, which no test may contact (the `storage` fixture does it)

Never patch a name a fixture already patches, such as `get_storage_client` under `storage`:
`autospec` refuses to spec a mock. Read what the fixture records instead.

Everything else runs for real:
- **A generated password** is read out of the email with `password_in(mail)` from
  `tests/mail.py`. Don't patch `secrets`. To prove the email holds the working password,
  `check_password(password_in(sent), recipient.password_hash)`.
- **That nothing was sent** is `mailoutbox == []`, not a patched `send_mail`.
- **A setting a test has to vary** goes through pytest-django's `settings` fixture, never
  through the environment. That's how a test proves a value comes from a setting: locally
  `FRONTEND_URL` and `DEFAULT_FROM_EMAIL` are the defaults in settings.py, so a link or
  sender hard-coded to the default would pass against them. Set a value that isn't the
  default, such as `settings.DEFAULT_FROM_EMAIL = "sender@example.com"`, and assert that.

When a patch is needed, patch a name **where it is looked up**, not where it's defined. For example, the create
view does `from ..helpers import send_message_link_email`, so the target is
`emailmessages.views.message_common.send_message_link_email`. Inside `helpers.py`, the
target is `emailmessages.helpers.send_mail`.

Pass `autospec=True` so that a call with the wrong arguments fails.

When the email's content is what you're testing, don't patch. Let the real helper send:

1. If the sender matters, set `settings.DEFAULT_FROM_EMAIL = "sender@example.com"` first
   and assert `sent.from_email == "sender@example.com"`.
2. Assert on `mailoutbox`: the recipient, the subject, and the body containing the ID or
   password.

Emails sent through `transaction.on_commit` don't go out in a normal test, because the
test's transaction never commits. Wrap the request in pytest-django's
`django_capture_on_commit_callbacks` fixture, whether you assert on `mailoutbox` or on a
patched helper:

```python
with django_capture_on_commit_callbacks(execute=True):
    response = authenticated_client.post(url, payload, format="json")
```

Do the same when asserting that a refused request sends nothing. Without it, that test
passes even if the code is wrong.

## The three jobs

### Tests for new or changed code

1. Read the code under test and the code that calls it. List its behaviours:
   - each branch, `raise` and early return
   - defaults
   - side effects, such as emails and rows created
   - the permission class
   - the route
2. Read `conftest.py` and the app's test files, and reuse what's there.
3. Write the tests. For **changed** code, find the tests that pin the old behaviour and
   update them. New tests sitting next to stale ones contradict each other.
4. If a model changed, check that a migration exists. If none does, say so; the tests
   won't catch it.

### Coverage gaps

There's no coverage tool, and the tests aren't run, so find gaps by reading the code:

1. For each module of the app (models, serializers, helpers, views, urls), list the
   behaviours as above.
2. For each behaviour, search `backend/tests/` (Grep for the function, the URL name and the
   field) for a test whose assertion would **fail if that behaviour broke**.
   - A test that only executes the line counts as a gap.
   - So does a test whose name promises something it never asserts.
3. Write down the gap list first. For each gap, give the behaviour, its `file:line` and
   why it matters. Then cover the gaps in this order:
   1. access control and ownership
   2. paths that change data
   3. validation and defaults
   4. read-only formatting
4. Put the gap list in the final message, marking which gaps you covered.

### Review and clean-up

Go through [references/cleanup.md](references/cleanup.md). It's the checklist of problems
to look for, with examples of how to fix each one.

Coverage must not drop. Before you rewrite or delete a test, note every behaviour it
asserted, and afterwards make sure each one is asserted somewhere. In the final message,
map old tests to new ones.

Clean-up changes tests only, never production code.

## When the code looks wrong

Tests describe what the code **should** do, meaning what it clearly intends or what the
user asked for. When the code doesn't do that:

- **Write the test for the correct behaviour.** Don't bend it to match the bug.
- **Don't quietly change production code** unless the task includes changing it.
- **Report it.** List each test you expect to fail, with the code location and the reason.

**Foreign keys: intent the user has confirmed.**

- **Every foreign key is required when the row is created.** That includes
  `associated_user` and each child's link to its parent: recipient → message or transfer,
  view or download → recipient.
  - The database columns allow NULL, so don't test this with `IntegrityError`. Test it
    where creation is validated: `full_clean()` (the fields are `blank=False`, so it
    rejects a missing link), or the serializer or view that creates the row.
- **`associated_user` is `SET_NULL` on purpose.** A message or transfer outlives its
  sender's account, which is the only reason that link can become NULL later.
- **Child links are `CASCADE` on purpose.** Deleting a parent deletes its recipients, and
  their views or downloads, with it. Test that children are removed, not kept.

Bugs that tests in this codebase tend to uncover:

- `validated_data["x"]` used for a field the serializer marks optional, which raises a
  `KeyError` and a 500
- an owner endpoint whose lookup isn't scoped to the owner, or a recipient endpoint whose
  lookup is
- a row changed before a check that then raises
- a toggle that saves every field when it should save one
- a view with no route

## Finishing up

1. Run `python -m py_compile` on every test file you created or changed. This only
   checks syntax.
2. Trace every new or changed test once by hand. Nothing will run before the user does,
   so this is the only check a test gets. For each assertion, find the line of code that
   makes it hold.
   - Pay attention to fixture state, `refresh_from_db()`, the patch target, and what DRF
     returns for the request.
   - If you can't trace an assertion you expect to pass, it's a guess. Fix the test, or
     report it as uncertain.
3. End with a short report:
   - **Files** you created, changed, moved or deleted, with the behaviours each new or
     changed test covers. Keep it to one line per behaviour.
   - **Expected failures**, if any: each test you expect to fail because the code looks
     buggy, with `file:line` and the reason.
   - **Gaps left**, if any, and why they're left.
   - **Not run.** Say plainly that the tests were written but not run, and give the
     commands. They're run from the repo root, and Docker Desktop must be running:

     ```
     docker compose run --rm backend python -m pytest tests/<app>/ -q --tb=short
     docker compose run --rm backend python -m pytest -q --tb=short
     ```

     If models changed, add:

     ```
     docker compose run --rm backend python src/manage.py makemigrations --check --dry-run
     ```
