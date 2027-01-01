"""Reading a site's pages and profiling them (issue #259, decision 0059).

A fixture site served through the `web` fixture: nothing leaves the machine, and the paid
fallback is a stub that is only "paid" when a test gives it a reply.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlsplit

import httpx
import pytest
from django.db.models import F
from django.utils import timezone

from briefs import jobs
from briefs.models import Job
from engine import fetch, pagefacts
from engine import profile as profiling
from sites import indexing
from sites.models import Page, PageLink, PageUrl, Site
from usage.models import Budget, CostRecord

from .helpers import send
from .test_site_pages import XML, find, make_site, site_web, urlset  # noqa: F401 - a fixture
from .test_url_import import PUBLIC, web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

HTML = {"content-type": "text/html; charset=utf-8"}


def page(title: str, h1: str, *sections: tuple[str, str], links: str = "", head: str = "") -> str:
    body = "".join(f"<h2>{h}</h2><p>{p}</p>" for h, p in sections)
    return (
        f"<html><head><title>{title}</title>{head}</head><body><nav>{links}</nav>"
        f"<main><h1>{h1}</h1>{body}</main></body></html>"
    )


FLIGHTS = page(
    "Cheap flights to Bali | Example",
    "Cheap flights to Bali",
    ("Bali flight deals", "Bali flight deals leave Sydney daily. A Bali flight deal books in minutes."),
    ("When to fly to Bali", "Dry season flights to Bali fill quickly. Dry season fares rise in July."),
    links=(
        '<a href="/au/hotels">Bali hotels</a> '
        '<a href="https://elsewhere.example/x" rel="nofollow">Partner</a>'
        ' <a href="mailto:hi@example.com">Mail</a> <a href="#top">Top</a>'
    ),
)
HOTELS = page(
    "Bali hotels | Example",
    "Bali hotels",
    ("Beach resorts in Seminyak", "Seminyak beach resorts sit on the sand. A Seminyak resort has a pool."),
    ("Villas in Ubud", "Ubud villas look over rice terraces. An Ubud villa suits a long stay."),
    links='<a href="/au/flights">Flights to Bali</a>',
)
CARS = page(
    "Car hire in Bali | Example",
    "Car hire in Bali",
    ("Scooter rental", "Scooter rental in Bali needs a licence. A scooter rental costs little."),
)


@pytest.fixture
def fixture_site(place, site_web, monkeypatch):  # noqa: F811
    """A three-page site found from its sitemap, ready to be read. Reads never wait: the pace
    keeps to a clock that a wait moves on."""
    _, requests, replies = site_web
    clock = [0.0]
    monkeypatch.setattr(indexing, "_clock", lambda: clock[0])
    monkeypatch.setattr(indexing, "_sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    replies["/sitemap.xml"] = httpx.Response(
        200, headers=XML, text=urlset("/au/flights", "/au/hotels", "/au/cars")
    )
    replies["/au/flights"] = httpx.Response(200, headers={**HTML, "etag": '"f1"'}, text=FLIGHTS)
    replies["/au/hotels"] = httpx.Response(200, headers=HTML, text=HOTELS)
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=CARS)
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    find(place["owner"], site)
    return place["owner"], site, requests, replies


def read(client, site: dict, query: str = "") -> dict:
    response = send(client, "post", f"/api/sites/{site['id']}/read-pages{query}", {})
    assert response.status_code == 202, response.content
    while jobs.run_next(("index_site",)):
        pass
    return next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])


def by_path(path: str) -> Page:
    return Page.objects.get(address=f"https://example.com{path}")


def profiles() -> dict[str, dict]:
    return {p.address: p.profile for p in Page.objects.order_by("address")}


def asked(requests, path: str) -> int:
    return sum(1 for r in requests if r.url.path == path)


# --- reading and profiling ------------------------------------------------------------


def test_reading_a_site_keeps_each_pages_text_headings_and_profile(fixture_site):
    client, site, _, _ = fixture_site
    shown = read(client, site)
    assert shown["index_status"] == "done" and shown["indexed_at"]
    assert (shown["index_total"], shown["index_read"], shown["index_failed"]) == (3, 3, 0)
    flights = by_path("/au/flights")
    assert flights.status_code == 200 and flights.read_via == "direct" and flights.mark == ""
    assert flights.title == "Cheap flights to Bali | Example" and flights.h1 == "Cheap flights to Bali"
    assert [h["text"] for h in flights.headings] == ["Bali flight deals", "When to fly to Bali"]
    assert "Dry season fares rise in July." in flights.text and len(flights.text_hash) == 64
    assert flights.words > 0 and flights.profile_version == profiling.PROFILE_VERSION
    anchors = {a["text"]: a["sources"] for a in flights.profile["anchors"]}
    # The title loses the site's ending and is the same phrase as the H1, so they are one.
    assert anchors["Cheap flights to Bali"] == ["title", "h1"]
    assert anchors["Bali flight deals"] == ["h2"] and anchors["flights"] == ["slug"]
    terms = [t["text"] for t in flights.profile["terms"]]
    assert terms and all(t["uses"] > 0 for t in flights.profile["terms"])
    assert any("flight deal" in t.lower() for t in terms)


def test_the_title_ending_is_found_across_the_site_and_can_be_set(fixture_site):
    client, site, _, _ = fixture_site
    assert read(client, site)["title_suffix"] == " | Example"
    body = {**site, "title_suffix": " in Bali | Example"}
    for field in ("id", "page_count", "briefs"):
        body.pop(field, None)
    response = send(client, "put", f"/api/sites/{site['id']}", body)
    assert response.status_code == 200, response.content
    assert response.json()["title_suffix_set"] is True
    read(client, site)
    anchors = {a["text"] for a in by_path("/au/cars").profile["anchors"]}
    assert "Car hire" in anchors


def test_the_same_site_gives_the_same_profiles_every_run(fixture_site):
    client, site, _, _ = fixture_site
    read(client, site)
    first = profiles()
    Page.objects.update(profile={}, profile_version=None, etag="")
    read(client, site)
    assert profiles() == first


def test_a_title_ending_is_only_one_most_titles_share():
    assert profiling.title_suffix(["A | Site", "B | Site", "C - Other"]) == " | Site"
    assert profiling.title_suffix(["Only one | Site", "Plain"]) == ""
    assert profiling.strip_suffix("Home | Site", " | Site") == "Home"
    assert profiling.slug_words("https://example.com/au/cheap-flights.html") == "cheap flights"
    assert profiling.slug_words("https://example.com/p/12345") == ""


# --- what is kept about each page -----------------------------------------------------


def test_outgoing_links_are_kept_with_their_anchor_text(fixture_site):
    client, site, _, _ = fixture_site
    read(client, site)
    links = list(PageLink.objects.filter(page=by_path("/au/flights")).order_by("position"))
    assert [(link.address, link.anchor, link.internal, link.nofollow) for link in links] == [
        ("https://example.com/au/hotels", "Bali hotels", True, False),
        ("https://elsewhere.example/x", "Partner", False, True),
    ]
    assert links[0].key == "example.com/au/hotels"


def test_a_page_that_asks_not_to_be_indexed_or_is_missing_is_marked(fixture_site):
    client, site, _, replies = fixture_site
    replies["/au/hotels"] = httpx.Response(
        200, headers=HTML, text=HOTELS.replace("<head>", '<head><meta name="robots" content="noindex">')
    )
    replies["/au/cars"] = httpx.Response(404)
    shown = read(client, site)
    assert by_path("/au/hotels").mark == "noindex" and by_path("/au/hotels").profile == {}
    cars = by_path("/au/cars")
    assert (cars.mark, cars.status_code, cars.profile) == ("not_ok", 404, {})
    assert (shown["index_read"], shown["index_excluded"], shown["index_failed"]) == (1, 1, 1)


def test_a_noindex_header_marks_the_page(fixture_site):
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers={**HTML, "x-robots-tag": "noindex"}, text=CARS)
    read(client, site)
    assert by_path("/au/cars").mark == "noindex"


@pytest.mark.parametrize(
    ("value", "noindex"),
    [("noindex", True), ("none", True), ("googlebot: noindex", False), ("openoptimizebot: noindex", True)],
)
def test_only_rules_for_every_bot_or_ours_count(value, noindex):
    assert pagefacts.noindex_in(value) is noindex


def test_a_redirect_to_a_new_address_makes_it_the_pages_own(fixture_site):
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/car-hire"})
    replies["/au/car-hire"] = httpx.Response(200, headers=HTML, text=CARS)
    read(client, site)
    moved = Page.objects.get(address="https://example.com/au/car-hire")
    kinds = dict(PageUrl.objects.filter(page=moved).values_list("key", "kind"))
    assert kinds == {"example.com/au/car-hire": "current", "example.com/au/cars": "redirect"}
    assert moved.mark == "" and moved.profile["terms"]
    assert Page.objects.count() == 3


def test_a_redirect_to_another_page_makes_an_alias_never_a_second_page(fixture_site):
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(301, headers={"location": "https://example.com/au/flights"})
    read(client, site)
    flights = by_path("/au/flights")
    kinds = dict(PageUrl.objects.filter(page=flights).values_list("key", "kind"))
    assert kinds == {"example.com/au/flights": "current", "example.com/au/cars": "redirect"}
    assert by_path("/au/cars").mark == "redirected" and by_path("/au/cars").profile == {}
    assert Page.objects.count() == 3


def test_a_canonical_naming_another_page_makes_an_alias(fixture_site):
    client, site, _, replies = fixture_site
    head = '<link rel="canonical" href="https://example.com/au/hotels">'
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=CARS.replace("<head>", f"<head>{head}"))
    read(client, site)
    hotels = by_path("/au/hotels")
    kinds = dict(PageUrl.objects.filter(page=hotels).values_list("key", "kind"))
    assert kinds == {"example.com/au/hotels": "current", "example.com/au/cars": "variant"}
    cars = by_path("/au/cars")
    assert (cars.mark, cars.canonical, cars.profile) == ("canonical", "https://example.com/au/hotels", {})


def test_a_canonical_outside_the_site_marks_the_page(fixture_site):
    client, site, _, replies = fixture_site
    head = '<link rel="canonical" href="https://other.example/cars">'
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=CARS.replace("<head>", f"<head>{head}"))
    read(client, site)
    assert by_path("/au/cars").mark == "canonical"
    assert PageUrl.objects.filter(key="other.example/cars").count() == 0


# --- reading again --------------------------------------------------------------------


def test_an_unchanged_page_is_not_read_again(fixture_site):
    client, site, requests, replies = fixture_site
    read(client, site)
    before = by_path("/au/flights")
    seen = []

    async def unchanged(request):
        seen.append(request.headers.get("if-none-match"))
        return httpx.Response(304)

    replies["/au/flights"] = unchanged
    shown = read(client, site)
    assert seen == ['"f1"']
    after = by_path("/au/flights")
    assert (after.text_hash, after.profile) == (before.text_hash, before.profile)
    assert after.read_at > before.read_at and shown["index_read"] == 3


def test_a_page_read_since_the_run_began_is_not_read_again_when_it_carries_on(fixture_site, monkeypatch):
    client, site, requests, _ = fixture_site
    real = indexing.write_one
    calls = []

    def dies_on_the_second(job, site_id, out, rules, **kw):
        calls.append(out.address)
        if len(calls) == 2:
            raise KeyboardInterrupt  # the worker is killed: the job is left running
        return real(job, site_id, out, rules, **kw)

    monkeypatch.setattr(indexing, "write_one", dies_on_the_second)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    with pytest.raises(KeyboardInterrupt):
        jobs.run_next(("index_site",))
    job = Job.objects.get(kind="index_site")
    Job.objects.filter(id=job.id).update(locked=timezone.now() - jobs.STALE_AFTER - timedelta(minutes=1))
    assert jobs.requeue_stale(("index_site",)) == 1
    monkeypatch.setattr(indexing, "write_one", real)
    kept, lost = (urlsplit(a).path for a in calls)
    before = {path: asked(requests, path) for path in (kept, lost)}
    while jobs.run_next(("index_site",)):
        pass
    # The first page was kept before the stop, so it is not asked for again; the second is.
    assert asked(requests, kept) == before[kept]
    assert asked(requests, lost) == before[lost] + 1
    shown = next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])
    assert shown["index_status"] == "done" and shown["index_read"] == 3


# --- paying for a page ----------------------------------------------------------------


def blocked(fixture_site, monkeypatch):
    client, site, requests, replies = fixture_site
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/au/cars"] = httpx.Response(403)
    replies["/v2/scrape"] = httpx.Response(
        200, json={"success": True, "data": {"rawHtml": CARS, "metadata": {"creditsUsed": 1}}}
    )
    return client, site, requests, replies


def test_a_page_the_site_turns_away_is_paid_for_once_and_recorded(fixture_site, monkeypatch):
    client, site, requests, _ = blocked(fixture_site, monkeypatch)
    shown = read(client, site)
    cars = by_path("/au/cars")
    assert (cars.read_via, cars.mark) == ("firecrawl", "")
    assert shown["index_refused"] == 1 and shown["index_cost"] == pytest.approx(0.001)
    paid = CostRecord.objects.filter(job_kind="index_site", cached=False)
    assert [(r.kind, r.usd) for r in paid] == [("pages", Decimal("0.001000"))]
    assert asked(requests, "/v2/scrape") == 1
    # Read again within a day: the site still turns it away, and it is not paid for again.
    shown = read(client, site)
    assert asked(requests, "/v2/scrape") == 1
    assert CostRecord.objects.filter(job_kind="index_site", cached=False).count() == 1
    assert shown["index_cost"] == 0


def test_a_payment_cut_off_part_way_is_not_made_again(fixture_site, monkeypatch):
    client, site, requests, _ = blocked(fixture_site, monkeypatch)
    real = indexing.write_one

    def dies_after_paying(job, site_id, out, rules, **kw):
        if out.via == "firecrawl":
            raise KeyboardInterrupt
        return real(job, site_id, out, rules, **kw)

    monkeypatch.setattr(indexing, "write_one", dies_after_paying)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    with pytest.raises(KeyboardInterrupt):
        jobs.run_next(("index_site",))
    Job.objects.filter(kind="index_site").update(
        locked=timezone.now() - jobs.STALE_AFTER - timedelta(minutes=1)
    )
    jobs.requeue_stale(("index_site",))
    monkeypatch.setattr(indexing, "write_one", real)
    while jobs.run_next(("index_site",)):
        pass
    assert asked(requests, "/v2/scrape") == 1
    assert by_path("/au/cars").read_via == "firecrawl"
    # What it cost was counted as soon as it was known, before the stop.
    shown = next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])
    assert shown["index_cost"] == pytest.approx(0.001)


def test_reading_asks_first_when_it_could_go_over_the_budget(fixture_site):
    client, site, _, _ = fixture_site
    Budget.objects.create(workspace=Site.objects.get(id=site["id"]).workspace, usd=Decimal("0.001"))
    response = send(client, "post", f"/api/sites/{site['id']}/read-pages", {})
    assert response.status_code == 409
    assert response.json()["budget"]["estimate"] == pytest.approx(0.015)
    assert not Job.objects.filter(kind="index_site").exists()
    # A go-ahead that doesn't say for how much is asked about again.
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages?over_budget=true", {}).status_code == 409
    assert read(client, site, "?over_budget=true&agreed=0.015")["index_status"] == "done"


def test_only_owners_and_admins_read_a_sites_pages(fixture_site, place):  # noqa: F811
    from .test_workspace_access import _login

    _, site, _, _ = fixture_site
    member = _login("mel@example.com")
    response = send(member, "post", f"/api/sites/{site['id']}/read-pages", {})
    assert response.status_code == 403


# --- how pages are read ---------------------------------------------------------------


def test_reads_name_the_bot_and_the_install(fixture_site, monkeypatch):
    client, site, requests, _ = fixture_site
    read(client, site)
    agents = {r.headers["user-agent"] for r in requests if r.url.path.startswith("/au/")}
    assert agents == {fetch.USER_AGENT}
    assert fetch.USER_AGENT.startswith("OpenOptimizeBot/") and fetch.BOT_GUIDE in fetch.USER_AGENT
    named = fetch.user_agent("Acme SEO (staging); x")
    assert named.endswith("; Acme SEO staging x)")


def test_robots_txt_and_the_rate_are_respected(fixture_site, monkeypatch):
    client, site, requests, replies = fixture_site
    replies["/robots.txt"] = httpx.Response(
        200, text="User-agent: OpenOptimizeBot\nDisallow: /au/cars\nCrawl-delay: 3\n"
    )
    clock = [0.0]
    sent: list[float] = []
    monkeypatch.setattr(indexing, "_clock", lambda: clock[0])
    monkeypatch.setattr(indexing, "_sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    send_plain = fetch._send_pinned

    async def plain(client, url, *args, **kw):
        if "/au/" in url:
            sent.append(clock[0])
        clock[0] += 1  # each answer takes a second
        return await send_plain(client, url, *args, **kw)

    monkeypatch.setattr(fetch, "_send_pinned", plain)
    shown = read(client, site)
    assert asked(requests, "/au/cars") == 0 and by_path("/au/cars").mark == "robots"
    assert shown["index_excluded"] == 1
    # Two reads, three seconds apart as robots.txt asks, though the site's rate allows two a second.
    assert len(sent) == 2 and sent[1] - sent[0] == pytest.approx(3)


def test_a_site_deleted_while_it_is_read_stops_the_run(fixture_site, monkeypatch):
    client, site, _, _ = fixture_site
    real = indexing.read_one

    def deletes_first(page, *args):
        Site.objects.filter(id=site["id"]).delete()
        return real(page, *args)

    monkeypatch.setattr(indexing, "read_one", deletes_first)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    jobs.run_next(("index_site",))
    assert Job.objects.get(kind="index_site").status == Job.Status.DONE


# --- what the run may read, follow and pay for ----------------------------------------


def edit_site(client, site: dict, **changes) -> None:
    body = {**site, **changes}
    for name in ("id", "page_count", "briefs"):
        body.pop(name, None)
    response = send(client, "put", f"/api/sites/{site['id']}", body)
    assert response.status_code == 200, response.content


def test_finding_and_reading_a_sites_pages_never_run_at_once(fixture_site):
    client, site, _, _ = fixture_site
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    response = send(client, "post", f"/api/sites/{site['id']}/find-pages", {})
    assert response.status_code == 409 and "being read" in response.json()["detail"]
    while jobs.run_next(("index_site",)):
        pass
    assert send(client, "post", f"/api/sites/{site['id']}/find-pages", {}).status_code == 202
    response = send(client, "post", f"/api/sites/{site['id']}/read-pages", {})
    assert response.status_code == 409 and "being found" in response.json()["detail"]


def test_a_run_never_pays_past_the_most_it_showed(fixture_site, monkeypatch):
    client, site, requests, _ = blocked(fixture_site, monkeypatch)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    # As if the site had grown since: the run was agreed for less than one paid page.
    job = Job.objects.get(kind="index_site")
    Job.objects.filter(id=job.id).update(payload={**job.payload, "most": "0.004"})
    while jobs.run_next(("index_site",)):
        pass
    assert asked(requests, "/v2/scrape") == 0
    cars = by_path("/au/cars")
    assert cars.mark == "refused" and cars.read_error == indexing.NO_MORE_PAYING


def test_a_path_the_owner_skips_is_not_read(fixture_site):
    client, site, requests, _ = fixture_site
    edit_site(client, site, exclude=["/au/cars"])
    shown = read(client, site)
    assert asked(requests, "/au/cars") == 0
    assert (shown["index_read"], shown["index_excluded"]) == (2, 1)


def test_a_redirect_where_it_may_not_read_is_not_followed(fixture_site):
    client, site, requests, replies = fixture_site
    replies["/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /au/private\n")
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/private"})
    replies["/au/private"] = httpx.Response(200, headers=HTML, text=CARS)
    shown = read(client, site)
    assert asked(requests, "/au/private") == 0
    cars = by_path("/au/cars")
    assert (cars.mark, cars.read_error) == ("redirected", indexing.LEFT_OUT)
    assert cars.final_address == "https://example.com/au/private"
    assert shown["index_excluded"] == 1


def test_validators_go_only_to_the_address_last_read(fixture_site):
    client, site, requests, replies = fixture_site
    read(client, site)
    seen = []

    async def moved_page(request):
        seen.append(request.headers.get("if-none-match"))
        if request.headers.get("if-none-match"):
            return httpx.Response(304)
        return httpx.Response(200, headers=HTML, stream=httpx.ByteStream(FLIGHTS.encode()))

    replies["/au/flights"] = httpx.Response(301, headers={"location": "/au/flight-deals"})
    replies["/au/flight-deals"] = moved_page
    read(client, site)
    assert seen == [None]
    assert Page.objects.filter(address="https://example.com/au/flight-deals").exists()


def test_a_page_this_one_leads_to_is_listed_and_read_in_the_same_run(fixture_site):
    client, site, requests, replies = fixture_site
    # Another site of the workspace lists /au/deals; this one does not, until /au/cars leads there.
    replies["/other.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/deals"))
    replies["/au/deals"] = httpx.Response(200, headers=HTML, text=CARS.replace("Car hire", "Car deals"))
    other = make_site(client, name="Deals", sitemaps=["https://example.com/other.xml"])
    find(client, other)
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/deals"})
    shown = read(client, site)
    # The page it leads to joins the run's total, so progress never passes it.
    assert (shown["index_total"], shown["index_read"], shown["index_excluded"]) == (4, 3, 1)
    from sites.models import SitePage

    deals = by_path("/au/deals")
    listed = SitePage.objects.get(site_id=site["id"], page=deals)
    assert listed.read_at is not None and deals.profile["terms"]


def test_a_canonical_comes_before_where_a_redirect_led(fixture_site):
    client, site, _, replies = fixture_site
    head = '<link rel="canonical" href="https://example.com/au/hotels">'
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/car-hire"})
    replies["/au/car-hire"] = httpx.Response(200, headers=HTML, text=CARS.replace("<head>", f"<head>{head}"))
    read(client, site)
    hotels = by_path("/au/hotels")
    keys = set(PageUrl.objects.filter(page=hotels).values_list("key", flat=True))
    assert keys == {"example.com/au/hotels", "example.com/au/cars"}
    assert not Page.objects.filter(address="https://example.com/au/car-hire").exists()
    assert by_path("/au/cars").mark == "redirected"


def test_each_site_keeps_its_own_place_when_its_run_carries_on(fixture_site, monkeypatch):
    client, site, requests, _ = fixture_site
    both = make_site(client, name="Example all", sitemaps=["https://example.com/sitemap.xml"])
    find(client, both)
    real = indexing.write_one
    calls = []

    def dies_on_the_second(job, site_id, out, rules, **kw):
        calls.append(out.address)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(job, site_id, out, rules, **kw)

    monkeypatch.setattr(indexing, "write_one", dies_on_the_second)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    with pytest.raises(KeyboardInterrupt):
        jobs.run_next(("index_site",))
    monkeypatch.setattr(indexing, "write_one", real)
    # The other site reads every page meanwhile, the one this run lost included.
    read(client, both)
    Job.objects.filter(kind="index_site", payload__site_id=site["id"]).update(
        locked=timezone.now() - jobs.STALE_AFTER - timedelta(minutes=1)
    )
    assert jobs.requeue_stale(("index_site",)) == 1
    while jobs.run_next(("index_site",)):
        pass
    shown = next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])
    assert shown["index_status"] == "done"
    assert (shown["index_read"], shown["index_failed"], shown["index_excluded"]) == (3, 0, 0)


def test_a_profile_is_never_written_over_a_page_read_again_meanwhile(fixture_site, monkeypatch):
    client, site, _, _ = fixture_site
    real = profiling.measure

    def read_again_meanwhile(reads, picked, suffix):
        Page.objects.filter(address="https://example.com/au/flights").update(text_hash="f" * 64)
        return real(reads, picked, suffix)

    monkeypatch.setattr(profiling, "measure", read_again_meanwhile)
    read(client, site)
    assert by_path("/au/flights").profile == {}
    assert by_path("/au/hotels").profile["terms"]


def test_a_title_ending_an_owner_sets_during_a_run_stands(fixture_site, monkeypatch):
    client, site, _, _ = fixture_site
    real = profiling.title_suffix

    def owner_sets_it_meanwhile(titles):
        Site.objects.filter(id=site["id"]).update(title_suffix=" | Mine", title_suffix_set=True)
        return real(titles)

    monkeypatch.setattr(profiling, "title_suffix", owner_sets_it_meanwhile)
    shown = read(client, site)
    assert (shown["title_suffix"], shown["title_suffix_set"]) == (" | Mine", True)
    assert by_path("/au/cars").profile["suffix"] == " | Mine"


def test_a_title_ending_longer_than_a_site_keeps_is_not_one():
    tail = " | " + "Example " * 30
    assert profiling.title_suffix(["One" + tail, "Two" + tail, "Three" + tail]) == ""


def test_the_h1_is_counted_once_and_every_way_a_page_writes_a_term_counts():
    read_ = profiling.Read(
        "https://example.com/au/komodo",
        "Komodo dragons",
        "Komodo dragons",
        [],
        [
            {"type": "p", "text": "Komodo dragons"},
            {"type": "p", "text": "A Bali villa sleeps four. Two Bali villas share a pool."},
        ],
    )
    [measured] = profiling.measure([read_], [[["Komodo dragons"], ["Bali villa", "Bali villas"]]], "")
    uses = {c["text"]: c["uses"] for c in measured["candidates"]}
    assert uses == {"Komodo dragons": 1, "Bali villa": 2}


def test_paid_reads_name_the_person_and_are_written_as_they_happen(fixture_site, monkeypatch):
    client, site, _, _ = blocked(fixture_site, monkeypatch)
    from usage import record

    flushes = []
    real = record.flush
    monkeypatch.setattr(record, "flush", lambda **kw: (flushes.append(1), real(**kw))[1])
    read(client, site)
    job = Job.objects.get(kind="index_site")
    [paid] = CostRecord.objects.filter(job_kind="index_site", cached=False)
    assert str(paid.user_id) == job.payload["user_id"]
    assert len(flushes) >= 3


def test_a_payment_whose_answer_never_came_is_not_made_again(fixture_site, monkeypatch):
    client, site, requests, replies = blocked(fixture_site, monkeypatch)

    async def no_answer(request):
        raise httpx.ReadTimeout("no answer", request=request)

    replies["/v2/scrape"] = no_answer
    shown = read(client, site)
    # It may have been charged: the most a page costs stays counted against the run.
    assert shown["index_cost"] == pytest.approx(0.005)
    read(client, site)
    # The request may have been charged for, so it is not sent again within the day.
    assert asked(requests, "/v2/scrape") == 1
    assert by_path("/au/cars").mark == "refused"


def test_the_last_redirect_is_checked_like_every_other_address(fixture_site):
    _, _, _, replies = fixture_site
    for n in range(fetch.MAX_REDIRECTS + 1):
        replies[f"/hop{n}"] = httpx.Response(302, headers={"location": f"/hop{n + 1}"})
    replies[f"/hop{fetch.MAX_REDIRECTS}"] = httpx.Response(302, headers={"location": "http://10.0.0.5/"})
    with pytest.raises(fetch.Blocked):
        fetch.read_site_page("https://example.com/hop0")


def test_a_cookie_a_redirect_sets_goes_with_the_next_request(fixture_site):
    _, _, _, replies = fixture_site
    replies["/start"] = httpx.Response(302, headers={"location": "/end", "set-cookie": "go=1; Path=/"})
    replies["/clears"] = httpx.Response(
        302, headers={"location": "/end", "set-cookie": "go=; Path=/; Max-Age=0"}
    )

    async def needs_cookie(request):
        allowed = request.headers.get("cookie") == "go=1"
        return httpx.Response(200 if allowed else 403, headers=HTML, stream=httpx.ByteStream(b"<p>Hi</p>"))

    replies["/end"] = needs_cookie
    read = fetch.read_site_page("https://example.com/start")
    assert (read.status, read.hops) == (200, ["https://example.com/start"])
    # A cookie a later redirect deletes is not sent on.
    replies["/start"] = httpx.Response(302, headers={"location": "/clears", "set-cookie": "go=1; Path=/"})
    assert fetch.read_site_page("https://example.com/start").status == 403


# --- second review ----------------------------------------------------------------------


def test_a_go_ahead_for_less_than_it_could_now_cost_is_asked_again(fixture_site):
    client, site, _, _ = fixture_site
    Budget.objects.create(workspace=Site.objects.get(id=site["id"]).workspace, usd=Decimal("0.001"))
    path = f"/api/sites/{site['id']}/read-pages?over_budget=true"
    response = send(client, "post", f"{path}&agreed=0.01", {})
    assert response.status_code == 409 and response.json()["budget"]["estimate"] == pytest.approx(0.015)
    assert send(client, "post", f"{path}&agreed=0.015", {}).status_code == 202


def test_a_paid_read_that_ends_where_it_may_not_read_is_not_kept(fixture_site, monkeypatch):
    client, site, _, replies = blocked(fixture_site, monkeypatch)
    edit_site(client, site, exclude=["/au/private"])
    replies["/v2/scrape"] = httpx.Response(
        200,
        json={
            "success": True,
            "data": {
                "rawHtml": CARS,
                "metadata": {"creditsUsed": 1, "url": "https://example.com/au/private"},
            },
        },
    )
    read(client, site)
    cars = by_path("/au/cars")
    assert (cars.mark, cars.read_error, cars.text) == ("redirected", indexing.LEFT_OUT, "")
    assert not PageUrl.objects.filter(key="example.com/au/private").exists()


def test_a_canonical_nobody_read_is_read_at_its_own_address(fixture_site):
    client, site, requests, replies = fixture_site
    head = '<link rel="canonical" href="https://example.com/au/car-hire">'
    replies["/au/cars"] = httpx.Response(
        200, headers={**HTML, "etag": '"old"'}, text=CARS.replace("<head>", f"<head>{head}")
    )
    hire = CARS.replace("Car hire", "Rental cars")
    replies["/au/car-hire"] = httpx.Response(200, headers={**HTML, "etag": '"hire"'}, text=hire)
    shown = read(client, site)
    page = Page.objects.get(address="https://example.com/au/car-hire")
    assert asked(requests, "/au/car-hire") == 1
    assert page.etag == '"hire"' and page.title.startswith("Rental cars")
    assert (shown["index_read"], shown["index_total"]) == (3, 3)


def test_an_alias_is_no_longer_one_of_the_sites_pages(fixture_site):
    from sites.models import SitePage

    client, site, requests, replies = fixture_site
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/flights"})
    read(client, site)
    cars = by_path("/au/cars")
    assert not SitePage.objects.filter(site_id=site["id"], page=cars).exists()
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=CARS)
    before = asked(requests, "/au/cars")
    read(client, site)
    # Its address belongs to the page it led to, so it is never profiled again on its own.
    assert asked(requests, "/au/cars") == before and by_path("/au/cars").profile == {}


def test_a_page_moved_while_it_was_read_is_read_at_its_new_address(fixture_site, monkeypatch):
    client, site, requests, replies = fixture_site
    replies["/au/flights-new"] = httpx.Response(
        200, headers=HTML, text=FLIGHTS.replace("Cheap flights", "Airfares")
    )
    real = indexing.read_one

    def moved_meanwhile(page, *args):
        out = real(page, *args)
        if page.address.endswith("/au/flights"):
            # As another site's run would: the page takes its new address.
            Page.objects.filter(id=page.id).update(address="https://example.com/au/flights-new")
        return out

    monkeypatch.setattr(indexing, "read_one", moved_meanwhile)
    shown = read(client, site)
    page = Page.objects.get(address="https://example.com/au/flights-new")
    assert asked(requests, "/au/flights-new") == 1 and page.title.startswith("Airfares")
    assert shown["index_read"] == 3


def test_a_profile_is_never_written_over_a_page_whose_title_changed_meanwhile(fixture_site, monkeypatch):
    client, site, _, _ = fixture_site
    real = profiling.measure

    def retitled_meanwhile(reads, picked, suffix):
        Page.objects.filter(address="https://example.com/au/flights").update(title="Cheap flights | Example")
        return real(reads, picked, suffix)

    monkeypatch.setattr(profiling, "measure", retitled_meanwhile)
    read(client, site)
    assert by_path("/au/flights").profile == {}


def test_a_pages_counts_do_not_depend_on_the_pages_beside_it():
    alone = profiling.Read(
        "https://example.com/a", "Feed", "Feed", [], [{"type": "p", "text": "feed and feeding"}]
    )
    other = profiling.Read("https://example.com/b", "B", "B", [], [{"type": "p", "text": "feeding time"}])
    [by_itself] = profiling.measure([alone], [[["feed"]]], "")
    together, _ = profiling.measure([alone, other], [[["feed"]], [["feed", "feeding"]]], "")
    assert by_itself["candidates"] == together["candidates"]


def test_a_page_the_owner_now_skips_loses_its_profile_and_its_say(fixture_site):
    client, site, _, _ = fixture_site
    read(client, site)
    edit_site(client, site, exclude=["/au/cars"])
    read(client, site)
    assert by_path("/au/cars").profile == {}
    assert by_path("/au/flights").profile["terms"]


def test_every_request_keeps_to_the_sites_pace(fixture_site):
    _, _, _, replies = fixture_site
    replies["/au/old"] = httpx.Response(301, headers={"location": "/au/flights"})
    paced = []

    @contextmanager
    def turn():
        paced.append("turn")
        yield
        paced.append("done")

    fetch.read_site_page("https://example.com/au/old", pace=turn)
    # Each request, the redirect's included, goes inside a turn of its own.
    assert paced == ["turn", "done", "turn", "done"]


# --- third review -----------------------------------------------------------------------


def test_a_page_paid_for_already_is_read_from_that_payment_at_the_runs_most(fixture_site, monkeypatch):
    client, site, requests, _ = blocked(fixture_site, monkeypatch)
    read(client, site)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    job = Job.objects.get(kind="index_site", status=Job.Status.QUEUED)
    Job.objects.filter(id=job.id).update(payload={**job.payload, "most": "0"})
    while jobs.run_next(("index_site",)):
        pass
    cars = by_path("/au/cars")
    assert asked(requests, "/v2/scrape") == 1 and cars.read_via == "firecrawl" and cars.mark == ""


def test_a_page_another_site_made_an_alias_is_replaced_by_the_page_it_leads_to(fixture_site):
    from sites.models import SitePage

    client, site, _, replies = fixture_site
    replies["/other.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/cars"))
    other = make_site(client, name="Cars", sitemaps=["https://example.com/other.xml"])
    find(client, other)
    # This site's run finds /au/cars leads to /au/flights, which it lists too.
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/flights"})
    read(client, site)
    shown = read(client, other)
    flights = by_path("/au/flights")
    assert SitePage.objects.filter(site_id=other["id"], page=flights).exists()
    assert not SitePage.objects.filter(site_id=other["id"], page=by_path("/au/cars")).exists()
    assert (shown["index_total"], shown["index_read"], shown["index_excluded"]) == (2, 1, 1)


def test_canonicals_are_followed_to_the_page_that_names_itself(fixture_site):
    client, site, requests, replies = fixture_site

    def named(to):
        return CARS.replace("<head>", f'<head><link rel="canonical" href="https://example.com{to}">')

    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=named("/au/b"))
    replies["/au/b"] = httpx.Response(200, headers=HTML, text=named("/au/c"))
    replies["/au/c"] = httpx.Response(200, headers=HTML, text=CARS.replace("Car hire", "Car rental"))
    read(client, site)
    page = Page.objects.get(address="https://example.com/au/c")
    assert asked(requests, "/au/c") == 1 and page.title.startswith("Car rental")


def test_a_page_that_becomes_an_alias_loses_its_profile(fixture_site):
    client, site, _, replies = fixture_site
    read(client, site)
    assert by_path("/au/cars").profile["terms"]
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/flights"})
    read(client, site)
    assert by_path("/au/cars").profile == {}


def test_a_page_moved_to_https_takes_that_address(fixture_site):
    client, site, _, replies = fixture_site
    read(client, site)
    cars = by_path("/au/cars")
    Page.objects.filter(id=cars.id).update(address="http://example.com/au/cars")

    async def upgrades(request):
        if request.url.scheme == "http":
            return httpx.Response(301, headers={"location": "https://example.com/au/cars"})
        return httpx.Response(200, headers=HTML, stream=httpx.ByteStream(CARS.encode()))

    replies["/au/cars"] = upgrades
    read(client, site)
    assert Page.objects.get(id=cars.id).address == "https://example.com/au/cars"


def test_a_stopped_run_keeps_its_total_when_it_carries_on(fixture_site, monkeypatch):
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/flights"})
    real = indexing.write_one
    calls = []

    def dies_on_the_third(job, site_id, out, rules, **kw):
        calls.append(1)
        if len(calls) == 3:
            raise KeyboardInterrupt
        return real(job, site_id, out, rules, **kw)

    monkeypatch.setattr(indexing, "write_one", dies_on_the_third)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    with pytest.raises(KeyboardInterrupt):
        jobs.run_next(("index_site",))
    monkeypatch.setattr(indexing, "write_one", real)
    Job.objects.filter(kind="index_site").update(
        locked=timezone.now() - jobs.STALE_AFTER - timedelta(minutes=1)
    )
    jobs.requeue_stale(("index_site",))
    while jobs.run_next(("index_site",)):
        pass
    shown = next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])
    done = shown["index_read"] + shown["index_failed"] + shown["index_excluded"]
    assert shown["index_total"] == 3 and done == 3


def test_a_title_ending_that_keeps_changing_fails_the_run(fixture_site, monkeypatch):
    client, site, _, _ = fixture_site
    real = profiling.measure
    endings = iter(range(100))

    def owner_keeps_changing_it(reads, picked, suffix):
        Site.objects.filter(id=site["id"]).update(title_suffix=f" | {next(endings)}", title_suffix_set=True)
        return real(reads, picked, suffix)

    monkeypatch.setattr(profiling, "measure", owner_keeps_changing_it)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    while jobs.run_next(("index_site",)):
        pass
    shown = next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])
    assert (shown["index_status"], shown["index_error"]) == ("failed", indexing.SUFFIX_MOVED)


def test_a_plain_http_sites_robots_txt_is_read_there(fixture_site, monkeypatch):
    from engine import sitemaps

    asked_for = []

    def https_fails(home):
        asked_for.append(home)
        if home.startswith("https://"):
            return sitemaps._nothing_allowed(home + "robots.txt"), [], "robots.txt could not be read"
        from urllib.robotparser import RobotFileParser

        parser = RobotFileParser(home + "robots.txt")
        parser.parse(["User-agent: *", "Allow: /"])
        return parser, [], None

    client, site, requests, _ = fixture_site
    monkeypatch.setattr(sitemaps, "robots", https_fails)
    shown = read(client, site)
    assert "http://example.com/" in asked_for and shown["index_read"] == 3


def test_the_pace_is_kept_from_after_the_address_lookup(fixture_site, monkeypatch):
    _, _, _, _ = fixture_site
    order = []
    real = fetch._resolve

    async def looked_up(url, public):
        order.append("lookup")
        return await real(url, public)

    monkeypatch.setattr(fetch, "_resolve", looked_up)

    @contextmanager
    def turn():
        order.append("pace")
        yield

    fetch.read_site_page("https://example.com/au/flights", pace=turn)
    assert order == ["lookup", "pace"]


# --- fourth review ----------------------------------------------------------------------


def test_a_canonical_chain_longer_than_a_page_is_read_leaves_the_page_marked(fixture_site):
    client, site, requests, replies = fixture_site

    def named(to):
        return CARS.replace("<head>", f'<head><link rel="canonical" href="https://example.com{to}">')

    hops = ["/au/cars", "/au/b", "/au/c", "/au/d", "/au/e"]
    for here, there in zip(hops, hops[1:], strict=False):
        replies[here] = httpx.Response(200, headers=HTML, text=named(there))
    read(client, site)
    assert asked(requests, "/au/e") == 0
    assert not Page.objects.filter(address="https://example.com/au/e").exists()
    page = Page.objects.get(address="https://example.com/au/d")
    assert page.mark == "canonical" and page.profile == {}


def test_a_title_ending_set_after_the_last_profile_is_built_again(fixture_site, monkeypatch):
    client, site, _, _ = fixture_site
    real = indexing.build_profiles
    calls = []

    def owner_sets_it_after(job, s, rules=None):
        used = real(job, s, rules)
        calls.append(used)
        if len(calls) == 1:
            Site.objects.filter(id=site["id"]).update(title_suffix=" | Mine", title_suffix_set=True)
        return used

    monkeypatch.setattr(indexing, "build_profiles", owner_sets_it_after)
    shown = read(client, site)
    assert shown["index_status"] == "done" and calls[-1] == " | Mine"
    assert by_path("/au/cars").profile["suffix"] == " | Mine"


def test_robots_that_https_cant_serve_are_not_replaced_by_none_over_http(fixture_site, monkeypatch):
    from engine import sitemaps

    def https_fails(home):
        if home.startswith("https://"):
            return sitemaps._nothing_allowed(home + "robots.txt"), [], "robots.txt could not be read"
        return None, [], None  # 404 over http

    client, site, requests, _ = fixture_site
    monkeypatch.setattr(sitemaps, "robots", https_fails)
    shown = read(client, site)
    assert shown["index_read"] == 0 and asked(requests, "/au/cars") == 0


def test_a_page_that_fails_loses_its_profile_as_it_is_marked(fixture_site, monkeypatch):
    client, site, _, replies = fixture_site
    read(client, site)
    replies["/au/cars"] = httpx.Response(403)
    monkeypatch.setattr(indexing, "build_profiles", lambda *a, **k: "")
    monkeypatch.setattr(indexing, "_build_profiles", lambda *a, **k: "")
    read(client, site)
    assert by_path("/au/cars").profile == {}


def test_spending_that_cant_be_recorded_is_never_counted_on_its_own(fixture_site, monkeypatch):
    client, site, _, _ = blocked(fixture_site, monkeypatch)

    def refuses(*args, **kwargs):
        raise RuntimeError("no room")

    monkeypatch.setattr(CostRecord.objects, "bulk_create", refuses)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    while jobs.run_next(("index_site",)):
        pass
    shown = next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])
    # Only the most set aside before paying stands: what it cost was never counted without
    # its record.
    assert shown["index_status"] == "failed" and shown["index_cost"] == pytest.approx(0.005)


# --- fifth review -----------------------------------------------------------------------


def test_a_canonical_into_a_skipped_path_only_marks_the_page(fixture_site):
    client, site, requests, replies = fixture_site
    edit_site(client, site, exclude=["/tag/"])
    head = '<link rel="canonical" href="https://example.com/tag/archive">'
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=CARS.replace("<head>", f"<head>{head}"))
    read(client, site)
    cars = Page.objects.get(id=by_path("/au/cars").id)
    assert (cars.address, cars.mark, cars.profile) == ("https://example.com/au/cars", "canonical", {})
    assert asked(requests, "/tag/archive") == 0


def test_a_paid_read_that_found_no_page_counts_what_it_cost(fixture_site, monkeypatch):
    client, site, _, replies = blocked(fixture_site, monkeypatch)
    replies["/v2/scrape"] = httpx.Response(
        200, json={"success": False, "data": {"metadata": {"creditsUsed": 1}}}
    )
    shown = read(client, site)
    assert shown["index_cost"] == pytest.approx(0.001)


# --- sixth review -----------------------------------------------------------------------


def test_a_page_another_site_points_out_of_this_ones_scope_is_not_listed_here(fixture_site):
    from sites.models import SitePage

    client, site, _, replies = fixture_site
    replies["/other.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/cars"))
    other = make_site(client, name="Cars", sitemaps=["https://example.com/other.xml"])
    find(client, other)
    edit_site(client, other, exclude=["/au/flights"])
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/flights"})
    read(client, site)
    read(client, other)
    assert not SitePage.objects.filter(site_id=other["id"]).exists()


def test_an_answer_the_paid_fallback_cant_change_is_never_paid_for(fixture_site, monkeypatch):
    client, site, requests, replies = blocked(fixture_site, monkeypatch)
    replies["/au/cars"] = httpx.Response(400)
    read(client, site)
    assert asked(requests, "/v2/scrape") == 0 and by_path("/au/cars").mark == "not_ok"


def test_an_unchanged_marked_page_is_still_counted_as_left_out(fixture_site):
    client, site, _, replies = fixture_site
    noindex = CARS.replace("<head>", '<head><meta name="robots" content="noindex">')
    replies["/au/cars"] = httpx.Response(200, headers={**HTML, "etag": '"c"'}, text=noindex)
    first = read(client, site)

    async def unchanged(request):
        if request.headers.get("if-none-match") == '"c"':
            return httpx.Response(304)
        return httpx.Response(200, headers={**HTML, "etag": '"c"'}, stream=httpx.ByteStream(noindex.encode()))

    replies["/au/cars"] = unchanged
    again = read(client, site)
    assert (
        (first["index_read"], first["index_excluded"])
        == (again["index_read"], again["index_excluded"])
        == (2, 1)
    )


# --- seventh review ---------------------------------------------------------------------


def test_a_canonical_whose_page_this_site_skips_only_marks_the_page(fixture_site):
    from sites.models import SitePage

    client, site, _, replies = fixture_site
    read(client, site)
    # /au/old is an alias of /au/hotels, which the site then skips.
    hotels = by_path("/au/hotels")
    PageUrl.objects.create(
        workspace_id=hotels.workspace_id,
        page=hotels,
        key="example.com/au/old",
        host="example.com",
        path="/au/old",
        kind=PageUrl.Kind.REDIRECT,
    )
    edit_site(client, site, exclude=["/au/hotels"])
    head = '<link rel="canonical" href="https://example.com/au/old">'
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=CARS.replace("<head>", f"<head>{head}"))
    read(client, site)
    cars = by_path("/au/cars")
    assert cars.mark == "canonical" and SitePage.objects.filter(site_id=site["id"], page=cars).exists()
    assert not PageUrl.objects.filter(page=hotels, key="example.com/au/cars").exists()


def test_a_page_too_large_to_read_keeps_its_noindex_header(fixture_site, monkeypatch):
    client, site, _, replies = blocked(fixture_site, monkeypatch)
    monkeypatch.setattr(fetch, "MAX_BYTES", 100)
    replies["/au/cars"] = httpx.Response(200, headers={**HTML, "x-robots-tag": "noindex"}, text=CARS)
    read(client, site)
    cars = by_path("/au/cars")
    assert cars.read_via == "firecrawl" and cars.mark == "noindex" and cars.profile == {}


def test_the_next_request_waits_a_full_gap_after_a_paid_read(fixture_site, monkeypatch):
    client, site, requests, replies = blocked(fixture_site, monkeypatch)
    clock = [0.0]
    sent: list[tuple[str, float]] = []
    monkeypatch.setattr(indexing, "_clock", lambda: clock[0])
    monkeypatch.setattr(indexing, "_sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    real = fetch._firecrawl

    async def slow_to_answer(url, **kw):
        sent.append(("paid", clock[0]))
        clock[0] += 5  # the answer takes five seconds
        return await real(url, **kw)

    monkeypatch.setattr(fetch, "_firecrawl", slow_to_answer)
    send_plain = fetch._send_pinned

    async def plain(*args, **kw):
        sent.append(("plain", clock[0]))
        return await send_plain(*args, **kw)

    monkeypatch.setattr(fetch, "_send_pinned", plain)
    edit_site(client, site, rate=1)
    # Every page is turned away, so a plain read follows the paid one whatever the order.
    for path in ("/au/flights", "/au/hotels"):
        replies[path] = httpx.Response(403)
    read(client, site)
    # Each plain read after a paid one waits a gap from that paid read's answer.
    gaps = [
        t - (sent[i - 1][1] + 5)
        for i, (kind, t) in enumerate(sent)
        if kind == "plain" and i and sent[i - 1][0] == "paid"
    ]
    assert gaps and all(gap >= 1 for gap in gaps)


def test_a_paid_read_whose_turn_comes_after_the_job_is_lost_sets_nothing_aside(fixture_site, monkeypatch):
    client, site, requests, _ = blocked(fixture_site, monkeypatch)
    real = indexing._Pace.paid
    lost = []

    def lost_while_waiting(pace):
        if requests[-1].url.path == "/au/cars" and not lost:
            # The plain read was turned away, and this is the paid read's turn: meanwhile the
            # job was taken by another attempt.
            lost.append(
                Job.objects.in_workspace(job.workspace_id)
                .filter(id=job.id)
                .update(attempts=F("attempts") + 1)
            )
        return real(pace)

    monkeypatch.setattr(indexing._Pace, "paid", lost_while_waiting)
    assert send(client, "post", f"/api/sites/{site['id']}/read-pages", {}).status_code == 202
    job = Job.objects.get(kind="index_site", status=Job.Status.QUEUED)
    jobs.run_next(("index_site",))
    assert lost == [1]
    assert asked(requests, "/v2/scrape") == 0
    assert Site.objects.get(id=site["id"]).index_cost == 0


def test_a_page_grown_too_large_keeps_what_was_read_before(fixture_site, monkeypatch):
    client, site, _, _ = fixture_site
    read(client, site)
    links = PageLink.objects.filter(page=by_path("/au/flights")).count()
    monkeypatch.setattr(fetch, "MAX_BYTES", 100)
    read(client, site)
    flights = by_path("/au/flights")
    assert flights.mark == "failed" and PageLink.objects.filter(page=flights).count() == links > 0


def test_a_page_that_is_no_longer_html_loses_its_links(fixture_site):
    client, site, _, replies = fixture_site
    read(client, site)
    replies["/au/flights"] = httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
    read(client, site)
    flights = by_path("/au/flights")
    assert flights.mark == "not_ok" and not PageLink.objects.filter(page=flights).exists()


def test_a_server_error_keeps_what_was_read_before(fixture_site):
    client, site, _, replies = fixture_site
    read(client, site)
    links = PageLink.objects.filter(page=by_path("/au/flights")).count()
    replies["/au/flights"] = httpx.Response(503)
    read(client, site)
    flights = by_path("/au/flights")
    assert flights.mark == "failed" and PageLink.objects.filter(page=flights).count() == links > 0
