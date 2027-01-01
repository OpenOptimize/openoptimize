# ruff: noqa: F811 (fixtures are named again where they are used)
"""The sitemaps Search Console knows of: docs/decisions/0198. Every address and number is made up."""

from datetime import timedelta

import httpx
import pytest
from django.utils import timezone

from accounts.models import Membership
from briefs.models import Job
from engine import fetch
from engine import sitemaps as files
from googledata.models import SiteProperty
from googleindex import checking, sitemaps
from googleindex.models import PageIndex, Sitemap, SitemapCheck, SitemapPage
from sites.models import Page, PageUrl, Site

from .helpers import send
from .test_google_index import (  # noqa: F401 (fixtures)
    HOME,
    WWW,
    add_pages,
    fake,
    refusal,
    site,
    switch,
    url,
    work,
)
from .test_site_pages import index, urlset

pytestmark = pytest.mark.django_db(transaction=True)
MAP = HOME + "sitemap.xml"


def google(address: str, **more) -> dict:
    """One as Google's reference shows it, with its long numbers as text."""
    return {
        "path": address,
        "lastSubmitted": "2026-11-01T02:03:04.000Z",
        "isPending": False,
        "isSitemapsIndex": False,
        "type": "sitemap",
        "lastDownloaded": "2026-12-20T02:03:04.000Z",
        "warnings": "0",
        "errors": "0",
        "contents": [{"type": "web", "submitted": "3", "indexed": "0"}],
        **more,
    }


@pytest.fixture
def web(monkeypatch) -> dict[str, object]:
    """What each file of the site holds. One that isn't here is a 404."""
    held: dict[str, object] = {}

    def read(address: str, **_) -> tuple[bytes, str, str]:
        found = held.get(address, httpx.HTTPError("HTTP 404"))
        if isinstance(found, Exception):
            raise found
        return found.encode(), address, "application/xml"

    monkeypatch.setattr(fetch, "read_site_file", read)
    monkeypatch.setattr(files.cache, "get", lambda *a, **k: None)
    monkeypatch.setattr(files.cache, "put", lambda *a, **k: None)
    return held


def pages(site: str, *tails: str) -> list[Page]:
    made = add_pages(site, *tails)
    for page in made:
        key, host, path = sitemaps.addresses.page_key(page.address)
        PageUrl.objects.create(
            workspace_id=page.workspace_id, page=page, key=key, host=host, path=path, kind="current"
        )
    return made


def stands(page: Page, indexed: bool | None) -> None:
    now = timezone.now()
    PageIndex.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        address=page.address,
        tried=now,
        checked=now,
        indexed=indexed,
    )


def read(client, site: str) -> dict:
    assert send(client, "post", url(site, "/sitemaps"), {}).status_code == 202
    work()
    return shown(client, site)


def shown(client, site: str) -> dict:
    response = client.get(url(site, "/sitemaps"))
    assert response.status_code == 200, response.content
    return response.json()


def paths(*tails: str) -> str:
    return urlset(*(f"/{t}" for t in tails), host="www.example.com")


def test_a_sitemap_says_how_its_pages_stand(owner, fake, site, web):
    a, b, c, d = pages(site, "a", "b", "c", "d")
    stands(a, True)
    stands(b, False)
    stands(d, True)
    fake.sitemaps[WWW] = [google(MAP, errors="2", warnings="1")]
    web[MAP] = paths("a", "b", "c", "elsewhere")
    assert shown(owner, site) == {
        "connected": True,
        "reading": False,
        "checked": None,
        "problem": "",
        "sitemaps": [],
    }
    found = read(owner, site)
    assert found["checked"] and not found["reading"] and found["problem"] == ""
    [row] = found["sitemaps"]
    assert (row["address"], row["errors"], row["warnings"], row["google_pages"]) == (MAP, 2, 1, 3)
    # The one that is no page of ours is counted, and is in none of the others.
    assert (row["holds"], row["indexed"], row["not_indexed"], row["unknown"]) == (4, 1, 1, 1)
    assert row["submitted"][:10] == "2026-11-01" and row["downloaded"][:10] == "2026-12-20"
    assert row["link"].startswith("https://search.google.com/search-console/sitemaps?resource_id=")
    listed = owner.get(url(site, f"/pages?sitemap={row['id']}&status=not-indexed")).json()
    assert listed["sitemap"] == row["address"]
    assert [r["address"] for r in listed["rows"]] == [HOME + "b"]
    assert owner.get(url(site, f"/pages?sitemap={a.id}")).json()["total"] == 0


