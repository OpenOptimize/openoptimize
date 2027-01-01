"""Finding a site's pages from its sitemaps (issue #258, decision 0053).

Every read goes through the `web` fixture: nothing leaves the machine and nothing is paid for.
"""

from __future__ import annotations

import gzip
import json

import httpx
import pytest

from briefs import jobs
from briefs.models import Brief
from engine import sitemaps
from sites import addresses, finding
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_url_import import PUBLIC, web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture
from .test_workspace_export_delete import _export

pytestmark = pytest.mark.django_db(transaction=True)

XML = {"content-type": "application/xml"}


def urlset(*paths: str, host: str = "example.com", scheme: str = "https") -> str:
    entries = "".join(f"<url><loc>{scheme}://{host}{p}</loc></url>" for p in paths)
    return (
        f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'
    )


def index(*locations: str) -> str:
    entries = "".join(f"<sitemap><loc>{loc}</loc></sitemap>" for loc in locations)
    return f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</sitemapindex>'


@pytest.fixture
def site_web(web):  # noqa: F811
    """`example.com` is public; no robots.txt unless a test adds one."""
    answers, requests, replies = web
    answers["example.com"] = [PUBLIC]
    replies["/robots.txt"] = httpx.Response(404)
    return answers, requests, replies


def make_site(client, **extra) -> dict:
    body = {
        "name": extra.pop("name", "Example AU"),
        "home": extra.pop("home", "https://example.com/au/"),
        "markets": [{"country": "AU", "language": "en"}],
        **extra,
    }
    response = send(client, "post", "/api/sites", body)
    assert response.status_code == 201, response.content
    return response.json()


def find(client, site: dict) -> dict:
    response = send(client, "post", f"/api/sites/{site['id']}/find-pages", {})
    assert response.status_code == 202, response.content
    while jobs.run_next(("discover_site_pages",)):
        pass
    return next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])


def addresses_found() -> set[str]:
    """Every page some site lists."""
    listed = SitePage.objects.values("page_id")
    return set(Page.objects.filter(id__in=listed).values_list("address", flat=True))


def listed_by(site: dict) -> set[str]:
    listed = SitePage.objects.filter(site_id=site["id"]).values("page_id")
    return set(Page.objects.filter(id__in=listed).values_list("address", flat=True))


# --- one spelling of an address -------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("https://Example.COM/au/a", "example.com/au/a"),
        ("http://example.com/au/a", "example.com/au/a"),
        ("https://example.com:443/au/a", "example.com/au/a"),
        ("https://example.com", "example.com/"),
        ("https://example.com/a?b=1", "example.com/a?b=1"),
    ],
)
def test_a_page_key_has_no_scheme_default_port_or_fragment(address, key):
    assert addresses.page_key(addresses.page_address(address))[0] == key


# --- reading sitemaps -------------------------------------------------------------------


def test_a_sitemap_index_is_followed_into_its_compressed_sitemaps(site_web):
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=index("https://example.com/pages.xml.gz"))
    replies["/pages.xml.gz"] = httpx.Response(200, content=gzip.compress(urlset("/au/a", "/au/b").encode()))
    found = sitemaps.discover(["https://example.com/sitemap.xml"])
    assert found.addresses == ["https://example.com/au/a", "https://example.com/au/b"]
    assert found.sitemaps_read == 2 and found.problems == []


def test_sitemaps_are_read_once_a_day(site_web):
    _, requests, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    sitemaps.discover(["https://example.com/sitemap.xml"])
    first = len(requests)
    again = sitemaps.discover(["https://example.com/sitemap.xml"])
    assert len(requests) == first
    assert again.from_cache == 1 and again.addresses == ["https://example.com/au/a"]


def test_a_large_sitemap_is_read_up_to_the_limit_and_marked_incomplete(site_web, monkeypatch):
    _, _, replies = site_web
    monkeypatch.setattr(sitemaps, "MAX_ADDRESSES", 3)
    replies["/sitemap.xml"] = httpx.Response(
        200, headers=XML, text=urlset("/au/a", "/au/b", "/au/c", "/au/d")
    )
    found = sitemaps.discover(["https://example.com/sitemap.xml"])
    assert len(found.addresses) == 3 and not found.complete
    assert "Stopped at 3 page addresses." in found.problems


