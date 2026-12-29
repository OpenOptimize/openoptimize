"""The Pages screen. See docs/decisions/0110.

Anyone who sees every brief can see a site's pages. Their Search Console figures are for owners
and admins, as everywhere (docs/decisions/0071): for anyone else they are left out."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import TypeAdapter, ValidationError

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from sites import api as sites_api
from sites.models import KEYWORD_MAX, Page, PageKeyword, SitePage
from usage import budget

from . import properties, query, sitepages
from .sites_api import GONE

router = Router(auth=django_auth)

PAGE_SIZE = 50
# Read best from the lowest: A to Z, and the highest position.
FIRST_UP = ("title", "address", "keyword", "keyword_position", "position")
PAGE_GONE = "That page is no longer in the site."
Sort = Literal[
    "title",
    "address",
    "keyword",
    "keyword_position",
    "clicks",
    "impressions",
    "ctr",
    "position",
    "queries",
]
# A spreadsheet runs a cell that starts with one of these.
_RUN = ("=", "+", "-", "@", "\t", "\r")


class FilterIn(Schema):
    on: Literal[
        "title",
        "address",
        "keyword",
        "keyword_position",
        "step",
        "clicks",
        "clicks_change",
        "impressions",
        "impressions_change",
        "ctr",
        "position",
        "position_change",
        "queries",
    ]
    operator: Literal["contains", "not_contains", "is", "at_least", "at_most", "between"]
    value: str
    to: str = ""


class AskedIn(Schema):
    range: Literal["28", "91", "all"] = "28"
    compare: Literal["previous", "last_year"] = "previous"
    q: str = ""
    # A list of `FilterIn`, as JSON.
    filters: str = "[]"
    # Left out, by clicks, or by title without figures.
    sort: Sort | None = None
    direction: Literal["asc", "desc"] | None = None


class NumbersOut(Schema):
    clicks: int
    impressions: int
    ctr: float | None
    position: float | None


class PeriodOut(Schema):
    start: date
    end: date


class RowOut(Schema):
    id: UUID
    address: str
    # Empty until the page is read.
    title: str
    brief: UUID | None
    keyword: str
    keyword_source: Literal["chosen", "brief", "suggested", ""]
    # A search that does clearly better than the keyword a person chose.
    keyword_better: str
    keyword_position: float | None
    # Another page of the site has the same one.
    keyword_shared: bool
    now: NumbersOut | None
    before: NumbersOut | None
    queries: int | None


class MissingOut(Schema):
    days: int
    first: date
    last: date


class SearchOut(Schema):
    """How the site stands with Search Console, for whoever may see its figures."""

    state: Literal["connect", "importing", "waiting", "ready"]
    importing: bool
    days_done: int
    days_total: int
    problem: str
    range: str
    compare: str
    ranges: list[str]
    compares: list[str]
    period: PeriodOut | None
    before: PeriodOut | None
    missing: MissingOut | None
    # Whether figures can be too low for another reason.
    partial: bool


class PagesOut(Schema):
    rows: list[RowOut]
    # How many match, and how many the site has.
    total: int
    all: int
    # How many of them have no title yet, as they haven't been read.
    unread: int
    page: int
    page_size: int
    # The most a brief for one page can cost, with reading the live page.
    cost: float
    # None for someone who may not see the figures.
    search: SearchOut | None


class PointOut(Schema):
    start: date
    end: date
    now: NumbersOut | None
    before: NumbersOut | None
    before_start: date | None
    before_end: date | None
    part: bool


class SearchedOut(NumbersOut):
    query: str


class PageOut(Schema):
    points: list[PointOut]
    searches: list[SearchedOut]


@dataclass(frozen=True)
class Asked:
    workspace: Workspace
    stand: sitepages.Standing | None
    dates: sitepages.Dates | None

    @property
    def periods(self) -> list[sitepages.Period] | None:
        return self.dates.periods if self.dates else None


def _asked(request: HttpRequest, site_id: UUID, span: str, compare: str) -> Asked:
    place = allowed(request, Action.SEE_ALL)
    workspace = place.workspace
    try:
        properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    if not place.allows(Action.MANAGE):
        return Asked(workspace, None, None)
    stand = sitepages.standing(workspace, site_id)
    if stand.first is None or stand.last is None:
        return Asked(workspace, stand, None)
    return Asked(workspace, stand, sitepages.dates(stand.first, stand.last, span, compare))


def _rows(asked: Asked, site_id: UUID, given: AskedIn) -> tuple[list[sitepages.Row], list[sitepages.Row]]:
    """Those that match, in order, and all of them."""
    try:
        filters = TypeAdapter(list[FilterIn]).validate_json(given.filters)
    except ValidationError:
        raise HttpError(400, "Those filters can't be read. Clear them and try again.") from None
    everything = sitepages.everything(
        asked.workspace, site_id, asked.periods, asked.stand.last if asked.stand else None
    )
    try:
        rows = sitepages.narrowed(everything, given.q, [sitepages.Filter(**f.dict()) for f in filters])
    except sitepages.Refused as e:
        raise HttpError(400, str(e)) from None
    sort = given.sort or ("clicks" if asked.periods else "title")
    # Best first: the most clicks, the highest position, A to Z.
    down = (given.direction or ("asc" if sort in FIRST_UP else "desc")) == "desc"
    return sitepages.ordered(rows, sort, down), everything


def _row(row: sitepages.Row) -> dict:
    return {
        "id": row.id,
        "address": row.address,
        "title": row.title,
        "brief": row.brief,
        "keyword": row.target.keyword,
        "keyword_source": row.target.source,
        "keyword_better": row.target.better,
        "keyword_position": row.keyword_position,
        "keyword_shared": row.shared,
        "now": row.found,
        "before": row.found["previous"] if row.found else None,
        "queries": row.queries if row.found else None,
    }


def _search(asked: Asked, site_id: UUID) -> dict | None:
    stand, chosen = asked.stand, asked.dates
    if stand is None:
        return None
    out = sitepages.left_out(asked.workspace, site_id, chosen.periods) if chosen else None
    missing = out["missing"] if out else []
    spans = [{"start": start, "end": end} for start, end in chosen.periods] if chosen else []
    return {
        "state": stand.state,
        "importing": stand.importing,
        "days_done": stand.days_done,
        "days_total": stand.days_total,
        "problem": stand.problem,
        "range": chosen.range if chosen else "",
        "compare": chosen.compare if chosen else "",
        "ranges": chosen.ranges if chosen else [],
        "compares": chosen.compares if chosen else [],
        "period": spans[0] if spans else None,
        "before": spans[1] if len(spans) > 1 else None,
        "missing": {"days": len(missing), "first": missing[0], "last": missing[-1]} if missing else None,
        "partial": bool(out and out["partial"]),
    }


@router.get("/sites/{site_id}/pages", response=PagesOut)
def list_pages(request: HttpRequest, site_id: UUID, given: Query[AskedIn], page: int = 1):
    try:
        with query.answering():
            asked = _asked(request, site_id, given.range, given.compare)
            rows, everything = _rows(asked, site_id, given)
            search = _search(asked, site_id)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    # The last page when the one asked for has gone, as rows leave a filtered list.
    page = min(max(page, 1), max(1, -(-len(rows) // PAGE_SIZE)))
    start = (page - 1) * PAGE_SIZE
    return {
        "rows": [_row(row) for row in rows[start : start + PAGE_SIZE]],
        "total": len(rows),
        "all": len(everything),
        "unread": sum(not row.title for row in everything),
        "page": page,
        "page_size": PAGE_SIZE,
        "cost": budget.estimate_build("build_brief", None) + budget.estimate_import(),
        "search": search,
    }


@router.get("/sites/{site_id}/pages.csv", response={200: None})
def export_pages(request: HttpRequest, site_id: UUID, given: Query[AskedIn]):
    """The whole list, with its filters and in its order."""
    try:
        with query.answering():
            asked = _asked(request, site_id, given.range, given.compare)
            rows, _everything = _rows(asked, site_id, given)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    out = io.StringIO()
    table = csv.writer(out)
    compared = asked.periods is not None and len(asked.periods) > 1
    head = ["Title", "Address", "Target keyword"]
    if asked.periods:
        head += ["Keyword position", "Clicks", "Impressions", "CTR", "Position", "Queries"]
    if compared:
        head += ["Clicks before", "Impressions before", "CTR before", "Position before"]
    table.writerow(head)
    for row in rows:
        cells: list = [_safe(row.title), _safe(row.address), _safe(row.target.keyword)]
        if row.found:
            cells += [row.keyword_position, *(row.found[m] for m in query.METRICS), row.queries]
            if compared:
                cells += [row.found["previous"][m] for m in query.METRICS]
        table.writerow(cells)
    # The mark tells a spreadsheet it is UTF-8.
    response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="pages.csv"'
    return response


def _safe(text: str) -> str:
    return f"'{text}" if text.startswith(_RUN) else text


@router.get("/sites/{site_id}/pages/{page_id}", response=PageOut)
def get_page(
    request: HttpRequest,
    site_id: UUID,
    page_id: UUID,
    range: Literal["28", "91", "all"] = "28",
    compare: Literal["previous", "last_year"] = "previous",
):
    """A page's figures over time and its searches. Both empty without figures."""
    try:
        with query.answering():
            asked = _asked(request, site_id, range, compare)
            listed = SitePage.objects.in_workspace(asked.workspace).filter(site_id=site_id, page_id=page_id)
            if not listed.exists() or not Page.objects.in_workspace(asked.workspace).filter(id=page_id):
                raise HttpError(404, PAGE_GONE)
            if asked.periods is None:
                return {"points": [], "searches": []}
            return sitepages.one(asked.workspace, site_id, page_id, asked.periods)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


