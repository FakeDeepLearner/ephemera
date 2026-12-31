"""Fixtures for every app. Each app's own fixtures are in its package's conftest.py.

The tests run in the docker compose stack, which loads every environment variable the app
needs from .env.local, so no test sets or removes any.
"""

import sys

import pytest
from rest_framework.test import APIClient


def pytest_configure():
    from django.conf import settings
    from emailmessages import views

    # emailmessages.urls imports its view module as "views"; mirror that
    # source-tree import so the production URL configuration can be loaded.
    sys.modules.setdefault("views", views)
    settings.ROOT_URLCONF = "main.urls"


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    from users.models import User

    return User.objects.create(email="owner@example.com", password="secret")


@pytest.fixture
def authenticated_client(api_client, user):
    api_client.force_authenticate(user=user)
    return api_client


@pytest.fixture
def unauthenticated_client(db):
    client = APIClient()
    #This triggers a logout, ensuring that nobody will be authenticated.
    client.force_authenticate(user=None)
    return client


@pytest.fixture
def other_user(db):
    """A second account, for proving that one user can't reach another's data."""
    from users.models import User

    return User.objects.create(email="other@example.com", password="secret")


@pytest.fixture
def other_client(other_user):
    """Logged in as `other_user`, who didn't send any of the messages or transfers here."""
    client = APIClient()
    client.force_authenticate(user=other_user)
    return client


@pytest.fixture(scope="session")
def django_db_use_migrations():
    return False
