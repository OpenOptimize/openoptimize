"""The Search Console screen. See docs/decisions/0113. Like every Search Console figure, only for
owners and admins (docs/decisions/0071)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from typing import Literal
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed
from accounts.models import Workspace
from filters import kept, tree
from filters.sql import Compiler, Split, split
from sharing import tables
from sharing.tables import Column
from sites import scoring
from usage import budget

from . import exports, keywords, performance, properties, query, sitepages
from .countries import two_letters
from .figures import Counted
from .models import Source
from .sitepages_api import (
    PAGE_SIZE,
    Compare,
    NumbersOut,
    PointOut,
    Range,
    RowOut,
    SearchOut,
    _row,
    _search,
    market,
)
from .sitepages_api import Asked as Standing
from .sites_api import GONE

router = Router(auth=django_auth)

NONE_YET = "There are no Search Console figures for this site yet."
HEADS = {
    "queries": "Query",
    "pages": "Page",
    "countries": "Country",
    "devices": "Device",
    "dates": "Date",
}
TITLES = {
    "queries": "Queries",
    "pages": "Pages",
    "countries": "Countries",
    "devices": "Devices",
    "dates": "Dates",
}
BANDED = {"3": "1 to 3", "10": "4 to 10", "20": "11 to 20", "more": "Past 20"}


class PerformanceIn(Schema):
    type: Source = Source.WEB
    range: Range = "28"
    compare: Compare = "previous"
    # As Search Console writes it, in three letters.
    country: str = ""
    device: Literal["", "desktop", "mobile", "tablet"] = ""
    # As `filters.tree` reads them.
    filters: str = "[]"


class TableIn(PerformanceIn):
    by: Literal["queries", "pages", "countries", "devices", "dates"] = "queries"
    q: str = ""
    band: Literal["", "3", "10", "20", "more"] = ""
    show: Literal["", "growing", "declining"] = ""
    sort: Literal["", "name", "clicks", "impressions", "ctr", "position"] = ""
    direction: Literal["", "asc", "desc"] = ""


class TypeOut(Schema):
    id: Source
    # The one it is a part of, so nobody adds the two up.
    part_of: Source | None


class DayOut(NumbersOut):
    day: date


class ChartOut(Schema):
    now: NumbersOut
    before: NumbersOut | None
    points: list[PointOut]
    # Days Google may still change. In none of the figures.
    changing: list[DayOut]
    counted: str
    # This split isn't in yet, or Google has none.
    absent: bool
    # A filter needs a split Google leaves rare searches out of, so these are less than the whole.
    rare_left_out: bool


class PerformanceOut(Schema):
    search: SearchOut
    # What was asked for, or web when the site has none of it.
    type: Source
    types: list[TypeOut]
    lists: list[str]
    # Whether there is a position for it.
    position: bool
    # Most shown first, each as Search Console writes it and in two letters.
    countries: list[tuple[str, str]]
    chart: ChartOut | None


class TableRowOut(Schema):
    name: str
    # In two letters, for a country.
    short: str = ""
    now: NumbersOut
    before: NumbersOut | None
    # Of a page, or the page that got the most from a query. None when it isn't one of the site's own.
    address: str = ""
    page: RowOut | None = None


class TableOut(Schema):
    by: str
    rows: list[TableRowOut]
    total: int
    page: int
    page_size: int
    # All the rows together, not only those on this page.
    clicks: int
    counted: str
    absent: bool
    partial: bool
    bands: dict[str, int] | None
    # As on the Pages screen.
    cost: float
    cost_paid: float


class QueryOut(Schema):
    now: NumbersOut
    before: NumbersOut | None
    points: list[PointOut]
    pages: list[TableRowOut]


@contextmanager
def _answering() -> Iterator[None]:
    try:
        with query.answering():
            yield
    except (query.Refused, tree.Refused) as e:
        raise HttpError(400, str(e)) from None


def _site(request: HttpRequest, site_id: UUID) -> Workspace:
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    return workspace


def _dates(
    workspace: Workspace, site_id: UUID, given: PerformanceIn, source: Source
) -> tuple[sitepages.Standing, sitepages.Dates | None]:
    stand = sitepages.standing(workspace, site_id)
    if stand.first is None or stand.last is None:
        return stand, None
    first = performance.first_day(workspace, site_id, source, stand.first)
    return stand, sitepages.dates(min(first, stand.last), stand.last, given.range, given.compare)


def _filters(
    workspace: Workspace, site_id: UUID, given: PerformanceIn, asked: performance.Asked, by: str = ""
) -> Split:
    return split(_chosen(workspace, site_id, given, asked.even, by))


def _chosen(
    workspace: Workspace, site_id: UUID, given: PerformanceIn, even: bool, by: str = ""
) -> tree.Group:
    # What a row is called, as filters on the table were once written.
    name = {"queries": "query", "pages": "address"}.get(by, "")
    group = kept.read(workspace, site_id, given.filters, tree.CONSOLE, name)
    # One by a change is kept for when there is a fair one again. Before they are split, or what it is
    # joined to would still be held for one on a figure.
    return group if even else tree.without_changes(group)


def _asked(
    workspace: Workspace, site_id: UUID, source: Source, dates: sitepages.Dates, given: PerformanceIn, by=""
) -> performance.Asked:
    # A device chosen for one kind of search is no use for one without.
    device = given.device if "devices" in performance.lists(source) else ""
    asked = performance.Asked(
        source,
        dates.periods,
        country=given.country.lower(),
        device=device,
        to_the_last=dates.periods[0][1] == dates.last,
    )
    # First, as what is asked of a change means nothing without them.
    asked = performance.fairly(workspace, site_id, asked)
    rows = _filters(workspace, site_id, given, asked, by).rows
    return replace(asked, narrow=Compiler(workspace, site_id).counted(rows))


def _needed(
    workspace: Workspace, site_id: UUID, given: PerformanceIn, by=""
) -> tuple[performance.Asked, date]:
    stand, dates = _dates(workspace, site_id, given, given.type)
    if dates is None or stand.last is None:
        raise HttpError(400, NONE_YET)
    return _asked(workspace, site_id, given.type, dates, given, by), stand.last


def _listed(
    workspace: Workspace, site_id: UUID, asked: performance.Asked, given: TableIn
) -> performance.Listed:
    figures = _filters(workspace, site_id, given, asked, given.by).listed
    narrow = Compiler(workspace, site_id).listed(figures, performance.LISTS.get(given.by))
    return performance.Listed(
        by=given.by,
        search=given.q,
        band=given.band if given.by == "queries" else "",
        show=given.show,
        narrow=narrow,
        passes=lambda now, before: tree.holds(
            figures, lambda part: part.holds(_figure(part.on, now, before))
        ),
        sort=given.sort,
        descending={"asc": False, "desc": True}.get(given.direction),
    )


def _figure(name: str, now: dict, before: dict | None) -> float | None:
    if not name.endswith("_change"):
        return now[name]
    metric = name.removesuffix("_change")
    was = (before or {}).get(metric)
    return None if was is None or now[metric] is None else now[metric] - was


def _shown_search(
    workspace: Workspace,
    site_id: UUID,
    stand: sitepages.Standing,
    dates: sitepages.Dates | None,
    asked: performance.Asked | None,
    chart: dict | None,
) -> dict:
    """How the site stands, and what is missing from the kind of search shown."""
    search = _search(Standing(workspace, stand, dates), site_id) or {}
    if dates is None or asked is None or chart is None:
        return search
    # A split that isn't in says so itself. The days are not at fault.
    splits = asked.country or asked.device or asked.narrow.needs
    missing = [] if chart["absent"] and splits else chart["missing"]
    return {
        **search,
        "before": search["before"] if chart["previous"] else None,
        "importing": performance.filling(workspace, site_id),
        "missing": {"days": len(missing), "first": missing[0], "last": missing[-1]} if missing else None,
        "partial": chart["partial"] and not chart["absent"],
        "empty": performance.empty_days(workspace, site_id, asked.source, dates.first, dates.last),
    }


def _drawn(chart: dict) -> dict:
    return {**chart, "now": {m: chart[m] for m in query.METRICS}, "before": chart["previous"]}


@router.get("/sites/{site_id}/performance", response=PerformanceOut)
def get_performance(request: HttpRequest, site_id: UUID, given: Query[PerformanceIn]):
    """The totals and the chart, and what else can be asked."""
    with _answering():
        workspace = _site(request, site_id)
        types = performance.types(workspace, site_id)
        source = given.type if given.type in types else Source.WEB
        stand, dates = _dates(workspace, site_id, given, source)
        asked = chart = None
        countries: list[str] = []
        if dates is not None:
            asked = _asked(workspace, site_id, source, dates, given)
            chart = performance.chart(workspace, site_id, asked)
            countries = performance.countries(workspace, site_id, asked)
            if asked.country and asked.country not in countries:
                # Still named, though it has nothing on these dates.
                countries.append(asked.country)
        search = _shown_search(workspace, site_id, stand, dates, asked, chart)
    return {
        "search": search,
        "type": source,
        "types": [{"id": t, "part_of": t.removesuffix("-ai") if t.endswith("-ai") else None} for t in types],
        "lists": performance.lists(source),
        "position": performance.places(source),
        "countries": [(code, two_letters(code)) for code in countries],
        "chart": _drawn(chart) if chart else None,
    }


@router.get("/sites/{site_id}/performance/table", response=TableOut)
def get_table(request: HttpRequest, site_id: UUID, given: Query[TableIn], page: int = 1):
    """What the chart is made up of, split one way."""
    with _answering():
        workspace = _site(request, site_id)
        asked, last = _needed(workspace, site_id, given, given.by)
        if given.by not in performance.lists(asked.source):
            raise HttpError(400, "Google doesn't split this kind of search that way.")
        listed = _listed(workspace, site_id, asked, given)
        page = max(page, 1)
        found = performance.table(workspace, site_id, asked, listed, PAGE_SIZE, (page - 1) * PAGE_SIZE)
        pages = max(1, -(-found["total"] // PAGE_SIZE))
        if page > pages:
            page = pages
            found = performance.table(workspace, site_id, asked, listed, PAGE_SIZE, (page - 1) * PAGE_SIZE)
        bands = None
        if given.by == "queries" and not found["absent"]:
            bands = performance.bands(workspace, site_id, asked, listed, found["reach"])
        rows = found["rows"]
        if given.by == "queries":
            best = performance.page_for(workspace, site_id, asked, [row["name"] for row in rows])
            rows = [{**row, "address": best.get(row["name"], "")} for row in rows]
        elif given.by == "pages":
            rows = [{**row, "address": row["name"]} for row in rows]
        elif given.by == "countries":
            rows = [{**row, "short": two_letters(row["name"])} for row in rows]
        rows = with_pages(workspace, site_id, asked, last, rows)
    return {
        **found,
        "by": given.by,
        "rows": rows,
        "page": page,
        "page_size": PAGE_SIZE,
        "bands": bands,
        "cost": budget.estimate_build("build_brief", None) + budget.estimate_import(),
        "cost_paid": budget.estimate_import(),
    }


def with_pages(
    workspace: Workspace, site_id: UUID, asked: performance.Asked, last: date | None, rows: list[dict]
) -> list[dict]:
    """Each with the site's own page: the one it names as `page_id`, or where its address is one."""
    at = performance.pages_at(workspace, site_id, [r["address"] for r in rows if r.get("address")])
    wanted_pages = [r.get("page_id") or at.get(r.get("address", "")) for r in rows]
    if not any(wanted_pages):
        return rows
    ids = {id_ for id_ in wanted_pages if id_}
    known = sitepages.some(workspace, site_id, ids, asked.periods, last, asked.source)
    wanted = {keywords.spelled(row.target.keyword) for row in known.values()}
    paid = scoring.paid_for(workspace, wanted, *market(workspace, site_id))
    # Not looked up here, and nothing here shows it.
    pages = {id_: {**_row(row, paid), "queries": None} for id_, row in known.items()}
    return [{**row, "page": pages.get(id_)} for row, id_ in zip(rows, wanted_pages, strict=True)]


