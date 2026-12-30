import asyncio
import gzip
import json
import os
import runpy
import socket
import sys
import time
from pathlib import Path
from threading import Barrier, Event, Thread
from time import monotonic, sleep

import httpx
import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import connection
from lxml import html

from accounts.models import Membership, User
from briefs import jobs
from briefs.models import Brief, Draft
from engine import cache, fetch
from engine.extract import page_fields

from .helpers import DOC, remove, send
from .test_api import make_ready_brief, offline_builder  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)
PAGE = (Path(__file__).parent / "fixtures" / "import-page.html").read_text("utf-8")
ORIGINAL = "https://article.example/old"
DESTINATION = "https://article.example/guides/starter/page"
PUBLIC = "93.184.216.34"
REAL_GETADDRINFO = socket.getaddrinfo


class Outcome:
    """An import as the editor sees it once the job has run: a status code like the old reply."""

    CODES = {jobs.UNREADABLE: 422, jobs.TOO_LONG: 413, jobs.NOT_EMPTY: 409}

    def __init__(self, state):
        self.state = state
        self.status_code = 200 if state["status"] == "done" else self.CODES.get(state["error"], 500)

    def json(self):
        return self.state if self.status_code == 200 else {"detail": self.state["error"]}


def run_import(owner, path, payload):
    started = send(owner, "post", path, payload)
    if started.status_code != 202:
        return started
    assert started.json()["status"] == "queued"
    jobs.run_next()
    return Outcome(owner.get(f"{path}/{started.json()['id']}").json())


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
    answers = {"article.example": [PUBLIC], "api.firecrawl.dev": [PUBLIC]}
    requests = []
    replies = {}

    real_resolve = fetch.socket.getaddrinfo
    database = settings.DATABASES["default"].get("HOST")

    def resolve(host, port, *args, **kwargs):
        if host == database:
            # The same function looks up the database: a worker thread that opens its
            # own connection still has to find it.
            return real_resolve(host, port, *args, **kwargs)
        return [(None, None, None, "", (address, port)) for address in answers.get(host, [])]

    async def respond(request):
        requests.append(request)
        reply = replies[request.url.path]
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return await reply(request)
        if reply.is_stream_consumed:
            return httpx.Response(
                reply.status_code, headers=reply.headers, stream=httpx.ByteStream(reply.content)
            )
        return reply

    real_client = httpx.AsyncClient
    monkeypatch.setattr(fetch.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(
        fetch.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs),
    )
    return answers, requests, replies


def test_import_preserves_main_content_and_reuses_the_page_cache(owner, ready_draft, web):
    _, requests, replies = web
    replies["/old"] = httpx.Response(302, headers={"location": DESTINATION})
    replies["/guides/starter/page"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    payload = {"url": ORIGINAL}
    imported = run_import(owner, f"{ready_draft}/import", payload)
    assert imported.status_code == 200, imported.content
    # Where a first send to WordPress looks for the page.
    assert Brief.objects.get().imported_from == DESTINATION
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
        word in fragment
        for word in (
            "Site navigation",
            "privacy policy",
            "javascript:",
            "track()",
            "discardScript",
            "<script",
            "<iframe",
            "Discard this frame",
            "<style",
            "style=",
            ".advert",
        )
    )
    assert "rise line" in fragment
    said = imported.json()
    assert (said["title"], said["description"], said["slug"]) == (
        "Refreshing a sourdough starter",
        "",
        "page",
    )
    again = run_import(owner, f"{ready_draft}/import", payload)
    assert again.json()["html"] == fragment
    assert [request.url.host for request in requests] == [PUBLIC, PUBLIC]
    assert cache.get(fetch.IMPORT_CACHE, ORIGINAL)["final_url"] == DESTINATION


ARTICLE = "<p>" + "Feed the starter twice a day and keep it somewhere warm. " * 40 + "</p>"


TITLE = "How to feed a starter"
BANNER = f"<header><h1>{TITLE}</h1></header>"


@pytest.mark.parametrize(
    ("page", "title"),
    [
        # Above the article, where the extractor does not look.
        (f"{BANNER}<article>{ARTICLE}</article>", TITLE),
        (f"<article><h1>{TITLE}</h1>{ARTICLE}</article>", TITLE),
        # Other H1s on the page are not the article's title.
        (f"<h1><a href='/'>Bread Site</a></h1>{BANNER}<article>{ARTICLE}</article>", TITLE),
        (f"<h1><a href='/'>Bread Site</a></h1><article>{ARTICLE}</article>", None),
        (f"<h1 style='display:none'>Popup</h1>{BANNER}<article>{ARTICLE}</article>", TITLE),
        (f"<div><h1>We value your privacy</h1></div>{BANNER}<article>{ARTICLE}</article>", TITLE),
        (f"<noscript><h1>Enable JavaScript</h1></noscript><article>{ARTICLE}</article>", None),
        (f"<h1><img src='/logo.png'></h1>{BANNER}<article>{ARTICLE}</article>", TITLE),
        (f"<article>{ARTICLE}</article><footer><h1>Join our newsletter</h1></footer>", None),
        # Only the words a reader sees, with a space between lines.
        (
            f"<header><h1><style>.a{{}}</style><div>How to feed</div><div>a starter</div></h1></header>"
            f"<article>{ARTICLE}</article>",
            TITLE,
        ),
        # A character XML does not allow never fails the import.
        (f"<header><h1>How to feed&#1; a starter</h1></header><article>{ARTICLE}</article>", TITLE),
        # Said again in the article: kept once.
        (f"{BANNER}<article><p>3 May</p><h2>How to Feed a Starter?</h2>{ARTICLE}</article>", TITLE),
        # No title on the page, so none is made up from its <title>.
        (f"<article><h2>Feeding</h2>{ARTICLE}</article>", None),
    ],
)
def test_an_imported_page_keeps_its_title_as_the_only_h1(page, title):
    from engine import extract

    kept = html.fromstring(
        extract.extract_draft_html(
            f"<html><head><title>{TITLE} | Bread Site</title></head><body>{page}</body></html>",
            "https://a.example/",
        )
    )
    assert [h.text_content() for h in kept.iter("h1")] == ([title] if title else [])
    if title:
        assert kept.text_content().strip().startswith(title)
        assert kept.text_content().casefold().count(title.casefold()) == 1


@pytest.mark.parametrize(
    ("name", "h1s", "title"),
    [
        # Which end of a <title> is the site is not known.
        ("Bread Site | How to feed a starter", ["How to feed a starter"], "How to feed a starter"),
        ("Sourdough - A beginner's guide", ["A beginner's guide"], "A beginner's guide"),
        ("Bacon | Good Food", ["Bacon"], "Bacon"),
        ("Sourdough | Sourdough", ["Sourdough"], "Sourdough"),
        ("Bacon | Good Food Magazine", ["Good Food Magazine", "Bacon"], None),
        ("Good Food | Bacon and egg pie", ["Good Food", "Bacon and egg pie"], None),
        (
            "Good Food | Bacon pie",
            ["<a href='https://www.a.example/'>Good Food</a>", "Bacon pie"],
            "Bacon pie",
        ),
        # A link in a heading to itself is not a logo, and one no browser could read is not a crash.
        ("Feed it | Bread", ["Feed it<a href='#feed-it'></a>", "Join our newsletter"], "Feed it"),
        ("Feed it | Bread", ["<a href='http://[bad'>Feed it</a>"], "Feed it"),
        # The best match, not the first.
        ("How to bake bread at home", ["Bread", "How to bake bread at home"], "How to bake bread at home"),
        ("Feed a starter | The Bread Site", ["Bread Site", "Feed a starter"], "Feed a starter"),
        ("Wedding menu ideas | Site", ["Menu", "50 weddings to try"], None),
        (
            "サワードウの育て方｜パンの店",
            ["<a href='/'>パンの店</a>", "サワードウの育て方"],
            "サワードウの育て方",
        ),
        ("Cafe\u0301 guide | Site", ["Menu", "Caf\u00e9 guide"], "Caf\u00e9 guide"),
        ("!!!", ["Privacy notice", "Menu"], None),
        ("Something else", ["Feeding your starter"], "Feeding your starter"),
    ],
)
def test_the_h1_that_names_the_page_is_the_title(name, h1s, title):
    from engine import extract

    page = "".join(f"<div><h1>{h}</h1></div>" for h in h1s)
    doc = f"<html><head><title>{name}</title></head><body>{page}</body></html>"
    assert extract._article_title(doc, "https://a.example/x") == (title or "")
    assert extract._article_title(f'<?xml version="1.0" encoding="UTF-8"?>{doc}', "https://a.example/x") == (
        title or ""
    )


