"""Pages added to a brief by address (decision 0104)."""

import asyncio
import gzip

import httpx
import pytest
from django.core.management import call_command
from django.test import Client

from accounts.models import User, Workspace
from briefs import aicheck, jobs
from briefs.models import Brief
from engine import build as build_mod
from engine import cache, extract, fetch
from publicapi import webhooks
from publicapi.models import ApiToken
from usage import budget

from .helpers import send
from .test_engine import _stub_web, _two_searches
from .test_related_searches import KEYWORD, searches, url  # noqa: F401 - a fixture, used by name

pytestmark = pytest.mark.django_db(transaction=True)

MAIN = "how to make sourdough starter"
OWN = "https://mine.example/guide"
OTHER = "https://other.example/new"


# --- the address --------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "example.com/page",
        "ftp://example.com/",
        "file:///etc/passwd",
        "https://",
        "https://user:secret@example.com/",
        "https://example.com:8443/",
        "http://localhost/",
        "http://intranet/",
        "http://printer.local/",
        "http://db.internal/",
        "http://127.0.0.1/",
        "http://10.1.2.3/",
        "http://169.254.169.254/latest/meta-data",
        "http://168.63.129.16/",
        "http://[::1]/",
        "http://[::ffff:10.0.0.1]/",
        "http://[fd00::1]/",
        "http://192.0.2.1/",
        "http://198.18.0.1/",
        "http://[2001:db8::1]/",
        "http://[3fff:123::1]/",
    ],
)
def test_only_public_web_addresses_are_taken(text):
    with pytest.raises(fetch.Blocked):
        fetch.added_address(text)


def test_an_address_is_kept_without_its_fragment():
    assert fetch.added_address("  https://Mine.Example/Guide?a=1#top ") == "https://mine.example/Guide?a=1"


def test_the_same_page_written_another_way_is_one_page():
    same = [
        "https://www.mine.example/guide/",
        "http://mine.example/guide#top",
        "https://MINE.example:443/guide",
    ]
    assert {fetch.page_key(u) for u in same} == {fetch.page_key(OWN)}
    other = [
        "https://mine.example/Guide",
        "https://mine.example/guide?p=2",
        "https://blog.mine.example/guide",
    ]
    assert fetch.page_key(OWN) not in {fetch.page_key(u) for u in other}


def _web(monkeypatch, handler, private=("inside.example",)):
    def getaddrinfo(host, port, **kwargs):
        # An address that is already a number resolves to itself.
        found = host if host[0].isdigit() else "10.0.0.5" if host in private else "93.184.216.34"
        return [(None, None, None, "", (found, port))]

    real = httpx.AsyncClient
    monkeypatch.setattr(fetch.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(
        fetch.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)


@pytest.mark.parametrize(
    "to", ["http://inside.example/admin", "http://127.0.0.1/", "https://ok.example:8443/"]
)
def test_a_typed_address_is_held_to_the_import_rules_at_each_redirect(monkeypatch, to):
    sent = []

    def handler(request):
        sent.append(request.headers["host"])
        return httpx.Response(302, headers={"location": to})

    _web(monkeypatch, handler)
    got = fetch.fetch(OWN, strict=True)
    assert got.html is None and sent == ["mine.example"]
    # Not kept: a search can list the same page, and is held to the usual rules.
    assert cache.get("page", fetch.cache_key(OWN)) is None


def test_a_typed_name_that_leads_inside_is_never_asked(monkeypatch):
    sent = []
    _web(monkeypatch, lambda request: sent.append(1), private=("mine.example",))
    assert fetch.fetch(OWN, strict=True).error == "Address is not public" and sent == []


def test_a_failure_under_the_stricter_rules_does_not_answer_for_a_result(monkeypatch):
    """A page always sent zipped cannot be read as an added one, but can as a search result."""
    sent = []

    def handler(request):
        sent.append(1)
        headers = {"content-type": "text/html", "content-encoding": "gzip"}
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(gzip.compress(b"<p>words</p>")))

    _web(monkeypatch, handler)
    refused = fetch.fetch(OWN, strict=True, before_paying=lambda: None)
    assert refused.html is None and "encoding" in refused.error
    # Kept for the added page, so a rebuild says the same without asking.
    assert fetch.fetch(OWN, strict=True).cached and sent == [1]
    assert fetch.fetch(OWN).html == "<p>words</p>"
    # From then on there is a copy, and it does for both.
    assert fetch.fetch(OWN, strict=True).html == "<p>words</p>"


