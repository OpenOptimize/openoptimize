"""Overlapping sites reading the same pages at once (issue #302, decision 0059).

Three sites cover nested parts of one host, so most pages belong to two or three of them.
Their reads run together on worker threads against the real database: nothing stands in for
a lock or a transaction. Only the web is a stub, answering after a short random pause so the
threads interleave differently each round. The seed gives each round other pauses, but
thread scheduling still differs, so a failing round can't be replayed from it. Run it many
times to shake races out:

    for n in $(seq 20); do uv run pytest -q -k overlapping || break; done
"""

from __future__ import annotations

import asyncio
import json
import random
import threading
from decimal import Decimal

import httpx
import pytest
from django.db import close_old_connections, connection
from django.db.models import Count, Sum

from briefs import jobs
from briefs.models import Job
from sites import addresses, indexing
from sites.models import Page, PageUrl, Site, SitePage
from usage.models import CostRecord

from .helpers import send
from .test_site_index import HTML, page
from .test_site_pages import XML, find, make_site, site_web, urlset  # noqa: F401 - a fixture
from .test_url_import import PUBLIC, web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

BASE = "https://example.com"


def _page(name: str, head: str = "") -> str:
    return page(
        f"{name.title()} guide | Example",
        f"{name.title()} guide",
        (f"About {name}", f"The {name} guide covers {name} in depth. Each {name} section is short."),
        (f"More on {name}", f"Readers of the {name} guide also ask about {name} prices."),
        links='<a href="/au/guides/g1">G1</a> <a href="/au/a1">A1</a>',
        head=head,
    )


# What each address answers. A 403 is turned away, so it is read through the paid fallback.
PLAIN = {
    "/au/guides/g1": _page("alpha"),
    "/au/guides/g2": _page("bravo"),
    "/au/guides/g3": _page("charlie"),
    "/au/guides/g4": _page("delta"),
    "/au/guides/new": _page("echo"),
    "/au/guides/copy": _page("alpha copy", head=f'<link rel="canonical" href="{BASE}/au/guides/g1">'),
    "/au/guides/v1": _page("kilo", head=f'<link rel="canonical" href="{BASE}/au/guides/v2">'),
    "/au/guides/v2": _page("kilo", head=f'<link rel="canonical" href="{BASE}/au/guides/v2">'),
    "/au/a1": _page("foxtrot"),
    "/au/a2": _page("golf"),
    "/nz/n1": _page("hotel"),
}
PAID = {
    "/au/guides/locked": _page("india"),
    "/au/shut": _page("juliet"),
}
LISTED = [*PLAIN, *PAID, "/au/guides/old", "/au/guides/moved", "/au/gone"]
LISTED.remove("/au/guides/new")  # reached only by the redirect from /au/guides/old
LISTED.remove("/au/guides/v2")  # reached only as /au/guides/v1's canonical

# What each site lists once read: the redirect's page takes its new address, and the copy
# is replaced by the page it names as canonical.
GUIDES = {f"/au/guides/{name}" for name in ("g1", "g2", "g3", "g4", "new", "v2", "locked")}
AU = GUIDES | {"/au/a1", "/au/a2", "/au/shut", "/au/gone"}
WHOLE = AU | {"/nz/n1"}


