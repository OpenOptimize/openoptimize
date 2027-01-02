"""The Analytics screen, for owners and admins. See docs/decisions/0143."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed
from accounts.models import Workspace
from googledata import keywords, properties, query, sitepages
from googledata.sitepages_api import (
    PAGE_GONE,
    PAGE_SIZE,
    Compare,
    PeriodOut,
    Range,
    RowOut,
    SearchOut,
    _row,
    market,
)
from googledata.sites_api import GONE
from sharing import tables
from sites import scoring
from sites.models import Site
from usage import budget

from . import visits
from .shapes import ChartOut, DayOut, FiguresOut, Measure, PointOut

router = Router(auth=django_auth)

NONE_YET = "There is no Google Analytics data for this site yet."
NOT_GIVEN = "Google hasn't given this data for these dates, so there is nothing to download."
NOT_SPLIT = (
    "With a filter on, Google Analytics data is only available by page and by "
    "date. Clear the filter to see other lists."
)
List = Literal["channels", "sources", "ai", "pages", "countries", "devices", "events", "dates"]
Cut = Literal["", "channel", "source", "ai", "country", "device", "event"]
HEADS = {
    "channels": "Channel",
    "sources": "Source / medium",
    "ai": "AI tool",
    "pages": "Landing page",
    "countries": "Country",
    "devices": "Device",
    "events": "Key event",
    "dates": "Date",
}
COLUMNS = {
    "sessions": "Sessions",
    "new_people": "New people",
    "engagement": "Engagement rate",
    "time": "Engagement time per session (seconds)",
    "key_events": "Key events",
    "revenue": "Revenue",
}


class VisitsIn(Schema):
    range: Range = "28"
    compare: Compare = "previous"
    # What everything is narrowed to: one row of a list, such as one channel.
    cut: Cut = ""
    value: str = ""


class TableIn(VisitsIn):
    by: List = "channels"
    q: str = ""
    show: Literal["", "growing", "declining"] = ""
    sort: Literal["", "name", "sessions", "new_people", "engagement", "key_events", "revenue"] = ""
    direction: Literal["", "asc", "desc"] = ""


class LeftOutOut(Schema):
    """What the totals leave out, in days, and in visits for the last."""

    # One of the site's properties is in for the day and another isn't.
    short: int
    sampled: int
    held_back: int
    rolled_up: int
    # Visits on the site's host with no page named.
    nowhere: int


class VisitsOut(Schema):
    # How the site stands with Google Analytics, in the shape the dates are chosen with.
    search: SearchOut
    lists: list[List]
    measures: list[Measure]
    # What revenue is in, in three letters.
    currency: str
    # Why some revenue is unknown.
    revenue_unknown: Literal["", "hidden", "currencies"]
    left_out: LeftOutOut | None
    chart: ChartOut | None


class VisitsRowOut(Schema):
    # As Google writes it, and in two letters for a country. For a page, its address without `https://`.
    name: str
    now: FiguresOut
    before: FiguresOut | None
    address: str = ""
    # None when it isn't one of the site's own pages, as the site knows them.
    page: RowOut | None = None


class VisitsTableOut(Schema):
    by: List
    rows: list[VisitsRowOut]
    total: int
    page: int
    page_size: int
    # Sessions, or key events for a list of those, over every row before a search.
    whole: float
    absent: bool
    # Google won't split this property's figures that way.
    refused: bool
    # Days of the period this list has nothing for, or not all.
    missing: int
    held_back: int
    rolled_up: int
    # As on the Pages screen.
    cost: float
    cost_paid: float


class LackOut(Schema):
    """A list that is short of some days of these dates, or has none of them."""

    by: List
    absent: bool
    missing: int


class PageVisitsOut(Schema):
    period: PeriodOut
    before_period: PeriodOut | None
    now: FiguresOut
    before: FiguresOut | None
    points: list[PointOut]
    measures: list[Measure]
    currency: str
    absent: bool
    channels: list[VisitsRowOut]
    sources: list[VisitsRowOut]
    events: list[VisitsRowOut]
    lacks: list[LackOut]


@contextmanager
def _answering() -> Iterator[None]:
    try:
        with query.answering():
            yield
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


def _site(request: HttpRequest, site_id: UUID) -> tuple[Workspace, Site]:
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        return workspace, properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None


def _dates(stand: visits.Standing, given: VisitsIn) -> sitepages.Dates | None:
    if stand.first is None or stand.last is None:
        return None
    return sitepages.dates(stand.first, stand.last, given.range, given.compare)


def _asked(dates: sitepages.Dates, given: VisitsIn, page: str = "") -> visits.Asked:
    value = query._clean(given.value) if given.cut else ""
    return visits.Asked(dates.periods, given.cut, value, (query._clean(page),) if page else ())


def _needed(
    workspace: Workspace, site_id: UUID, given: VisitsIn, page: str = ""
) -> tuple[visits.Asked, sitepages.Dates]:
    dates = _dates(visits.standing(workspace, site_id), given)
    if dates is None:
        raise HttpError(400, NONE_YET)
    return _asked(dates, given, page), dates


def _search(stand: visits.Standing, dates: sitepages.Dates | None) -> dict:
    spans = [{"start": start, "end": end} for start, end in dates.periods] if dates else []
    return {
        **{
            name: getattr(stand, name)
            for name in ("state", "importing", "updating", "days_done", "days_total", "problem")
        },
        "range": dates.range if dates else "",
        "compare": dates.compare if dates else "",
        "spans": {name: {"start": s, "end": e} for name, (s, e) in dates.spans.items()} if dates else {},
        "first": stand.first,
        "last": stand.last,
        "empty": stand.empty,
        "period": spans[0] if spans else None,
        "before": spans[1] if len(spans) > 1 else None,
        "missing": None,
        "partial": False,
    }


@router.get("/sites/{site_id}/visits", response=VisitsOut)
def get_visits(request: HttpRequest, site_id: UUID, given: Query[VisitsIn]):
    """The totals and the chart, and what else can be asked."""
    with _answering():
        workspace, _ = _site(request, site_id)
        stand = visits.standing(workspace, site_id)
        dates = _dates(stand, given)
        out = {
            "search": _search(stand, dates),
            "lists": visits.lists(given.cut, given.value),
            "measures": [],
            "currency": "",
            "revenue_unknown": "",
            "left_out": None,
            "chart": None,
        }
        if dates is None:
            return out
        asked = _asked(dates, given)
        pay = visits.money(workspace, site_id, asked.periods)
        # Drawn only on from the newest dates, or they would hang in the air, and never after points that
        # are whole weeks.
        first, last = dates.periods[0]
        by_day = (last - first).days < sitepages.POINTS_MAX
        changing = stand.changing if by_day and last == dates.last else []
        chart = visits.chart(workspace, site_id, asked, changing, pay)
        cover = chart.pop("cover")
        gone = cover["missing"]
        if gone and not chart["absent"]:
            out["search"]["missing"] = {"days": len(gone), "first": gone[0], "last": gone[-1]}
        return {
            **out,
            "measures": visits.measures(given.cut, pay),
            "currency": pay.currency,
            "revenue_unknown": pay.why,
            "left_out": {
                **{name: cover[name] for name in ("short", "sampled", "held_back", "rolled_up")},
                "nowhere": 0 if given.cut else visits.nowhere(workspace, site_id, asked.periods[0]),
            },
            "chart": chart,
        }


def _listed(given: TableIn) -> visits.Listed:
    return visits.Listed(
        given.by, given.q, given.show, given.sort, {"asc": False, "desc": True}.get(given.direction)
    )


@router.get("/sites/{site_id}/visits/table", response=VisitsTableOut)
def get_table(request: HttpRequest, site_id: UUID, given: Query[TableIn], page: int = 1):
    """What the chart is made up of, split one way."""
    with _answering():
        workspace, site = _site(request, site_id)
        asked, _ = _needed(workspace, site_id, given)
        if given.by not in visits.lists(given.cut, given.value):
            raise HttpError(400, NOT_SPLIT)
        found = visits.table(workspace, site_id, asked, _listed(given), None, 0)
        pages = max(1, -(-found["total"] // PAGE_SIZE))
        page = min(max(page, 1), pages)
        rows = found["rows"][(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        if given.by == "pages":
            rows = _with_pages(workspace, site, rows)
    return {
        **found,
        "by": given.by,
        "rows": rows,
        "page": page,
        "page_size": PAGE_SIZE,
        "cost": budget.estimate_build("build_brief", None) + budget.estimate_import(),
        "cost_paid": budget.estimate_import(),
    }


def _with_pages(workspace: Workspace, site: Site, rows: list[dict]) -> list[dict]:
    known = visits.pages_at(workspace, site.id, [row["name"] for row in rows])
    wanted = {keywords.spelled(row.target.keyword) for row in known.values()}
    paid = scoring.paid_for(workspace, wanted, *market(workspace, site.id)) if known else set()
    return [
        {
            **row,
            "address": _address(site, row["name"]),
            "page": _row(known[row["name"]], paid) if row["name"] in known else None,
        }
        for row in rows
    ]


def _address(site: Site, key: str) -> str:
    # Google gives no scheme, so it is the one the site uses.
    return f"{urlsplit(site.home).scheme or 'https'}://{key}"


@router.get("/sites/{site_id}/visits/page", response=PageVisitsOut)
def get_page(request: HttpRequest, site_id: UUID, given: Query[VisitsIn], name: str = ""):
    """One landing page's visits, by the name the list of them gives it."""
    with _answering():
        workspace, _ = _site(request, site_id)
        if not query._clean(name):
            raise HttpError(400, "Say which page.")
        asked, dates = _needed(workspace, site_id, VisitsIn(range=given.range, compare=given.compare), name)
        pay = visits.money(workspace, site_id, asked.periods)
        said = visits.one(workspace, site_id, asked, pay)
    spans = [{"start": start, "end": end} for start, end in dates.periods]
    return {
        **said,
        "period": spans[0],
        "before_period": spans[1] if len(spans) > 1 else None,
        "measures": visits.measures("", pay),
        "currency": pay.currency,
    }