def test_a_run_cut_short_leaves_the_whole_sitemap_for_the_next(site_web, monkeypatch):
    _, _, replies = site_web
    monkeypatch.setattr(sitemaps, "MAX_ADDRESSES", 1)
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/b"))
    assert not sitemaps.discover(["https://example.com/sitemap.xml"]).complete
    monkeypatch.setattr(sitemaps, "MAX_ADDRESSES", 10)
    again = sitemaps.discover(["https://example.com/sitemap.xml"])
    assert len(again.addresses) == 2 and again.complete


def test_a_sitemap_cut_short_while_parsing_is_not_cached(site_web, monkeypatch):
    _, requests, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/b"))
    assert sitemaps.read_sitemap("https://example.com/sitemap.xml", 1)[3]
    first = len(requests)
    assert sitemaps.read_sitemap("https://example.com/sitemap.xml")[1:] == (
        ["https://example.com/au/a", "https://example.com/au/b"],
        False,
        False,
    )
    assert len(requests) > first


def test_a_failed_file_makes_the_run_incomplete(site_web):
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(
        200, headers=XML, text=index("https://example.com/a.xml", "https://example.com/b.xml")
    )
    replies["/a.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    replies["/b.xml"] = httpx.Response(503)
    found = sitemaps.discover(["https://example.com/sitemap.xml"])
    assert found.addresses == ["https://example.com/au/a"] and not found.complete


def test_each_file_read_shows_the_run_is_alive(site_web):
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=index("https://example.com/a.xml"))
    replies["/a.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    ticks = []
    sitemaps.discover(["https://example.com/sitemap.xml"], tick=lambda: ticks.append(1))
    assert len(ticks) == 2


def test_robots_txt_the_site_fails_to_serve_allows_nothing(site_web):
    _, _, replies = site_web
    replies["/robots.txt"] = httpx.Response(503)
    parser, named, problem = sitemaps.robots("https://example.com/")
    assert parser is not None and not parser.can_fetch("x", "https://example.com/au/a")
    assert named == [] and "could not be read" in problem


@pytest.mark.parametrize("status", [401, 403, 404])
def test_robots_txt_the_site_refuses_allows_everything(site_web, status):
    _, _, replies = site_web
    replies["/robots.txt"] = httpx.Response(status)
    assert sitemaps.robots("https://example.com/") == (None, [], None)


@pytest.mark.parametrize(
    ("path", "pattern", "matched"),
    [
        ("/tag", "/tag", True),
        ("/tag/x", "/tag", True),
        ("/au/tag/x", "/tag", True),
        ("/tagline-ideas", "/tag", False),
        ("/tags/x", "/tag", False),
        ("/au/tag/x", "/tag/", True),
        ("/au/tagged/x", "/tag/", False),
    ],
)
def test_a_pattern_matches_whole_segments_only(path, pattern, matched):
    assert finding.matches(path, pattern) is matched


def test_repeats_cut_short_by_the_limit_still_mark_the_run_incomplete(site_web, monkeypatch):
    _, _, replies = site_web
    monkeypatch.setattr(sitemaps, "MAX_ADDRESSES", 3)
    # Two files in all, so the read itself is cut at the one address of room left.
    monkeypatch.setattr(sitemaps, "MAX_FILES", 2)
    replies["/a.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/b"))
    # Room for one more: the first entry here repeats a page already held.
    replies["/b.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/c", "/au/d"))
    found = sitemaps.discover(["https://example.com/a.xml", "https://example.com/b.xml"])
    assert not found.complete


