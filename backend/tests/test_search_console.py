"""Importing Search Console figures for a site: docs/decisions/0071. Every address, query and
number here is made up. Google is a stand-in on httpx's own transport."""

import itertools
import json
from datetime import date, timedelta
from importlib import import_module
from types import SimpleNamespace
from urllib.parse import unquote

import httpx
import pytest
from django.apps import apps
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounts.models import Membership, Workspace
from briefs import jobs
from briefs.models import Job
from googledata import console, figures, google, importing, properties
from googledata.models import (
    PageDay,
    Property,
    PropertyTotal,
    QueryDay,
    SearchAddress,
    SearchDay,
    SearchPart,
    SearchQuery,
    SiteProperty,
    Source,
    WorkspaceConnection,
)
from sites import finding
from sites.models import SiteScope

from .helpers import send
from .test_google_connection import FakeGoogle, connect
from .test_site_pages import make_site

pytestmark = pytest.mark.django_db(transaction=True)

DOMAIN = "sc-domain:example.com"
WWW = "https://www.example.com/"
AU = "https://www.example.com/au/"
D1, D2, D3 = (date.today() - timedelta(days=n) for n in (6, 5, 4))
KINDS = (properties.IMPORT_JOB, properties.REMOVE_JOB)


class FakeConsole(FakeGoogle):
    """Search Console as well: properties, and rows per property and day."""

    def __init__(self) -> None:
        super().__init__()
        self.sites: list[dict] = []
        # site_url -> day -> [(page, query, country, clicks, impressions, position)], then a
        # device and the appearances if they matter.
        self.rows: dict[str, dict[date, list[tuple]]] = {}
        # The same for every other source, by (site_url, type, whether generative AI only).
        self.more: dict[tuple, dict[date, list[tuple]]] = {}
        self.asked: list[tuple[str, dict]] = []
        self.on_query = lambda body: None
        # Google's word for each search, for a property it tells branded ones apart for.
        self.brands: dict[str, str] = {}
        # The last day whose figures are final. Later ones are only for a reader that asks for all.
        self.final_until = date.today()

    def add(self, site_url: str, days: dict, level: str = "siteOwner") -> None:
        self.sites.append({"siteUrl": site_url, "permissionLevel": level})
        self.rows[site_url] = days

    def answer(self, transport, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if not url.startswith(console.BASE):
            return super().answer(transport, request)
        if request.headers["authorization"] != "Bearer ya29.sentinel" or not self.live:
            return httpx.Response(401, json={"error": {"code": 401}})
        if url == console.BASE:
            return httpx.Response(200, json={"siteEntry": self.sites})
        site_url = unquote(url.removeprefix(console.BASE + "/").split("/searchAnalytics")[0])
        body = json.loads(request.content)
        self.asked.append((site_url, body))
        refused = self.on_query(body)
        if refused is not None:
            return refused
        fresh = body["dataState"] == "all"
        hourly = body["dataState"] == "hourly_all"
        assert fresh or hourly or body["dataState"] == "final"
        ai = body.get("scope") == "generativeAi"
        if refuses(body["type"], ai, body):
            return error("invalidParameter", 400)
        web = (body["type"], ai) == ("web", False)
        days = self.rows[site_url] if web else self.more.get((site_url, body["type"], ai), {})
        if not fresh:
            days = {d: rows for d, rows in days.items() if d <= self.final_until}
        dims = body["dimensions"]
        only = [f["expression"] for g in body.get("dimensionFilterGroups", []) for f in g["filters"]]
        assert hourly == ("hour" in dims)
        if hourly:
            days = {d: rows for d, rows in days.items() if d >= properties.google_today() - timedelta(days=9)}
        # An import asks for a day at a time. Only describing a property asks across days.
        described = fresh and dims in (["country"], ["page"])
        assert dims == ["date"] or described or body["startDate"] == body["endDate"]
        totals: dict[tuple, list] = {}
        for day in sorted(days):
            if not body["startDate"] <= day.isoformat() <= body["endDate"]:
                continue
            for page, query, country, clicks, impressions, position, *extra in days[day]:
                device, shown = extra or ("MOBILE", ())
                # A rare query: Google counts it for the page and never names it. It leaves it out
                # as soon as anything is asked for beside the page, or the rows are filtered.
                beside = "query" in dims or only or ("page" in dims and dims != ["page"])
                if (query is None and beside) or not set(only) <= set(shown):
                    continue
                named = {"date": str(day), "page": page, "query": query, "country": country, "device": device}
                named["hour"] = f"{day}T{9 + len(page) % 3:02}:00:00-08:00"
                named["brandedClassification"] = self.brands.get(query or "", "NON_BRANDED")
                if "brandedClassification" in dims and not self.brands:
                    continue
                for appearance in shown if "searchAppearance" in dims else [""]:
                    named["searchAppearance"] = appearance
                    total = totals.setdefault(tuple(named[d] for d in dims), [0, 0, 0.0])
                    total[0] += clicks
                    total[1] += impressions
                    total[2] += position * impressions
            if dims == ["date"] and not days[day]:
                totals[(str(day),)] = [1, 1, 1.0]
        placed = body["type"] not in ("discover", "googleNews") and not ai
        rows = [
            {
                "keys": list(k),
                "clicks": c,
                "impressions": i,
                "ctr": 0,
                **({"position": p / i} if placed else {}),
            }
            for k, (c, i, p) in totals.items()
        ]
        start = body["startRow"]
        found = rows[start : start + body["rowLimit"]]
        said: dict = {"rows": found} if found else {}
        # Google names it only by date, and only when the range has such a day.
        if fresh and dims == ["date"] and any(d > self.final_until + timedelta(days=1) for d in days):
            said["metadata"] = {"first_incomplete_date": str(self.final_until + timedelta(days=2))}
        return httpx.Response(200, json=said)


def refuses(type_: str, ai: bool, body: dict) -> bool:
    """What Google's pages say it won't answer, and what its own reports don't show."""
    dims = set(body["dimensions"])
    filtered = {f["dimension"] for g in body.get("dimensionFilterGroups", []) for f in g["filters"]}
    apart = type_ in ("discover", "googleNews")
    return (
        (ai and type_ not in ("web", "webMultimodal", "discover"))
        or (ai and body["startDate"] < "2026-05-18")
        or ("searchAppearance" in dims and len(dims) > 1)
        or (body.get("aggregationType") == "byProperty" and (apart or "page" in dims | filtered))
        or ("query" in dims and (apart or ai))
        or ("device" in dims and type_ == "discover")
    )


@pytest.fixture
def fake(monkeypatch, settings) -> FakeConsole:
    settings.GOOGLE_CLIENT_ID = "client-id.apps.googleusercontent.com"
    settings.GOOGLE_CLIENT_SECRET = "client-secret-sentinel-0123456789"
    settings.CSRF_TRUSTED_ORIGINS = []
    found = FakeConsole()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda t, r: found.answer(t, r))
    monkeypatch.setattr(console.time, "sleep", lambda s: None)
    return found