def test_an_index_has_the_pages_of_every_sitemap_in_it(owner, fake, site, web):
    a, b, _ = pages(site, "a", "b", "c")
    stands(a, True)
    stands(b, True)
    one, two = HOME + "one.xml", HOME + "two.xml"
    fake.sitemaps[WWW] = [google(MAP, isSitemapsIndex=True)]
    # Google can list the index itself among those in it.
    fake.sitemaps[MAP] = [google(MAP, isSitemapsIndex=True), google(one), google(two)]
    web[one], web[two] = paths("a"), paths("b", "c")
    rows = {row["address"]: row for row in read(owner, site)["sitemaps"]}
    assert set(rows) == {MAP, one, two}
    assert rows[one]["within"] == rows[two]["within"] == rows[MAP]["id"] and rows[MAP]["within"] is None
    assert (rows[MAP]["holds"], rows[MAP]["indexed"], rows[MAP]["unknown"]) == (3, 2, 1)
    # While one can't be read, what the index holds isn't known.
    del web[two]
    Sitemap.objects.filter(address=two).delete()
    rows = {row["address"]: row for row in read(owner, site)["sitemaps"]}
    assert rows[two]["error"] == "The site answered 404." and rows[two]["holds"] is None
    assert (rows[MAP]["holds"], rows[MAP]["indexed"]) == (None, None)


@pytest.mark.parametrize(
    ("kind", "held", "says"),
    [
        ("rssFeed", "<rss></rss>", sitemaps.NOT_XML),
        ("sitemap", "<html></html>", "The file is not a sitemap."),
        ("sitemap", index(HOME + "x.xml"), sitemaps.AN_INDEX),
        ("sitemap", fetch.Blocked("no"), sitemaps.NOT_PUBLIC),
    ],
)
def test_a_file_that_cannot_be_read_says_why(owner, fake, site, web, kind, held, says):
    fake.sitemaps[WWW] = [google(MAP, type=kind)]
    web[MAP] = held
    [row] = read(owner, site)["sitemaps"]
    assert (row["error"], row["holds"], row["indexed"], row["google_pages"]) == (says, None, None, 3)


def test_a_file_that_fails_later_keeps_what_it_held(owner, fake, site, web):
    pages(site, "a", "b")
    fake.sitemaps[WWW] = [google(MAP)]
    web[MAP] = paths("a", "b")
    first = read(owner, site)["sitemaps"][0]
    web[MAP] = httpx.HTTPError("HTTP 503")
    [row] = read(owner, site)["sitemaps"]
    assert (row["error"], row["holds"], row["read"]) == ("The site answered 503.", 2, first["read"])
    web[MAP] = paths("b")
    [row] = read(owner, site)["sitemaps"]
    assert (row["error"], row["holds"]) == ("", 1)
    assert list(SitemapPage.objects.values_list("page__address", flat=True)) == [HOME + "b"]


def test_robots_txt_is_followed_unless_the_site_says_not_to(owner, fake, site, web):
    fake.sitemaps[WWW] = [google(MAP)]
    web[MAP] = paths("a")
    web[HOME + "robots.txt"] = "User-agent: *\nDisallow: /sitemap.xml"
    assert read(owner, site)["sitemaps"][0]["error"] == sitemaps.ROBOTS
    Site.objects.update(respect_robots=False)
    assert read(owner, site)["sitemaps"][0]["error"] == ""


def test_one_google_no_longer_lists_goes_unless_it_did_not_answer(owner, fake, site, web):
    other = HOME + "other.xml"
    fake.sitemaps[WWW] = [google(MAP), google(other)]
    read(owner, site)
    fake.on_list = lambda asked: refusal(403)
    found = read(owner, site)
    assert found["problem"] == "no-access" and len(found["sitemaps"]) == 2
    fake.on_list = lambda asked: None
    fake.sitemaps[WWW] = [google(MAP)]
    found = read(owner, site)
    assert found["problem"] == "" and [s["address"] for s in found["sitemaps"]] == [MAP]
    fake.sitemaps[WWW] = []
    assert read(owner, site)["sitemaps"] == []