def test_an_index_listing_more_sitemaps_than_a_run_reads_is_cut_and_marked(site_web, monkeypatch):
    _, requests, replies = site_web
    monkeypatch.setattr(sitemaps, "MAX_FILES", 3)
    children = [f"https://example.com/{n}.xml" for n in range(10)]
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=index(*children))
    for n in range(10):
        replies[f"/{n}.xml"] = httpx.Response(200, headers=XML, text=urlset(f"/au/{n}"))
    found = sitemaps.discover(["https://example.com/sitemap.xml"])
    assert found.sitemaps_read == 3 and not found.complete


def test_files_that_fail_count_toward_the_limit(site_web, monkeypatch):
    _, requests, replies = site_web
    monkeypatch.setattr(sitemaps, "MAX_FILES", 3)
    for n in range(10):
        replies[f"/{n}.xml"] = httpx.Response(503)
    found = sitemaps.discover([f"https://example.com/{n}.xml" for n in range(10)])
    assert len(requests) == 3 and not found.complete


def test_a_sitemap_that_is_not_utf8_is_refused():
    bomb = (
        '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "aa">]>'
        "<urlset><url><loc>&a;</loc></url></urlset>"
    )
    with pytest.raises(sitemaps.Unreadable):
        sitemaps.parse(bomb.encode("utf-16"))
    with pytest.raises(sitemaps.Unreadable):
        sitemaps.parse(b'<?xml version="1.0" encoding="UTF-16"?><urlset/>')


def test_a_sitemap_with_a_document_type_is_refused():
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><urlset><url><loc>&a;</loc></url></urlset>'
    with pytest.raises(sitemaps.Unreadable):
        sitemaps.parse(bomb)


def test_a_sitemap_on_a_private_address_is_never_read(site_web):
    answers, requests, _ = site_web
    answers["intranet.example"] = ["10.0.0.1"]
    found = sitemaps.discover(["https://intranet.example/sitemap.xml"])
    assert found.addresses == [] and requests == []
    assert "not a public address" in found.problems[0]


def test_a_sitemap_index_never_loops(site_web):
    _, _, replies = site_web
    replies["/a.xml"] = httpx.Response(200, headers=XML, text=index("https://example.com/b.xml"))
    replies["/b.xml"] = httpx.Response(200, headers=XML, text=index("https://example.com/a.xml"))
    found = sitemaps.discover(["https://example.com/a.xml"])
    assert found.sitemaps_read == 2 and found.addresses == []


# --- finding a site's pages ----------------------------------------------------------


def test_finding_pages_keeps_only_those_inside_the_site(place, site_web):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(
        200, headers=XML, text=urlset("/au/a", "/au/b", "/au/tag/x", "/nz/c", "/au/careers/d")
    )
    site = make_site(
        place["owner"],
        sitemaps=["https://example.com/sitemap.xml"],
        scopes=[
            {"host": "example.com", "path": "/au/", "kind": "include"},
            {"host": "example.com", "path": "/au/careers/", "kind": "exclude"},
        ],
    )
    shown = find(place["owner"], site)
    assert addresses_found() == {"https://example.com/au/a", "https://example.com/au/b"}
    assert shown["find_status"] == "done" and shown["found_at"]
    assert shown["page_count"] == 2
    assert shown["read_cost_max"] == pytest.approx(0.01)


def test_robots_txt_is_followed_unless_the_site_says_not_to(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/robots.txt"] = httpx.Response(
        200,
        text="User-agent: *\nDisallow: /au/private/\nSitemap: https://example.com/listed.xml\n",
    )
    replies["/listed.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/private/b"))
    site = make_site(place["owner"])
    find(place["owner"], site)
    # No sitemap given: the one robots.txt names is read, and what it disallows is left out.
    assert addresses_found() == {"https://example.com/au/a"}
    edited = {**site, "respect_robots": False, "is_default": False}
    assert send(place["owner"], "put", f"/api/sites/{site['id']}", edited).status_code == 200
    find(place["owner"], site)
    assert addresses_found() == {"https://example.com/au/a", "https://example.com/au/private/b"}