@pytest.fixture
def overlapping(place, site_web, monkeypatch):  # noqa: F811
    """Three sites, nested: the whole host, its `/au/` section and that section's guides."""
    _, requests, replies = site_web
    monkeypatch.setattr(indexing, "_sleep", lambda _s: None)
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    lock = threading.Lock()

    def shaken(reply):
        async def answer(request):
            # A short random pause, about as long as a page's write, so each round the threads
            # meet at other points. Each thread draws its own, from the round's seed.
            await asyncio.sleep(pauses().random() * 0.004)
            return reply(request)

        return answer

    def plain(path: str):
        return lambda _r: httpx.Response(200, headers=HTML, stream=httpx.ByteStream(PLAIN[path].encode()))

    for path in PLAIN:
        replies[path] = shaken(plain(path))
    for path in PAID:
        replies[path] = shaken(lambda _r: httpx.Response(403))
    replies["/au/guides/old"] = shaken(lambda _r: httpx.Response(301, headers={"location": "/au/guides/new"}))
    # Out of the guides site, into the AU one: an alias of /au/a1 for AU, only marked for guides.
    replies["/au/guides/moved"] = shaken(lambda _r: httpx.Response(301, headers={"location": "/au/a1"}))
    replies["/au/gone"] = shaken(lambda _r: httpx.Response(404))
    paid: list[str] = []

    def scrape(request):
        path = httpx.URL(json.loads(request.content)["url"]).path
        with lock:
            paid.append(path)
        return httpx.Response(
            200, json={"success": True, "data": {"rawHtml": PAID[path], "metadata": {"creditsUsed": 1}}}
        )

    replies["/v2/scrape"] = shaken(scrape)
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset(*LISTED))
    client = place["owner"]
    sitemaps = [f"{BASE}/sitemap.xml"]
    sites = {
        "whole": make_site(client, name="Whole", home=f"{BASE}/", sitemaps=sitemaps, rate=10),
        "au": make_site(client, name="AU", home=f"{BASE}/au/", sitemaps=sitemaps, rate=10),
        "guides": make_site(client, name="Guides", home=f"{BASE}/au/guides/", sitemaps=sitemaps, rate=10),
    }
    for site in sites.values():
        find(client, site)
    return client, sites, paid


_READ_ONE = indexing.read_one
_local = threading.local()
_seed = [0]


def pauses() -> random.Random:
    """This thread's own source of pauses, so a round can be told apart by its seed."""
    if not hasattr(_local, "random"):
        _local.random = random.Random(f"{_seed[0]} {threading.current_thread().name}")
    return _local.random


def read_at_once(client, sites: dict, monkeypatch) -> None:
    """Ask every site to read its pages, then run the reads on one worker thread each, and
    check that the sites were fetching pages at once. Writes are too short to be sure they
    meet in every round; the rounds together, and the test below, cover that."""
    reading = [0, 0]  # now, most at once
    count = threading.Lock()
    real = _READ_ONE

    def counted(*args, **kwargs):
        with count:
            reading[0] += 1
            reading[1] = max(reading[1], reading[0])
        try:
            return real(*args, **kwargs)
        finally:
            with count:
                reading[0] -= 1

    monkeypatch.setattr(indexing, "read_one", counted)
    for site in sites.values():
        response = send(client, "post", f"/api/sites/{site['id']}/read-pages", {})
        assert response.status_code == 202, response.content
    errors: list[BaseException] = []
    start = threading.Barrier(len(sites))

    def worker() -> None:
        try:
            close_old_connections()
            start.wait()
            while jobs.run_next(("index_site",)):
                pass
        except BaseException as e:  # noqa: BLE001 - reported below
            errors.append(e)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, name=f"worker {n}") for n in range(len(sites))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads), "a read never finished"
    assert not errors, errors
    assert reading[1] >= 2, "the sites' reads never overlapped"


def listed(site: dict) -> set[str]:
    ids = SitePage.objects.filter(site_id=site["id"]).values("page_id")
    return {a.removeprefix(BASE) for a in Page.objects.filter(id__in=ids).values_list("address", flat=True)}


