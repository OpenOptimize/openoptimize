"""The Search Console screen. See docs/decisions/0113. Like every Search Console figure, only for
owners and admins (docs/decisions/0071)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Literal
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import TypeAdapter, ValidationError

from accounts.access import Action
from accounts.api import allowed
from accounts.models import Workspace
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
UNREADABLE = "Those filters can't be read. Clear them and try again."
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


class PartIn(Schema):
    """One filter on the table: on what a row is called, or on a figure."""

    on: Literal["name", "clicks", "clicks_change", "impressions", "impressions_change", "ctr", "position"]
    operator: Literal["contains", "not_contains", "at_least", "at_most", "between"]
    value: str
    to: str = ""


class TableIn(PerformanceIn):
    by: Literal["queries", "pages", "countries", "devices", "dates"] = "queries"
    q: str = ""
    band: Literal["", "3", "10", "20", "more"] = ""
    show: Literal["", "growing", "declining"] = ""
    # A list of `PartIn`, as JSON.
    filters: str = "[]"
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
    except query.Refused as e:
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


def _asked(source: Source, dates: sitepages.Dates, given: PerformanceIn) -> performance.Asked:
    # A device chosen for one kind of search is no use for one without.
    device = given.device if "devices" in performance.lists(source) else ""
    to_the_last = dates.periods[0][1] == dates.last
    return performance.Asked(source, dates.periods, given.country.lower(), device, to_the_last)


def _needed(workspace: Workspace, site_id: UUID, given: PerformanceIn) -> tuple[performance.Asked, date]:
    stand, dates = _dates(workspace, site_id, given, given.type)
    if dates is None or stand.last is None:
        raise HttpError(400, NONE_YET)
    return _asked(given.type, dates, given), stand.last


def _parts(said: str) -> list[PartIn]:
    try:
        return TypeAdapter(list[PartIn]).validate_json(said)
    except ValidationError:
        raise HttpError(400, UNREADABLE) from None


def _listed(given: TableIn) -> performance.Listed:
    words, limits = [], []
    for part in _parts(given.filters):
        if part.on == "name":
            if part.operator not in ("contains", "not_contains") or given.by not in ("queries", "pages"):
                raise HttpError(400, UNREADABLE)
            words.append(query.Filter(performance.LISTS[given.by], part.operator, [part.value]))
        else:
            limits.append(_limit(part))
    return performance.Listed(
        by=given.by,
        search=given.q,
        band=given.band if given.by == "queries" else "",
        show=given.show,
        filters=words,
        limits=limits,
        sort=given.sort,
        descending={"asc": False, "desc": True}.get(given.direction),
    )


def _limit(part: PartIn) -> query.Limit:
    # A CTR is written in percent, and kept as a part of one.
    scale = 100 if part.on == "ctr" else 1
    try:
        low, high = float(part.value) / scale, float(part.to or "0") / scale
    except ValueError:
        raise HttpError(400, UNREADABLE) from None
    if part.operator == "at_least":
        return query.Limit(part.on, at_least=low)
    if part.operator == "at_most":
        return query.Limit(part.on, at_most=low)
    if part.operator == "between":
        return query.Limit(part.on, at_least=low, at_most=high)
    raise HttpError(400, UNREADABLE)


def _shown_search(
    workspace: Workspace,
    site_id: UUID,
    source: Source,
    stand: sitepages.Standing,
    dates: sitepages.Dates | None,
    chart: dict | None,
) -> dict:
    """How the site stands, and what is missing from the kind of search shown."""
    search = _search(Standing(workspace, stand, dates), site_id) or {}
    if dates is None or chart is None:
        return search
    missing = [] if chart["absent"] else chart["missing"]
    return {
        **search,
        "importing": performance.filling(workspace, site_id),
        "missing": {"days": len(missing), "first": missing[0], "last": missing[-1]} if missing else None,
        "partial": chart["partial"] and not chart["absent"],
        "empty": performance.empty_days(workspace, site_id, source, dates.first, dates.last),
    }


@router.get("/sites/{site_id}/performance", response=PerformanceOut)
def get_performance(request: HttpRequest, site_id: UUID, given: Query[PerformanceIn]):
    """The totals and the chart, and what else can be asked."""
    with _answering():
        workspace = _site(request, site_id)
        types = performance.types(workspace, site_id)
        source = given.type if given.type in types else Source.WEB
        stand, dates = _dates(workspace, site_id, given, source)
        chart = None
        countries: list[str] = []
        if dates is not None:
            asked = _asked(source, dates, given)
            chart = performance.chart(workspace, site_id, asked)
            countries = performance.countries(workspace, site_id, asked)
            if asked.country and asked.country not in countries:
                # Still named, though it has nothing on these dates.
                countries.append(asked.country)
        search = _shown_search(workspace, site_id, source, stand, dates, chart)
    return {
        "search": search,
        "type": source,
        "types": [{"id": t, "part_of": t.removesuffix("-ai") if t.endswith("-ai") else None} for t in types],
        "lists": performance.lists(source),
        "position": performance.places(source),
        "countries": [(code, two_letters(code)) for code in countries],
        "chart": {
            **chart,
            "now": {m: chart[m] for m in query.METRICS},
            "before": chart["previous"],
        }
        if chart
        else None,
    }


@router.get("/sites/{site_id}/performance/table", response=TableOut)
def get_table(request: HttpRequest, site_id: UUID, given: Query[TableIn], page: int = 1):
    """What the chart is made up of, split one way."""
    listed = _listed(given)
    with _answering():
        workspace = _site(request, site_id)
        asked, last = _needed(workspace, site_id, given)
        if given.by not in performance.lists(asked.source):
            raise HttpError(400, "Google doesn't split this kind of search that way.")
        page = max(page, 1)
        found = performance.table(workspace, site_id, asked, listed, PAGE_SIZE, (page - 1) * PAGE_SIZE)
        pages = max(1, -(-found["total"] // PAGE_SIZE))
        if page > pages:
            page = pages
            found = performance.table(workspace, site_id, asked, listed, PAGE_SIZE, (page - 1) * PAGE_SIZE)
        bands = None
        if given.by == "queries" and not found["absent"]:
            bands = performance.bands(workspace, site_id, asked, listed)
        rows = found["rows"]
        if given.by == "queries":
            best = performance.page_for(workspace, site_id, asked, [row["name"] for row in rows])
            rows = [{**row, "address": best.get(row["name"], "")} for row in rows]
        elif given.by == "pages":
            rows = [{**row, "address": row["name"]} for row in rows]
        elif given.by == "countries":
            rows = [{**row, "short": two_letters(row["name"])} for row in rows]
        rows = _with_pages(workspace, site_id, asked, last, rows)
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


def _with_pages(
    workspace: Workspace, site_id: UUID, asked: performance.Asked, last: date, rows: list[dict]
) -> list[dict]:
    """Each with the site's own page, where its address is one."""
    at = performance.pages_at(workspace, site_id, [r["address"] for r in rows if r.get("address")])
    if not at:
        return rows
    known = sitepages.some(workspace, site_id, set(at.values()), asked.periods, last, asked.source)
    wanted = {keywords.spelled(row.target.keyword) for row in known.values()}
    paid = scoring.paid_for(workspace, wanted, *market(workspace, site_id))
    # Not looked up here, and nothing here shows it.
    held = sitepages.known(workspace, site_id, asked.periods)
    pages = {id_: {**_row(row, paid, held), "queries": None} for id_, row in known.items()}
    return [{**row, "page": pages.get(at.get(row.get("address", "")))} for row in rows]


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
        said["pages"] = _with_pages(workspace, site_id, asked, last, rows)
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
    listed = _listed(given)
    with _answering():
        workspace = _site(request, site_id)
        asked, _last = _needed(workspace, site_id, given)
        if given.by not in performance.lists(asked.source):
            raise HttpError(400, "Google doesn't split this kind of search that way.")
        found = performance.table(workspace, site_id, asked, listed, performance.EVERY, 0)
        stand, dates = _dates(workspace, site_id, given, asked.source)
        chart = performance.chart(workspace, site_id, asked)
        search = _shown_search(workspace, site_id, asked.source, stand, dates, chart)
        site = exports.site_of(workspace, site_id)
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
            *_narrowed_by(given, asked.even),
        ),
        _notes(given.by, asked.source, found, search),
    )
    return tables.answer(sheet, as_, site.name, "search console", given.by, exports.dated(asked.periods))


def _narrowed_by(given: TableIn, even: bool) -> list[tuple[str, str]]:
    """Only what the table went by: dates are all listed, and a change needs fair dates."""
    if given.by == "dates":
        return []
    named = given.by in ("queries", "pages")
    parts = [part for part in _parts(given.filters) if even or not part.on.endswith("_change")]
    return [
        ("Search", given.q.strip() if named else ""),
        ("Position", BANDED.get(given.band, "") if given.by == "queries" else ""),
        ("Shown", given.show.capitalize() if even else ""),
        ("Filters", exports.filters(parts, HEADS[given.by])),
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