def site_for(client, home: str = WWW, **extra) -> str:
    return make_site(client, home=home, **extra)["id"]


def path(site: str, tail: str = "") -> str:
    return f"/api/sites/{site}/search-console{tail}"


def use(client, site: str, *site_urls: str, status: int = 200) -> dict:
    wanted = [{"site_url": s} for s in site_urls]
    shown = client.get(path(site)).json()["properties"]
    seen = [p["id"] for p in shown]
    response = send(client, "put", path(site), {"properties": wanted, "seen": seen})
    assert response.status_code == status, response.content
    return response.json()


def erase(client) -> None:
    """Delete what is kept for the one property no site uses, as someone who typed its name."""
    [row] = client.get("/api/search-console/kept").json()
    said = {k: row[k] for k in ("name", "days", "first", "last", "parts")}
    assert send(client, "post", f"/api/search-console/kept/{row['id']}/delete", said).status_code == 200


def work() -> None:
    while jobs.run_next(KINDS):
        pass


def fetch(client, site: str, months: int = 1) -> dict:
    assert send(client, "post", path(site, "/import"), {"months": months}).status_code == 200
    work()
    return client.get(path(site)).json()


def total(site: str, rows=figures.page_days) -> tuple[int, int]:
    found = rows(Workspace.objects.earliest("created"), site).aggregate(c=Sum("clicks"), i=Sum("impressions"))
    return found["c"] or 0, found["i"] or 0


def error(reason: str, status: int = 403) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": status, "errors": [{"reason": reason}]}})


def as_before(clicks: int, impressions: int, **which) -> None:
    """Days as they were when pages were asked for by country."""
    PageDay.objects.filter(**which).update(country="aus", clicks=clicks, impressions=impressions)
    SearchDay.objects.filter(**which).update(by_page=False)


def test_an_import_stores_each_page_and_query_with_the_address_as_google_gave_it(owner, fake):
    connect(owner, fake)
    raw = "https://www.example.com/Gutters/?utm=x#part"
    fake.add(
        WWW,
        {
            D1: [(raw, "gutter guard", "aus", 3, 40, 4.0), (raw, None, "aus", 1, 60, 9.0)],
            D3: [(raw, "a\x00b", "nzl", 0, 5, 2.0)],
        },
    )
    site = site_for(owner)
    use(owner, site, WWW)
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["days"], row["days_total"], row["days_done"]) == ("done", 2, 2, 2)
    assert (row["first"], row["last"], row["final_until"]) == (str(D1), str(D3), str(D3))
    assert row["imported_at"] and row["capped"] == 0
    assert SearchAddress.objects.get().address == raw
    page = PageDay.objects.get(day=D1)
    # The page's own total holds the query Google wouldn't name.
    assert (page.clicks, page.impressions, page.position) == (4, 100, 7.0)
    assert (page.country, page.address.host) == ("", "www.example.com")
    assert set(SearchQuery.objects.values_list("query", flat=True)) == {"gutter guard", "ab"}
    assert QueryDay.objects.get(day=D1).clicks == 3
    # The quiet day between was never asked for.
    assert str(D2) not in {b["startDate"] for _s, b in fake.asked}