@router.get("/sites/{site_id}/visits.csv", response={200: None})
def export_table(request: HttpRequest, site_id: UUID, given: Query[TableIn]):
    """The whole table, as searched and in its order."""
    with _answering():
        workspace, site = _site(request, site_id)
        asked, _ = _needed(workspace, site_id, given)
        if given.by not in visits.lists(given.cut, given.value):
            raise HttpError(400, NOT_SPLIT)
        pay = visits.money(workspace, site_id, asked.periods)
        found = visits.table(workspace, site_id, asked, _listed(given), None, 0, pay)
        if found["absent"]:
            raise HttpError(400, NOT_GIVEN)
    only = given.cut == "event" or given.by == "events"
    names = {"key_events": COLUMNS["key_events"]} if only else dict(COLUMNS)
    if "revenue" in names:
        if pay.any:
            names["revenue"] += f" ({pay.currency})" if pay.currency else ""
        else:
            del names["revenue"]
    out = io.StringIO()
    writer = csv.writer(out)
    compared = len(asked.periods) > 1
    before = [f"{label} before" for label in names.values()] if compared else []
    writer.writerow([HEADS[given.by], *names.values(), *before])
    for row in found["rows"]:
        name = _address(site, row["name"]) if given.by == "pages" else row["name"]
        cells = [tables.safe(name), *(row["now"][m] for m in names)]
        if compared:
            cells += [(row["before"] or {}).get(m) for m in names]
        writer.writerow(cells)
    # The mark tells a spreadsheet it is UTF-8.
    response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="google-analytics-{given.by}.csv"'
    return response


