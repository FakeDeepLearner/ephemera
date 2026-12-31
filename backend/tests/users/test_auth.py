"""Accounts, through allauth's headless API.

These go through the same paths the React app calls, such as `/_allauth/browser/v1/auth/login`.
allauth's URL names are its own business, and the paths are what the frontend depends on.
"""

import base64
import re

import pytest
from allauth.account.models import EmailAddress
from django.urls import reverse
from rest_framework import status

from users.models import User

pytestmark = pytest.mark.django_db

AUTH = "/_allauth/browser/v1/"
PASSWORD = "plum-orbit-candle-42"
NEW_PASSWORD = "copper-lantern-meadow-17"
# allauth's verification codes are two groups of four capital letters, such as "BCDF-GHJK".
CODE = re.compile(r"\b[A-Z]{4}-[A-Z]{4}\b")


@pytest.fixture(autouse=True)
def no_rate_limits(settings):
    """allauth counts attempts per address and per IP in the cache, which outlives a test.
    Without this, tests that sign up or log in start failing with 429 partway through."""
    settings.ACCOUNT_RATE_LIMITS = False


@pytest.fixture
def verified_account(db):
    """Signed up with a password and has confirmed their address."""
    account = User.objects.create_user("sender@example.com", PASSWORD)
    EmailAddress.objects.create(user=account, email=account.email, verified=True, primary=True)
    return account


@pytest.fixture
def unverified_account(db):
    """Signed up with a password but never entered the emailed code."""
    account = User.objects.create_user("sender@example.com", PASSWORD)
    EmailAddress.objects.create(user=account, email=account.email, verified=False, primary=True)
    return account


def post_json(client, path, data):
    return client.post(AUTH + path, data, content_type="application/json")


def pending_flow(response):
    """The step allauth is waiting for, such as "verify_email", or None."""
    flows = response.json()["data"].get("flows", [])
    return next((flow["id"] for flow in flows if flow.get("is_pending")), None)


def code_in(mail):
    match = CODE.search(mail.body)
    assert match, mail.body
    return match.group()


def error_params(response):
    return {error.get("param") for error in response.json()["errors"]}


def reset_key_in(mail, frontend_url):
    """The key at the end of the reset link, which leads to the React app."""
    match = re.search(rf"{re.escape(frontend_url)}/reset-password/(\S+)", mail.body)
    assert match, mail.body
    return match.group(1)


def log_in(client, email, password):
    return post_json(client, "auth/login", {"email": email, "password": password})


# --- Signing up and verifying the address ---


def test_signup_waits_for_the_emailed_code(client, mailoutbox):
    """Signing up creates the account but doesn't log in. It emails a code to the address
    instead, and the answer tells the page to ask for it."""
    response = post_json(client, "auth/signup", {"email": "new@example.com", "password": PASSWORD})

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["meta"]["is_authenticated"] is False
    assert pending_flow(response) == "verify_email"
    assert User.objects.filter(email="new@example.com").exists()
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == ["new@example.com"]
    assert CODE.search(mailoutbox[0].body)


def test_the_emailed_code_verifies_the_address_and_logs_in(client, mailoutbox):
    """Entering the code from the signup email confirms the address and finishes the login,
    in the same browser session."""
    post_json(client, "auth/signup", {"email": "new@example.com", "password": PASSWORD})

    response = post_json(client, "auth/email/verify", {"key": code_in(mailoutbox[0])})

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["meta"]["is_authenticated"] is True
    assert EmailAddress.objects.get(email="new@example.com").verified is True


def test_a_wrong_code_does_not_verify(client, mailoutbox):
    """Only the code that was sent works."""
    post_json(client, "auth/signup", {"email": "new@example.com", "password": PASSWORD})
    sent = code_in(mailoutbox[0])
    # Another code in the same format, so only its value is wrong.
    wrong = "BCDF-GHJK" if sent != "BCDF-GHJK" else "KJHG-FDCB"

    response = post_json(client, "auth/email/verify", {"key": wrong})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "key" in error_params(response)
    assert EmailAddress.objects.get(email="new@example.com").verified is False


def test_another_code_can_be_sent(client, mailoutbox):
    """If the first email doesn't arrive, a second one brings a code that works. allauth
    refuses this unless settings.py turns it on."""
    post_json(client, "auth/signup", {"email": "new@example.com", "password": PASSWORD})

    resent = post_json(client, "auth/email/verify/resend", {})

    assert resent.status_code == status.HTTP_200_OK
    assert [mail.to for mail in mailoutbox] == [["new@example.com"], ["new@example.com"]]
    response = post_json(client, "auth/email/verify", {"key": code_in(mailoutbox[1])})
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["meta"]["is_authenticated"] is True