def test_importing_again_asks_only_for_days_not_held(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 1, 2, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    fake.asked.clear()
    fake.rows[WWW][D2] = [(WWW, "a", "aus", 1, 2, 1.0)]
    fetch(owner, site)
    assert {b["startDate"] for _s, b in fake.asked if b["dimensions"] != ["date"]} == {str(D2)}
    assert total(site) == (2, 4)


def test_importing_without_a_range_keeps_how_far_back_each_property_goes(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 1, 2, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)

    def asked() -> str:
        assert send(owner, "post", path(site, "/import"), {}).status_code == 200
        return Job.objects.filter(kind=properties.IMPORT_JOB).latest("created").payload["since"]

    today = properties.google_today()
    assert asked() == str(properties.first_day(today, properties.MONTHS_MAX))
    Property.objects.update(status="stopped", since=properties.first_day(today, 3))
    assert asked() == str(properties.first_day(today, 3))


def test_a_page_found_only_by_rare_searches_is_counted(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 0, 50, 1.0), (f"{WWW}rare", None, "nzl", 7, 90, 3.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    row = fetch(owner, site)["properties"][0]
    assert total(site) == (7, 140) and (row["partial"], row["short"]) == (0, 0)
    assert total(site, figures.query_days) == (0, 50)


def test_a_day_imported_by_country_is_read_again_and_replaced(owner, fake):
    connect(owner, fake)
    rows = [(WWW, "a", "aus", 1, 20, 1.0), (f"{WWW}rare", None, "aus", 5, 80, 1.0)]
    fake.add(WWW, {d: rows for d in (D1, D2, D3)})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    # As it was before: short of a page. Google has dropped one of the two since.
    SearchDay.objects.filter(day__in=[D1, D2]).update(by_page=False)
    old = PageDay.objects.filter(day__in=[D1, D2])
    old.filter(address__address=WWW).update(country="aus")
    old.filter(country="").delete()
    del fake.rows[WWW][D1]
    ws = Workspace.objects.get()

    def partial(first, last) -> bool:
        return figures.site_figures(ws, site, Source.WEB, figures.By.NOTHING, first, last).partial

    # So the site is counted by page, and not by the property's own totals.
    PropertyTotal.objects.all().delete()
    SearchPart.objects.filter(kind="total").delete()
    assert total(site) == (8, 140) and partial(D1, D3) and not partial(D3, D3)
    assert owner.get(path(site)).json()["properties"][0]["partial"] == 2
    fake.asked.clear()
    row = fetch(owner, site)["properties"][0]
    web = [b for _s, b in fake.asked if b["dimensions"] == ["page", "query", "country"]]
    assert [b["startDate"] for b in web] == [str(D2)]
    # The dropped day keeps what there is of it, and is still said to be part.
    assert (row["status"], row["days"], row["partial"]) == ("done", 3, 1)
    assert total(site) == (13, 220) and total(site, figures.query_days) == (3, 60)
    assert SearchDay.objects.count() == 3
    fake.asked.clear()
    fetch(owner, site)
    assert not [b for _s, b in fake.asked if b["dimensions"] == ["page", "query", "country"]]


@pytest.mark.parametrize("source", [Source.WEB, Source.IMAGE])
@pytest.mark.parametrize(
    ("given", "said"),
    [((100, 1000), False), ((95, 950), False), ((100, 1300), False), ((89, 1000), True), ((100, 800), True)],
)
def test_pages_that_fall_well_short_of_googles_own_total_are_said(owner, fake, caplog, source, given, said):
    connect(owner, fake)
    rows = {D1: [(WWW, "a", "aus", 100, 1000, 1.0)]}
    fake.add(WWW, rows if source == Source.WEB else {})
    if source == Source.IMAGE:
        fake.more[(WWW, "image", False)] = rows
    site = site_for(owner)
    use(owner, site, WWW)
    clicks, impressions = given
    page = {"keys": [WWW], "clicks": clicks, "impressions": impressions, "position": 1.0}
    fake.on_query = lambda b: (
        httpx.Response(200, json={"rows": [page]} if not b["startRow"] else {})
        if b["dimensions"] == ["page"] and b["type"] == source and b["dataState"] == "final"
        else None
    )
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "done"
    short = {(p["source"], p["kind"]) for p in row["parts"] if p["short"]}
    if source == Source.WEB:
        assert (row["short"], short) == (int(said), set())
    else:
        assert (row["short"], short) == (0, {("image", "page-total")} if said else set())
    logged = [r.getMessage() for r in caplog.records if r.name == "googledata.importing"]
    assert bool(logged) is said and "example.com" not in "".join(logged)


def test_a_day_google_cuts_short_is_said_to_be_that_and_not_wrong(owner, fake, monkeypatch):
    monkeypatch.setattr(console, "PAGE_ROWS", 2)
    monkeypatch.setattr(console, "DAY_ROWS", 2)
    connect(owner, fake)
    fake.add(WWW, {D1: [(f"{WWW}{n}", "a", "aus", 20, 200, 1.0) for n in range(5)]})
    site = site_for(owner)
    use(owner, site, WWW)
    row = fetch(owner, site)["properties"][0]
    assert (row["capped"], row["short"]) == (1, 0)


def test_days_imported_whole_by_an_older_release_are_not_read_again(owner, fake):
    """1.6.0 has no column for it: a day asked for by page alone has no country."""
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 1, 2, 1.0)] for d in (D1, D2)})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    SearchDay.objects.update(by_page=False)
    PageDay.objects.filter(day=D2).update(country="aus")
    import_module("googledata.migrations.0007_pages_asked_for_alone").mark(apps, None)
    assert dict(SearchDay.objects.values_list("day", "by_page")) == {D1: True, D2: False}