def test_a_page_of_huge_titles_is_read_quickly():
    from engine import extract

    long = "word " * 40_000
    doc = f"<html><head><title>{long}</title></head><body>{'<h1>word</h1>' * 5_000}</body></html>"
    started = monotonic()
    extract._article_title(doc, "https://a.example/x")
    assert monotonic() - started < 5


def test_an_image_in_a_repeated_title_is_kept():
    from engine import extract

    page = (
        f'{BANNER}<article><h2>{TITLE} <img src="https://a.example/k.jpg" alt="Jar"></h2>{ARTICLE}</article>'
    )
    kept = html.fromstring(
        extract.extract_draft_html(f"<html><body>{page}</body></html>", "https://a.example/")
    )
    assert len(kept.findall(".//img")) == 1 and kept.find(".//h2") is None


def test_an_imported_title_never_lands_inside_a_list_or_table():
    from engine import extract

    page = (
        f"<header><h1>Rye</h1></header><article><ul><li><p>Rye</p></li><li>Wheat</li></ul>{ARTICLE}</article>"
    )
    kept = html.fromstring(
        extract.extract_draft_html(f"<html><body>{page}</body></html>", "https://a.example/")
    )
    h1 = kept.find(".//h1")
    assert h1.text == "Rye"
    assert not [el.tag for el in h1.iterancestors() if el.tag in ("ul", "li", "table")]


def test_imported_draft_uses_normal_revision_and_score_on_save(owner, blank_draft, web):
    _, _, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    empty = {"type": "doc", "content": [{"type": "heading", "attrs": {"level": 1}}, {"type": "paragraph"}]}
    assert send(owner, "put", blank_draft, {"doc": empty, "revision": 0}).status_code == 200
    assert run_import(owner, f"{blank_draft}/import", {"url": ORIGINAL}).status_code == 200
    # The editor converts the returned HTML using Tiptap before using the normal save route.
    saved = send(owner, "put", blank_draft, {"doc": DOC, "revision": 1})
    assert saved.status_code == 200
    assert 0 < saved.json()["score"] < 100
    assert saved.json()["revision"] == 2
    assert send(owner, "put", blank_draft, {"doc": DOC, "revision": 1}).status_code == 409
    assert run_import(owner, f"{blank_draft}/import", {"url": ORIGINAL}).status_code == 409
    assert owner.get(blank_draft.removesuffix("/draft")).json()["draft"]["doc"] == DOC


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "169.254.169.254",
        "168.63.129.16",
        "::1",
        "192.168.1.4",
        "172.16.0.1",
        "10.0.0.1",
        "0.0.0.0",
        "::ffff:127.0.0.1",
        "fc00::1",
        "fe80::1",
    ],
)
def test_import_refuses_private_and_mixed_dns_addresses(owner, ready_draft, web, address):
    answers, requests, _ = web
    answers[address] = [address]
    answers["mixed.example"] = [PUBLIC, address]
    host = f"[{address}]" if ":" in address else address
    for url in (f"http://{host}/", "http://mixed.example/"):
        refused = run_import(owner, f"{ready_draft}/import", {"url": url})
        assert refused.status_code == 422
        assert "couldn’t read" in refused.json()["detail"]
    assert not requests


@pytest.mark.parametrize("host", ["2130706433", "0x7f000001", "127.1"])
def test_import_refuses_alternate_loopback_spellings(owner, ready_draft, web, host):
    answers, requests, _ = web
    answers[host] = ["127.0.0.1"]
    assert run_import(owner, f"{ready_draft}/import", {"url": f"http://{host}/"}).status_code == 422
    assert not requests


def test_import_refuses_non_web_ports(owner, ready_draft, web):
    _, requests, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    url = "https://article.example:8443/old"
    assert run_import(owner, f"{ready_draft}/import", {"url": url}).status_code == 400
    assert not requests


def test_import_refuses_a_redirect_to_a_non_web_port(owner, ready_draft, web):
    _, requests, replies = web
    replies["/old"] = httpx.Response(302, headers={"location": "//article.example:8443/new"})
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 422
    assert len(requests) == 1


def test_import_retries_a_timeout_without_affecting_the_builder(owner, ready_draft, web):
    _, requests, replies = web
    replies["/old"] = httpx.ReadTimeout("Page took too long to read")
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 422
    assert cache.get("page", ORIGINAL) is None
    assert cache.get(fetch.IMPORT_CACHE, ORIGINAL) is None
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 200
    assert fetch.fetch(ORIGINAL).html == PAGE
    assert len(requests) == 3


def test_import_uses_the_builders_legacy_page_cache(owner, ready_draft, web):
    _, requests, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    cache.put("page", ORIGINAL, {"html": PAGE, "via": "direct", "error": None})
    imported = run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL})
    assert imported.status_code == 200
    assert "Refreshing a sourdough starter" in imported.json()["html"]
    assert not requests


def test_thin_import_does_not_prevent_builder_fallback(owner, ready_draft, web, monkeypatch):
    _, requests, replies = web
    replies["/old"] = httpx.Response(
        200,
        headers={"content-type": "text/html"},
        text="<article><h1>Public update</h1><p>Our opening hours have changed for the summer. "
        "The office is now open from nine until five every weekday.</p></article>",
    )
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 200
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    built = fetch.fetch(ORIGINAL, usable=lambda content, _: len(content) >= len(PAGE))
    assert (built.html, built.via) == (PAGE, "firecrawl")
    assert [request.url.path for request in requests] == ["/old", "/old", "/v2/scrape"]


def test_import_refreshes_after_the_cache_expires(owner, ready_draft, web, monkeypatch):
    _, requests, replies = web
    now = cache.time.time()
    monkeypatch.setattr(cache.time, "time", lambda: now)
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 200
    now += 24 * 60 * 60 + 1
    replies["/old"] = httpx.Response(
        200, headers={"content-type": "text/html"}, text=PAGE.replace("Wholemeal flour", "White flour")
    )
    again = run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL})
    assert "White flour" in again.json()["html"]
    assert len(requests) == 2


def test_writing_an_import_prunes_expired_entries_only(web, monkeypatch):
    _, _, replies = web
    now = cache.time.time()
    monkeypatch.setattr(cache.time, "time", lambda: now)
    reply = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    replies["/old"] = replies["/fresh"] = replies["/new"] = reply
    fresh = "https://article.example/fresh"
    cache.put("page", ORIGINAL, {"html": PAGE, "via": "direct", "error": None})
    stale = "https://article.example/old?import"
    assert fetch.fetch(stale, for_import=True).html == PAGE
    folder = cache.cache_dir() / fetch.IMPORT_CACHE
    abandoned = folder / "abandoned.tmp"
    abandoned.touch()
    os.utime(abandoned, (now, now))
    now += fetch.IMPORT_MAX_AGE / 2
    assert fetch.fetch(fresh, for_import=True).html == PAGE
    recent = folder / "recent.tmp"
    recent.touch()
    os.utime(recent, (now, now))
    now += fetch.IMPORT_MAX_AGE / 2 + 1
    assert fetch.fetch("https://article.example/new", for_import=True).html == PAGE

    assert cache.get(fetch.IMPORT_CACHE, stale) is None  # No age filter: the file was deleted.
    assert cache.get(fetch.IMPORT_CACHE, fresh)["html"] == PAGE
    assert cache.get("page", ORIGINAL)["html"] == PAGE
    assert not abandoned.exists()
    assert recent.exists()


def test_regular_cache_works_without_fcntl(monkeypatch):
    monkeypatch.setitem(sys.modules, "fcntl", None)
    module = runpy.run_path(cache.__file__)
    module["put"]("page", ORIGINAL, {"html": PAGE})
    assert module["get"]("page", ORIGINAL) == {"html": PAGE}
    # Entries that expire take a lock; that must not fail only once a page has been paid for.
    module["put"](fetch.PAID, ORIGINAL, {"html": PAGE}, max_age=60)
    assert module["get"](fetch.PAID, ORIGINAL, max_age=60) == {"html": PAGE}


