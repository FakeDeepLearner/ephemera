import pytest

from users.models import User

pytestmark = pytest.mark.django_db


def test_create_user_stores_only_a_hash_of_the_password():
    """The password itself never reaches the database, and it still checks out."""
    account = User.objects.create_user("sender@example.com", "plum-orbit-candle-42")

    account.refresh_from_db()
    assert account.password != "plum-orbit-candle-42"
    assert account.check_password("plum-orbit-candle-42")


def test_create_user_lowercases_the_domain_of_the_address():
    """The domain part of an address isn't case-sensitive, so it's stored in one form."""
    account = User.objects.create_user("Sender@EXAMPLE.com", "plum-orbit-candle-42")

    # Only the domain: the part before the @ may be case-sensitive for some mail servers.
    assert account.email == "Sender@example.com"


@pytest.mark.parametrize(
    "email",
    [
        pytest.param("", id="empty"),
        pytest.param(None, id="none"),
    ],
)
def test_create_user_requires_an_email(email):
    """The address is the account's only name, so an account without one can't exist."""
    with pytest.raises(ValueError):
        User.objects.create_user(email, "plum-orbit-candle-42")

    assert not User.objects.exists()


def test_new_user_is_active_and_not_staff():
    """A normal account can log in, and has no access to the admin."""
    account = User.objects.create_user("sender@example.com", "plum-orbit-candle-42")

    account.refresh_from_db()
    assert account.is_active is True
    assert account.is_staff is False
    assert account.is_superuser is False


def test_create_superuser_sets_every_admin_flag():
    """`createsuperuser` goes through this. It used to fail with a TypeError, because
    `is_active` wasn't a field and couldn't be passed to the model."""
    admin = User.objects.create_superuser("admin@example.com", "plum-orbit-candle-42")

    admin.refresh_from_db()
    assert admin.is_staff is True
    assert admin.is_superuser is True
    assert admin.is_active is True
    assert admin.check_password("plum-orbit-candle-42")


@pytest.mark.parametrize(
    "flag",
    [
        pytest.param("is_staff", id="not-staff"),
        pytest.param("is_superuser", id="not-superuser"),
        pytest.param("is_active", id="not-active"),
    ],
)
def test_create_superuser_refuses_a_missing_admin_flag(flag):
    """A superuser without one of these flags couldn't use the admin, so it's refused
    instead of being created half-working."""
    with pytest.raises(ValueError):
        User.objects.create_superuser("admin@example.com", "plum-orbit-candle-42", **{flag: False})

    assert not User.objects.exists()