@pytest.mark.parametrize("thin", [False, True])
def test_an_answer_with_less_than_is_held_never_replaces_it(owner, fake, thin):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 40, 400, 1.0), (WWW, None, "aus", 60, 600, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    as_before(day=D1, clicks=40, impressions=400)

    def answer(body: dict) -> httpx.Response | None:
        if "page" not in body["dimensions"]:
            return None
        keys = [WWW, "a", "aus"][: len(body["dimensions"])]
        row = {"keys": keys, "clicks": 1, "impressions": 9, "position": 1.0}
        return httpx.Response(200, json={"rows": [row]} if thin and not body["startRow"] else {})

    fake.on_query = answer
    assert fetch(owner, site)["properties"][0]["status"] == "done"
    assert total(site) == total(site, figures.query_days) == (40, 400)
    fake.on_query = lambda b: None
    fetch(owner, site)
    assert total(site) == (100, 1000) and total(site, figures.query_days) == (40, 400)


def test_a_day_google_drops_while_it_is_read_again_keeps_what_there_was(owner, fake):
    connect(owner, fake)
    old = properties.first_day(properties.google_today(), 16)
    fake.add(WWW, {old: [(WWW, "a", "aus", 40, 400, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, months=16)
    as_before(day=old, clicks=30, impressions=300)

    def drop(body: dict) -> httpx.Response | None:
        if "page" not in body["dimensions"]:
            return None
        # Part of it, though no less than there was.
        fake.rows[WWW].pop(old, None)
        row = {"keys": [WWW, "a", "aus"][: len(body["dimensions"])], "clicks": 35, "impressions": 350}
        return httpx.Response(200, json={} if body["startRow"] else {"rows": [{**row, "position": 1.0}]})

    fake.on_query = drop
    assert fetch(owner, site, months=16)["properties"][0]["status"] == "done"
    assert total(site) == (30, 300) and total(site, figures.query_days) == (40, 400)


def test_fewer_searches_do_not_hold_back_a_days_pages(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 40, 400, 1.0), (WWW, None, "aus", 60, 600, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    as_before(day=D1, clicks=40, impressions=400)

    def fewer(body: dict) -> httpx.Response | None:
        if body["dimensions"] != ["page", "query", "country"]:
            return None
        row = {"keys": [WWW, "a", "aus"], "clicks": 5, "impressions": 50, "position": 1.0}
        return httpx.Response(200, json={} if body["startRow"] else {"rows": [row]})

    fake.on_query = fewer
    fetch(owner, site)
    assert total(site) == (100, 1000) and total(site, figures.query_days) == (40, 400)


def test_a_day_that_is_kept_is_asked_for_once_in_an_import_of_many_jobs(owner, fake, monkeypatch):
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 40, 400, 1.0)] for d in (D1, D2, D3)})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    as_before(clicks=40, impressions=400)
    fake.on_query = lambda b: httpx.Response(200, json={}) if "page" in b["dimensions"] else None
    fake.asked.clear()
    # A second passes at each look at the clock, so every job reads one day.
    clock = SimpleNamespace(monotonic=itertools.count().__next__, sleep=lambda _seconds: None)
    monkeypatch.setattr(importing, "time", clock)
    monkeypatch.setattr(importing, "SLICE_SECONDS", 1)
    assert fetch(owner, site)["properties"][0]["status"] == "done"
    alone = [b for _s, b in fake.asked if b["dimensions"] == ["page"] and b["dataState"] == "final"]
    assert len([b for b in alone if b.get("type", "web") == "web"]) == 3
    assert total(site) == (120, 1200)


def test_an_import_queued_by_an_older_version_carries_on(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 1, 20, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    send(owner, "post", path(site, "/import"), {"months": 1})
    job = Job.objects.get(kind=properties.IMPORT_JOB)
    # What 1.6.0 wrote.
    job.payload = {k: job.payload[k] for k in ("property_id", "run", "since", "requested_by")}
    job.save()
    work()
    assert Property.objects.get().status == "done" and total(site) == (1, 20)


def test_a_whole_day_of_a_broader_property_beats_part_of_one(owner, fake):
    connect(owner, fake)
    rows = {d: [(WWW, "a", "aus", 1, 20, 1.0), (WWW, None, "aus", 9, 80, 1.0)] for d in (D1, D2)}
    fake.add(WWW, rows)
    fake.add(DOMAIN, rows)
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site)
    assert total(site) == (20, 200)
    narrow = Property.objects.get(site_url=WWW)
    as_before(property=narrow, clicks=1, impressions=20)
    assert total(site) == (20, 200)
    held = {p.id: [D1, D2] for p in Property.objects.all()}
    ws = Workspace.objects.get()
    assert figures.workspace_days(PageDay, ws, held).aggregate(c=Sum("clicks"))["c"] == 20
    # A snapshot without the broader one's day has only the part.
    held[Property.objects.get(site_url=DOMAIN).id] = [D1]
    assert figures.workspace_days(PageDay, ws, held).aggregate(c=Sum("clicks"))["c"] == 11
    # Part of it is still better than none.
    as_before(day=D2, clicks=1, impressions=20)
    assert total(site) == (11, 120)


def test_a_day_that_comes_far_short_is_asked_for_a_few_times(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 100, 1000, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    page = {"keys": [WWW], "clicks": 1, "impressions": 10, "position": 1.0}

    def alone(body: dict) -> bool:
        return body["dimensions"] == ["page"] and body["dataState"] == "final"

    fake.on_query = lambda b: (
        httpx.Response(200, json={"rows": [page]} if not b["startRow"] else {}) if alone(b) else None
    )
    asked = []
    for _ in range(importing.SHORT_TRIES + 1):
        fake.asked.clear()
        assert fetch(owner, site)["properties"][0]["short"] == 1
        asked.append(any(alone(b) for _s, b in fake.asked))
    assert asked == [True] * importing.SHORT_TRIES + [False]
    ws = Workspace.objects.get()
    PropertyTotal.objects.all().delete()  # So the site is counted by page.
    SearchPart.objects.filter(kind="total").delete()
    assert figures.site_figures(ws, site, Source.WEB, figures.By.NOTHING, D1, D3).partial
    SearchDay.objects.update(short=1)
    fake.on_query = lambda b: None
    assert fetch(owner, site)["properties"][0]["short"] == 0 and total(site) == (100, 1000)


def test_tries_at_an_old_day_do_not_count_once_its_pages_are_asked_for_alone(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 100, 1000, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    as_before(day=D1, clicks=5, impressions=50)
    SearchDay.objects.update(short=importing.SHORT_TRIES)

    def some(body: dict) -> httpx.Response | None:
        if body["dimensions"] != ["page"] or body["dataState"] != "final":
            return None
        row = {"keys": [WWW], "clicks": 20, "impressions": 200, "position": 1.0}
        return httpx.Response(200, json={} if body["startRow"] else {"rows": [row]})

    fake.on_query = some
    assert fetch(owner, site)["properties"][0]["short"] == 1
    assert SearchDay.objects.get().short == 1 and total(site) == (20, 200)


def test_a_source_whose_pages_are_not_in_yet_is_partial(owner, fake):
    connect(owner, fake)
    fake.add(DOMAIN, {})
    fake.more[(DOMAIN, "image", False)] = {D1: [(WWW, "a", "aus", 1, 2, 1.0)]}
    site = site_for(owner)
    use(owner, site, DOMAIN)
    fetch(owner, site)

    def partial() -> bool:
        ws = Workspace.objects.get()
        return figures.site_figures(ws, site, Source.IMAGE, figures.By.NOTHING, D1, D3).partial

    assert not partial()
    SearchPart.objects.filter(kind="page-total").delete()
    assert partial()


def test_rows_are_paged_and_a_repeat_is_kept_once(owner, fake, monkeypatch):
    monkeypatch.setattr(console, "PAGE_ROWS", 2)
    monkeypatch.setattr(console, "DAY_ROWS", 4)
    connect(owner, fake)
    fake.add(WWW, {D1: [(f"{WWW}{n}", "a", "aus", 1, 2, 1.0) for n in range(3)]})
    site = site_for(owner)
    use(owner, site, WWW)
    assert fetch(owner, site)["properties"][0]["capped"] == 0
    assert PageDay.objects.count() == 3


def test_a_row_pushed_off_both_pages_is_found_by_reading_the_day_again(monkeypatch):
    monkeypatch.setattr(console, "PAGE_ROWS", 2)
    monkeypatch.setattr(console, "DAY_ROWS", 40)

    def row(n: int) -> dict:
        return {"keys": [f"{WWW}{n}", "aus"], "clicks": 1, "impressions": 2, "position": 1.0}

    def read(*pages) -> tuple[int, bool]:
        left = iter(pages)
        monkeypatch.setattr(console, "_ask", lambda *a: {"rows": next(left)})
        rows, short = console.day_rows("t", WWW, D1, ["page", "country"], lambda: None)
        assert next(left, None) is None
        return len(rows), short

    # Rows 1 and 2 swapped places between the two pages, so 2 was on neither.
    assert read([row(0), row(1)], [row(1)], [row(0), row(1)], [row(2)]) == (3, False)
    # It never came: the day says it is short.
    assert read(*[[row(0), row(1)], [row(1)]] * console.DAY_READS) == (2, True)


def test_a_day_google_cuts_short_is_marked(owner, fake, monkeypatch):
    monkeypatch.setattr(console, "PAGE_ROWS", 2)
    monkeypatch.setattr(console, "DAY_ROWS", 4)
    connect(owner, fake)
    fake.add(WWW, {D1: [(f"{WWW}{n}", "a", "aus", 1, 2, 1.0) for n in range(4)]})
    site = site_for(owner)
    use(owner, site, WWW)
    assert fetch(owner, site)["properties"][0]["capped"] == 1


def test_a_domain_property_counts_only_what_the_site_covers(owner, fake):
    connect(owner, fake)
    pages = {
        f"{AU}": 1,
        f"{AU}gutters": 2,
        "https://www.example.com/australia": 10,
        "https://www.example.com/au/careers/job": 20,
        "https://shop.example.com/au/": 40,
        "not an address": 80,
    }
    fake.add(DOMAIN, {D1: [(p, "a", "aus", c, c, 1.0) for p, c in pages.items()]})
    scopes = [
        {"host": "www.example.com", "path": "/au/", "kind": "include"},
        {"host": "www.example.com", "path": "/au/careers/", "kind": "exclude"},
    ]
    au = site_for(owner, AU, scopes=scopes)
    shop = site_for(owner, "https://shop.example.com/", name="Shop")
    use(owner, au, DOMAIN)
    use(owner, shop, DOMAIN)
    assert Property.objects.count() == 1
    fetch(owner, au)
    # One import feeds both, and every row is kept, whichever site it is for.
    assert PageDay.objects.count() == 6
    assert total(au) == (3, 3) and total(au, figures.query_days) == (3, 3)
    assert total(shop) == (40, 40)


def test_overlapping_properties_are_never_counted_twice(owner, fake):
    connect(owner, fake)
    row = (f"{AU}gutters", "a", "aus", 5, 50, 1.0)
    other = ("https://www.example.com/blog", "b", "aus", 1, 10, 1.0)
    fake.add(DOMAIN, {D1: [row, other], D2: [row, other]})
    fake.add(WWW, {D1: [row, other], D2: [row, other]})
    fake.add(AU, {D2: [row]})
    site = site_for(owner)
    use(owner, site, DOMAIN)
    assert fetch(owner, site)["properties"][0]["days"] == 2
    assert total(site) == (12, 120)
    use(owner, site, DOMAIN, WWW, AU)
    fetch(owner, site)
    assert PageDay.objects.count() == 9
    assert total(site) == (12, 120)
    assert total(site, figures.query_days) == (12, 120)
    # The narrowest has only one of the days: the next fills in the other.
    by = figures.page_days(Workspace.objects.get(), site).filter(address__address=row[0])
    assert dict(by.values_list("day", "property__site_url")) == {D1: WWW, D2: AU}


def test_stopping_keeps_finished_days_and_importing_again_carries_on(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 1, 2, 1.0)] for d in (D1, D2, D3)})
    site = site_for(owner)
    use(owner, site, WWW)

    def halt(body):
        if body["startDate"] == str(D2) and "query" in body["dimensions"]:
            fake.on_query = lambda b: None
            stopped = send(owner, "post", path(site, "/stop"), {})
            assert stopped.json()["properties"][0]["status"] == "stopped"

    fake.on_query = halt
    row = fetch(owner, site)["properties"][0]
    # Newest first, and the day under way when it stopped left nothing.
    assert (row["status"], row["days"], row["first"]) == ("stopped", 1, str(D3))
    assert not PageDay.objects.filter(day=D2).exists()
    assert fetch(owner, site)["properties"][0]["days"] == 3
    assert total(site) == (3, 6)