def test_answers_in_another_shape_are_left_out():
    assert sitemaps.entry({"path": "javascript:alert(1)"}) is None
    assert sitemaps.entry({}) is None
    odd = sitemaps.entry({"path": MAP, "errors": "many", "contents": ["x"], "lastSubmitted": 5})
    assert odd is not None and (odd.errors, odd.pages, odd.submitted) == (0, None, None)
    never = sitemaps.entry({"path": MAP, "lastDownloaded": "1970-01-01T00:00:00Z"})
    assert never is not None and never.downloaded is None


def test_they_are_read_once_a_day_while_pages_are_checked(owner, fake, site, web):
    pages(site, "a", "b")
    fake.sitemaps[WWW] = [google(MAP)]
    web[MAP] = paths("a")
    switch(owner, site)
    work()
    assert fake.lists == [WWW] and sorted(fake.order) == ["a", "b"]
    row = Job.objects.filter(kind=checking.JOB).first()
    sitemaps.start_if_due(row.workspace, site)
    assert not Job.objects.filter(status=Job.Status.QUEUED, kind=sitemaps.JOB).exists()
    ago = timezone.now() - timedelta(days=2)
    SitemapCheck.objects.update(tried=ago)
    # One that broke off today isn't tried again until tomorrow.
    sitemaps.start_if_due(row.workspace, site)
    assert not Job.objects.filter(status=Job.Status.QUEUED, kind=sitemaps.JOB).exists()
    Job.objects.filter(kind=sitemaps.JOB).update(created=ago)
    sitemaps.start_if_due(row.workspace, site)
    assert Job.objects.filter(status=Job.Status.QUEUED, kind=sitemaps.JOB).count() == 1


def test_asking_twice_reads_them_once(owner, fake, site, web):
    fake.sitemaps[WWW] = [google(MAP)]
    for _ in range(2):
        response = send(owner, "post", url(site, "/sitemaps"), {})
        assert response.status_code == 202 and response.json()["reading"]
    assert Job.objects.filter(kind=sitemaps.JOB).count() == 1


def test_a_slow_site_goes_on_another_time(owner, fake, site, web, monkeypatch):
    names = [HOME + f"{n}.xml" for n in range(3)]
    fake.sitemaps[WWW] = [google(name) for name in names]
    web.update({name: paths("a") for name in names})
    monkeypatch.setattr(sitemaps, "READ_SECONDS", -1)
    assert [s["holds"] for s in read(owner, site)["sitemaps"]] == [None] * 3
    monkeypatch.setattr(sitemaps, "READ_SECONDS", 60)
    assert [s["holds"] for s in read(owner, site)["sitemaps"]] == [1] * 3


def test_it_needs_a_property_and_a_role(owner, fake, site, web):
    fake.sitemaps[WWW] = [google(MAP)]
    read(owner, site)
    SiteProperty.objects.all().delete()
    assert send(owner, "post", url(site, "/sitemaps"), {}).status_code == 400
    assert shown(owner, site)["connected"] is False
    Membership.objects.update(role="member")
    assert owner.get(url(site, "/sitemaps")).status_code == 403
    assert send(owner, "post", url(site, "/sitemaps"), {}).status_code == 403


def test_deleting_the_site_takes_them_too(owner, fake, site, web):
    pages(site, "a")
    fake.sitemaps[WWW] = [google(MAP)]
    web[MAP] = paths("a")
    read(owner, site)
    assert SitemapPage.objects.exists()
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert not Sitemap.objects.exists() and not SitemapPage.objects.exists()
    assert not SitemapCheck.objects.exists()


def test_one_that_turns_out_to_be_an_index_starts_again(owner, fake, site, web):
    a, b = pages(site, "a", "b")
    stands(a, True)
    stands(b, True)
    fake.sitemaps[WWW] = [google(MAP)]
    web[MAP] = paths("a", "b")
    read(owner, site)
    fake.sitemaps[WWW] = [google(MAP, isSitemapsIndex=True)]
    [row] = read(owner, site)["sitemaps"]
    # With nothing in it yet, nothing is known of it.
    assert (row["error"], row["read"], row["holds"], row["indexed"]) == ("", None, None, None)
    one = HOME + "one.xml"
    fake.sitemaps[MAP] = [google(one)]
    web[one] = paths("a")
    row = next(r for r in read(owner, site)["sitemaps"] if r["index"])
    assert (row["error"], row["holds"], row["indexed"]) == ("", 1, 1)