@router.get("/sites/{site_id}/performance/query", response=QueryOut)
def get_query(request: HttpRequest, site_id: UUID, given: Query[PerformanceIn], text: str = ""):
    """One query's figures over time, and the pages Google showed for it."""
    with _answering():
        workspace = _site(request, site_id)
        asked, last = _needed(workspace, site_id, given)
        if not text or asked.source in sitepages.UNNAMED:
            raise HttpError(400, "Google gives no queries for this kind of search.")
        said = performance.one(workspace, site_id, asked, text)
        rows = [{**row, "address": row["name"]} for row in said["pages"]]
        said["pages"] = with_pages(workspace, site_id, asked, last, rows)
    return said


@router.get("/sites/{site_id}/performance.csv", response={200: None})
def export_table(request: HttpRequest, site_id: UUID, given: Query[TableIn]):
    """The whole table, with its filters and in its order."""
    return _export_table(request, site_id, given, "csv")


@router.get("/sites/{site_id}/performance.xlsx", response={200: None})
def export_table_to_excel(request: HttpRequest, site_id: UUID, given: Query[TableIn]):
    """The same, for Excel."""
    return _export_table(request, site_id, given, "xlsx")


def _export_table(request: HttpRequest, site_id: UUID, given: TableIn, as_: tables.Format) -> HttpResponse:
    with _answering():
        workspace = _site(request, site_id)
        asked, _last = _needed(workspace, site_id, given, given.by)
        if given.by not in performance.lists(asked.source):
            raise HttpError(400, "Google doesn't split this kind of search that way.")
        listed = _listed(workspace, site_id, asked, given)
        found = performance.table(workspace, site_id, asked, listed, performance.EVERY, 0)
        stand, dates = _dates(workspace, site_id, given, asked.source)
        chart = performance.chart(workspace, site_id, asked)
        search = _shown_search(workspace, site_id, stand, dates, asked, chart)
        site = exports.site_of(workspace, site_id)
        narrowed_by = _narrowed_by(workspace, site_id, given, asked.even)
    placed, compared = performance.places(asked.source), len(asked.periods) > 1

    def name(row: dict) -> str | date:
        if given.by == "countries":
            return two_letters(row["name"]) or row["name"]
        return date.fromisoformat(row["name"]) if given.by == "dates" else row["name"]

    def cells(row: dict) -> list:
        before = exports.cells(row["before"], placed) if compared else []
        return [name(row), *exports.cells(row["now"], placed), *before]

    first = Column(HEADS[given.by], "day" if given.by == "dates" else "text")
    sheet = tables.Sheet(
        TITLES[given.by],
        [first, *exports.figures(placed, compared)],
        # As on the screen: a split that isn't all in would pass for the whole of it.
        (cells(row) for row in ([] if found["absent"] else found["rows"])),
        exports.facts(
            site,
            asked.periods,
            *exports.search_facts(asked.source, asked.country, asked.device),
            *narrowed_by,
        ),
        _notes(given.by, asked.source, found, search),
    )
    return tables.answer(sheet, as_, site.name, "search console", given.by, exports.dated(asked.periods))


def _narrowed_by(workspace: Workspace, site_id: UUID, given: TableIn, even: bool) -> list[tuple[str, str]]:
    """Only what the table went by: dates are never searched or kept to growing ones, and a change needs
    fair dates."""
    named = given.by in ("queries", "pages")
    return [
        ("Search", given.q.strip() if named else ""),
        ("Position", BANDED.get(given.band, "") if given.by == "queries" else ""),
        ("Shown", given.show.capitalize() if even and given.by != "dates" else ""),
        ("Filters", exports.filters(workspace, site_id, _chosen(workspace, site_id, given, even, given.by))),
    ]


def _notes(by: str, source: Source, found: dict, search: dict) -> list[str]:
    if found["absent"]:
        return [exports.ABSENT]
    said = exports.left_out(search, found)
    if by == "queries":
        said = [note for note in said if note != exports.SOME] + [exports.RARE]
    if found["counted"]:
        said.append(exports.BY_PAGE if found["counted"] == Counted.PAGE else exports.BY_PROPERTY)
    if source.endswith("-ai"):
        said.append(exports.AI)
    return said