def test_codes_cannot_be_sent_without_end(client, mailoutbox):
    """After two more codes the answer is a 409, and the page then says to start over."""
    post_json(client, "auth/signup", {"email": "new@example.com", "password": PASSWORD})

    statuses = [
        post_json(client, "auth/email/verify/resend", {}).status_code for _ in range(3)
    ]

    assert statuses == [status.HTTP_200_OK, status.HTTP_200_OK, status.HTTP_409_CONFLICT]
    # The one from signing up, and the two that were asked for.
    assert len(mailoutbox) == 3


@pytest.mark.parametrize(
    "password",
    [
        pytest.param("Zx9!a", id="too-short"),
        pytest.param("12345678", id="only-digits"),
        pytest.param("password123", id="common"),
    ],
)
def test_signup_refuses_a_weak_password(client, mailoutbox, password):
    """Django's password validators apply to signup, and the error names the field."""
    response = post_json(client, "auth/signup", {"email": "new@example.com", "password": password})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "password" in error_params(response)
    assert not User.objects.filter(email="new@example.com").exists()
    assert mailoutbox == []


# --- Logging in ---


def test_verified_login_goes_straight_in(client, verified_account, mailoutbox):
    """Once the address is verified, email and password are all it takes. No code is
    emailed, unlike the old setup that asked for one on every login."""
    response = post_json(client, "auth/login", {"email": verified_account.email, "password": PASSWORD})

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["meta"]["is_authenticated"] is True
    assert pending_flow(response) is None
    assert mailoutbox == []


def test_login_waits_for_verification_when_the_address_was_never_verified(
    client, unverified_account, mailoutbox
):
    """The right password isn't enough until the address is confirmed. allauth emails a
    new code, and the session stays logged out."""
    response = post_json(client, "auth/login", {"email": unverified_account.email, "password": PASSWORD})

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["meta"]["is_authenticated"] is False
    assert pending_flow(response) == "verify_email"
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [unverified_account.email]
    # The session can't reach the API either.
    assert client.get(reverse("emailmessages:email-message-list")).status_code == (
        status.HTTP_403_FORBIDDEN
    )


def test_login_refuses_a_wrong_password(client, verified_account):
    """A wrong password is a 400 on the password field, and nobody is logged in."""
    response = post_json(client, "auth/login", {"email": verified_account.email, "password": "wrong-password"})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "email_password_mismatch" in {error["code"] for error in response.json()["errors"]}
    assert "password" in error_params(response)
    assert client.get(AUTH + "auth/session").json()["meta"]["is_authenticated"] is False


# --- How the API knows who is logged in ---


def test_the_logged_in_session_reaches_the_api(client, verified_account):
    """allauth's login is a normal Django session, and the API's views accept it."""
    post_json(client, "auth/login", {"email": verified_account.email, "password": PASSWORD})

    response = client.get(reverse("emailmessages:email-message-list"))

    assert response.status_code == status.HTTP_200_OK