def test_a_full_quota_waits_and_carries_on(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 1, 2, 1.0)] for d in (D1, D2)})
    site = site_for(owner)
    use(owner, site, WWW)
    fake.on_query = lambda b: error("quotaExceeded") if b["startDate"] == str(D1) else None
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["days"], row["error"]) == ("waiting", 1, "")
    waiting = Job.objects.get(kind=properties.IMPORT_JOB, status="queued")
    first = waiting.run_after - timezone.now()
    assert timedelta(minutes=14) < first <= timedelta(minutes=15)
    # Still no room: a longer pause, in a new job, and as often as it takes.
    for _ in range(7):
        Job.objects.filter(status="queued").update(run_after=timezone.now())
        work()
    waiting = Job.objects.get(kind=properties.IMPORT_JOB, status="queued")
    assert timedelta(hours=3) < waiting.run_after - timezone.now() <= timedelta(hours=4)
    fake.on_query = lambda b: None
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    row = owner.get(path(site)).json()["properties"][0]
    assert (row["status"], row["days"], row["days_done"], row["days_total"]) == ("done", 2, 2, 2)
    assert row["waiting_until"] is None


@pytest.mark.parametrize(
    "answer",
    [error("rateLimitExceeded", 429), error("userRateLimitExceeded"), httpx.Response(429, text="slow")],
)
def test_every_kind_of_quota_answer_is_a_pause(owner, fake, answer):
    connect(owner, fake)
    fake.add(WWW, {D1: []})
    site = site_for(owner)
    use(owner, site, WWW)
    fake.on_query = lambda b: answer
    assert fetch(owner, site)["properties"][0]["status"] == "waiting"


