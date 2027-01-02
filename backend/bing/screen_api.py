"""The Bing screen. See docs/decisions/0181. Like every Bing figure, only for owners and admins."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.models import Workspace
from googledata.sitepages_api import Compare, NumbersOut, PointOut, Range, SearchOut
from sharing import tables
from sites.models import Site

from . import beside, crawl, linking, screen, state
from .api import _manage, _site
from .importing import BUSY
from .models import BingSite, CrawlIssue, LinkedPage

router = Router(auth=django_auth)

NONE_YET = "There are no Bing figures for this site yet."


class Asked(Schema):
    range: Range = "28"
    compare: Compare = "previous"


class ListedIn(Asked):
    by: Literal["queries", "pages"] = "queries"
    q: str = ""
    # `growing` or `declining` in clicks, or everything.
    show: Literal["", "growing", "declining"] = ""
    sort: Literal["", "name", "clicks", "impressions", "ctr", "position"] = ""
    direction: Literal["", "asc", "desc"] = ""


class ChartOut(Schema):
    now: NumbersOut | None
    before: NumbersOut | None
    points: list[PointOut]
    # Dates were compared, and Bing gives a different number of figures in each.
    uneven: bool
    # `day`, `week`, or empty when too few dates are held to say.
    grain: str


class ScreenOut(Schema):
    search: SearchOut
    # The Bing site the figures are of, and whether it takes in pages outside this site's.
    url: str
    covers_more: bool
    # How the lists of searches and pages are dated.
    lists_grain: str
    chart: ChartOut | None


class ListedOut(Schema):
    name: str
    now: NumbersOut
    before: NumbersOut | None
    # The site's own page, when the address is one.
    page_id: str | None = None
    page_address: str | None = None


class TableOut(Schema):
    by: str
    rows: list[ListedOut]
    total: int
    page: int
    page_size: int
    compared: bool


class InsideOut(Schema):
    name: str
    now: NumbersOut
    page_id: str | None = None
    page_address: str | None = None


class OneOut(Schema):
    name: str
    page_id: str | None = None
    page_address: str | None = None
    now: NumbersOut | None
    points: list[PointOut]
    rows: list[InsideOut]


def _nothing(stand: str, problem: str = "", importing: bool = False, done: int = 0, total: int = 0) -> dict:
    return {
        "state": stand,
        "importing": importing,
        "days_done": done,
        "days_total": total,
        "problem": problem,
        "range": "",
        "compare": "",
        "spans": {},
        "first": None,
        "last": None,
        "empty": [],
        "period": None,
        "before": None,
        "missing": None,
        "partial": False,
    }


def _search(workspace: Workspace, row: BingSite, chosen, chart: screen.Chart) -> dict:
    spans = [{"start": start, "end": end} for start, end in chosen.periods]
    missing = chart.missing
    return {
        **_nothing("ready", state.warning(workspace, row), row.status in BUSY, row.done, row.total),
        "range": chosen.range,
        "compare": chosen.compare,
        "spans": {name: {"start": s, "end": e} for name, (s, e) in chosen.spans.items()},
        "first": chosen.first,
        "last": chosen.last,
        "empty": screen.empty_days(workspace, row, chosen.first, chosen.last),
        "period": spans[0],
        "before": spans[1] if len(spans) > 1 else None,
        "missing": {"days": len(missing), "first": missing[0], "last": missing[-1]} if missing else None,
    }


def _needed(workspace: Workspace, site: Site, given: Asked) -> tuple[BingSite, list]:
    row = linking.linked(workspace, site.id)
    chosen = screen.dates(workspace, row, given.range, given.compare) if row else None
    if row is None or chosen is None:
        raise HttpError(404, NONE_YET)
    return row, chosen.periods


@router.get("/sites/{site_id}/bing/performance", response=ScreenOut)
def performance(request: HttpRequest, site_id: UUID, given: Query[Asked]):
    workspace = _manage(request)
    site = _site(workspace, site_id)
    row = linking.linked(workspace, site.id)
    empty = {"url": "", "covers_more": False, "lists_grain": "", "chart": None}
    if row is None:
        return {**empty, "search": _nothing("connect")}
    empty |= {
        "url": row.url,
        "covers_more": linking.covers_more(row.url, list(site.scopes.filter(workspace=workspace))),
    }
    chosen = screen.dates(workspace, row, given.range, given.compare)
    if chosen is None:
        importing = row.status in BUSY
        stand = "importing" if importing else "waiting"
        problem = state.warning(workspace, row) or row.error
        return {**empty, "search": _nothing(stand, problem, importing, row.done, row.total)}
    chart = screen.chart(workspace, row, chosen.periods)
    held = state.searches(workspace, row.id)
    return {
        **empty,
        "search": _search(workspace, row, chosen, chart),
        "lists_grain": held["grain"] if held else "",
        "chart": chart,
    }


def _rows(workspace: Workspace, site: Site, given: ListedIn) -> tuple[list[dict], bool]:
    row, periods = _needed(workspace, site, given)
    found = screen.listed(workspace, row, given.by, periods, given.q.strip())
    descending = {"asc": False, "desc": True}.get(given.direction)
    return screen.arranged(found, given.show, given.sort, descending), found.compared


@router.get("/sites/{site_id}/bing/performance/table", response=TableOut)
def table(request: HttpRequest, site_id: UUID, given: Query[ListedIn], page: int = 1):
    workspace = _manage(request)
    site = _site(workspace, site_id)
    rows, compared = _rows(workspace, site, given)
    pages = max(1, -(-len(rows) // screen.PAGE_SIZE))
    page = min(max(page, 1), pages)
    shown = rows[(page - 1) * screen.PAGE_SIZE : page * screen.PAGE_SIZE]
    if given.by == "pages":
        own = screen.pages_of(workspace, site.id, [r["name"] for r in shown])
        shown = [{**r, **own.get(r["name"], {})} for r in shown]
    return {
        "by": given.by,
        "rows": shown,
        "total": len(rows),
        "page": page,
        "page_size": screen.PAGE_SIZE,
        "compared": compared,
    }


@router.get("/sites/{site_id}/bing/performance/one", response=OneOut)
def one(
    request: HttpRequest,
    site_id: UUID,
    given: Query[Asked],
    name: str = "",
    by: Literal["queries", "pages"] = "queries",
):
    """One search's figures over time and its pages, or one page's and its searches."""
    workspace = _manage(request)
    site = _site(workspace, site_id)
    row, periods = _needed(workspace, site, given)
    found = screen.one(workspace, row, by, name, periods)
    if found is None:
        raise HttpError(404, NONE_YET)
    addresses = [name] if by == "pages" else [r["name"] for r in found.rows]
    own = screen.pages_of(workspace, site.id, addresses)
    return {
        "name": name,
        **(own.get(name, {}) if by == "pages" else {}),
        "now": found.now,
        "points": found.points,
        "rows": [{**r, **(own.get(r["name"], {}) if by == "queries" else {})} for r in found.rows],
    }


@router.get("/sites/{site_id}/bing/performance.csv", response={200: None})
def export(request: HttpRequest, site_id: UUID, given: Query[ListedIn]):
    """The whole list, as filtered and ordered."""
    workspace = _manage(request)
    rows, compared = _rows(workspace, _site(workspace, site_id), given)
    names = {"clicks": "Clicks", "impressions": "Impressions", "ctr": "CTR", "position": "Position"}
    before = [f"{label} before" for label in names.values()] if compared else []
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Query" if given.by == "queries" else "Page", *names.values(), *before])
    for row in rows:
        cells = [tables.safe(row["name"]), *(row["now"][m] for m in names)]
        if compared:
            cells += [(row["before"] or {}).get(m) for m in names]
        writer.writerow(cells)
    # The mark tells a spreadsheet it is UTF-8.
    response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="bing-{given.by}-{date.today()}.csv"'
    return response


# --- crawling and links (docs/decisions/0182) --------------------------------------------


class CrawlDayOut(Schema):
    day: date
    in_index: int | None
    in_links: int | None
    crawled: int | None
    errors: int | None


class CrawlTotalsOut(Schema):
    crawled: int | None
    errors: int | None
    code_2xx: int | None
    code_301: int | None
    code_302: int | None
    code_4xx: int | None
    code_5xx: int | None
    other_codes: int | None
    blocked_by_robots: int | None
    dns_failures: int | None
    timeouts: int | None


class SitemapOut(Schema):
    url: str
    parent: str
    status: str
    url_count: int | None
    last_crawled: date | None


class CrawlOut(Schema):
    days: list[CrawlDayOut]
    totals: CrawlTotalsOut
    given: CrawlTotalsOut
    # Why there is nothing, when that isn't known to be so.
    note: str = ""
    latest: CrawlDayOut | None
    sitemaps: list[SitemapOut]


class IssueOut(Schema):
    address: str
    http_code: int | None
    issues: list[str]
    in_links: int | None
    first_seen: datetime
    page_id: str | None = None
    page_address: str | None = None


class IssuesOut(Schema):
    note: str = ""
    rows: list[IssueOut]
    total: int
    page: int
    page_size: int


class LinkedOut(Schema):
    address: str
    count: int
    page_id: str | None = None
    page_address: str | None = None


class LinksOut(Schema):
    note: str = ""
    rows: list[LinkedOut]
    total: int
    page: int
    page_size: int


class SourceOut(Schema):
    source: str
    anchor: str
    first_seen: datetime
    last_seen: datetime


class SourcesOut(Schema):
    rows: list[SourceOut]
    total: int


def _linked(request: HttpRequest, site_id: UUID) -> tuple[Workspace, Site, BingSite]:
    workspace = _manage(request)
    site = _site(workspace, site_id)
    row = linking.linked(workspace, site.id)
    if row is None:
        raise HttpError(404, NONE_YET)
    return workspace, site, row


def _paged(found, page: int) -> tuple[list, int, int]:
    total = found.count()
    page = min(max(page, 1), max(1, -(-total // crawl.PAGE_SIZE)))
    return list(found[(page - 1) * crawl.PAGE_SIZE : page * crawl.PAGE_SIZE]), total, page


@router.get("/sites/{site_id}/bing/crawl", response=CrawlOut)
def crawling(request: HttpRequest, site_id: UUID, days: Literal["30", "90", "0"] = "90"):
    workspace, _site_row, row = _linked(request, site_id)
    return {**crawl.crawl(workspace, row, int(days)), "note": crawl.unknown(workspace, row, "GetCrawlStats")}


@router.get("/sites/{site_id}/bing/crawl/issues", response=IssuesOut)
def crawl_issues(request: HttpRequest, site_id: UUID, page: int = 1):
    workspace, site, row = _linked(request, site_id)
    rows, total, page = _paged(crawl.issues(workspace, row), page)
    note = crawl.unknown(workspace, row, "GetCrawlIssues")
    own = screen.pages_of(workspace, site.id, [r.address for r in rows], CrawlIssue)
    return {
        "note": note,
        "rows": [
            {
                "address": r.address,
                "http_code": r.http_code,
                "issues": crawl.issue_names(r.issues),
                "in_links": r.in_links,
                "first_seen": r.first_seen,
                **own.get(r.address, {}),
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": crawl.PAGE_SIZE,
    }


@router.get("/sites/{site_id}/bing/links", response=LinksOut)
def links(request: HttpRequest, site_id: UUID, page: int = 1):
    workspace, site, row = _linked(request, site_id)
    rows, total, page = _paged(crawl.linked(workspace, row), page)
    own = screen.pages_of(workspace, site.id, [r.address for r in rows], LinkedPage)
    return {
        "note": crawl.unknown(workspace, row, "GetLinkCounts"),
        "rows": [{"address": r.address, "count": r.count, **own.get(r.address, {})} for r in rows],
        "total": total,
        "page": page,
        "page_size": crawl.PAGE_SIZE,
    }


@router.get("/sites/{site_id}/bing/links/one", response=SourcesOut)
def link_sources(request: HttpRequest, site_id: UUID, address: str = ""):
    workspace, _site_row, row = _linked(request, site_id)
    found = crawl.sources(workspace, row, address)
    if found is None:
        raise HttpError(404, NONE_YET)
    return {"rows": found[0], "total": found[1]}


# --- beside Google (docs/decisions/0183) -------------------------------------------------


class SearchNumbersOut(Schema):
    query: str
    now: NumbersOut


class OnPage(Schema):
    start: date
    end: date
    # None when Bing didn't list the page on these dates.
    now: NumbersOut | None
    searches: list[SearchNumbersOut]


class OnPageOut(Schema):
    # None when the site has no Bing figures for pages.
    bing: OnPage | None


class BesideRowOut(Schema):
    query: str
    bing: NumbersOut
    google: NumbersOut


class BesideOut(Schema):
    start: date
    end: date
    # Whether Google has queries for these dates.
    google: bool
    # Why there are none, and what Google's figures say of themselves.
    note: str = ""
    notes: list[str] = []
    # Queries both list with a position, and those Google doesn't list.
    compared: int
    bing_only: int
    # Bing has the site on its first page and Google lower down, and the other way round.
    bing: list[BesideRowOut]
    bing_total: int = 0
    other: list[BesideRowOut]
    other_total: int = 0


@router.get("/sites/{site_id}/bing/pages/{page_id}", response=OnPageOut)
def on_page(
    request: HttpRequest, site_id: UUID, page_id: UUID, start: date | None = None, end: date | None = None
):
    workspace = _manage(request)
    site = _site(workspace, site_id)
    row = linking.linked(workspace, site.id)
    given = (start, end) if start and end else None
    return {"bing": beside.on_page(workspace, row, site.id, page_id, given) if row else None}


@router.get("/sites/{site_id}/bing/beside", response=BesideOut)
def beside_google(request: HttpRequest, site_id: UUID, given: Query[Asked]):
    workspace = _manage(request)
    site = _site(workspace, site_id)
    row, periods = _needed(workspace, site, given)
    found = beside.report(workspace, row, site.id, periods[0])
    return {**found, "start": periods[0][0], "end": periods[0][1]}
