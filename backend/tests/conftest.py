import httpx
import pytest
from django.test import Client

from . import helpers
from .helpers import OWNER, send


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Tests never touch the real cache and never spend money."""
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("DATAFORSEO_LOGIN", raising=False)
    monkeypatch.delenv("DATAFORSEO_PASSWORD", raising=False)
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)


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