def test_quota_pauses_never_use_up_the_tries_for_no_answer(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 1, 2, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fake.on_query = lambda b: error("quotaExceeded")
    fetch(owner, site)
    for _ in range(importing.UNREACHABLE_MAX):
        Job.objects.filter(status="queued").update(run_after=timezone.now())
        work()
    fake.on_query = lambda b: httpx.Response(503)
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    assert owner.get(path(site)).json()["properties"][0]["status"] == "waiting"


def test_an_import_that_runs_past_midnight_still_covers_the_range_asked_for(owner, fake, monkeypatch):
    connect(owner, fake)
    today = date.today()
    first = properties.first_day(today, 1)
    fake.add(WWW, {first: [(WWW, "a", "aus", 1, 2, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    monkeypatch.setattr(properties, "google_today", lambda: today)
    assert send(owner, "post", path(site, "/import"), {"months": 1}).status_code == 200
    monkeypatch.setattr(importing, "google_today", lambda: today + timedelta(days=1))
    work()
    assert SearchDay.objects.get().day == first


def test_no_answer_is_tried_again_and_then_given_up(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: []})
    site = site_for(owner)
    use(owner, site, WWW)
    fake.on_query = lambda b: httpx.Response(503)
    fetch(owner, site)
    for _ in range(importing.UNREACHABLE_MAX):
        Job.objects.filter(status="queued").update(run_after=timezone.now())
        work()
    row = owner.get(path(site)).json()["properties"][0]
    assert (row["status"], row["error"]) == ("failed", importing.UNREACHABLE)


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (error("forbidden"), importing.NO_ACCESS),
        (error("accessNotConfigured"), importing.API_OFF),
        (error("invalidParameter", 400), importing.REFUSED),
        (httpx.Response(401, json={}), importing.WITHDRAWN),
    ],
)
def test_what_a_person_has_to_fix_is_said_plainly(owner, fake, answer, said):
    connect(owner, fake)
    fake.add(WWW, {D1: []})
    site = site_for(owner)
    use(owner, site, WWW)
    fake.on_query = lambda b: answer
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["error"]) == ("failed", said)


def test_a_withdrawn_or_disconnected_account_stops_the_import_and_keeps_the_figures(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 1, 2, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    fake.live.clear()
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["error"]) == ("failed", importing.WITHDRAWN)
    assert owner.get("/api/google").json()["accounts"][0]["problem"] == "reconnect"
    WorkspaceConnection.objects.all().delete()
    now = fetch(owner, site)
    assert now["connected"] is False and now["properties"][0]["error"] == importing.NOT_CONNECTED
    assert total(site) == (1, 2)


def test_disconnecting_stops_an_import_under_way(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 1, 2, 1.0)] for d in (D1, D2)})
    site = site_for(owner)
    use(owner, site, WWW)
    fake.on_query = lambda b: (
        WorkspaceConnection.objects.all().delete() and None if b["startDate"] == str(D2) else None
    )
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["error"], row["days"]) == ("failed", importing.NOT_CONNECTED, 0)