@pytest.mark.parametrize("cached", [False, True])
def test_import_deadline_includes_dns(monkeypatch, web, cached):
    resolve = fetch.socket.getaddrinfo

    def slow_lookup(*args, **kwargs):
        sleep(0.4)
        return resolve(*args, **kwargs)

    monkeypatch.setattr(fetch.socket, "getaddrinfo", slow_lookup)
    monkeypatch.setattr(fetch, "IMPORT_DIRECT_TIMEOUT", 0.05)
    if cached:
        cache.put(fetch.IMPORT_CACHE, ORIGINAL, {"html": PAGE, "via": "direct", "error": None})
    start = monotonic()
    got = fetch.fetch(ORIGINAL, for_import=True)
    assert got.error == "Page took too long to read"
    assert monotonic() - start < 0.3


def test_import_dns_can_resolve_while_four_lookups_are_stalled(monkeypatch, web):
    answers, _, _ = web
    answers["slow.example"] = [PUBLIC]
    resolve = fetch.socket.getaddrinfo
    started = Event()
    release = Event()
    stalled = Barrier(4, action=started.set, timeout=3)

    def lookup(host, *args, **kwargs):
        if host == "slow.example":
            stalled.wait()
            release.wait(5)
        return resolve(host, *args, **kwargs)

    async def resolve_while_stalled():
        pending = [asyncio.create_task(fetch._resolve("https://slow.example/", True)) for _ in range(4)]
        try:
            assert await asyncio.to_thread(started.wait, 3)
            assert await asyncio.wait_for(fetch._resolve(ORIGINAL, True), 1) == [PUBLIC]
        finally:
            release.set()
            await asyncio.gather(*pending)

    monkeypatch.setattr(fetch.socket, "getaddrinfo", lookup)
    asyncio.run(resolve_while_stalled())


@pytest.mark.parametrize("phase", ["headers", "body", "fallback"])
def test_import_deadline_cancels_pending_http(web, monkeypatch, phase):
    _, _, replies = web
    closed = []

    async def wait_for_headers(request):
        try:
            await asyncio.sleep(1)
        finally:
            closed.append("headers")
        return httpx.Response(200)

    class WaitingBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"<html>"
            await asyncio.sleep(1)

        async def aclose(self):
            closed.append("body")

    monkeypatch.setattr(fetch, "IMPORT_DIRECT_TIMEOUT", 0.12)
    monkeypatch.setattr(fetch, "IMPORT_FALLBACK_TIMEOUT", 0.12)
    monkeypatch.setattr(fetch, "_FALLBACK_RESPONSE_SECONDS", 0.02)
    if phase == "fallback":
        monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
        replies["/old"] = httpx.Response(503)
        replies["/v2/scrape"] = wait_for_headers
    elif phase == "body":
        replies["/old"] = httpx.Response(200, stream=WaitingBody())
    else:
        replies["/old"] = wait_for_headers
    start = monotonic()
    assert fetch.fetch(ORIGINAL, for_import=True).html is None
    assert closed == ["body" if phase == "body" else "headers"]
    assert monotonic() - start < 0.6


def test_import_refuses_redirect_beyond_the_hop_limit(owner, ready_draft, web):
    answers, requests, replies = web
    answers["inside.example"] = ["10.0.0.2"]
    for hop in range(fetch.MAX_REDIRECTS):
        replies["/old" if hop == 0 else f"/{hop}"] = httpx.Response(302, headers={"location": f"/{hop + 1}"})
    replies[f"/{fetch.MAX_REDIRECTS}"] = httpx.Response(
        302, headers={"location": "http://inside.example/hidden"}
    )
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 422
    assert len(requests) == fetch.MAX_REDIRECTS + 1


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
def test_import_plain_fetch_bounds_the_body_and_uses_identity_encoding(web, monkeypatch, encoding):
    _, requests, replies = web
    monkeypatch.setattr(fetch, "MAX_BYTES", 64)
    body = b"p" * 65
    replies["/old"] = httpx.Response(
        200,
        stream=httpx.ByteStream(gzip.compress(body) if encoding == "gzip" else body),
        headers={"content-encoding": encoding},
    )
    with pytest.raises(httpx.HTTPError, match="Page too large" if encoding == "identity" else "encoding"):
        asyncio.run(fetch._direct(ORIGINAL, for_import=True))
    assert requests[0].headers["accept-encoding"] == "identity"


def test_builder_accepts_compressed_direct_html(web):
    _, requests, replies = web
    replies["/old"] = httpx.Response(
        200, headers={"content-encoding": "gzip"}, stream=httpx.ByteStream(gzip.compress(PAGE.encode()))
    )
    page = fetch.fetch(ORIGINAL)
    assert (page.html, page.via) == (PAGE, "direct")
    assert "gzip" in requests[0].headers["accept-encoding"]


def test_direct_client_uses_environment_and_default_pool_only_for_builder(web, monkeypatch):
    _, _, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    options = []
    mock_client = fetch.httpx.AsyncClient

    def client(**kwargs):
        options.append(kwargs)
        return mock_client(**kwargs)

    monkeypatch.setattr(fetch.httpx, "AsyncClient", client)
    assert fetch.fetch(ORIGINAL).html == PAGE
    assert asyncio.run(fetch._direct(ORIGINAL, for_import=True))[0] == PAGE
    assert options[0].get("trust_env", True)
    assert "limits" not in options[0]
    assert options[1]["trust_env"] is False
    assert options[1]["limits"].max_keepalive_connections == 0


@pytest.mark.parametrize(
    ("host", "address"),
    [
        ("dotless", PUBLIC),
        ("site.local", PUBLIC),
        ("site.internal", PUBLIC),
        ("article.example", "224.0.0.1"),
        ("article.example", "168.63.129.16"),
    ],
)
def test_stricter_address_checks_apply_only_to_imports(web, host, address):
    answers, requests, replies = web
    answers[host] = [address]
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    url = f"https://{host}/old"
    assert fetch.fetch(url).html == PAGE
    assert fetch.fetch(url, for_import=True).html is None
    assert len(requests) == 1