# --- beside search ------------------------------------------------------------------------


class BesideIn(Schema):
    """The very dates another chart is of, so that both have the same points. Google Analytics may not
    have them all, which the answer says."""

    start: date
    end: date
    before_start: date | None = None
    before_end: date | None = None
    # The last of the days Search Console may still change, which come after the period.
    until: date | None = None
    # One page of the site, or all of them.
    page: UUID | None = None


class BesideOut(Schema):
    """All but the first are empty without a property."""

    connected: bool
    # The page's address is told from another only by what follows its "?", which Google leaves out.
    queried: bool = False
    now: FiguresOut | None = None
    # None too when Google Analytics lacks a day of either period: it would look like a rise or a fall.
    before: FiguresOut | None = None
    points: list[PointOut] = []
    changing: list[DayOut] = []
    measures: list[Measure] = []
    currency: str = ""
    revenue_unknown: Literal["", "hidden", "currencies"] = ""
    # Days of the period with no figures, and with only some of the site's properties.
    missing: int = 0
    short: int = 0
    absent: bool = False
    # One page only.
    channels: list[VisitsRowOut] = []
    sources: list[VisitsRowOut] = []
    events: list[VisitsRowOut] = []
    lacks: list[LackOut] = []


# Google Analytics properties of this kind began in 2020, and Search Console gives 16 months at first.
DAYS_MOST = 366 * 12
ODD_DATES = "Those dates can't be used. Choose others and try again."


def _span(first: date, last: date) -> sitepages.Period:
    # Counting back from the very first date there is would fail.
    if not 0 <= (last - first).days < DAYS_MOST or first.year < 2000 or last.year > 2100:
        raise HttpError(400, ODD_DATES)
    return first, last


@router.get("/sites/{site_id}/visits/beside", response=BesideOut)
def get_beside(request: HttpRequest, site_id: UUID, given: Query[BesideIn]):
    """The site's visits, or one page's, on the dates of a Search Console chart. See
    docs/decisions/0144."""
    with _answering():
        workspace, _ = _site(request, site_id)
        periods = [_span(given.start, given.end)]
        if given.before_start and given.before_end:
            periods.append(_span(given.before_start, given.before_end))
        after = _span(given.end, given.until) if given.until else None
        keys = visits.keys_of(workspace, site_id, given.page) if given.page else None
        if keys == ():
            raise HttpError(404, PAGE_GONE)
        if keys and not (keys := tuple(key for key in keys if "?" not in key)):
            return {"connected": bool(visits.of_site(workspace, site_id)), "queried": True}
        said = visits.beside(workspace, site_id, periods, after, keys)
    return {"connected": False} if said is None else {"connected": True, **said}