def test_a_typed_page_is_read_once_and_kept(monkeypatch):
    sent = []

    def handler(request):
        sent.append(1)
        return httpx.Response(
            200, headers={"content-type": "text/html"}, stream=httpx.ByteStream(b"<p>hi</p>")
        )

    _web(monkeypatch, handler)
    assert fetch.fetch(OWN, strict=True).html == fetch.fetch(OWN, strict=True).html == "<p>hi</p>"
    assert sent == [1]


ELSEWHERE = ["http://inside.example/admin", "http://127.0.0.1/", "https://ok.example:8443/"]


@pytest.mark.parametrize("landed", ELSEWHERE)
def test_a_copy_kept_under_the_looser_rules_is_checked_too(monkeypatch, landed):
    sent = []
    _web(monkeypatch, lambda request: sent.append(1))
    kept = {"html": "<p>hi</p>", "via": "direct", "error": None, "final_url": landed}
    cache.put("page", fetch.cache_key(OWN), kept)
    got = fetch.fetch(OWN, strict=True)
    assert got.html is None and got.error in ("Address is not public", "Only standard web ports are allowed")
    assert sent == []
    # As a search result it is read as before, and the copy is still there.
    assert fetch.fetch(OWN).html == "<p>hi</p>"


def test_a_kept_copy_of_a_name_that_now_leads_inside_is_not_used(monkeypatch):
    _web(monkeypatch, lambda request: None, private=("mine.example",))
    kept = {"html": "<p>hi</p>", "via": "direct", "error": None, "final_url": "https://ok.example/"}
    cache.put("page", fetch.cache_key(OWN), kept)
    assert fetch.fetch(OWN, strict=True).error == "Address is not public"


def test_a_kept_copy_is_used_while_its_name_does_not_resolve(monkeypatch):
    _web(monkeypatch, lambda request: None)
    kept = {"html": "<p>hi</p>", "via": "direct", "error": None, "final_url": OWN}
    cache.put("page", fetch.cache_key(OWN), kept)

    def down(*args, **kwargs):
        raise fetch.socket.gaierror("no answer")

    monkeypatch.setattr(fetch.socket, "getaddrinfo", down)
    assert fetch.fetch(OWN, strict=True).html == "<p>hi</p>"


def test_a_typed_page_that_trickles_is_given_up_on(monkeypatch):
    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(200):
                await asyncio.sleep(0.02)
                yield b"<p>a</p>"

    _web(
        monkeypatch,
        lambda request: httpx.Response(200, headers={"content-type": "text/html"}, stream=Trickle()),
    )
    monkeypatch.setattr(fetch, "TYPED_DIRECT_TIMEOUT", 0.3)
    got = fetch.fetch(OWN, strict=True)
    assert got.html is None and "Page took too long to read" in got.error


@pytest.mark.parametrize("landed", [*ELSEWHERE, "https://ok.example/"])
def test_where_a_paid_read_landed_is_checked_and_paid_for_once(monkeypatch, landed):
    paid = []

    def handler(request):
        if request.headers["host"] != "api.firecrawl.dev":
            return httpx.Response(403)
        paid.append(1)
        page = {"rawHtml": "<p>hi</p>", "metadata": {"url": landed, "creditsUsed": 1}}
        return httpx.Response(200, json={"success": True, "data": page})

    _web(monkeypatch, handler)
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test")
    for _ in range(2):  # and again on a rebuild
        got = fetch.fetch(OWN, strict=True, before_paying=lambda: None)
        assert got.html == ("<p>hi</p>" if landed == "https://ok.example/" else None)
    assert paid == [1]