def test_builder_keeps_its_redirect_resolution(web):
    _, _, replies = web
    destination = "https://article.example:8443/new#section"
    replies["/old"] = httpx.Response(302, headers={"location": destination})
    replies["/new"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    assert fetch.fetch(ORIGINAL).final_url == destination
    assert fetch.fetch(ORIGINAL, for_import=True).html is None


def test_builder_accepts_fallback_html_larger_than_the_direct_limit(web, monkeypatch):
    _, _, replies = web
    monkeypatch.setattr(fetch, "MAX_BYTES", 64)
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    page = fetch.fetch(ORIGINAL)
    assert (page.html, page.via) == (PAGE, "firecrawl")


def test_builder_falls_back_without_resolving_the_checked_page_again(web, monkeypatch):
    answers, _, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")

    async def unavailable(_request):
        answers.pop("article.example")
        return httpx.Response(503)

    replies["/old"] = unavailable
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    page = fetch.fetch(ORIGINAL)
    assert (page.html, page.via) == (PAGE, "firecrawl")


def test_import_checks_redirects_and_cached_destinations(owner, ready_draft, web):
    answers, requests, replies = web
    answers["inside.example"] = ["10.0.0.2"]
    inside = "http://inside.example/hidden"
    replies["/old"] = httpx.Response(302, headers={"location": inside})
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 422
    cache.put(
        fetch.IMPORT_CACHE, ORIGINAL, {"html": PAGE, "via": "direct", "error": None, "final_url": inside}
    )
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 422
    # The cached page is skipped, and reading the page again is refused at the same redirect.
    assert [request.url.path for request in requests] == ["/old", "/old"]


@pytest.mark.parametrize(
    ("destination", "raw_html", "status"),
    [
        (DESTINATION, PAGE, 200),
        (DESTINATION, "<html></html>", 422),
        ("http://inside.example/hidden", PAGE, 422),
    ],
)
def test_import_uses_the_cached_fallback_only_after_unreadable_direct_html(
    owner, ready_draft, web, monkeypatch, destination, raw_html, status
):
    answers, requests, replies = web
    answers["inside.example"] = ["10.0.0.2"]
    replies["/old"] = httpx.Response(
        200, headers={"content-type": "text/html"}, text="<html><body></body></html>"
    )
    calls = []

    async def provider(request):
        assert requests[-2].url.path == "/old"
        assert request.headers["host"] == "api.firecrawl.dev"
        assert request.method == "POST"
        calls.append(json.loads(request.content)["url"])
        return httpx.Response(
            200,
            stream=httpx.ByteStream(
                json.dumps(
                    {
                        "success": True,
                        "data": {"rawHtml": raw_html, "metadata": {"url": destination}},
                    }
                ).encode()
            ),
        )

    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/v2/scrape"] = provider
    for _ in range(2):
        assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == status
    entry = cache.get(fetch.PAID, ORIGINAL)
    assert calls == [ORIGINAL]
    assert entry["html"] == raw_html
    assert entry["final_url"] == destination


def test_unreadable_cached_fallback_still_allows_direct_recovery(owner, ready_draft, web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(
        200, json={"success": True, "data": {"rawHtml": "<html></html>", "metadata": {"url": DESTINATION}}}
    )
    path = f"{ready_draft}/import"
    assert run_import(owner, path, {"url": ORIGINAL}).status_code == 422
    assert cache.get(fetch.PAID, ORIGINAL)["html"] == "<html></html>"
    assert run_import(owner, path, {"url": ORIGINAL}).status_code == 422
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    assert run_import(owner, path, {"url": ORIGINAL}).status_code == 200
    assert [request.url.path for request in requests] == ["/old", "/v2/scrape", "/old", "/old"]
    assert cache.get(fetch.IMPORT_CACHE, ORIGINAL)["via"] == "direct"
    # Reading it directly leaves the record that it was paid for.
    assert cache.get(fetch.PAID, ORIGINAL)["html"] == "<html></html>"
    assert cache.spend_total()["firecrawl"] == fetch.FIRECRAWL_USD_PER_CREDIT


def test_import_fallback_leaves_time_for_the_response(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    resolve = fetch._resolve

    async def slow_service_lookup(url, standard_ports):
        if url.startswith("https://api.firecrawl.dev/"):
            await asyncio.sleep(0.1)
        return await resolve(url, standard_ports)

    monkeypatch.setattr(fetch, "_resolve", slow_service_lookup)
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    assert fetch.fetch(ORIGINAL, for_import=True).html == PAGE
    timeout = json.loads(requests[-1].content)["timeout"]
    assert 0 < timeout <= (fetch.IMPORT_FALLBACK_TIMEOUT - 2) * 1000 - 100


def test_import_records_estimated_spend_when_the_fallback_response_exceeds_the_cap(web, monkeypatch):
    _, _, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    monkeypatch.setattr(fetch, "MAX_BYTES", 64)
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, stream=httpx.ByteStream(b"x" * 66_000))
    assert fetch.fetch(ORIGINAL, for_import=True).html is None
    assert cache.spend_total()["firecrawl"] == fetch.FIRECRAWL_USD_PER_CREDIT


def test_import_does_not_pay_again_for_a_page_the_builder_paid_for(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    monkeypatch.setattr(fetch, "MAX_BYTES", 64)
    cache.put("page", ORIGINAL, {"html": PAGE, "via": "firecrawl", "error": None, "final_url": ORIGINAL})
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    assert fetch.fetch(ORIGINAL, for_import=True).html is None
    assert [request.url.path for request in requests] == ["/old"]
    assert "firecrawl" not in cache.spend_total()


def test_import_uses_a_paid_page_the_builder_rejected_without_paying_again(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(
        200, json={"success": True, "data": {"rawHtml": PAGE, "metadata": {"url": DESTINATION}}}
    )
    built = fetch.fetch(ORIGINAL, usable=lambda content, _: len(content) > len(PAGE))
    assert built.html is None
    assert cache.get("page", ORIGINAL)["fallback_html"] == PAGE
    imported = fetch.fetch(ORIGINAL, for_import=True)
    assert (imported.html, imported.via, imported.final_url) == (PAGE, "firecrawl", DESTINATION)
    assert [request.url.path for request in requests] == ["/old", "/v2/scrape"]
    assert cache.spend_total()["firecrawl"] == fetch.FIRECRAWL_USD_PER_CREDIT


def test_builder_page_fetch_client_honours_the_environment(web, monkeypatch):
    _, _, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = replies["/other"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    options = []
    mock_client = fetch.httpx.AsyncClient

    def client(**kwargs):
        options.append(kwargs)
        return mock_client(**kwargs)

    monkeypatch.setattr(fetch.httpx, "AsyncClient", client)
    assert fetch.fetch(ORIGINAL).via == "firecrawl"
    assert fetch.fetch("https://article.example/other", for_import=True).via == "firecrawl"
    builder_service, import_service = options[1], options[3]
    assert builder_service["trust_env"] is True
    assert import_service["trust_env"] is False


@pytest.mark.parametrize("for_import", [False, True])
@pytest.mark.parametrize("body", [b'{"success": true, "data": null}', b"<html>Bad gateway</html>", b"[]"])
def test_unreadable_fallback_reply_records_estimated_spend(web, monkeypatch, for_import, body):
    _, _, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, stream=httpx.ByteStream(body))
    assert fetch.fetch(ORIGINAL, for_import=for_import).html is None
    assert cache.spend_total()["firecrawl"] == fetch.FIRECRAWL_USD_PER_CREDIT


def test_builder_cache_writes_prune_abandoned_temporary_files(monkeypatch):
    now = cache.time.time()
    monkeypatch.setattr(cache.time, "time", lambda: now)
    cache.put("page", ORIGINAL, {"html": PAGE})
    folder = cache.cache_dir() / "page"
    old = folder / "crashed.tmp"
    recent = folder / "writing.tmp"
    for path, age in ((old, cache.ABANDONED_AGE + 1), (recent, 60)):
        path.touch()
        os.utime(path, (now - age, now - age))
    cache.put("page", "https://article.example/next", {"html": PAGE})
    assert not old.exists()
    assert recent.exists()
    assert cache.get("page", ORIGINAL) == {"html": PAGE}


def test_import_request_returns_at_once_and_the_job_reads_the_page(owner, ready_draft, web):
    _, requests, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL + "#part"})
    assert started.status_code == 202
    job = started.json()
    assert (job["status"], job["html"], job["error"]) == ("queued", None, "")
    assert not requests
    assert jobs.Job.objects.get(id=job["id"]).payload["url"] == ORIGINAL
    seen = []
    record = jobs.Job.objects.filter(id=job["id"])
    real_fetch = jobs.fetch

    def watched(*args, **kwargs):
        seen.append(record.values_list("status", "progress").get())
        return real_fetch(*args, **kwargs)

    jobs.fetch = watched
    try:
        assert jobs.run_next()
    finally:
        jobs.fetch = real_fetch
    assert seen == [("running", "Reading the page")]
    done = owner.get(f"{ready_draft}/import/{job['id']}").json()
    assert done["status"] == "done"
    assert "Refreshing a sourdough starter" in done["html"]
    assert done["progress"] == ""


def test_a_slow_page_fails_clearly_in_the_job_and_can_be_retried(owner, ready_draft, web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setattr(fetch, "IMPORT_DIRECT_TIMEOUT", 0.2)

    async def stalled(_request):
        await asyncio.sleep(5)

    replies["/old"] = stalled
    start = monotonic()
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL})
    assert started.status_code == 202
    assert monotonic() - start < 0.5
    assert not requests
    start = monotonic()
    jobs.run_next()
    assert monotonic() - start < 2
    failed = owner.get(f"{ready_draft}/import/{started.json()['id']}").json()
    assert (failed["status"], failed["html"], failed["error"]) == ("failed", None, jobs.UNREADABLE)
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    assert run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 200
    # Finished imports are cleared a day later, not by the next import.
    assert jobs.Job.objects.filter(kind="import_page").count() == 2
    day_old = jobs.timezone.now() - jobs.KEEP_IMPORTS - jobs.timedelta(seconds=1)
    jobs.Job.objects.filter(kind="import_page").update(finished=day_old)
    send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL})
    assert jobs.Job.objects.filter(kind="import_page").count() == 1


