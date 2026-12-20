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
from sites import addresses
from sites.models import Page, PageUrl, Site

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
    return set(Page.objects.filter(listed=True).values_list("address", flat=True))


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
    assert shown["read_cost_max"] == pytest.approx(0.002)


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
    assert set(Page.objects.filter(listed=False).values_list("address", flat=True)) == {
        "https://example.com/au/b"
    }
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