def check(sites: dict, paid: list[str], rounds: int) -> None:
    failed = Job.objects.filter(kind="index_site").exclude(status=Job.Status.DONE)
    assert not failed.exists(), list(failed.values("status", "result"))
    for site in Site.objects.all():
        assert site.index_status == Site.FindStatus.DONE, (site.name, site.index_error)

    # Every page a site still covers is on its list, once, and nothing else is. The guides
    # site may still list /au/guides/moved, marked, if it read it before the AU site made it
    # an alias of /au/a1, which it may not read: each site's run changes only its own list, so
    # its next run takes it off, whichever order the runs went in.
    guides = listed(sites["guides"])
    if rounds == 1 and "/au/guides/moved" in guides:
        moved = Page.objects.get(address=f"{BASE}/au/guides/moved")
        assert moved.mark == Page.Mark.REDIRECTED and moved.profile_version is None
        guides.discard("/au/guides/moved")
    assert guides == GUIDES
    assert listed(sites["au"]) == AU
    assert listed(sites["whole"]) == WHOLE
    twice = SitePage.objects.values("site_id", "page_id").annotate(n=Count("id")).filter(n__gt=1)
    assert not twice.exists()
    # Each run counted every page it dealt with once, and dealt with every page it lists.
    for site in Site.objects.all():
        counted = site.index_read + site.index_failed + site.index_excluded
        assert counted == site.index_total, (site.name, counted, site.index_total)
        rows = SitePage.objects.filter(site_id=site.id)
        assert not rows.filter(read_at__lt=site.index_started).exists(), site.name
        assert not rows.filter(read_at__isnull=True).exists(), site.name

    # One row per page, whatever order the sites read it in: a page has one current address,
    # its own, and every address belongs to one page.
    for p in Page.objects.filter(id__in=SitePage.objects.values("page_id")).exclude(
        address=f"{BASE}/au/guides/moved"
    ):
        urls = PageUrl.objects.filter(page=p, kind=PageUrl.Kind.CURRENT)
        current = list(urls.values_list("key", flat=True))
        assert current == [addresses.page_key(p.address)[0]], (p.address, current)
    keys = PageUrl.objects.values("key").annotate(n=Count("id")).filter(n__gt=1)
    assert not keys.exists()
    new = Page.objects.get(address=f"{BASE}/au/guides/new")
    old = PageUrl.objects.filter(page=new, key="example.com/au/guides/old")
    assert old.filter(kind=PageUrl.Kind.REDIRECT).exists()
    g1 = Page.objects.get(address=f"{BASE}/au/guides/g1")
    copied = PageUrl.objects.filter(page=g1, key="example.com/au/guides/copy")
    assert copied.filter(kind=PageUrl.Kind.VARIANT).exists()
    for alias, of in (("copy", "/au/guides/g1"), ("moved", "/au/a1")):
        page_ = Page.objects.get(address=f"{BASE}/au/guides/{alias}")
        assert page_.mark in (Page.Mark.CANONICAL, Page.Mark.REDIRECTED) and page_.profile_version is None
        assert not PageUrl.objects.filter(page=page_).exists(), alias
        assert PageUrl.objects.get(key=f"example.com/au/guides/{alias}").page.address == f"{BASE}{of}"
    assert Page.objects.count() == len(LISTED)
    for path in GUIDES - {"/au/guides/locked"}:
        p = Page.objects.get(address=f"{BASE}{path}")
        assert (p.mark, p.read_via, p.profile_version is not None) == ("", "direct", True), path
    gone = Page.objects.get(address=f"{BASE}/au/gone")
    assert gone.mark == Page.Mark.NOT_OK

    # Each turned-away page is paid for once in the day, whichever site got to it first, and
    # every payment is one cost record, counted once in the runs' totals.
    assert sorted(paid) == sorted(PAID)
    for path in PAID:
        p = Page.objects.get(address=f"{BASE}{path}")
        assert (p.read_via, p.mark) == ("firecrawl", ""), path
    # And every paid-fallback read another site made within the day is one free record: the
    # guides page is listed by three sites, the AU one by two, in each round.
    covering = {"/au/guides/locked": 3, "/au/shut": 2}
    served = sum(covering.values()) * rounds - len(PAID)
    assert CostRecord.objects.filter(job_kind="index_site", cached=True).count() == served
    charged = CostRecord.objects.filter(job_kind="index_site", cached=False)
    assert charged.count() == len(PAID)
    usd = charged.aggregate(total=Sum("usd"))["total"]
    # The runs' totals are their last run's, so only the first round's add up to every charge.
    if rounds == 1:
        assert Site.objects.aggregate(total=Sum("index_cost"))["total"] == usd
    assert usd == Decimal("0.001") * len(PAID)