class KeywordIn(Schema):
    # Empty to go back to the one suggested.
    keyword: str = Field(max_length=KEYWORD_MAX)


@router.put("/sites/{site_id}/pages/{page_id}/keyword", response={204: None})
def choose_keyword(request: HttpRequest, site_id: UUID, page_id: UUID, payload: KeywordIn):
    """Give a page the target keyword a person chose, or let go of theirs."""
    place = allowed(request, Action.SEE_ALL)
    if not place.allows(Action.CHANGE):
        raise HttpError(403, refusal(Action.CHANGE))
    workspace, keyword = place.workspace, " ".join(payload.keyword.split())
    with transaction.atomic():
        # The workspace, the site, then the page, as every write that points at them.
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.CHANGE, workspace):
            raise HttpError(403, refusal(Action.CHANGE))
        try:
            sites_api.hold(workspace.id, site_id)
            sites_api.page_held(workspace.id, site_id, page_id)
        except HttpError:
            raise HttpError(404, PAGE_GONE) from None
        own = PageKeyword.objects.in_workspace(workspace)
        if keyword:
            own.update_or_create(
                workspace=workspace, site_id=site_id, page_id=page_id, defaults={"keyword": keyword}
            )
        else:
            own.filter(site_id=site_id, page_id=page_id).delete()
    return Status(204, None)
