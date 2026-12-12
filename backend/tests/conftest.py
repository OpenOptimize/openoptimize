import pytest


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Tests never touch the real cache and never spend money."""
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("DATAFORSEO_LOGIN", raising=False)
    monkeypatch.delenv("DATAFORSEO_PASSWORD", raising=False)
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