def test_a_failed_fetch_is_reported_and_an_unexpected_error_is_not_shown(
    owner, ready_draft, web, monkeypatch
):
    _, _, replies = web
    replies["/old"] = httpx.Response(503)
    failed = run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL})
    assert (failed.status_code, failed.json()["detail"]) == (422, jobs.UNREADABLE)

    def broken(*_args, **_kwargs):
        raise KeyError("internal detail")

    monkeypatch.setattr(jobs, "fetch", broken)
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    jobs.run_next()
    state = owner.get(f"{ready_draft}/import/{started['id']}").json()
    assert state["status"] == "failed"
    assert "internal" not in state["error"] and "KeyError" not in state["error"]
    assert state["error"] == "We couldn’t import that page. Try again."


def test_two_imports_run_at_the_same_time(owner, web, monkeypatch):
    answers, _, replies = web
    workspace = owner.get("/api/session").json()["workspace"]["id"]
    paths = []
    for keyword in ("starter", "rye"):
        brief = Brief.objects.create(workspace_id=workspace, status=Brief.Status.READY, keyword=keyword)
        Draft.objects.create(workspace_id=workspace, brief=brief)
        paths.append(f"/api/briefs/{brief.id}/draft/import")
    both_reading = Barrier(2, timeout=5)

    async def page(_request):
        # Neither page is answered until both imports are reading.
        await asyncio.get_running_loop().run_in_executor(None, both_reading.wait)
        return httpx.Response(
            200, headers={"content-type": "text/html"}, stream=httpx.ByteStream(PAGE.encode())
        )

    replies["/a"] = replies["/b"] = page
    # The worker threads open their own database connections, which may need a real lookup.
    fake = fetch.socket.getaddrinfo
    monkeypatch.setattr(
        fetch.socket,
        "getaddrinfo",
        lambda host, *args, **kwargs: (fake if host in answers else REAL_GETADDRINFO)(host, *args, **kwargs),
    )
    started = [
        send(owner, "post", path, {"url": f"https://article.example/{name}"}).json()
        for path, name in zip(paths, "ab", strict=True)
    ]

    def worker():
        try:
            jobs.run_next(jobs.QUICK_KINDS)
        finally:
            connection.close()

    threads = [Thread(target=worker) for _ in started]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    states = [owner.get(f"{path}/{job['id']}").json() for path, job in zip(paths, started, strict=True)]
    assert [state["status"] for state in states] == ["done", "done"]
    assert all("Refreshing a sourdough starter" in state["html"] for state in states)


def test_the_job_checks_the_brief_again_when_it_runs(owner, ready_draft, web):
    _, requests, _ = web
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    assert send(owner, "put", ready_draft, {"doc": DOC, "revision": 0}).status_code == 200
    jobs.run_next()
    state = owner.get(f"{ready_draft}/import/{started['id']}").json()
    assert (state["status"], state["error"]) == ("failed", jobs.NOT_EMPTY)
    assert not requests


def test_a_job_for_a_moved_brief_never_reads_across_workspaces(owner, ready_draft, web, monkeypatch):
    from accounts.models import Organisation, Workspace

    _, requests, _ = web
    # Get past the requester check, which would stop it first, to test the brief lookup itself.
    monkeypatch.setattr(jobs, "_still_allowed", lambda _job: True)
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    job = jobs.Job.objects.get(id=started["id"])
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    # A job whose workspace does not own the brief finds nothing to import into.
    jobs.Job.objects.filter(id=job.id).update(workspace=other)
    jobs.run_next()
    job.refresh_from_db()
    assert (job.status, job.error) == ("failed", jobs.NOT_EMPTY)
    assert owner.get(f"{ready_draft}/import/{job.id}").status_code == 404
    assert not requests


def test_import_threads_take_only_imports_and_lost_imports_go_back_quickly(owner, ready_draft):
    workspace = Brief.objects.get().workspace
    build = jobs.enqueue(workspace, "build_brief", {"brief_id": str(Brief.objects.get().id)})
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    claimed = jobs.claim(jobs.QUICK_KINDS)
    assert str(claimed.id) == started["id"]
    assert jobs.claim(jobs.QUICK_KINDS) is None
    build.refresh_from_db()
    assert build.status == "queued"
    lost = jobs.timezone.now() - jobs.IMPORT_STALE_AFTER - jobs.timedelta(seconds=1)
    jobs.Job.objects.filter(id=claimed.id).update(locked=lost)
    assert jobs.requeue_stale() == 1
    assert jobs.Job.objects.get(id=claimed.id).status == "queued"


def _scrapes(requests):
    return sum(request.url.path == "/v2/scrape" for request in requests)


@pytest.mark.parametrize(
    "reply",
    [
        {"success": True, "data": {"rawHtml": "", "metadata": {"creditsUsed": 1}}},
        {"success": True, "data": {"metadata": {"creditsUsed": 1}}},
        {"success": True, "data": {"rawHtml": {"text": "oops"}}},
        {"success": True, "data": None},
        "not json",
    ],
)
def test_a_paid_reply_with_nothing_usable_is_never_paid_for_again(web, monkeypatch, reply):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    body = reply.encode() if isinstance(reply, str) else json.dumps(reply).encode()
    replies["/v2/scrape"] = httpx.Response(200, stream=httpx.ByteStream(body))
    assert fetch.fetch(ORIGINAL).html is None
    for _ in range(2):
        assert fetch.fetch(ORIGINAL, for_import=True).html is None
    assert _scrapes(requests) == 1
    assert cache.spend_total()["firecrawl"] == fetch.FIRECRAWL_USD_PER_CREDIT


def test_an_import_does_not_pay_for_a_page_the_builder_paid_for_meanwhile(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})

    async def builder_pays_meanwhile(_request):
        cache.put("page", ORIGINAL, {"html": PAGE, "via": "firecrawl", "error": None, "final_url": ORIGINAL})
        return httpx.Response(503)

    replies["/old"] = builder_pays_meanwhile
    imported = fetch.fetch(ORIGINAL, for_import=True)
    assert (imported.html, imported.via) == (PAGE, "firecrawl")
    assert _scrapes(requests) == 0


