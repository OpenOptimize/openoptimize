import hashlib
from pathlib import Path

import httpx
import pytest
from django.conf import settings
from django.test import Client

from . import helpers
from .helpers import OWNER, send
from .parts import pytest_addoption, pytest_collection_modifyitems  # noqa: F401 - hooks
from .timelimit import pytest_configure as _limit_time
from .timelimit import (  # noqa: F401 - hooks
    pytest_runtest_call,
    pytest_runtest_setup,
    pytest_runtest_teardown,
    pytest_unconfigure,
)

CHECKOUT = Path(__file__).resolve().parents[2]


def database_for(name: str, checkout: Path = CHECKOUT) -> str:
    """`name` for this checkout alone. Postgres cuts a name at 63 bytes, so the end that tells
    one from another is made from all of it and always fits."""
    end = hashlib.sha256(f"{checkout} {name}".encode()).hexdigest()[:8]
    return f"{name.encode()[:54].decode(errors='ignore')}_{end}"


def pytest_configure(config) -> None:
    """Hash passwords cheaply. Django's own hash is slow on purpose, near half a second each,
    and most tests make several accounts: it was most of the suite's time, and long enough
    between dots to look like a hang (issue #321)."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    _limit_time(config)


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Tests never touch the real cache and never spend money."""
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("DATAFORSEO_LOGIN", raising=False)
    monkeypatch.delenv("DATAFORSEO_PASSWORD", raising=False)
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_LANGUAGE_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_CRUX_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def no_google_keys(settings):
    """A developer's own Google client is never used by a test."""
    settings.GOOGLE_CLIENT_ID = settings.GOOGLE_CLIENT_SECRET = ""


@pytest.fixture(autouse=True)
def no_search_updates(settings):
    """A test that runs the whole worker doesn't have it read Google's list of updates."""
    settings.SEARCH_UPDATES = False


@pytest.fixture(scope="session")
def django_db_modify_db_settings(django_db_modify_db_settings_parallel_suffix) -> str:
    """A test database for each checkout. Every checkout uses the same development server, so
    under one name two runs at once emptied each other's tables and waited on each other's
    locks (issue #321). The browser tests' database is named the same way (decision 0062).
    Gives the name it had before."""
    from django.db import connection

    test = connection.settings_dict["TEST"]
    before = test["NAME"] or f"test_{connection.settings_dict['NAME']}"
    test["NAME"] = database_for(before)
    return before


class NetworkInTests(AssertionError):
    pass


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test reaches a real server: a search or page fetch would cost money.
    A test that needs a response stubs the call or uses httpx.MockTransport."""

    def refuse(self, request, *args, **kwargs):
        raise NetworkInTests(f"A test tried to reach {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse)


@pytest.fixture
def client() -> Client:
    return Client(enforce_csrf_checks=True)


@pytest.fixture
def owner(client) -> Client:
    assert send(client, "post", "/api/setup", OWNER).status_code == 200
    return client


@pytest.fixture(autouse=True)
def lock_order(request):
    """Rule 1 of decision 0040, checked on every statement every test runs: no
    transaction takes workspace locks out of the order a workspace delete takes them."""
    uses_db = request.node.get_closest_marker("django_db") or "db" in request.fixturenames
    if not uses_db or request.node.get_closest_marker("no_lock_order_check"):
        yield
        return
    # The test's own transaction, if it has one, is open first: the check watches the
    # transactions the code under test opens inside it.
    request.getfixturevalue("_django_db_helper")
    from .sqlguard import LockOrder, watching

    checker = LockOrder()
    with watching(checker):
        yield
    assert not checker.problems, "Locks taken out of order (decision 0040):\n" + "\n\n".join(
        "\n".join(p) for p in checker.problems
    )


@pytest.fixture(autouse=True)
def no_build_outlives_its_test(monkeypatch):
    """A build that fails leaves its AI answers to stop by themselves. On a busy machine one
    could still be on its way when the next test began, and be counted by that test's fake
    (issue #313). Asks for `monkeypatch` so as to wait before the fakes are taken away."""
    with helpers.builds_finished():
        yield