def test_a_page_no_longer_listed_is_kept_and_marked(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/b"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    find(place["owner"], site)
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    # A day later: the sitemap is read again.
    monkeypatch.setattr(sitemaps.cache, "get", lambda *args, **kwargs: None)
    shown = find(place["owner"], site)
    assert Page.objects.count() == 2
    assert listed_by(site) == {"https://example.com/au/a"}
    assert shown["page_count"] == 1


def test_overlapping_sites_share_one_page(place, site_web):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/b"))
    whole = make_site(
        place["owner"],
        name="Whole",
        home="https://example.com/",
        sitemaps=["https://example.com/sitemap.xml"],
    )
    section = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    find(place["owner"], whole)
    shown = find(place["owner"], section)
    assert Page.objects.count() == 2 and PageUrl.objects.count() == 2
    assert shown["page_count"] == 1


def test_one_sites_run_never_unlists_another_sites_pages(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/blog/x"))
    replies["/au/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/b"))
    whole = make_site(
        place["owner"],
        name="Whole",
        home="https://example.com/",
        sitemaps=["https://example.com/sitemap.xml"],
    )
    section = make_site(place["owner"], sitemaps=["https://example.com/au/sitemap.xml"])
    find(place["owner"], section)
    shown = find(place["owner"], whole)
    assert shown["page_count"] == 1
    again = next(s for s in place["owner"].get("/api/sites").json()["sites"] if s["id"] == section["id"])
    assert again["page_count"] == 2
    assert listed_by(section) == {"https://example.com/au/a", "https://example.com/au/b"}


def test_a_run_that_could_not_read_every_sitemap_unlists_nothing(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(
        200, headers=XML, text=index("https://example.com/a.xml", "https://example.com/b.xml")
    )
    replies["/a.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    replies["/b.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/b"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    find(place["owner"], site)
    replies["/b.xml"] = httpx.Response(503)
    monkeypatch.setattr(sitemaps.cache, "get", lambda *args, **kwargs: None)
    shown = find(place["owner"], site)
    assert shown["find_status"] == "done" and shown["page_count"] == 2
    assert shown["find_problems"][0] == finding.PARTIAL


def test_a_run_without_the_sitemaps_robots_txt_names_unlists_nothing(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/robots.txt"] = httpx.Response(200, text="Sitemap: https://example.com/listed.xml\n")
    replies["/listed.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/b"))
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    site = make_site(place["owner"], respect_robots=False)
    assert find(place["owner"], site)["page_count"] == 2
    replies["/robots.txt"] = httpx.Response(503)
    monkeypatch.setattr(sitemaps.cache, "get", lambda *args, **kwargs: None)
    shown = find(place["owner"], site)
    assert shown["page_count"] == 2 and shown["find_problems"][0] == finding.PARTIAL


def test_robots_txt_a_site_ignores_does_not_stop_it_unlisting(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/b"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"], respect_robots=False)
    find(place["owner"], site)
    replies["/robots.txt"] = httpx.Response(503)
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    monkeypatch.setattr(sitemaps.cache, "get", lambda *args, **kwargs: None)
    shown = find(place["owner"], site)
    assert shown["page_count"] == 1 and finding.PARTIAL not in shown["find_problems"]


def test_an_index_counts_one_child_spelled_two_ways_once(site_web, monkeypatch):
    _, _, replies = site_web
    monkeypatch.setattr(sitemaps, "MAX_FILES", 3)
    replies["/sitemap.xml"] = httpx.Response(
        200,
        headers=XML,
        text=index("https://Example.com/0.xml", "https://example.com/0.xml", "https://example.com/1.xml"),
    )
    for n in range(2):
        replies[f"/{n}.xml"] = httpx.Response(200, headers=XML, text=urlset(f"/au/{n}"))
    found = sitemaps.discover(["https://example.com/sitemap.xml"])
    assert found.complete and len(found.addresses) == 2


def test_an_index_repeated_under_another_name_is_not_cut(site_web, monkeypatch):
    _, _, replies = site_web
    monkeypatch.setattr(sitemaps, "MAX_FILES", 6)
    children = [f"https://example.com/{n}.xml" for n in range(3)]
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=index(*children))
    replies["/sitemap_index.xml"] = httpx.Response(200, headers=XML, text=index(*children))
    for n in range(3):
        replies[f"/{n}.xml"] = httpx.Response(200, headers=XML, text=urlset(f"/au/{n}"))
    found = sitemaps.discover(["https://example.com/sitemap.xml", "https://example.com/sitemap_index.xml"])
    assert found.complete and len(found.addresses) == 3


def test_a_site_whose_robots_txt_fails_reads_nothing(place, site_web):  # noqa: F811
    _, requests, replies = site_web
    replies["/robots.txt"] = httpx.Response(503)
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    shown = find(place["owner"], site)
    assert shown["find_status"] == "failed" and "robots.txt could not be read" in shown["find_error"]
    assert not any(r.url.path == "/sitemap.xml" for r in requests)


def test_a_run_whose_job_was_taken_back_stops_reading(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    assert send(place["owner"], "post", f"/api/sites/{site['id']}/find-pages", {}).status_code == 202

    def taken(job):
        raise jobs.LeaseLost

    monkeypatch.setattr(jobs, "heartbeat", taken)
    jobs.run_next(("discover_site_pages",))
    assert not Page.objects.exists()


def test_the_https_address_wins_even_when_http_was_seen_first(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", scheme="http"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    find(place["owner"], site)
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    monkeypatch.setattr(sitemaps.cache, "get", lambda *args, **kwargs: None)
    find(place["owner"], site)
    assert Page.objects.get().address == "https://example.com/au/a"
    assert PageUrl.objects.get().kind == PageUrl.Kind.CURRENT


def test_an_http_only_address_is_kept_as_a_variant(place, site_web):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", scheme="http"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    find(place["owner"], site)
    url = PageUrl.objects.get()
    assert url.key == "example.com/au/a" and url.kind == PageUrl.Kind.VARIANT


def test_pasted_addresses_are_taken_without_reading_anything(place, site_web):  # noqa: F811
    _, requests, _ = site_web
    site = make_site(place["owner"], pages=["https://example.com/au/a", "https://example.com/nz/b"])
    shown = find(place["owner"], site)
    assert requests == []
    assert addresses_found() == {"https://example.com/au/a"}
    assert shown["find_status"] == "done"


def test_a_site_whose_sitemaps_cannot_be_read_fails_with_the_reason(place, site_web):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(500)
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    shown = find(place["owner"], site)
    assert shown["find_status"] == "failed"
    assert "answered 500" in shown["find_error"]
    assert not Page.objects.exists()


def test_asking_twice_queues_one_run(place, site_web):  # noqa: F811
    site = make_site(place["owner"], pages=["https://example.com/au/a"])
    for _ in range(2):
        assert send(place["owner"], "post", f"/api/sites/{site['id']}/find-pages", {}).status_code == 202
    from briefs.models import Job

    assert Job.objects.filter(kind="discover_site_pages").count() == 1


# --- who can find pages --------------------------------------------------------------


@pytest.mark.parametrize("email", ["mel@example.com", "vic@example.com", "gus@example.com"])
def test_only_an_owner_or_admin_finds_pages(place, site_web, email):  # noqa: F811
    from .test_workspace_access import _login

    site = make_site(place["owner"], pages=["https://example.com/au/a"])
    client = _login(email)
    response = send(client, "post", f"/api/sites/{site['id']}/find-pages", {})
    assert response.status_code in (403, 404)
    assert not jobs.run_next(("discover_site_pages",))


def test_another_workspaces_site_is_not_found(place, site_web):  # noqa: F811
    theirs = Site.objects.create(workspace=place["b"], name="B", home="https://example.com/", is_default=True)
    response = send(place["owner"], "post", f"/api/sites/{theirs.id}/find-pages", {})
    assert response.status_code == 404


# --- briefs, export and delete -----------------------------------------------------------


def test_a_brief_loses_its_page_when_the_page_goes(place, site_web):  # noqa: F811
    site = make_site(place["owner"], pages=["https://example.com/au/a"])
    find(place["owner"], site)
    page = Page.objects.get()
    brief = place["briefs"]["theirs"]
    Brief.objects.filter(id=brief.id).update(page=page)
    Page.objects.filter(id=page.id).delete()
    assert Brief.objects.get(id=brief.id).page_id is None


def test_the_export_carries_pages_and_their_addresses(place, site_web):  # noqa: F811
    site = make_site(place["owner"], pages=["https://example.com/au/a"])
    find(place["owner"], site)
    files, _ = _export(place["owner"])
    pages = json.loads(files["pages.json"])
    urls = json.loads(files["page-urls.json"])
    assert [p["address"] for p in pages] == ["https://example.com/au/a"]
    assert [u["key"] for u in urls] == ["example.com/au/a"]
    assert urls[0]["page"] == pages[0]["id"]
    listed = json.loads(files["site-pages.json"])
    assert [(row["site"], row["page"]) for row in listed] == [(site["id"], pages[0]["id"])]


def test_an_http_page_listed_at_https_sends_none_of_its_validators_there(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", scheme="http"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    find(place["owner"], site)
    Page.objects.update(etag='"http"', last_modified="Mon, 21 Dec 2026 00:00:00 GMT")
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    monkeypatch.setattr(sitemaps.cache, "get", lambda *args, **kwargs: None)
    find(place["owner"], site)
    page = Page.objects.get()
    assert (page.address, page.etag, page.last_modified) == ("https://example.com/au/a", "", "")


def test_a_canonical_alias_is_never_taken_for_the_pages_http_address(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/new"))
    site = make_site(place["owner"], sitemaps=["https://example.com/sitemap.xml"])
    find(place["owner"], site)
    page = Page.objects.get()
    # As a read would: /au/old named /au/new as its canonical.
    PageUrl.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        key="example.com/au/old",
        host="example.com",
        path="/au/old",
        kind=PageUrl.Kind.VARIANT,
    )
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/new", "/au/old"))
    monkeypatch.setattr(sitemaps.cache, "get", lambda *args, **kwargs: None)
    find(place["owner"], site)
    assert Page.objects.get(id=page.id).address == "https://example.com/au/new"
    assert PageUrl.objects.get(key="example.com/au/old").kind == PageUrl.Kind.VARIANT


def in_sitemap() -> dict[str, bool | None]:
    rows = SitePage.objects.values_list("page__address", "in_sitemap")
    return {address.rsplit("/", 1)[-1]: mapped for address, mapped in rows}


def test_which_pages_the_sitemaps_have_is_kept(place, site_web, monkeypatch):  # noqa: F811
    _, _, replies = site_web
    listing = index("https://example.com/a.xml", "https://example.com/b.xml")
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=listing)
    replies["/a.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    replies["/b.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/b"))
    site = make_site(
        place["owner"],
        sitemaps=["https://example.com/sitemap.xml"],
        pages=["https://example.com/au/pasted"],
    )
    find(place["owner"], site)
    assert in_sitemap() == {"a": True, "b": True, "pasted": False}
    monkeypatch.setattr(sitemaps.cache, "get", lambda *args, **kwargs: None)
    # One that can't be read says nothing of the pages it had.
    replies["/a.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a", "/au/pasted"))
    replies["/b.xml"] = httpx.Response(503)
    find(place["owner"], site)
    assert in_sitemap() == {"a": True, "b": True, "pasted": True}
    for tail in "ab":
        replies[f"/{tail}.xml"] = httpx.Response(503)
    find(place["owner"], site)
    assert in_sitemap() == {"a": True, "b": True, "pasted": True}
    replies["/b.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/c"))
    replies["/a.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/a"))
    find(place["owner"], site)
    assert in_sitemap() == {"a": True, "c": True, "pasted": False}


def test_a_site_without_sitemaps_does_not_say_its_pages_are_missing_from_them(place, site_web):  # noqa: F811
    site = make_site(place["owner"], pages=["https://example.com/au/pasted"])
    find(place["owner"], site)
    assert in_sitemap() == {"pasted": None}