@pytest.mark.parametrize("seed", range(3))
def test_overlapping_sites_reading_at_once_keep_one_consistent_row_per_page(overlapping, seed, monkeypatch):
    client, sites, paid = overlapping
    _seed[0] = seed
    read_at_once(client, sites, monkeypatch)
    check(sites, paid, 1)
    # Read again together: pages are already known, and nothing is paid for twice in a day.
    read_at_once(client, sites, monkeypatch)
    check(sites, paid, 2)
    assert Site.objects.aggregate(total=Sum("index_cost"))["total"] == 0


def test_overlapping_page_made_an_alias_on_its_last_read_lists_the_page_it_leads_to(
    place,  # noqa: F811
    site_web,  # noqa: F811
    monkeypatch,
):
    """One site reads a page for the last time it may. Before it writes, another site's run
    finds the page now redirects to a page both sites cover, and makes it an alias of that
    page. The first site lists that page in its place rather than neither."""
    _, _, replies = site_web
    monkeypatch.setattr(indexing, "_sleep", lambda _s: None)
    monkeypatch.setattr(indexing, "MAX_READS", 1)
    asked = [0]

    async def moving(_request):
        asked[0] += 1
        if asked[0] == 1:  # the AU site's read
            return httpx.Response(200, headers=HTML, stream=httpx.ByteStream(_page("lima").encode()))
        return httpx.Response(301, headers={"location": "/au/q"})

    replies["/au/p"] = moving
    mike = _page("mike").encode()

    async def q(_request):
        return httpx.Response(200, headers=HTML, stream=httpx.ByteStream(mike))

    replies["/au/q"] = q
    replies["/au-sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/p"))
    replies["/sitemap.xml"] = httpx.Response(200, headers=XML, text=urlset("/au/p", "/au/q"))
    client = place["owner"]
    au = make_site(client, name="AU", home=f"{BASE}/au/", sitemaps=[f"{BASE}/au-sitemap.xml"], rate=10)
    whole = make_site(client, name="Whole", home=f"{BASE}/", sitemaps=[f"{BASE}/sitemap.xml"], rate=10)
    for site in (au, whole):
        find(client, site)
    errors: list[BaseException] = []
    done = []

    def other() -> None:
        try:
            assert send(client, "post", f"/api/sites/{whole['id']}/read-pages", {}).status_code == 202
            while jobs.run_next(("index_site",)):
                pass
        except BaseException as e:  # noqa: BLE001 - reported below
            errors.append(e)
        finally:
            connection.close()

    def whole_reads_meanwhile(execute, sql, params, many, context):
        # The AU site's write has found no other page with this one's address, and is about
        # to lock the page: the whole site's run goes now, start to finish.
        if not done and 'FROM "sites_page"' in sql and "FOR UPDATE" in sql:
            done.append(1)
            meanwhile = threading.Thread(target=other)
            meanwhile.start()
            meanwhile.join(timeout=60)
            assert not meanwhile.is_alive(), "the whole site's read never finished"
        return execute(sql, params, many, context)

    assert send(client, "post", f"/api/sites/{au['id']}/read-pages", {}).status_code == 202

    def first() -> None:
        try:
            with connection.execute_wrapper(whole_reads_meanwhile):
                jobs.run_next(("index_site",))
        except BaseException as e:  # noqa: BLE001 - reported below
            errors.append(e)
        finally:
            connection.close()

    reader = threading.Thread(target=first, name="au")
    reader.start()
    reader.join(timeout=60)
    assert not reader.is_alive(), "the AU site's read never finished"
    assert not errors, errors
    assert done
    alias = PageUrl.objects.get(key="example.com/au/p")
    assert alias.page.address == f"{BASE}/au/q"
    assert listed(whole) == {"/au/q"}
    assert listed(au) == {"/au/q"}