def test_a_long_import_goes_to_the_back_of_the_queue(owner, fake, monkeypatch):
    monkeypatch.setattr(importing, "SLICE_SECONDS", -1)
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 1, 2, 1.0)] for d in (D1, D2)})
    site = site_for(owner)
    use(owner, site, WWW)
    assert send(owner, "post", path(site, "/import"), {"months": 1}).status_code == 200
    assert jobs.run_next(KINDS)
    assert Job.objects.filter(kind=properties.IMPORT_JOB).count() == 2
    monkeypatch.setattr(importing, "SLICE_SECONDS", 600)
    work()
    assert owner.get(path(site)).json()["properties"][0]["days"] == 2


def test_imports_never_take_a_brief_builders_thread():
    assert set(KINDS) <= set(jobs.LONG_KINDS)


def test_someone_demoted_while_it_waited_imports_nothing(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 1, 2, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    assert send(owner, "post", path(site, "/import"), {"months": 1}).status_code == 200
    Membership.objects.update(role="member")
    work()
    assert Property.objects.get().error == importing.NOT_ALLOWED and not PageDay.objects.exists()
    for method, tail, body in (
        ("get", "", None),
        ("get", "/available", None),
        ("put", "", {"properties": [], "seen": []}),
        ("post", "/import", {"months": 1}),
        ("post", "/stop", {}),
    ):
        assert send(owner, method, path(site, tail), body).status_code == 403


def test_someone_demoted_part_way_imports_no_more(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 1, 2, 1.0)] for d in (D1, D2)})
    site = site_for(owner)
    use(owner, site, WWW)

    def demote(body: dict) -> None:
        if body["startDate"] == str(D1):
            Membership.objects.update(role="member")

    fake.on_query = demote
    assert send(owner, "post", path(site, "/import"), {"months": 1}).status_code == 200
    work()
    assert Property.objects.get().error == importing.NOT_ALLOWED
    # The day finished before is kept.
    assert list(SearchDay.objects.values_list("day", flat=True)) == [D2]


def test_a_disconnect_part_way_through_a_day_leaves_that_day_out(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 1, 2, 1.0)] for d in (D1, D2)})
    site = site_for(owner)
    use(owner, site, WWW)

    def disconnect(body: dict) -> None:
        # Google's own token still works: only the connection here has gone.
        if body["startDate"] == str(D1) and "query" in body["dimensions"]:
            WorkspaceConnection.objects.all().delete()

    fake.on_query = disconnect
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["error"]) == ("failed", importing.NOT_CONNECTED)
    assert list(SearchDay.objects.values_list("day", flat=True)) == [D2]


def test_a_site_of_one_path_holds_that_path_with_a_query(owner, fake):
    connect(owner, fake)
    at = "https://www.example.com/au"
    clicks = {at: 1, f"{at}?ref=partner": 2, f"{at}/x": 4, "https://www.example.com/aut?x=1": 8}
    fake.add(WWW, {D1: [(address, "a", "aus", n, n, 1.0) for address, n in clicks.items()]})
    site = site_for(owner, home=at, scopes=[{"host": "www.example.com", "path": "/au", "kind": "include"}])
    use(owner, site, WWW)
    fetch(owner, site)
    assert total(site) == (7, 7)
    rules = finding.Rules(list(SiteScope.objects.filter(site_id=site)), [], [], {})
    for address in clicks:
        found = SearchAddress.objects.get(address=address)
        assert rules.in_scope(found.host, found.path) is (clicks[address] != 8), address


def test_a_stale_choice_never_drops_a_property_someone_else_chose(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {})
    fake.add(DOMAIN, {})
    site = site_for(owner)
    use(owner, site, WWW)
    first = str(Property.objects.get().id)
    use(owner, site, WWW, DOMAIN)
    mine = [{"site_url": WWW}]
    stale = send(owner, "put", path(site), {"properties": mine, "seen": [first]})
    assert stale.status_code == 409 and SiteProperty.objects.count() == 2
    assert not Job.objects.filter(kind=properties.REMOVE_JOB).exists()
    # Deleted and added again, it is not the one they saw.
    use(owner, site)
    work()
    use(owner, site, WWW)
    assert send(owner, "put", path(site), {"properties": [], "seen": [first]}).status_code == 409


def test_a_property_another_account_took_over_meanwhile_can_still_be_taken_off(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {})
    site = site_for(owner)
    use(owner, site, WWW)
    seen = [str(Property.objects.get().id)]
    Property.objects.update(level="organisation")
    assert send(owner, "put", path(site), {"properties": [], "seen": seen}).status_code == 200
    assert not SiteProperty.objects.exists()


def test_google_is_not_asked_again_once_the_import_may_not_go_on(monkeypatch):
    asked = []
    monkeypatch.setattr(console.time, "sleep", lambda s: None)
    monkeypatch.setattr(
        console.httpx.Client, "request", lambda self, *a, **k: asked.append(1) or httpx.Response(503)
    )

    def gone() -> None:
        raise RuntimeError("stopped")

    with pytest.raises(RuntimeError):
        console.days("t", WWW, D1, D2, gone)
    assert len(asked) == 1