def test_a_file_that_breaks_the_reader_holds_up_no_other(owner, fake, site, web):
    assert sitemaps.entry({"path": "http://[bad/sitemap.xml"}) is None
    first = HOME + "a.xml"
    fake.sitemaps[WWW] = [google(first), google(MAP)]
    web[first] = RuntimeError("odd")
    web[MAP] = paths("a")
    rows = {r["address"]: r for r in read(owner, site)["sitemaps"]}
    assert rows[first]["error"] == sitemaps.ODD and rows[MAP]["holds"] == 1


def test_someones_own_check_goes_between_two_files(owner, fake, site, web, monkeypatch):
    [page] = pages(site, "a")
    names = [HOME + f"{n}.xml" for n in range(3)]
    fake.sitemaps[WWW] = [google(name) for name in names]
    web.update({name: paths("a") for name in names})
    seen = []
    real = sitemaps._read

    def reading(row, barred):
        if not seen:
            asked = send(owner, "post", url(site, "/check"), {"pages": [str(page.id)]})
            assert asked.status_code == 202
        seen.append((row.address, len(fake.order)))
        return real(row, barred)

    monkeypatch.setattr(sitemaps, "_read", reading)
    rows = read(owner, site)["sitemaps"]
    # Each file once, the second after the check, and Google listed them once.
    assert seen == [(names[0], 0), (names[1], 1), (names[2], 1)]
    assert [r["holds"] for r in rows] == [1] * 3 and fake.lists == [WWW]


def test_an_index_google_wont_tell_of_leaves_the_rest(owner, fake, site, web):
    one, plain = HOME + "one.xml", HOME + "plain.xml"
    fake.sitemaps[WWW] = [google(MAP, isSitemapsIndex=True), google(plain)]
    fake.sitemaps[MAP] = [google(one)]
    web.update({one: paths("a"), plain: paths("b")})
    read(owner, site)
    fake.on_list = lambda asked: refusal(404) if asked == MAP else None
    found = read(owner, site)
    rows = {r["address"]: r for r in found["sitemaps"]}
    assert found["problem"] == "" and rows.keys() == {MAP, one, plain}
    assert rows[MAP]["error"] == sitemaps.UNTOLD and rows[plain]["error"] == ""


def test_a_page_in_it_at_two_addresses_is_not_missing(owner, fake, site, web):
    [page] = pages(site, "a")
    key, host, path = sitemaps.addresses.page_key(HOME + "old")
    PageUrl.objects.create(
        workspace_id=page.workspace_id, page=page, key=key, host=host, path=path, kind="alias"
    )
    stands(page, True)
    fake.sitemaps[WWW] = [google(MAP)]
    web[MAP] = paths("a", "old", "elsewhere")
    [row] = read(owner, site)["sitemaps"]
    assert (row["holds"], row["indexed"], row["away"]) == (3, 1, 1)
    # One left out of the list since is in the file and not in Pages.
    Page.objects.update(excluded=True)
    assert shown(owner, site)["sitemaps"][0]["away"] == 2


def test_robots_txt_that_cannot_be_read_is_not_a_refusal(owner, fake, site, web):
    fake.sitemaps[WWW] = [google(MAP)]
    web[HOME + "robots.txt"] = httpx.HTTPError("HTTP 503")
    assert "could not be read" in read(owner, site)["sitemaps"][0]["error"]


def test_the_days_copy_keeps_its_own_time(owner, fake, site, web, monkeypatch):
    fake.sitemaps[WWW] = [google(MAP)]
    web[MAP] = paths("a")
    first = read(owner, site)["sitemaps"][0]["read"]
    real = files.read_sitemap
    monkeypatch.setattr(files, "read_sitemap", lambda *a: (*real(*a)[:2], True, False))
    assert read(owner, site)["sitemaps"][0]["read"] == first
