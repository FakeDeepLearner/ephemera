"""The helpers settings.py reads the environment with. No database needed.

These use the environment the tests run in, as the app does: the compose stack's .env.local,
where ENVIRONMENT is local and mail goes to Mailpit.
"""

import os
import re
from email.utils import parseaddr

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

from main.settings import env_list, from_address, mail_settings


def test_env_list_splits_the_allowed_hosts_on_commas():
    """DJANGO_ALLOWED_HOSTS is a comma-separated list. Each host comes out on its own, with
    no spaces around it and no empty entries."""
    hosts = env_list("DJANGO_ALLOWED_HOSTS")

    assert hosts
    assert all(host and host == host.strip() for host in hosts)
    # Only the commas and spaces are dropped: every other character is kept, in order.
    assert "".join(hosts) == re.sub(r"[\s,]", "", os.environ["DJANGO_ALLOWED_HOSTS"])


def test_env_list_is_empty_for_a_missing_variable():
    """An unset list means no entries, not an error. No env file sets this name."""
    assert env_list("EPHEMERA_NEVER_SET") == []


# --- Email ---


def build_mailer(config):
    """Construct the backend the way Django's mailers do. Nothing connects until a message
    is sent, so this only checks that the options are ones the backend accepts: Django
    refuses unknown ones."""
    default = config["default"]
    return import_string(default["BACKEND"])(alias="default", **default.get("OPTIONS", {}))


def test_local_mail_goes_to_the_smtp_server_from_the_environment():
    """Locally, mail goes over SMTP to Mailpit, with no login or encryption."""
    config = mail_settings("local")

    assert config["default"]["BACKEND"] == "django.core.mail.backends.smtp.EmailBackend"
    mailer = build_mailer(config)
    assert (mailer.host, mailer.port) == (os.environ["EMAIL_HOST"], int(os.environ["EMAIL_PORT"]))
    assert mailer.username is None
    assert (mailer.use_tls, mailer.use_ssl) == (False, False)


def test_local_mail_gives_up_on_a_silent_server():
    """Django's default is to wait forever. A recipient's password request sends its email
    while holding a lock on the recipient, so a server that stops answering mustn't hold it
    for long."""
    assert build_mailer(mail_settings("local")).timeout == 10


@pytest.mark.parametrize(
    "environment",
    [
        pytest.param("prod", id="abbreviation"),
        pytest.param("Production", id="capital"),
        pytest.param("", id="empty"),
    ],
)
def test_mail_settings_refuse_an_unknown_environment(environment):
    """A typo stops the start instead of counting as local, which would leave a deployment
    printing its mail, recipients' passwords included, to its logs."""
    with pytest.raises(ImproperlyConfigured) as error:
        mail_settings(environment)

    assert "ENVIRONMENT" in str(error.value)


def test_from_address_refuses_an_unknown_environment():
    """Same rule as the mail settings: a typo isn't treated as local."""
    with pytest.raises(ImproperlyConfigured) as error:
        from_address("prod")

    assert "ENVIRONMENT" in str(error.value)


def test_local_from_address_is_a_complete_address():
    """Every email, ours and allauth's, is sent from this. Locally it works with or without
    DEFAULT_FROM_EMAIL, and it's always an address a mail server accepts."""
    _, address = parseaddr(from_address("local"))

    local_part, at, domain = address.partition("@")
    assert (bool(local_part), at, bool(domain)) == (True, "@", True)
