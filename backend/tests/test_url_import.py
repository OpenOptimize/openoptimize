from pathlib import Path

import httpx
import pytest
from lxml import html

from briefs.models import Brief, Draft
from engine import cache, fetch

from .helpers import DOC, send
from .test_api import make_ready_brief, offline_builder  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)
PAGE = (Path(__file__).parent / "fixtures" / "import-page.html").read_text("utf-8")
ORIGINAL = "https://article.example/old"
DESTINATION = "https://article.example/guides/starter/page"
PUBLIC = "93.184.216.34"


@pytest.fixture
def blank_draft(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    return f"/api/briefs/{brief_id}/draft"


@pytest.fixture
def ready_draft(owner):
    workspace = owner.get("/api/session").json()["workspace"]["id"]
    brief = Brief.objects.create(workspace_id=workspace, status=Brief.Status.READY, keyword="starter")
    Draft.objects.create(workspace_id=workspace, brief=brief)
    return f"/api/briefs/{brief.id}/draft"


@pytest.fixture
def web(monkeypatch):
    """All destination resolution and both transports are replaced before the request."""
    answers = {"article.example": [PUBLIC]}
    requests = []
    replies = {}

    def resolve(host, port, **_):
        return [(None, None, None, "", (address, port)) for address in answers.get(host, [])]

    def respond(request):
        requests.append(request)
        return replies[request.url.path]

    def no_fallback(*args, **kwargs):
        pytest.fail("Unexpected fallback request")

    real_client = httpx.Client
    monkeypatch.setattr(fetch.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(
        fetch.httpx, "Client", lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs)
    )
    monkeypatch.setattr(fetch.httpx, "post", no_fallback)
    return answers, requests, replies


def test_import_preserves_main_content_and_reuses_the_page_cache(owner, ready_draft, web):
    _, requests, replies = web
    replies["/old"] = httpx.Response(302, headers={"location": DESTINATION})
    replies["/guides/starter/page"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    payload = {"url": ORIGINAL}
    imported = send(owner, "post", f"{ready_draft}/import", payload)
    assert imported.status_code == 200, imported.content
    fragment = imported.json()["html"]
    page = html.fromstring(fragment)
    assert page.findtext(".//h1") == "Refreshing a sourdough starter"
    assert page.findtext(".//h2") == "How to feed your starter"
    assert page.find(".//ul/li/ul/li") is not None
    assert page.find(".//ol/li") is not None
    assert page.findtext(".//table/tr/th") == "Ingredient"
    assert page.find(".//a").get("href") == "https://article.example/guides/feeding-guide"
    image = page.find(".//img")
    assert image.get("src") == "https://article.example/guides/starter/images/starter.jpg"
    assert image.get("alt") == "A jar of sourdough starter"
    assert not any(
        word in fragment for word in ("Site navigation", "privacy policy", "javascript:", "track()")
    )
    assert "rise line" in fragment
    again = send(owner, "post", f"{ready_draft}/import", payload)
    assert again.json()["html"] == fragment
    assert [request.url.host for request in requests] == [PUBLIC, PUBLIC]
    assert cache.get("page", ORIGINAL)["final_url"] == DESTINATION


def test_imported_draft_uses_normal_revision_and_score_on_save(owner, blank_draft, web):
    _, _, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    empty = {"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}}, {"type": "paragraph"}]}
    assert send(owner, "put", blank_draft, {"doc": empty, "revision": 0}).status_code == 200
    assert send(owner, "post", f"{blank_draft}/import", {"url": ORIGINAL}).status_code == 200
    # The editor converts the returned HTML using Tiptap before using the normal save route.
    saved = send(owner, "put", blank_draft, {"doc": DOC, "revision": 1})
    assert saved.status_code == 200
    assert 0 < saved.json()["score"] < 100
    assert saved.json()["revision"] == 2
    assert send(owner, "put", blank_draft, {"doc": DOC, "revision": 1}).status_code == 409
    assert send(owner, "post", f"{blank_draft}/import", {"url": ORIGINAL}).status_code == 409
    assert owner.get(blank_draft.removesuffix("/draft")).json()["draft"]["doc"] == DOC


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "169.254.169.254", "::1", "192.168.1.4", "172.16.0.1", "10.0.0.1"]
)
def test_import_refuses_private_and_mixed_dns_addresses(owner, ready_draft, web, address):
    answers, requests, _ = web
    answers[address] = [address]
    answers["mixed.example"] = [PUBLIC, address]
    host = f"[{address}]" if ":" in address else address
    for url in (f"http://{host}/", "http://mixed.example/"):
        refused = send(owner, "post", f"{ready_draft}/import", {"url": url})
        assert refused.status_code == 422
        assert "couldn’t read" in refused.json()["detail"]
    assert not requests


def test_import_checks_redirects_and_cached_destinations(owner, ready_draft, web):
    answers, requests, replies = web
    answers["inside.example"] = ["10.0.0.2"]
    inside = "http://inside.example/hidden"
    replies["/old"] = httpx.Response(302, headers={"location": inside})
    assert send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 422
    cache.put("page", ORIGINAL, {"html": PAGE, "via": "direct", "error": None, "final_url": inside})
    assert send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 422
    assert len(requests) == 1


@pytest.mark.parametrize("destination", [DESTINATION, "http://inside.example/hidden"])
def test_import_uses_the_cached_fallback_only_after_unreadable_direct_html(
    owner, ready_draft, web, monkeypatch, destination
):
    answers, requests, replies = web
    answers["inside.example"] = ["10.0.0.2"]
    replies["/old"] = httpx.Response(
        200, headers={"content-type": "text/html"}, text="<html><body></body></html>"
    )
    calls = []

    def provider(endpoint, **kwargs):
        assert len(requests) == 1
        assert endpoint == "https://api.firecrawl.dev/v2/scrape"
        calls.append(kwargs["json"]["url"])
        return httpx.Response(
            200, json={"success": True, "data": {"rawHtml": PAGE, "metadata": {"url": destination}}}
        )

    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    monkeypatch.setattr(fetch.httpx, "post", provider)
    status = 200 if destination == DESTINATION else 422
    for _ in range(2):
        assert send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).status_code == status
    assert calls == [ORIGINAL]
    assert cache.get("page", ORIGINAL)["via"] == ("firecrawl" if status == 200 else "none")
