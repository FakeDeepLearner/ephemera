# Review and clean-up checklist

Work through every test file in scope with this list. Each item explains why it matters,
so you can judge cases the list doesn't cover.

## Before you change anything

Make an inventory. For each existing test, write down every behaviour it asserts. Many
tests in this suite check several behaviours at once, and each one has to survive the
rewrite. The inventory becomes the "old test → new tests" mapping in your final message.

## Structure

- **The file is in an older layout.** A test file directly in `backend/tests/`, such as
  `test_views.py` or `test_transfers_views.py`, predates the per-app packages. Move its
  tests into `<app>/test_<layer>.py`, as described in SKILL.md.
  - In a clean-up, you can split a test in the same change.
  - Do the move first, then the rewrites, so the diff reads as "moved" plus "changed".
- **A test checks several behaviours.** You can spot one by "and" in its name, several
  setup-act-assert cycles in one body, or state reset halfway through (`revoked = False`
  followed by another check).
  - Split it into one test per behaviour.
  - Variations of one behaviour become `parametrize` cases.
  - This matters because the first failing assert hides every later one: you learn about
    one broken behaviour per run, and the test name doesn't say which one broke.
- **The same setup is repeated inline,** for example a second user or another user's
  message created in several tests. Move it into the app's `conftest.py`, as a fixture such as
  `other_user`.
- **There's a test class.** Use plain functions, as the rest of the suite does.

## Assertions that can't fail, or that lie

- **The name promises something the body doesn't check.** Example: a test named
  `..._uses_default_expiry_...` that always sends `expires_at`, so the default path never
  runs.
  - Rename it to what it does, and add the missing test for the promised behaviour.
  - Report this as a gap that had been hidden.
- **The test is a tautology.** It creates an object with a value and asserts the same
  value back, without any code under test in between. Either point it at real behaviour,
  such as a default, a validation or a computed field, or delete it and say why.
- **A state change is never saved.** A test sets `obj.revoked = False` (or any field)
  halfway through, never calls `save()`, and then checks a different rule. The database
  still has the old value, so the later check is answered by the *earlier* rule and
  passes for the wrong reason.
  - Look for attribute assignments that aren't followed by `save()`.
  - In the rewrite, give each rule its own test.
  - Assert a key phrase of the error message, so a refusal can't come from the wrong
    check.
- **The test calls a different endpoint than its name says.** For example, a "delete
  requires auth" check that sends its DELETE to the list URL never runs the delete view.
  Check that every `reverse(...)` name and HTTP method matches the subject in the test
  name.
- **The status code is loose.** `status_code in (403, 405)` passes for two different
  outcomes, and one of them (405) means the test hit the wrong method or URL. Pin the one
  correct status.
- **Only the status is checked** on a request that changes or returns data. Add
  assertions on the response fields and on the database state after `refresh_from_db()`.
- **A refusal is never shown to have no effect.** A 404 or 403 test should also assert
  that the row didn't change and that no email was sent.
- **A bare `assert serializer.is_valid()`.** Use `assert serializer.is_valid(),
  serializer.errors`, so a failure says why.
- **An output serializer is checked only by spot values.** Assert the exact set of keys,
  so an accidentally exposed field fails the test.

## Setup that is fragile

- **A time is computed at collection time.** `parametrize` arguments built with
  `timezone.now()` are evaluated once, when tests are collected. Pass offsets
  (`timedelta`) instead, and add them to `timezone.now()` inside the test.
- **The test fakes the environment.** `monkeypatch.setenv` or `delenv`, or a fixture
  that wraps them. Every variable the app needs is set wherever tests run, so remove the
  faking and assert against `os.environ[...]` where the value matters. A case that only
  exists with other values is dropped and listed under "Gaps left".
- **A patch the test doesn't need.** Patching `secrets` to know a password: read it from
  the email with `password_in()` instead. Patching `send_mail` to prove nothing was sent:
  assert `mailoutbox == []`. Keep a patch only for the clock, a failure or storage.
- **A view is called through `.cls().<method>()`.** That skips DRF's exception handling
  and authentication. Call through `reverse()` with a client, or call the view function
  with a factory request if the view isn't routed.
- **The patch target is wrong.** Patching `emailmessages.helpers.send_message_link_email`
  doesn't affect a view that did `from ..helpers import send_message_link_email`. Patch
  the view module's name instead.

## Noise

- **Redundant `@pytest.mark.django_db`** on a test in a module that already has
  `pytestmark = pytest.mark.django_db`. Remove the decorator.
- **Fixtures requested and never used**, including `db` when another fixture already
  brings it in. Remove them.
- **Unused imports.** Remove them.
- **Mixed status styles.** Use `rest_framework.status` constants throughout.

## Comments

Every rewritten or new test gets:

- a docstring saying which behaviour it checks and, where it isn't obvious, why it matters
- comments on non-obvious lines, such as patch targets, `refresh_from_db()`,
  `update_fields`, time offsets, zero UUIDs and `type(user)` tricks

Leave alone a test you didn't otherwise touch, unless the user asked for the whole suite.

## Limits

- **Production code stays unchanged.** If a rewritten test exposes a bug, keep the test
  asserting the correct behaviour and report it as an expected failure.
- **`conftest.py`'s `pytest_configure` and `django_db_use_migrations`.** Leave both as
  they are. Mention them if you think they're wrong.
- **Coverage.** The final mapping must account for every behaviour in your inventory:
  kept, moved, split, or deliberately dropped (with the reason, such as a tautology).
