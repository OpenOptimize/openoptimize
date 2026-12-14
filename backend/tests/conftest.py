import pytest
from django.test import Client

from .helpers import OWNER, send


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Tests never touch the real cache and never spend money."""
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("DATAFORSEO_LOGIN", raising=False)
    monkeypatch.delenv("DATAFORSEO_PASSWORD", raising=False)
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)


@pytest.fixture
def client() -> Client:
    return Client(enforce_csrf_checks=True)


@pytest.fixture
def owner(client) -> Client:
    assert send(client, "post", "/api/setup", OWNER).status_code == 200
    return client