def test_builder_and_import_share_one_spelling_of_an_address(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    assert fetch.fetch("https://Article.example:443/old#top").via == "firecrawl"
    assert fetch.fetch(ORIGINAL, for_import=True).html == PAGE
    assert fetch.fetch(ORIGINAL).html == PAGE
    assert _scrapes(requests) == 1


def test_an_unclear_credit_count_is_recorded_as_one_credit(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(
        200, json={"success": True, "data": {"rawHtml": PAGE, "metadata": {"creditsUsed": "unknown"}}}
    )
    assert fetch.fetch(ORIGINAL).html == PAGE
    assert fetch.fetch("https://article.example/old?second", for_import=True).html == PAGE
    assert cache.spend_total()["firecrawl"] == 2 * fetch.FIRECRAWL_USD_PER_CREDIT
    assert _scrapes(requests) == 2


def test_two_imports_of_one_page_at_the_same_time_pay_once(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)

    async def slow_service(_request):
        await asyncio.sleep(0.3)
        return httpx.Response(
            200, stream=httpx.ByteStream(json.dumps({"success": True, "data": {"rawHtml": PAGE}}).encode())
        )

    replies["/v2/scrape"] = slow_service
    results = []
    threads = [
        Thread(target=lambda: results.append(fetch.fetch(ORIGINAL, for_import=True))) for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert [result.html for result in results] == [PAGE, PAGE]
    assert _scrapes(requests) == 1
    assert cache.spend_total()["firecrawl"] == fetch.FIRECRAWL_USD_PER_CREDIT


def test_an_import_stops_when_its_requester_has_left_the_workspace(owner, ready_draft, web):

    _, requests, _ = web
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    user_id = jobs.Job.objects.get(id=started["id"]).payload["user_id"]
    workspace = jobs.Job.objects.get(id=started["id"]).workspace
    remove(user_id, workspace.organisation_id)
    jobs.run_next()
    job = jobs.Job.objects.get(id=started["id"])
    assert (job.status, job.error) == ("failed", jobs.NO_ACCESS)
    assert not requests


def test_an_import_stops_when_its_requester_is_deactivated(owner, ready_draft, web):
    _, requests, _ = web
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    user_id = jobs.Job.objects.get(id=started["id"]).payload["user_id"]
    User.objects.filter(pk=user_id).update(is_active=False)
    jobs.run_next()
    job = jobs.Job.objects.get(id=started["id"])
    assert (job.status, job.error) == ("failed", jobs.NO_ACCESS)
    assert not requests


def test_an_import_stops_when_its_requester_loses_access_without_the_signal(owner, ready_draft, web):
    _, requests, _ = web
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    user_id = jobs.Job.objects.get(id=started["id"]).payload["user_id"]
    # A raw delete sends no post_delete, so nothing else turns the job off.
    Membership.objects.filter(user_id=user_id)._raw_delete("default")
    jobs.run_next()
    job = jobs.Job.objects.get(id=started["id"])
    assert (job.status, job.error) == ("failed", jobs.NO_ACCESS)
    assert not requests


def test_a_stalled_attempt_never_overwrites_a_later_one(owner, ready_draft, web, monkeypatch):
    _, _, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    stalled = jobs.claim(jobs.QUICK_KINDS)
    lost = jobs.timezone.now() - jobs.IMPORT_STALE_AFTER - jobs.timedelta(seconds=1)
    jobs.Job.objects.filter(id=stalled.id).update(locked=lost)
    assert jobs.requeue_stale() == 1
    assert jobs.run_next(jobs.QUICK_KINDS)

    def wakes_and_fails(_job):
        raise jobs.JobFailed(jobs.UNREADABLE)

    monkeypatch.setitem(jobs.HANDLERS, "import_page", wakes_and_fails)
    jobs.run(stalled)
    state = owner.get(f"{ready_draft}/import/{started['id']}").json()
    assert state["status"] == "done"
    assert "Refreshing a sourdough starter" in state["html"]


def test_a_second_import_leaves_an_uncollected_one_alone(owner, ready_draft, web):
    _, _, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    first = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    jobs.run_next()
    assert send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).status_code == 202
    state = owner.get(f"{ready_draft}/import/{first['id']}")
    assert state.status_code == 200
    assert state.json()["status"] == "done"


class _CutOff(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b'{"success": true, "da'
        raise httpx.ReadError("Connection lost")


def _cut_off(_request):
    async def reply():
        return httpx.Response(200, stream=_CutOff())

    return reply()


def _compressed(_request):
    async def reply():
        body = json.dumps({"success": True, "data": {"rawHtml": PAGE}}).encode()
        return httpx.Response(200, headers={"content-encoding": "br"}, stream=httpx.ByteStream(body))

    return reply()


@pytest.mark.parametrize(
    ("reply", "credits"),
    [
        (_cut_off, 1),
        (_compressed, 1),
        (httpx.Response(200, json={"data": {"metadata": {"creditsUsed": 2}}}), 2),
    ],
    ids=["cut-off", "compressed", "no-success"],
)
def test_a_paid_reply_lost_on_the_way_is_never_paid_for_again(web, monkeypatch, reply, credits):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = reply
    for _ in range(2):
        assert fetch.fetch(ORIGINAL, for_import=True).html is None
    assert fetch.fetch(ORIGINAL).html is None
    assert _scrapes(requests) == 1
    assert cache.spend_total()["firecrawl"] == credits * fetch.FIRECRAWL_USD_PER_CREDIT


def test_reading_a_paid_page_directly_keeps_the_record_that_it_was_paid_for(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": ""}})
    assert fetch.fetch(ORIGINAL, for_import=True).html is None
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    assert fetch.fetch(ORIGINAL, for_import=True).via == "direct"
    replies["/old"] = httpx.Response(503)
    assert fetch.fetch(ORIGINAL).html is None
    assert _scrapes(requests) == 1


def test_a_bare_host_and_its_root_path_are_one_page(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    assert fetch.fetch("https://article.example").via == "firecrawl"
    assert fetch.fetch("https://article.example/", for_import=True).html == PAGE
    assert _scrapes(requests) == 1


def test_a_slower_builder_never_replaces_a_paid_page_another_kept(web, monkeypatch):
    _, _, replies = web

    async def another_builder_pays_meanwhile(_request):
        cache.put("page", ORIGINAL, {"html": PAGE, "via": "firecrawl", "error": None, "final_url": ORIGINAL})
        return httpx.Response(404)

    replies["/old"] = another_builder_pays_meanwhile
    assert fetch.fetch(ORIGINAL).html is None
    assert cache.get("page", ORIGINAL)["html"] == PAGE


def test_an_import_finds_a_page_the_builder_kept_under_another_spelling(owner, ready_draft, web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    spelt = "https://Article.example:443/old"
    cache.put(
        "page",
        spelt,
        {"html": None, "via": "none", "error": "HTTP 503", "fallback_html": PAGE, "fallback_url": spelt},
    )
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    call_command("normalise_page_cache")
    imported = run_import(owner, f"{ready_draft}/import", {"url": spelt})
    assert imported.status_code == 200, imported.content
    assert _scrapes(requests) == 0


def test_a_credit_count_too_large_for_a_float_is_recorded_as_one_credit(web, monkeypatch):
    _, _, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    body = json.dumps({"success": True, "data": {"rawHtml": PAGE, "metadata": {"creditsUsed": 0}}})
    body = body.replace('"creditsUsed": 0', '"creditsUsed": 1' + "0" * 350)
    replies["/v2/scrape"] = httpx.Response(200, content=body.encode())
    assert fetch.fetch(ORIGINAL).html == PAGE
    assert cache.spend_total()["firecrawl"] == fetch.FIRECRAWL_USD_PER_CREDIT


def test_a_lone_surrogate_in_a_paid_page_does_not_break_a_later_import(web, monkeypatch):
    _, _, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    body = json.dumps({"success": True, "data": {"rawHtml": "\ud800" + PAGE}})
    replies["/v2/scrape"] = httpx.Response(200, content=body.encode())
    assert fetch.fetch(ORIGINAL).via == "firecrawl"
    assert "Refreshing a sourdough starter" in fetch.fetch(ORIGINAL, for_import=True).html


def test_import_threads_put_back_their_own_lost_imports(owner, ready_draft, web):
    from briefs.management.commands.runworker import work

    _, _, replies = web
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    started = send(owner, "post", f"{ready_draft}/import", {"url": ORIGINAL}).json()
    lost = jobs.claim(jobs.QUICK_KINDS)
    jobs.Job.objects.filter(id=lost.id).update(
        locked=jobs.timezone.now() - jobs.IMPORT_STALE_AFTER - jobs.timedelta(seconds=1)
    )
    work(jobs.QUICK_KINDS, True)
    job = jobs.Job.objects.get(id=started["id"])
    assert (job.status, job.attempts) == ("done", 2)


def test_an_import_thread_keeps_going_after_the_database_drops_out(monkeypatch):
    from django.db import OperationalError

    from briefs.management.commands import runworker

    class Stopped(BaseException):
        pass

    calls = []

    def requeue(kinds):
        calls.append(kinds)
        if len(calls) <= 2:
            raise OperationalError("server closed the connection unexpectedly")
        raise Stopped

    pauses = []
    monkeypatch.setattr(runworker.jobs, "requeue_stale", requeue)
    with pytest.raises(Stopped):
        runworker.work_on_imports(pauses.append)
    assert calls == [jobs.QUICK_KINDS] * 3
    # It waits longer each time the database is still away.
    assert pauses == [1, 2]


def test_an_import_thread_logs_the_pause_it_really_takes(monkeypatch, caplog):
    from django.db import OperationalError

    from briefs.management.commands import runworker

    class Stopped(BaseException):
        pass

    at = [0.0]
    # Two quick failures, then a long healthy run before the third.
    runs = iter([0, 0, 65])

    def requeue(kinds):
        try:
            at[0] += next(runs)
        except StopIteration:
            raise Stopped from None
        raise OperationalError("server closed the connection unexpectedly")

    pauses = []
    monkeypatch.setattr(runworker.jobs, "requeue_stale", requeue)
    with caplog.at_level("ERROR", logger=runworker.__name__), pytest.raises(Stopped):
        runworker.work_on_imports(pauses.append, lambda: at[0])
    assert pauses == [1, 2, 1]
    logged = [r.getMessage() for r in caplog.records if r.name == runworker.__name__]
    assert logged == [f"Worker thread for import_page hit an error; trying again in {p} s" for p in pauses]


def test_older_cache_entries_move_to_one_spelling_keeping_what_was_paid(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    paid = {"html": PAGE, "via": "firecrawl", "error": None, "final_url": ORIGINAL}
    # Written by earlier versions, each under the address as it was given.
    cache.put("page", "https://article.example", {**paid, "html": None, "fallback_html": PAGE, "via": "none"})
    cache.put("page", ORIGINAL, {"html": None, "via": "none", "error": "HTTP 503", "final_url": ORIGINAL})
    cache.put("page", "https://Article.example:443/old", paid)
    cache.put(fetch.IMPORT_CACHE, "https://article.example/other", {**paid, "html": ""})
    call_command("normalise_page_cache")
    assert cache.get("page", ORIGINAL)["html"] == PAGE
    assert cache.get(fetch.PAID, "https://article.example/other")["html"] == ""
    replies["/"] = replies["/old"] = replies["/other"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    assert fetch.fetch("https://article.example/", for_import=True).html == PAGE
    assert fetch.fetch(ORIGINAL, for_import=True).html == PAGE
    assert fetch.fetch("https://article.example/other", for_import=True).html is None
    assert _scrapes(requests) == 0
    # It runs once per cache folder.
    cache.put("page", "https://Article.example/later", paid)
    call_command("normalise_page_cache")
    assert cache.get("page", "https://article.example/later") is None


def test_a_paying_builder_keeps_its_result_before_another_builder_keeps_a_failure(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    answers = iter([httpx.Response(503), httpx.Response(404)])

    async def direct(_request):
        return next(answers)

    replies["/old"] = direct
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    judging = Event()

    def slow_to_judge(page, _url):
        if page == PAGE:
            judging.set()
            sleep(0.5)
        return bool(page)

    paying = Thread(target=lambda: fetch.fetch(ORIGINAL, usable=slow_to_judge))
    paying.start()
    assert judging.wait(5)
    fetch.fetch(ORIGINAL)
    paying.join(5)
    assert cache.get("page", ORIGINAL)["html"] == PAGE
    assert _scrapes(requests) == 1


def test_an_import_waits_for_a_payment_still_arriving_instead_of_failing(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    arriving = Event()

    class Slow(httpx.AsyncByteStream):
        async def __aiter__(self):
            arriving.set()
            await asyncio.sleep(0.4)
            yield json.dumps({"success": True, "data": {"rawHtml": PAGE}}).encode()

    async def service(_request):
        return httpx.Response(200, stream=Slow())

    replies["/v2/scrape"] = service
    results = []
    first = Thread(target=lambda: results.append(fetch.fetch(ORIGINAL, for_import=True)))
    first.start()
    assert arriving.wait(5)
    results.append(fetch.fetch(ORIGINAL, for_import=True))
    first.join(5)
    assert [result.html for result in results] == [PAGE, PAGE]
    assert _scrapes(requests) == 1


def test_a_builder_never_keeps_an_empty_page_paid_for_by_an_import(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, content=b"not json")
    assert fetch.fetch(ORIGINAL, for_import=True).html is None
    assert fetch.fetch(ORIGINAL).html is None
    assert cache.get("page", ORIGINAL) is None
    assert _scrapes(requests) == 1
    # Once the payment record has expired, an import may try the service again.
    record = cache.get(fetch.PAID, ORIGINAL)
    cache.put_saved(fetch.PAID, ORIGINAL, record, record["paid_at"] - fetch.PAID_WINDOW - 1)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    assert fetch.fetch(ORIGINAL, for_import=True).html == PAGE
    assert _scrapes(requests) == 2


def test_cached_and_fresh_direct_reads_share_one_import_deadline(web, monkeypatch):
    _, _, replies = web
    replies["/old"] = httpx.Response(503)
    resolve = fetch.socket.getaddrinfo

    def slow_lookup(*args, **kwargs):
        sleep(0.1)
        return resolve(*args, **kwargs)

    monkeypatch.setattr(fetch.socket, "getaddrinfo", slow_lookup)
    monkeypatch.setattr(fetch, "IMPORT_DIRECT_TIMEOUT", 0.25)
    # Two cached pages, each unusable for the import and reached at another address:
    # each check fits the deadline on its own, but not together with a fresh read.
    cache.put(
        "page",
        ORIGINAL,
        {"html": "<p>x</p>", "via": "direct", "error": None, "final_url": "https://article.example/moved"},
    )
    cache.put(
        fetch.PAID,
        ORIGINAL,
        {"paid_at": 0, "html": "<p>y</p>", "final_url": "https://article.example/again", "in_flight": False},
        max_age=fetch.PAID_WINDOW,
    )
    start = monotonic()
    fetch.fetch(ORIGINAL, usable=lambda page, _url: len(page) > 100, for_import=True)
    assert monotonic() - start < 0.4


def test_an_older_cached_page_with_a_lone_surrogate_still_imports(web):
    cache.put(
        "page", ORIGINAL, {"html": "\ud800" + PAGE, "via": "firecrawl", "error": None, "final_url": ORIGINAL}
    )
    assert "Refreshing a sourdough starter" in fetch.fetch(ORIGINAL, for_import=True).html


@pytest.mark.parametrize("newer", ["https://article.example/", "https://article.example"])
def test_normalising_keeps_the_newest_payment_for_a_page(web, monkeypatch, newer):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    paid = {"html": "<p>x</p>", "via": "firecrawl", "error": None, "final_url": "https://article.example/"}
    hour = 60 * 60
    for spelling in ("https://article.example/", "https://article.example"):
        age = hour if spelling == newer else 23 * hour
        cache.put_saved(fetch.IMPORT_CACHE, spelling, paid, time.time() - age)
    call_command("normalise_page_cache")
    assert time.time() - cache.get(fetch.PAID, "https://article.example/")["paid_at"] < 2 * hour
    # Two more hours on, the older payment would have run out and been paid again.
    record = cache.get(fetch.PAID, "https://article.example/")
    cache.put_saved(fetch.PAID, "https://article.example/", record, record["paid_at"] - 2 * hour)
    replies["/"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    fetch.fetch("https://article.example/", usable=lambda page, _url: page == PAGE, for_import=True)
    assert _scrapes(requests) == 0


def test_normalising_keeps_a_readable_page_over_a_failure(web):
    _, requests, replies = web
    cache.put("page", "https://article.example/", {"html": None, "via": "none", "error": "HTTP 404"})
    cache.put("page", "https://article.example", {"html": PAGE, "via": "direct", "error": None})
    call_command("normalise_page_cache")
    replies["/"] = httpx.Response(404)
    assert fetch.fetch("https://article.example/").html == PAGE


def test_a_page_an_import_paid_for_and_could_not_use_is_tried_again_by_a_later_build(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, content=b"not json")
    assert fetch.fetch(ORIGINAL, for_import=True).html is None
    # Unusable for this build only: nothing is kept for good.
    assert fetch.fetch(ORIGINAL).html is None
    assert cache.get("page", ORIGINAL) is None
    assert _scrapes(requests) == 1
    # A day on, the payment has run out and a build pays for the page itself.
    record = cache.get(fetch.PAID, ORIGINAL)
    cache.put_saved(fetch.PAID, ORIGINAL, record, record["paid_at"] - fetch.PAID_WINDOW - 60 * 60)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    assert fetch.fetch(ORIGINAL).html == PAGE
    assert _scrapes(requests) == 2


def test_an_import_checks_a_rejected_paid_page_once(web, monkeypatch):
    _, _, replies = web
    replies["/old"] = httpx.Response(503)
    cache.put(
        fetch.PAID,
        ORIGINAL,
        {
            "paid_at": time.time(),
            "html": "<p>y</p>",
            "final_url": "https://article.example/again",
            "in_flight": False,
        },
        max_age=fetch.PAID_WINDOW,
    )
    checked = []
    resolve = fetch._resolve

    async def counting(address, *args):
        checked.append(address)
        return await resolve(address, *args)

    monkeypatch.setattr(fetch, "_resolve", counting)
    fetch.fetch(ORIGINAL, usable=lambda page, _url: len(page) > 100, for_import=True)
    assert checked.count("https://article.example/again") == 1


def _built_during_an_outage(web, monkeypatch, maintenance_url):
    """A build met a 503, paid for the page and rejected the maintenance notice it got."""
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    notice = "<html><body><p>Back soon.</p></body></html>"
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(
        200, json={"success": True, "data": {"rawHtml": notice, "metadata": {"url": maintenance_url}}}
    )
    assert fetch.fetch(ORIGINAL, usable=lambda page, _url: len(page) > len(notice)).html is None
    assert cache.get("page", ORIGINAL)["fallback_html"] == notice
    # A month on.
    month = 30 * 24 * 60 * 60
    for kind in ("page", fetch.PAID):
        old = cache.entry(kind, ORIGINAL)
        cache.put_saved(kind, ORIGINAL, old["value"], old["saved"] - month)
    return notice


def test_an_import_reads_a_recovered_page_instead_of_a_months_old_maintenance_notice(web, monkeypatch):
    _, requests, replies = web
    _built_during_an_outage(web, monkeypatch, DESTINATION)
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    imported = fetch.fetch(ORIGINAL, for_import=True)
    assert (imported.html, imported.via) == (PAGE, "direct")
    assert _scrapes(requests) == 1


def test_an_import_reads_a_recovered_page_after_the_maintenance_host_has_gone(web, monkeypatch):
    answers, requests, replies = web
    answers["maintenance.example"] = [PUBLIC]
    _built_during_an_outage(web, monkeypatch, "https://maintenance.example/")
    del answers["maintenance.example"]
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    imported = fetch.fetch(ORIGINAL, for_import=True)
    assert (imported.html, imported.via, imported.error) == (PAGE, "direct", None)
    assert _scrapes(requests) == 1


def test_an_import_of_a_page_still_down_reuses_the_old_paid_page_without_paying(web, monkeypatch):
    _, requests, replies = web
    notice = _built_during_an_outage(web, monkeypatch, DESTINATION)
    imported = fetch.fetch(ORIGINAL, for_import=True)
    assert imported.html == notice
    assert [request.url.path for request in requests][-1] == "/old"
    assert _scrapes(requests) == 1


def test_an_old_kept_page_is_never_imported_while_its_own_address_cannot_be_checked(web, monkeypatch):
    answers, requests, replies = web
    answers["maintenance.example"] = [PUBLIC]
    _built_during_an_outage(web, monkeypatch, "https://maintenance.example/")
    resolve = fetch._resolve

    async def stalled_for_the_page(address, *args):
        if address.startswith("https://article.example"):
            await asyncio.sleep(5)
        return await resolve(address, *args)

    monkeypatch.setattr(fetch, "_resolve", stalled_for_the_page)
    monkeypatch.setattr(fetch, "IMPORT_DIRECT_TIMEOUT", 0.05)
    monkeypatch.setattr(fetch, "IMPORT_FALLBACK_TIMEOUT", 0.3)
    imported = fetch.fetch(ORIGINAL, for_import=True)
    assert imported.html is None
    assert _scrapes(requests) == 1


def test_an_import_reads_a_recovered_page_the_same_day_after_the_maintenance_host_has_gone(web, monkeypatch):
    answers, requests, replies = web
    answers["maintenance.example"] = [PUBLIC]
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    notice = "<html><body><p>Back soon.</p></body></html>"
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(
        200,
        json={
            "success": True,
            "data": {"rawHtml": notice, "metadata": {"url": "https://maintenance.example/"}},
        },
    )
    assert fetch.fetch(ORIGINAL, usable=lambda page, _url: len(page) > len(notice)).html is None
    del answers["maintenance.example"]
    # Still down: no import, and no second payment.
    assert fetch.fetch(ORIGINAL, for_import=True).html is None
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=PAGE)
    imported = fetch.fetch(ORIGINAL, for_import=True)
    assert (imported.html, imported.via, imported.error) == (PAGE, "direct", None)
    assert _scrapes(requests) == 1


def test_what_a_page_loses_on_import_is_taken_out_in_one_pass(monkeypatch):
    """One at a time, the text left behind is copied each time: time that grows with its square."""
    from lxml.html import HtmlElement

    from engine import extract

    def one_at_a_time(self):
        raise AssertionError("taken out one at a time")

    monkeypatch.setattr(HtmlElement, "drop_tag", one_at_a_time)
    monkeypatch.setattr(HtmlElement, "drop_tree", one_at_a_time)
    page = (
        '<html><body><p>before <a href="javascript:x"><b>kept</b> words</a> between <img src="">after '
        '<a href="/b">link</a> end</p><script>gone</script> tail<!-- gone --></body></html>'
    )
    monkeypatch.setattr(extract, "_main_content", lambda *a, **k: page)
    html = extract.extract_draft_html("", "https://a.example/")
    assert "<b>kept</b> words between after " in html and "gone" not in html and " tail" in html
    assert '<a href="https://a.example/b">link</a>' in html and "oo-" not in html


@pytest.mark.parametrize(
    "url, slug",
    [
        ("https://a.example/guides/clean-gutters/", "clean-gutters"),
        ("https://a.example/guides/clean-gutters.html?utm=1#top", "clean-gutters"),
        ("https://a.example/guides/index.php", "guides"),
        ("https://a.example/caf%C3%A9-guide", "café-guide"),
        ("https://a.example/v1.5-notes", "v1.5-notes"),
        ("https://a.example/", ""),
        ("https://a.example", ""),
    ],
)
def test_a_page_names_its_own_title_description_and_slug(url, slug):
    page = (
        "<head><title> Clean gutters\n| Example </title>"
        "<meta name='Description' content='Do it &amp; stay safe.'></head>"
        "<body><svg><title>Logo</title></svg><p>Text</p></body>"
    )
    assert page_fields(page, url) == {
        "title": "Clean gutters | Example",
        "description": "Do it & stay safe.",
        "slug": slug,
        "social_title": "",
        "social_description": "",
    }
    assert page_fields("<p>Text</p>", url)["title"] == ""
    drawing = "<head></head><body><svg><title>Close menu</title></svg><h1>Real</h1></body>"
    assert page_fields(drawing, url)["title"] == ""


def test_what_a_page_says_when_shared_comes_only_where_it_is_something_else():
    def shared(*metas: str) -> tuple[str, str]:
        head = "<title>Clean gutters</title><meta name='description' content='Do it safely.'>"
        found = page_fields(f"<head>{head}{''.join(metas)}</head><p>Text</p>", ORIGINAL)
        assert (found["title"], found["description"]) == ("Clean gutters", "Do it safely.")
        return found["social_title"], found["social_description"]

    title, same = "<meta property='og:title' content='{}'>", "<meta property='og:description' content='{}'>"
    assert shared() == ("", "")
    assert shared(title.format(" Clean  gutters "), same.format("Do it safely.")) == ("", "")
    assert shared(title.format("Your gutters &amp; you"), same.format("Up a ladder?")) == (
        "Your gutters & you",
        "Up a ladder?",
    )
    assert shared("<meta name='og:title' content='By name'>") == ("By name", "")
    assert shared(title.format("")) == ("", "")


def test_a_shared_text_a_plugin_filled_in_by_itself_is_not_brought():
    def shared(own: str) -> tuple[str, str]:
        metas = "<meta property='og:title' content='Gutters'>"
        metas += "<meta property='og:description' content='Start at the downpipe and [&hellip;]'>"
        found = page_fields(f"<head>{own}{metas}</head><p>Text</p>", ORIGINAL)
        return found["social_title"], found["social_description"]

    title, description = "<title>Clean gutters</title>", "<meta name='description' content='{}'>"
    assert shared("") == ("", "")
    assert shared(title) == ("Gutters", "")
    assert shared(title + description.format(" ")) == ("Gutters", "")
    assert shared(description.format("Do it safely.")) == ("", "Start at the downpipe and […]")


def test_more_than_a_draft_can_hold_is_cut(owner, ready_draft, web):
    _, _, replies = web
    head = f"<title>{'t' * 400}</title><meta name='description' content='{'d' * 1200}'>"
    head += f"<meta property='og:title' content='{'s' * 400}'>"
    head = f"<head>{head}<meta property='og:description' content='{'e' * 1200}'></head>"
    page = PAGE.replace("<head><title>Refreshing a sourdough starter</title></head>", head)
    replies["/old"] = httpx.Response(200, headers={"content-type": "text/html"}, text=page)
    said = run_import(owner, f"{ready_draft}/import", {"url": ORIGINAL}).json()
    assert (len(said["title"]), len(said["description"]), said["slug"]) == (300, 1000, "old")
    assert (len(said["social_title"]), len(said["social_description"])) == (300, 1000)
