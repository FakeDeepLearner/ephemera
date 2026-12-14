# Examples by layer

These examples use `emailmessages`, because it's the finished app. The same shapes apply
to `transfers`, `users` and any app added later. Each file starts with its imports and
`pytestmark = pytest.mark.django_db`. The blocks below leave the imports out unless they
matter.

## Contents

- [A shared fixture in conftest.py](#a-shared-fixture-in-conftestpy)
- [Models](#models)
- [Serializers](#serializers)
- [Helpers: email through mailoutbox](#helpers-email-through-mailoutbox)
- [Helpers: patching a dependency](#helpers-patching-a-dependency)
- [Views](#views)
- [A view with no route](#a-view-with-no-route)
- [A required parent link](#a-required-parent-link)

## A shared fixture in conftest.py

```python
@pytest.fixture
def other_user(db):
    """A second account, for proving that one user can't reach another's data."""
    from users.models import User

    return User.objects.create(email="other@example.com", password="secret")
```

Models are imported inside the body, as in the existing fixtures. It's added once, here,
and not created inline in every ownership test.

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
    "recipients": [{"destination_email": "a@example.com", "is_password_protected": False}],
}


@pytest.mark.parametrize(
    "field, bad_value",
    [
        pytest.param("title", "", id="blank-title"),
        pytest.param("title", "   ", id="whitespace-title"),  # CharField trims, then sees blank
        pytest.param("content", None, id="null-content"),
        pytest.param("recipients", [], id="no-recipients"),
        pytest.param("recipients", [{"destination_email": "nope", "is_password_protected": False}],
                     id="malformed-recipient-email"),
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
def test_send_recipient_id_email_sends_the_id_to_the_recipient(recipient, mailoutbox, monkeypatch):
    """The recipient learns their ID only from this email, so it must reach them
    and contain the ID."""
    # The helper reads EMAIL_HOST_USER from the environment, and no env file sets it.
    monkeypatch.setenv("EMAIL_HOST_USER", "sender@example.com")

    send_recipient_id_email(recipient.destination_email, recipient.recipient_id)

    # pytest-django swaps in the locmem backend, so "sent" mail lands in mailoutbox.
    assert len(mailoutbox) == 1
    sent = mailoutbox[0]
    assert sent.to == [recipient.destination_email]
    assert sent.from_email == "sender@example.com"
    assert str(recipient.recipient_id) in sent.body
```

## Helpers: patching a dependency

Patch the dependency when the test is about something else and the email is only a side
effect, or when the dependency is random or external.

```python
@pytest.mark.parametrize(
    "state",
    [
        pytest.param({"revoked": True}, id="revoked"),
        pytest.param({"password_hash": "already-set"}, id="password-already-issued"),
    ],
)
def test_issue_recipient_password_refuses_recipient_in_wrong_state(recipient, state):
    """A password is issued once, and never for a revoked recipient. Issuing it again
    would let whoever triggers it read the message."""
    for name, value in state.items():
        setattr(recipient, name, value)
    recipient.save(update_fields=list(state))

    # Patch send_mail where helpers.py looks it up, so the test also proves no mail went out.
    with patch("emailmessages.helpers.send_mail", autospec=True) as send_mail:
        with pytest.raises(ValueError):
            issue_recipient_password(recipient.destination_email, recipient.recipient_id)

    send_mail.assert_not_called()
    recipient.refresh_from_db()
    assert recipient.password_created_at is None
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


@patch("emailmessages.views.message_common.send_recipient_id_email", autospec=True)
def test_message_create_emails_each_recipient_their_id(send_email, authenticated_client):
    """Every recipient gets exactly one email with their own ID. The patch target is the
    view module, because that's where the view looks the helper up."""
    response = authenticated_client.post(
        reverse("emailmessages:email-message-create"),
        {
            "title": "T",
            "content": "C",
            "expires_at": (timezone.now() + timedelta(hours=2)).isoformat(),
            "recipients": [
                {"destination_email": "one@example.com", "is_password_protected": False},
                {"destination_email": "two@example.com", "is_password_protected": True},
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
tell the user it isn't routed. Put the call in a small helper, so every test gets the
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
        is_password_protected=False,
    )

    # The column allows NULL, so the database wouldn't object. Model validation does,
    # because the field is blank=False.
    with pytest.raises(ValidationError) as error:
        orphan.full_clean()

    assert "associated_transfer" in error.value.message_dict
```

`full_clean()` may report other fields as well, for example `password_hash` (`null=True`
without `blank=True`). Assert only on the field the test is about.