def test_a_connection_replaced_while_google_was_asked_is_asked_again(owner, fake, monkeypatch):
    connect(owner, fake)
    fake.add(WWW, {})
    site = site_for(owner)
    asked = console.properties

    def then_replaced(token: str):
        found = asked(token)
        connect(owner, fake)
        return found

    monkeypatch.setattr(console, "properties", then_replaced)
    use(owner, site, WWW, status=409)
    assert not SiteProperty.objects.exists()


def test_a_property_dropped_while_it_was_chosen_again_is_checked_with_google(owner, fake, monkeypatch):
    connect(owner, fake)
    fake.add(WWW, {})
    site = site_for(owner)
    of_site = properties.of_site

    def then_dropped(workspace, site_id):
        found = of_site(workspace, site_id)
        # Between the first look and the write, someone else takes it off the site.
        if not transaction.get_connection().in_atomic_block:
            with transaction.atomic():
                SiteProperty.objects.all().delete()
        return found

    mine = [{"site_url": WWW}]
    for drop in (False, True):
        use(owner, site, WWW)
        seen = [] if drop else [str(Property.objects.get().id)]
        with monkeypatch.context() as patched:
            patched.setattr(properties, "of_site", then_dropped)
            answer = send(owner, "put", path(site), {"properties": mine, "seen": seen})
        assert answer.status_code == 409, seen


def test_a_removal_that_fails_is_tried_again_and_works_in_parts(owner, fake, monkeypatch):
    connect(owner, fake)
    fake.add(WWW, {D1: [(f"{WWW}{n}", str(n), "aus", 1, 2, 1.0) for n in range(5)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    use(owner, site)
    erase(owner)
    monkeypatch.setattr(importing, "REMOVE_BATCH", 2)
    some = importing._delete_some

    def broken(*args):
        raise RuntimeError("made up")

    monkeypatch.setattr(importing, "_delete_some", broken)
    work()
    waiting = Job.objects.get(kind=properties.REMOVE_JOB, status="queued")
    assert waiting.run_after > timezone.now() + timedelta(minutes=50) and Property.objects.exists()
    monkeypatch.setattr(importing, "_delete_some", some)
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    for model in (Property, SearchAddress, SearchQuery):
        assert not model.objects.exists(), model


def test_a_figure_pointing_at_another_workspaces_address_is_never_read(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 1, 2, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    mine = Workspace.objects.get()
    other = Workspace.objects.create(name="Other", organisation=mine.organisation)
    SearchQuery.objects.update(workspace=other)
    assert total(site, figures.query_days) == (0, 0) and total(site) == (1, 2)
    SearchAddress.objects.update(workspace=other)
    assert total(site) == (0, 0)


def test_a_property_stays_when_its_last_site_goes_until_it_is_deleted_by_name(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {d: [(WWW, "a", "aus", 1, 2, 1.0)] for d in (D1, D2)})
    one, two = site_for(owner), site_for(owner, AU, name="AU")
    use(owner, one, WWW)
    use(owner, two, WWW)
    fetch(owner, one)
    use(owner, one)
    work()
    assert PageDay.objects.count() == 2
    assert send(owner, "delete", f"/api/sites/{two}").status_code in (200, 204)
    work()
    assert PageDay.objects.count() == 2
    erase(owner)
    work()
    for model in (SiteProperty, Property, SearchDay, SearchAddress, SearchQuery, PageDay, QueryDay):
        assert not model.objects.exists(), model


def test_a_property_taken_up_again_has_what_it_had(owner, fake):
    connect(owner, fake)
    fake.add(WWW, {D1: [(WWW, "a", "aus", 1, 2, 1.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    use(owner, site)
    use(owner, site, WWW)
    work()
    assert total(site) == (1, 2)


def test_only_properties_the_account_can_read_are_offered_and_accepted(owner, fake):
    connect(owner, fake)
    fake.add("https://other.example/", {})
    fake.add(DOMAIN, {})
    fake.add(AU, {}, level="siteRestrictedUser")
    fake.add("https://unverified.example/", {}, level="siteUnverifiedUser")
    fake.add("sc-creator-profile:abc", {})
    site = site_for(owner)
    found = owner.get(path(site, "/available")).json()
    assert [(p["site_url"], p["covers"]) for p in found["properties"]] == [
        (AU, True),
        (DOMAIN, True),
        ("https://other.example/", False),
    ]
    assert found["problems"] == []
    use(owner, site, "https://unverified.example/", status=400)
    use(owner, site, "https://elsewhere.example/", status=400)
    assert not Property.objects.exists()
    use(owner, site, AU)
    # One the site has already isn't asked about again, so it can stay while Google is away.
    fake.live.clear()
    assert owner.get(path(site, "/available")).json()["problems"] == [
        {"email": "sam@agency.example", "problem": "reconnect"}
    ]
    assert len(use(owner, site, AU)["properties"]) == 1


def test_no_error_or_log_carries_the_token(owner, fake, caplog):
    connect(owner, fake)
    fake.add(WWW, {D1: []})
    site = site_for(owner)
    use(owner, site, WWW)
    fake.on_query = lambda b: httpx.Response(200, json={"rows": [{"keys": ["ya29.sentinel"]}]})
    body = json.dumps(fetch(owner, site))
    stored = str(list(Job.objects.values())) + str(list(Property.objects.values()))
    assert "ya29" not in body + stored + caplog.text and "refresh-sentinel" not in body + stored + caplog.text


def test_the_range_goes_back_whole_months():
    assert properties.first_day(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert properties.first_day(date(2026, 3, 31), 16) == date(2024, 11, 30)
    assert issubclass(console.QuotaUsed, google.GoogleError)
