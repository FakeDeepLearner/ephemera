# Edge cases to work through

For each behaviour, go down this list and keep the cases that apply to the code in front
of you. A case belongs in a test only if a plausible bug would make it fail. Cases that
can't fail are noise.

## Time and expiry

- **Exactly now.** The check `expires_at <= now` treats "now" as expired, and `< now`
  doesn't. Test the boundary the code actually uses.
  - Freeze "now" by patching the `timezone` name in the module under test.
  - Otherwise the clock moves between the setup and the check, and the case can't tell
    `<` from `<=`.
- **Past.** One second ago, and long ago.
- **Future.** One second ahead, and far ahead. When a maximum exists, test exactly at it
  and one second over it.
- **Null.** Test `None` where the field allows it.
- **Rolling windows** such as "Last Hour". Put rows just inside the window, just outside it,
  and exactly on the cutoff (`viewed_at__gte` includes the cutoff).
- **Defaults.** When an input is optional, test the path that omits it. The default is
  computed there, and an optional field read as `validated_data["x"]` raises a `KeyError`
  there.

## Text and email input

- **Missing, `None`, empty string, whitespace only.** A `CharField` strips whitespace by
  default, so `"   "` is blank.
- **Maximum length**, where a `max_length` exists. Test at the limit and one over it.
- **Malformed email**, such as `"not-an-email"` or `"a@"`.
- **Case.** Note how the code treats case: `normalize_email` lowercases only the domain.
- **Unicode** in titles and content, when the value is rendered or emailed.

## Identifiers and ownership

- **The owner's object.** The success case.
- **Another user's object.** Expect 404 rather than 403, so that IDs can't be probed. Also
  check that nothing changed.
- **An unknown but well-formed UUID**, such as `00000000-0000-0000-0000-000000000000`.
- **A malformed ID in the URL.** The `<uuid:...>` converter never matches it, so it's a 404
  from the router. This is worth one test per URL pattern at most.
- **An object whose owner was deleted.** `associated_user` is `SET_NULL`, so check who can
  still reach it.

## State

- **Revoked at each level.** The recipient itself, and its parent message or transfer.
  These are separate cases, because the code checks them separately.
- **Repeated actions.**
  - A toggle applied twice returns to the starting state.
  - A one-shot action applied twice is refused the second time, for example issuing a
    password that has already been issued.
- **Cascades.** Deleting a parent removes or keeps each kind of child, according to its
  `on_delete`.
- **Parent links are required at creation.**
  - A recipient, view, download, message or transfer created without its link should be
    rejected. Test this with `full_clean()` or the creating serializer or view, because
    the database column allows NULL.
  - Afterwards, `associated_user` becomes NULL when the user is deleted (`SET_NULL`). Child
    links cascade: the child is deleted with its parent.

## Collections and lists

- **Zero, one and many.** An empty list in the input should give a 400 when
  `allow_empty=False`.
- **Ordering.** Newest first. Create rows with distinct `created_at` values (set them after
  creation with `update_fields`) so the order is actually tested.
- **Pagination.** Use `page_size=1` to get two pages. Check that `next` is set on page 1 and
  `None` on the last page. Check `max_page_size` capping. The page parameter is
  `page_number`, not `page`.
- **Scoping.** Another user's rows never appear, not even in `count`.

## Permissions

- **Anonymous.** 403 on `IsAuthenticated` views.
- **Authenticated non-owner.** 404 (see above).
- **Staff.** `is_staff=True` doesn't bypass ownership in API views. Test it if the code
  could plausibly special-case staff.
- **`AllowAny` recipient views.** Anonymous access works, but the revoked, expiry and
  password rules still apply.

## Passwords

- **Recipients with no password yet.** `password_hash` is `None`.
- **Bad passwords.** Wrong, empty and missing are distinct inputs. Empty and missing fail
  in the serializer (400) before the check runs.
- **The correct password.** Also check the side effect, such as a view being logged.

## Side effects

- **Counts.** One email per recipient, and one `MessageView` per view.
- **Nothing on failure.** No email sent and no row created when the request is refused or
  invalid.
- **Content.** The email contains the recipient's link or password. Use `mailoutbox`, and
  set `settings.DEFAULT_FROM_EMAIL` to a non-default address when the sender matters. A password is read out with
  `password_in()` from `tests/mail.py`.
- **Response headers** that exist for security, such as `Cache-Control` and
  `Referrer-Policy` on rendered messages.

## Output shape

- **Exact field set.** Assert the exact set of keys an output serializer exposes. A field
  added by accident, such as a hash or an internal flag, then fails the test.
- **Types.** UUIDs come back as strings and datetimes as ISO strings.