def test_the_api_ignores_basic_auth(api_client, verified_account):
    """A correct email and password in an Authorization header don't log in. Accepting
    them would skip email verification. DRF accepts Basic auth by default, so settings.py
    turns it off."""
    credentials = base64.b64encode(f"{verified_account.email}:{PASSWORD}".encode()).decode()

    response = api_client.get(
        reverse("emailmessages:email-message-list"), HTTP_AUTHORIZATION=f"Basic {credentials}"
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


# --- How allauth's emails read ---


@pytest.mark.parametrize(
    "path, data",
    [
        pytest.param(
            "auth/signup", {"email": "new@example.com", "password": PASSWORD}, id="signup-code"
        ),
        pytest.param("auth/password/request", {"email": "sender@example.com"}, id="password-reset"),
        pytest.param(
            "auth/password/request", {"email": "nobody@example.com"}, id="unknown-account"
        ),
    ],
)
def test_account_emails_are_signed_veilpost(client, verified_account, mailoutbox, path, data):
    """allauth would name the site after the API's host, as in "[api.example.com]" in the
    subject and "Hello from api.example.com!" in the body. Every account email says Veilpost
    instead. The test client's host is "testserver", so that must appear nowhere."""
    post_json(client, path, data)

    [sent] = mailoutbox
    assert sent.subject.startswith("[Veilpost] ")
    # allauth trims the body, so these are its first and last lines.
    assert sent.body.startswith("Hello from Veilpost!\n")
    assert sent.body.endswith("\nThank you for using Veilpost!")
    assert "testserver" not in sent.subject + sent.body


# --- What the frontend is offered ---


def test_config_offers_only_email_and_password(client):
    """No social login and no MFA: the answer the login page is built from has neither
    section, and no emailed login codes."""
    response = client.get(AUTH + "config")

    data = response.json()["data"]
    assert "socialaccount" not in data
    assert "mfa" not in data
    assert data["account"]["login_methods"] == ["email"]
    assert data["account"]["login_by_code_enabled"] is False


# --- Resetting a forgotten password ---


def test_reset_request_emails_a_link_to_the_react_app(client, settings, verified_account, mailoutbox):
    """Asking for a reset emails the address a link to the React app's reset page, with
    the key that proves the email was received."""
    response = post_json(client, "auth/password/request", {"email": verified_account.email})

    assert response.status_code == status.HTTP_200_OK
    [sent] = mailoutbox
    assert sent.to == [verified_account.email]
    assert reset_key_in(sent, settings.FRONTEND_URL)


def test_reset_request_answers_the_same_for_an_unknown_address(
    client, settings, verified_account, mailoutbox
):
    """The answer doesn't reveal whether an account exists, and no reset link goes to an
    address that has no account."""
    known = post_json(client, "auth/password/request", {"email": verified_account.email})
    mailoutbox.clear()

    unknown = post_json(client, "auth/password/request", {"email": "nobody@example.com"})

    assert (unknown.status_code, unknown.json()) == (known.status_code, known.json())
    assert all(f"{settings.FRONTEND_URL}/reset-password/" not in mail.body for mail in mailoutbox)


def test_reset_key_from_the_email_checks_out(client, settings, verified_account, mailoutbox):
    """The reset page can check the key before showing the form, so a stale link says so
    straight away."""
    post_json(client, "auth/password/request", {"email": verified_account.email})
    key = reset_key_in(mailoutbox[0], settings.FRONTEND_URL)

    response = client.get(AUTH + "auth/password/reset", HTTP_X_PASSWORD_RESET_KEY=key)

    assert response.status_code == status.HTTP_200_OK


def test_browser_may_send_the_reset_key_from_the_react_app(client, settings):
    """The app and the API have different addresses, so before the check above the browser
    asks whether it may send this header. Without a yes, the reset page can't load."""
    response = client.options(
        AUTH + "auth/password/reset",
        HTTP_ORIGIN=settings.FRONTEND_URL,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="x-password-reset-key",
    )

    allowed = response["Access-Control-Allow-Headers"].split(", ")
    assert "x-password-reset-key" in allowed
    # The header that every change needs is still there as well.
    assert "x-csrftoken" in allowed


def test_reset_key_that_was_never_sent_is_refused(client, verified_account):
    """A made-up key is a 400 on the key."""
    response = client.get(AUTH + "auth/password/reset", HTTP_X_PASSWORD_RESET_KEY="1-made-up-key")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "key" in error_params(response)


def test_reset_replaces_the_password(client, settings, verified_account, mailoutbox):
    """After the reset, the new password logs in and the old one doesn't. The reset itself
    doesn't log in: the answer is "not logged in", and the page sends the person to log in."""
    post_json(client, "auth/password/request", {"email": verified_account.email})
    key = reset_key_in(mailoutbox[0], settings.FRONTEND_URL)

    response = post_json(client, "auth/password/reset", {"key": key, "password": NEW_PASSWORD})

    assert response.status_code == status.HTTP_401_UNAUTHORIZED
    assert response.json()["meta"]["is_authenticated"] is False
    verified_account.refresh_from_db()
    assert verified_account.check_password(NEW_PASSWORD)
    assert log_in(client, verified_account.email, PASSWORD).status_code == status.HTTP_400_BAD_REQUEST
    assert log_in(client, verified_account.email, NEW_PASSWORD).status_code == status.HTTP_200_OK


def test_reset_link_works_only_once(client, settings, verified_account, mailoutbox):
    """Once used, the key is dead, so a link left in an inbox can't change the password
    again. Django's reset keys depend on the current password, which just changed."""
    post_json(client, "auth/password/request", {"email": verified_account.email})
    key = reset_key_in(mailoutbox[0], settings.FRONTEND_URL)
    post_json(client, "auth/password/reset", {"key": key, "password": NEW_PASSWORD})

    response = post_json(client, "auth/password/reset", {"key": key, "password": "another-pass-9081"})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "key" in error_params(response)
    verified_account.refresh_from_db()
    assert verified_account.check_password(NEW_PASSWORD)


def test_reset_refuses_a_weak_password(client, settings, verified_account, mailoutbox):
    """The password rules apply to a reset as they do to signup, and the old password
    keeps working."""
    post_json(client, "auth/password/request", {"email": verified_account.email})
    key = reset_key_in(mailoutbox[0], settings.FRONTEND_URL)

    response = post_json(client, "auth/password/reset", {"key": key, "password": "12345678"})

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "password" in error_params(response)
    verified_account.refresh_from_db()
    assert verified_account.check_password(PASSWORD)
