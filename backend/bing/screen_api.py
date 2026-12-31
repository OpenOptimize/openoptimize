"""The Bing screen. See docs/decisions/0181. Like every Bing figure, only for owners and admins."""

from __future__ import annotations

import csv
import io
from datetime import date
from typing import Literal
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.models import Workspace
from googledata.sitepages_api import Compare, NumbersOut, PointOut, Range, SearchOut, _safe
from sites.models import Site

from . import linking, screen, state
from .api import _manage, _site
from .importing import BUSY
from .models import BingSite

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
        cells = [_safe(row["name"]), *(row["now"][m] for m in names)]
        if compared:
            cells += [(row["before"] or {}).get(m) for m in names]
        writer.writerow(cells)
    # The mark tells a spreadsheet it is UTF-8.
    response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="bing-{given.by}-{date.today()}.csv"'
    return response
