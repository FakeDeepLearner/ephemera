# Examples by layer

These examples use `emailmessages`, because it's the finished app. The same shapes apply
to `transfers`, `users` and any app added later. Each file starts with its imports and
`pytestmark = pytest.mark.django_db`. The blocks below leave the imports out unless they
matter.

## Contents

- [A fixture in conftest.py](#a-fixture-in-conftestpy)
- [Models](#models)
- [Serializers](#serializers)
- [Helpers: email through mailoutbox](#helpers-email-through-mailoutbox)
- [Helpers: patching a dependency](#helpers-patching-a-dependency)
- [Views](#views)
- [A view with no route](#a-view-with-no-route)
- [A required parent link](#a-required-parent-link)

## A fixture in conftest.py

```python
@pytest.fixture
def other_user(db):
    """A second account, for proving that one user can't reach another's data."""
    from users.models import User

    return User.objects.create(email="other@example.com", password="secret")
```

Models are imported inside the body, as in the existing fixtures. It's added once, and not
created inline in every ownership test. Every app's ownership tests use it, so it's in
`tests/conftest.py`. A fixture only one app uses goes in that app's `conftest.py`.

## Models

```python
def test_deleting_owner_keeps_their_messages(user, message):
    """Deleting a user keeps their messages (SET_NULL), so recipients holding a link
    can still open them until they expire."""
    user.delete()

    message.refresh_from_db()
    assert message.associated_user is None


@pytest.mark.parametrize(
    "child_factory",
    [
        pytest.param(lambda recipient: recipient, id="recipient"),
        pytest.param(
            lambda recipient: MessageView.objects.create(recipient=recipient),
            id="view-log",
        ),
    ],
)
def test_deleting_message_cascades_to_children(message, recipient, child_factory):
    """Deleting a message removes everything hanging off it. A recipient or view log
    left behind would point at a message that no longer exists."""
    child = child_factory(recipient)

    message.delete()

    # `type(child)` is the child's model class, so one query checks either kind of child.
    assert not type(child).objects.filter(pk=child.pk).exists()
```

## Serializers

```python
VALID_MESSAGE = {
    "title": "Title",
    "content": "Content",
    "recipients": [{"destination_email": "a@example.com"}],
}


@pytest.mark.parametrize(
    "field, bad_value",
    [
        pytest.param("title", "", id="blank-title"),
        pytest.param("title", "   ", id="whitespace-title"),  # CharField trims, then sees blank
        pytest.param("content", None, id="null-content"),
        pytest.param("recipients", [], id="no-recipients"),
        pytest.param("recipients", [{"destination_email": "nope"}], id="malformed-recipient-email"),
    ],
)
def test_message_create_serializer_rejects_invalid_field(field, bad_value):
    """Each required field rejects values that would create an unusable message,
    and the error names the field so the frontend can show it in the right place."""
    # Copy the valid payload and break exactly one field, so any error comes from it.
    data = {**VALID_MESSAGE, field: bad_value}

    serializer = EmailMessageCreateSerializer(data=data)

    assert not serializer.is_valid()
    assert field in serializer.errors


def test_message_serializer_exposes_exactly_the_public_fields(message, recipient):
    """The list endpoint returns this shape. Pinning the exact key set means a field
    added by accident, such as an internal flag, fails here."""
    data = EmailMessageSerializer(message).data

    assert set(data) == {"message_id", "title", "created_at", "recipients", "revoked"}
```

## Helpers: email through mailoutbox

Let the real helper send when the email's content is what you're testing.

```python
def test_send_message_link_email_sends_the_link_to_the_recipient(
    recipient, mailoutbox, settings
):
    """The recipient learns their link only from this email, so it must reach them
    and contain the link with their own ID."""
    # Neither is the default, so the test shows that the link follows FRONTEND_URL and the
    # sender follows DEFAULT_FROM_EMAIL.
    settings.FRONTEND_URL = "https://ephemera.example.com"
    settings.DEFAULT_FROM_EMAIL = "sender@example.com"

    send_message_link_email(recipient.destination_email, recipient.recipient_id)

    # pytest-django swaps in the locmem backend, so "sent" mail lands in mailoutbox.
    assert len(mailoutbox) == 1
    sent = mailoutbox[0]
    assert sent.to == [recipient.destination_email]
    # The helper sends without a sender, so Django uses DEFAULT_FROM_EMAIL.
    assert sent.from_email == "sender@example.com"
    assert f"https://ephemera.example.com/m/{recipient.recipient_id}" in sent.body
```

## Helpers: patching a dependency

Patch only what the test can't control any other way: here, a mail server that fails. A
generated password is read out of the email instead (`password_in()` from `tests/mail.py`),
and "nothing was sent" is `mailoutbox == []`.

```python
@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(ConnectionRefusedError(), id="server-unreachable"),
        pytest.param(smtplib.SMTPException("refused"), id="smtp-error"),
    ],
)
def test_issue_recipient_password_reports_a_failed_email(recipient, failure):
    """An ApiError rolls the request back, so the recipient can ask again. Any other
    exception would be a 500 with no explanation. The view tests show the rollback."""
    # Patch send_mail where helpers.py looks it up.
    with patch("emailmessages.helpers.send_mail", autospec=True, side_effect=failure):
        with pytest.raises(ApiError) as error:
            issue_recipient_password(recipient)

    assert error.value.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert "could not be sent" in str(error.value.detail)
```

## Views

```python
def test_message_revoke_toggles_owned_message(authenticated_client, message):
    """The owner can revoke a message. Calling the endpoint again restores it, which is
    how the frontend's single revoke/unrevoke button works."""
    url = reverse("emailmessages:email-message-revoke", args=[message.message_id])

    first = authenticated_client.patch(url)
    message.refresh_from_db()
    revoked_after_first = message.revoked
    second = authenticated_client.patch(url)
    message.refresh_from_db()

    assert first.status_code == status.HTTP_200_OK
    assert second.status_code == status.HTTP_200_OK
    assert revoked_after_first is True
    assert message.revoked is False


def test_message_revoke_requires_authentication(unauthenticated_client, message):
    """Anonymous callers are refused before any lookup happens."""
    url = reverse("emailmessages:email-message-revoke", args=[message.message_id])

    response = unauthenticated_client.patch(url)

    assert response.status_code == status.HTTP_403_FORBIDDEN
    message.refresh_from_db()
    assert message.revoked is False


@pytest.mark.parametrize(
    "use_other_users_message",
    [
        pytest.param(True, id="other-users-message"),
        pytest.param(False, id="unknown-id"),
    ],
)
def test_message_revoke_hides_messages_the_caller_does_not_own(
    authenticated_client, other_user, use_other_users_message
):
    """Someone else's message and a nonexistent one get the same 404, so the endpoint
    can't be used to discover which IDs exist."""
    other_message = EmailMessage.objects.create(
        associated_user=other_user,
        title="Not yours",
        content="Body",
        expires_at=timezone.now() + timedelta(hours=1),
    )
    # The all-zero UUID is well formed (so the <uuid:> route matches) but never generated.
    target_id = other_message.message_id if use_other_users_message else uuid.UUID(int=0)

    response = authenticated_client.patch(
        reverse("emailmessages:email-message-revoke", args=[target_id])
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND
    other_message.refresh_from_db()
    assert other_message.revoked is False  # refused, and nothing changed on the way


@patch("emailmessages.views.message_common.send_message_link_email", autospec=True)
def test_message_create_emails_each_recipient_their_link(
    send_email, authenticated_client, django_capture_on_commit_callbacks
):
    """Every recipient gets exactly one email with their own link. The patch target is the
    view module, because that's where the view looks the helper up."""
    # The emails wait for the commit, which never happens inside a test on its own.
    with django_capture_on_commit_callbacks(execute=True):
        response = authenticated_client.post(
            reverse("emailmessages:email-message-create"),
            {
                "title": "T",
                "content": "C",
                "expires_at": (timezone.now() + timedelta(hours=2)).isoformat(),
                "recipients": [
                    {"destination_email": "one@example.com"},
                    {"destination_email": "two@example.com"},
                ],
            },
            format="json",
        )

    assert response.status_code == status.HTTP_201_CREATED
    sent_to = {call.args[0] for call in send_email.call_args_list}
    assert sent_to == {"one@example.com", "two@example.com"}
```

## A view with no route

When a view exists but `urls.py` doesn't route it, test the view function directly and
tell the user it isn't routed. (The delete views below have routes by now. They only show
the technique.) Put the call in a small helper, so every test gets the
savepoint.

```python
def call_unrouted_view(view, method, user, *args):
    """Call a DRF function view directly, the way the router would.

    ATOMIC_REQUESTS is on. Through the test client Django gives every view its own
    savepoint, and a direct call has none. On a refusal, DRF marks the enclosing
    transaction for rollback, and without this atomic() block that would be the test's
    own transaction, which breaks every query that follows.
    """
    request = getattr(APIRequestFactory(), method)("/")
    if user is not None:
        # force_authenticate attaches the user the way the real auth classes would.
        force_authenticate(request, user=user)
    with transaction.atomic():
        # Calling the decorated function (not .cls()) keeps DRF's exception handling,
        # so an ApiError comes back as a Response, as it would for a real client.
        return view(request, *args)


def test_message_delete_removes_owned_message(user, message):
    """The owner can delete their message."""
    response = call_unrouted_view(email_message_delete, "delete", user, message.message_id)

    assert response.status_code == status.HTTP_204_NO_CONTENT
    assert not EmailMessage.objects.filter(pk=message.pk).exists()


def test_message_delete_hides_other_users_messages(other_user, message):
    """Another user's delete is refused with 404, and the message survives."""
    response = call_unrouted_view(email_message_delete, "delete", other_user, message.message_id)

    assert response.status_code == status.HTTP_404_NOT_FOUND
    # This query works only because the refusal was rolled back inside the helper's savepoint.
    assert EmailMessage.objects.filter(pk=message.pk).exists()
```

## A required parent link

```python
def test_transfer_recipient_requires_a_transfer_when_created():
    """A recipient always starts out attached to a transfer. One without a transfer
    could never be reached, revoked or removed by the cascade."""
    orphan = FileTransferRecipient(
        associated_transfer=None,
        destination_email="orphan@example.com",
    )

    # The column allows NULL, so the database wouldn't object. Model validation does,
    # because the field is blank=False.
    with pytest.raises(ValidationError) as error:
        orphan.full_clean()

    assert "associated_transfer" in error.value.message_dict
```

`full_clean()` may report other fields as well, for example `password_hash` (`null=True`
without `blank=True`). Assert only on the field the test is about.