def test_a_pages_own_title_and_description():
    html = (
        '<html><head><title> Feed  it </title><meta name="Description" content="How to feed."></head></html>'
    )
    assert extract.shown_texts(html) == ("Feed it", "How to feed.")
    named = '<?xml version="1.0" encoding="UTF-8"?>\n' + html
    assert extract.shown_texts(named) == ("Feed it", "How to feed.")
    assert extract.shown_texts("<p>nothing</p>") == extract.shown_texts("") == ("", "")


# --- the build ----------------------------------------------------------------------


def test_an_added_page_counts_and_is_marked(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    strict = {}
    stub = build_mod.fetch

    def spy(url, usable=None, **kwargs):
        strict[url] = kwargs["strict"]
        return stub(url, usable)

    monkeypatch.setattr(build_mod, "fetch", spy)
    chosen = [f"https://main{r}.example/p" for r in (1, 2, 3)]
    brief = build_mod.build(MAIN, only=[*chosen, OWN], added=[OWN, OTHER])
    read = [c for c in brief["competitors"] if c["excluded"] is None]
    assert [c["url"] for c in read] == [*chosen, OWN]
    assert all(len(t["uses"]) == 4 for t in brief["terms"])
    mine, other = brief["competitors"][-2:]
    assert (mine["added"], mine["rank"], mine["domain"]) == (True, 0, "mine.example")
    assert mine["title"] and isinstance(mine["score"], int) and mine["words"] > 0
    # Cleared, it stays in the list to be selected again.
    assert (other["url"], other["added"], other["excluded"]) == (OTHER, True, "Not chosen")
    assert not any("added" in c for c in brief["competitors"][:-2])
    assert strict == {**dict.fromkeys(chosen, False), OWN: True}


def test_an_added_page_keeps_its_mark_when_a_term_changes(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    chosen = [f"https://main{r}.example/p" for r in (1, 2, 3)]
    asked = {"only": [*chosen, OWN], "added": [OWN, OTHER]}
    first = build_mod.build(MAIN, **asked)
    # Nothing cached, so the results come from the brief, which lists the added pages too.
    monkeypatch.setattr(build_mod.serp, "search", lambda *a, **k: None)
    again = build_mod.build(MAIN, **asked, saved=first)
    pages = [(c["url"], c["rank"], c.get("added"), c["excluded"]) for c in again["competitors"]]
    assert pages == [(c["url"], c["rank"], c.get("added"), c["excluded"]) for c in first["competitors"]]


def test_an_added_page_does_not_set_the_title_length(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    monkeypatch.setattr(build_mod, "shown_texts", lambda html: ("A title " * 30, "A description " * 40))
    chosen = [f"https://main{r}.example/p" for r in range(1, 6)]
    without = build_mod.build(MAIN, only=chosen)
    with_it = build_mod.build(MAIN, only=[*chosen, OWN], added=[OWN])

    def lengths(brief):
        return [c for c in brief["checks"] if c["kind"] in ("seo_title_length", "description_length")]

    assert lengths(without) == lengths(with_it)


def test_an_added_page_that_a_search_lists_is_a_result(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    chosen = [f"https://main{r}.example/p" for r in (1, 2, 3)]
    brief = build_mod.build(MAIN, only=chosen, added=[chosen[0]])
    assert brief["competitors"][0]["rank"] == 1 and "added" not in brief["competitors"][0]
    assert len(brief["competitors"]) == 12


def test_an_unreadable_added_page_is_listed_with_its_reason(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    stub = build_mod.fetch
    monkeypatch.setattr(
        build_mod,
        "fetch",
        lambda url, usable=None, **_: (
            fetch.Fetched(url, None, "none", "HTTP 403") if url == OWN else stub(url, usable)
        ),
    )
    chosen = [f"https://main{r}.example/p" for r in (1, 2, 3)]
    for _ in range(2):  # and again on a rebuild
        brief = build_mod.build(MAIN, only=[*chosen, OWN], added=[OWN])
        assert brief["competitors"][-1]["excluded"] == "Could not be read (HTTP 403)"
    with pytest.raises(build_mod.BuildError, match=f"at least 3. {OWN}: Could not be read \\(HTTP 403\\)"):
        build_mod.build(MAIN, only=[*chosen[:2], OWN], added=[OWN])


# --- the API ------------------------------------------------------------------------


@pytest.fixture
def choosing(owner, searches, monkeypatch) -> str:  # noqa: F811
    _pages_only(monkeypatch)
    made = send(owner, "post", "/api/briefs", {"keyword": KEYWORD, "choose_pages": True})
    call_command("runworker", "--once")
    return made.json()["id"]


def _pages_only(monkeypatch) -> None:
    """Canned pages for every address, with the searches of the `searches` fixture."""
    _stub_web(monkeypatch)
    monkeypatch.setattr(build_mod.answers, "ask", lambda *a, **k: build_mod.answers.Asked([], [], 0.0))


def test_added_pages_are_built_from_and_survive_a_rebuild(owner, choosing):
    path = f"/api/briefs/{choosing}/pages"
    listed = [url(KEYWORD, 1), url(KEYWORD, 2)]
    # One is new. The other is a listed page written another way: selected there, not added.
    again = "http://www.sourdough-starter3.example"
    sent = send(owner, "post", path, {"urls": listed, "added": [f"{OWN}#top", OWN, again]})
    assert sent.status_code == 200, sent.content
    call_command("runworker", "--once")
    brief = Brief.objects.get(id=choosing)
    assert brief.status == "ready", brief.error
    assert brief.pages == [*listed, OWN, url(KEYWORD, 3)] and brief.pages_added == [OWN]
    assert [c["url"] for c in brief.data["competitors"] if c.get("added")] == [OWN]

    # A rebuild for a new term reads it again.
    send(owner, "put", f"/api/briefs/{choosing}/terms", {"off": [], "added": ["levain"]})
    call_command("runworker", "--once")
    brief.refresh_from_db()
    assert brief.data["competitors"][-1]["added"] and brief.data["competitors"][-1]["excluded"] is None

    # On the built brief, another is added and the first cleared. It stays listed.
    sent = send(owner, "post", path, {"urls": [*listed, url(KEYWORD, 3)], "added": [OTHER]})
    assert sent.status_code == 200, sent.content
    call_command("runworker", "--once")
    brief.refresh_from_db()
    rows = {c["url"]: c["excluded"] for c in brief.data["competitors"] if c.get("added")}
    assert rows == {OWN: "Not chosen", OTHER: None} and brief.pages_added == [OWN, OTHER]


def test_an_address_unticked_before_it_was_sent_stays_listed(owner, choosing):
    listed = [url(KEYWORD, r) for r in (1, 2, 3)]
    # Through an extra search first, then a build, then a rebuild with another.
    body = {"also": ["rye starter"], "urls": listed, "unticked": [OWN, listed[0]]}
    assert send(owner, "post", f"/api/briefs/{choosing}/also", body).status_code == 200
    call_command("runworker", "--once")
    found = owner.get(f"/api/briefs/{choosing}").json()["found"]
    assert [(f["url"], f["ticked"]) for f in found if f.get("added")] == [(OWN, False)]
    assert [f["ticked"] for f in found if f["url"] == listed[0]] == [True]

    path = f"/api/briefs/{choosing}/pages"
    assert send(owner, "post", path, {"urls": listed, "unticked": [OTHER]}).status_code == 200
    call_command("runworker", "--once")
    brief = Brief.objects.get(id=choosing)
    assert brief.pages == listed and brief.pages_added == [OWN, OTHER]
    rows = {c["url"]: c["excluded"] for c in brief.data["competitors"] if c.get("added")}
    assert rows == {OWN: "Not chosen", OTHER: "Not chosen"}

    third = "https://third.example/"
    assert send(owner, "post", path, {"urls": listed, "unticked": [third]}).status_code == 200
    call_command("runworker", "--once")
    brief.refresh_from_db()
    assert (
        brief.pages_added == [OWN, OTHER, third] and brief.data["competitors"][-1]["excluded"] == "Not chosen"
    )
    # They are held to the same rules.
    refused = send(owner, "post", path, {"urls": listed, "unticked": ["http://10.0.0.1/"]})
    assert refused.status_code == 400


@pytest.mark.parametrize("listed", [0, 2])
def test_a_search_with_too_few_results_still_lets_pages_be_added(owner, searches, monkeypatch, listed):  # noqa: F811
    _pages_only(monkeypatch)
    everything = build_mod.serp.search

    def few(*args, **kwargs):
        found = everything(*args, **kwargs)
        found.results = found.results[:listed]
        return found

    monkeypatch.setattr(build_mod.serp, "search", few)
    made = send(owner, "post", "/api/briefs", {"keyword": KEYWORD, "choose_pages": True}).json()["id"]
    call_command("runworker", "--once")
    brief = owner.get(f"/api/briefs/{made}").json()
    assert (brief["status"], brief["error"], len(brief["found"])) == ("choosing", "", listed)
    own = [OWN, OTHER, "https://third.example/"]
    sent = send(
        owner, "post", f"/api/briefs/{made}/pages", {"urls": [f["url"] for f in brief["found"]], "added": own}
    )
    assert sent.status_code == 200, sent.content
    call_command("runworker", "--once")
    built = Brief.objects.get(id=made)
    assert built.status == "ready", built.error
    assert len([c for c in built.data["competitors"] if c["excluded"] is None]) == listed + 3


def test_a_failed_rebuild_puts_the_added_pages_back(owner, choosing, monkeypatch):
    listed = [url(KEYWORD, r) for r in (1, 2, 3)]
    send(owner, "post", f"/api/briefs/{choosing}/pages", {"urls": listed, "added": [OWN]})
    call_command("runworker", "--once")

    def fails(*args, **kwargs):
        raise build_mod.BuildError("no")

    monkeypatch.setattr(build_mod, "build", fails)
    send(owner, "post", f"/api/briefs/{choosing}/pages", {"urls": listed, "added": [OTHER]})
    call_command("runworker", "--once")
    brief = Brief.objects.get(id=choosing)
    assert brief.status == "ready" and brief.pages == [*listed, OWN] and brief.pages_added == [OWN]


def test_a_refused_address_is_named_and_nothing_starts(owner, choosing):
    listed = [url(KEYWORD, r) for r in (1, 2, 3)]
    for bad in ("http://127.0.0.1/", "https://me:pw@mine.example/", "https://a.example/" + "x" * 2048):
        sent = send(owner, "post", f"/api/briefs/{choosing}/pages", {"urls": listed, "added": [OWN, bad]})
        assert sent.status_code == 400 and bad[:100] in sent.json()["detail"]
        assert ("too long" in sent.json()["detail"]) == (len(bad) > 2048)
    # An address that is not in the list still has to be sent as one of your own.
    assert send(owner, "post", f"/api/briefs/{choosing}/pages", {"urls": [*listed, OWN]}).status_code == 400
    brief = Brief.objects.get(id=choosing)
    assert brief.status == "choosing" and brief.pages_added == []


def test_added_pages_are_kept_through_an_extra_search(owner, choosing):
    # The extra search lists one of them, so that one is a result from then on.
    now_listed = url("rye starter", 2)
    body = {"also": ["rye starter"], "urls": [url(KEYWORD, 1)], "added": [OWN, now_listed]}
    sent = send(owner, "post", f"/api/briefs/{choosing}/also", body)
    assert sent.status_code == 200, sent.content
    call_command("runworker", "--once")
    brief = owner.get(f"/api/briefs/{choosing}").json()
    assert [(f["url"], f["ticked"]) for f in brief["found"] if f.get("added")] == [(OWN, True)]
    assert [f["ticked"] for f in brief["found"] if f["url"] == now_listed] == [True]
    # It is in the list now, so it is picked like any other.
    picked = {"urls": [url(KEYWORD, 1), now_listed, OWN]}
    assert send(owner, "post", f"/api/briefs/{choosing}/pages", picked).status_code == 200
    assert Brief.objects.get(id=choosing).pages_added == [OWN]


@pytest.mark.parametrize("ticked", [True, False])
def test_an_added_page_listed_another_way_keeps_its_selection(ticked):
    row = {"suggested": True, "choosable": True}
    before = [{**row, "url": "http://www.a.example/x/", "ticked": ticked, "added": True}]
    kept = jobs._with_results(before, [{**row, "url": "https://a.example/x"}])
    assert kept == [{**row, "url": "https://a.example/x", "ticked": ticked}]


def test_a_page_unticked_before_an_extra_search_that_lists_it_stays_unticked(owner, choosing):
    # Added with www., so the search lists the same page under another address.
    now_listed = url("rye starter", 2)
    body = {
        "also": ["rye starter"],
        "urls": [url(KEYWORD, 1)],
        "unticked": [now_listed.replace("//", "//www.")],
    }
    assert send(owner, "post", f"/api/briefs/{choosing}/also", body).status_code == 200
    call_command("runworker", "--once")
    found = owner.get(f"/api/briefs/{choosing}").json()["found"]
    assert [(f["ticked"], f.get("added")) for f in found if f["url"] == now_listed] == [(False, None)]


def test_a_first_build_that_reads_too_few_goes_back_to_choosing(owner, choosing, monkeypatch):
    read = build_mod.fetch
    gone = fetch.Fetched(OWN, None, "none", "HTTP 404")
    monkeypatch.setattr(build_mod, "fetch", lambda u, *a, **k: gone if u == OWN else read(u, *a, **k))
    listed = [url(KEYWORD, 1), url(KEYWORD, 2)]
    path = f"/api/briefs/{choosing}/pages"
    sent = send(owner, "post", path, {"urls": listed, "added": [OWN], "unticked": [OTHER]})
    assert sent.status_code == 200 and sent.json()["found"] == []
    call_command("runworker", "--once")
    brief = owner.get(f"/api/briefs/{choosing}").json()
    assert brief["status"] == "choosing" and OWN in brief["error"] and brief["pages"] == []
    assert webhooks.event_for(Brief.objects.get(id=choosing)) == "brief.failed"
    # What was selected still is, with why it could not be read, and the rest is still there.
    assert {f["url"] for f in brief["found"] if f["ticked"]} == {*listed, OWN}
    notes = {f["url"]: f["note"] for f in brief["found"]}
    assert "HTTP 404" in notes[OWN] and notes[listed[0]] is None and OTHER in notes
    assert brief["related"] == ["rye starter", "sourdough recipe"]

    # The page is swapped for another, and the brief is built.
    assert send(owner, "post", path, {"urls": [*listed, OTHER]}).status_code == 200
    call_command("runworker", "--once")
    built = Brief.objects.get(id=choosing)
    assert built.status == "ready" and built.found == [] and built.pages_added == [OWN, OTHER]


def test_the_public_api_takes_added_pages(owner, choosing):
    _, secret = ApiToken.issue(Workspace.objects.get(), "t", User.objects.get())
    bearer = {"Authorization": f"Bearer {secret}"}
    path = f"/api/v1/briefs/{choosing}"
    body = {"urls": [url(KEYWORD, 1), url(KEYWORD, 2)], "added": [OWN]}
    sent = Client().post(f"{path}/pages", body, content_type="application/json", headers=bearer)
    assert sent.status_code == 200, sent.content
    assert sent.json()["pages_added"] == [OWN] and OWN in sent.json()["pages"]


def test_the_estimate_grows_with_the_pages_chosen():
    usual = budget.estimate_build("build_brief", [])
    assert budget.estimate_build("build_brief", [], 5) == usual
    more = budget.estimate_build("build_brief", [], build_mod.MAX_FETCHES + 3)
    assert more == usual + 3 * budget.PAGE_USD


def test_an_added_page_is_last_among_the_ranking_pages():
    def page(address, rank, **more):
        return {"url": address, "rank": rank, "excluded": None, **more}

    brief = Brief(keyword="k", data={"competitors": [page("own", 0, added=True), page("b", 2), page("a", 1)]})
    assert aicheck._ranking(brief) == ["a", "b", "own"]
