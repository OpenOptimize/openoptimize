"""The Pages screen. See docs/decisions/0110.

Anyone who sees every brief can see a site's pages. Their Search Console figures are for owners
and admins, as everywhere (docs/decisions/0071): for anyone else they are left out."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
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
from sharing import tables
from sharing.tables import Column
from sites import api as sites_api
from sites import scoring
from sites.models import KEYWORD_MAX, Page, PageKeyword, SiteMarket, SitePage
from usage import budget

from . import exports, keywords, kinds, properties, query, sitepages
from .models import Source
from .sites_api import GONE

router = Router(auth=django_auth)

PAGE_SIZE = 50
# Read best from the lowest: A to Z, and the highest position.
FIRST_UP = ("title", "address", "keyword", "keyword_position", "position")
PAGE_GONE = "That page is no longer in the site."
DAYS = r"\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}"
Range = Annotated[str, Field(pattern=rf"^(7|28|91|182|365|487|this_month|last_month|this_year|all|{DAYS})$")]
Compare = Annotated[str, Field(pattern=rf"^(previous|last_year|none|{DAYS})$")]
Sort = Literal[
    "title",
    "address",
    "keyword",
    "keyword_position",
    "score",
    "clicks",
    "impressions",
    "ctr",
    "position",
    "queries",
]
PAGE_COLUMNS = (
    Column("Title"),
    Column("Address"),
    Column("Target keyword"),
    Column("Content score", "count"),
    Column("Scored for"),
    Column("Scored on", "day"),
)


class FilterIn(Schema):
    on: Literal[
        "title",
        "address",
        "keyword",
        "keyword_position",
        "step",
        "score",
        "score_state",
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
    range: Range = "28"
    compare: Compare = "previous"
    q: str = ""
    # A list of `FilterIn`, as JSON.
    filters: str = "[]"
    # Left out, by clicks, or by title without figures.
    sort: Sort | None = None
    direction: Literal["asc", "desc"] | None = None
    # Whether titles are shown. By title is by address without them.
    titles: bool = True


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
    # The content score of the live page. None until it is scored.
    score: int | None
    score_at: datetime | None
    # Its target keyword has changed since.
    score_old: bool
    # Why the last try to score it failed.
    score_error: str
    # That was the site turning the read away, which its owner can put right.
    score_refused: bool
    # The brief for its keyword was built to score it, so building one costs nothing more.
    paid: bool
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
    # The dates with a name that can be chosen, the first and last day with figures, and the days
    # between without any.
    spans: dict[str, PeriodOut]
    first: date | None
    last: date | None
    empty: list[date]
    period: PeriodOut | None
    before: PeriodOut | None
    missing: MissingOut | None
    # Whether figures can be too low for another reason.
    partial: bool


class RunOut(Schema):
    """The site's last scoring run."""

    state: Literal["queued", "running", "done", "stopped", "failed"]
    total: int
    done: int
    failed: int
    error: str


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
    # With the brief paid for already, as the page was scored: only reading the page.
    cost_paid: float
    # None before the first, and once an old one is cleared away.
    scoring: RunOut | None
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
    part_before: bool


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


def _filters(said: str) -> list[FilterIn]:
    try:
        return TypeAdapter(list[FilterIn]).validate_json(said)
    except ValidationError:
        raise HttpError(400, "Those filters can't be read. Clear them and try again.") from None


def _rows(asked: Asked, site_id: UUID, given: AskedIn) -> tuple[list[sitepages.Row], list[sitepages.Row]]:
    """Those that match, in order, and all of them."""
    filters = _filters(given.filters)
    everything = sitepages.everything(
        asked.workspace, site_id, asked.periods, asked.stand.last if asked.stand else None
    )
    # One by a change is kept for when there is a fair one again.
    if not sitepages.even(asked.periods or []):
        filters = [f for f in filters if not f.on.endswith("_change")]
    try:
        rows = sitepages.narrowed(everything, given.q, [sitepages.Filter(**f.dict()) for f in filters])
    except sitepages.Refused as e:
        raise HttpError(400, str(e)) from None
    sort = given.sort or ("clicks" if asked.periods else "title")
    # Best first: the most clicks, the highest position, A to Z.
    down = (given.direction or ("asc" if sort in FIRST_UP else "desc")) == "desc"
    return sitepages.ordered(rows, sitepages.shown_as(sort, given.titles), down), everything


def _row(row: sitepages.Row, paid: set[str], known: list[bool]) -> dict:
    """`known` is as `sitepages.known` gives it."""
    now = row.found if known and known[0] else None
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
        "score": row.score,
        "score_at": row.measured,
        "score_old": row.score_old,
        "score_error": row.score_error,
        "score_refused": row.score_error == scoring.TURNED_AWAY,
        "paid": keywords.spelled(row.target.keyword) in paid,
        "now": now,
        "before": row.found["previous"] if row.found and known[1:] == [True] else None,
        "queries": row.queries if now else None,
    }


def market(workspace: Workspace, site_id: UUID) -> tuple[str, str]:
    """The country and language the site's pages are scored in: its main market, as Optimize uses."""
    found = SiteMarket.objects.in_workspace(workspace).filter(site_id=site_id)
    for place in found.order_by("-is_primary", "position").values_list("country", "language"):
        return place
    return "AU", "en"


def last_run(workspace: Workspace, site_id: UUID) -> dict | None:
    job = scoring.latest(workspace, site_id)
    if job is None:
        return None
    said = job.result or {}
    return {
        "state": "stopped" if said.get("stopped") else job.status,
        "total": len(job.payload["pages"]),
        "done": said.get("done", 0),
        "failed": said.get("failed", 0),
        "error": said.get("error", ""),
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
        "spans": {name: {"start": s, "end": e} for name, (s, e) in chosen.spans.items()} if chosen else {},
        "first": chosen.first if chosen else None,
        "last": chosen.last if chosen else None,
        "empty": [day for day in stand.empty if day > chosen.first] if chosen else [],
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
            known = sitepages.known(asked.workspace, site_id, asked.periods)
            # With the rows, so a run that has ended never comes beside a score from before it did.
            run = last_run(asked.workspace, site_id)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    # The last page when the one asked for has gone, as rows leave a filtered list.
    page = min(max(page, 1), max(1, -(-len(rows) // PAGE_SIZE)))
    start = (page - 1) * PAGE_SIZE
    listed = rows[start : start + PAGE_SIZE]
    wanted = {keywords.spelled(row.target.keyword) for row in listed}
    paid = scoring.paid_for(asked.workspace, wanted, *market(asked.workspace, site_id))
    return {
        "rows": [_row(row, paid, known) for row in listed],
        "total": len(rows),
        "all": len(everything),
        "unread": sum(not row.title for row in everything),
        "page": page,
        "page_size": PAGE_SIZE,
        "cost": budget.estimate_build("build_brief", None) + budget.estimate_import(),
        "cost_paid": budget.estimate_import(),
        "scoring": run,
        "search": search,
    }


@router.get("/sites/{site_id}/pages.csv", response={200: None})
def export_pages(request: HttpRequest, site_id: UUID, given: Query[AskedIn]):
    """The whole list, with its filters and in its order."""
    return _export_pages(request, site_id, given, "csv")


@router.get("/sites/{site_id}/pages.xlsx", response={200: None})
def export_pages_to_excel(request: HttpRequest, site_id: UUID, given: Query[AskedIn]):
    """The same, for Excel."""
    return _export_pages(request, site_id, given, "xlsx")


def _export_pages(request: HttpRequest, site_id: UUID, given: AskedIn, as_: tables.Format) -> HttpResponse:
    try:
        with query.answering():
            asked = _asked(request, site_id, given.range, given.compare)
            rows, _everything = _rows(asked, site_id, given)
            search = _search(asked, site_id)
            known = [*sitepages.known(asked.workspace, site_id, asked.periods), False]
            site = exports.site_of(asked.workspace, site_id)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    compared = asked.periods is not None and len(asked.periods) > 1
    columns = [*PAGE_COLUMNS]
    if asked.periods:
        columns += [Column("Keyword position", "decimal")]
        columns += exports.figures(True, compared, [Column("Queries", "count")])

    def cells(row: sitepages.Row) -> list:
        own: list = [row.title, row.address, row.target.keyword, row.score, row.scored_for]
        own.append(row.measured.date() if row.measured else None)
        if asked.periods:
            now = row.found if known[0] else None
            own += [row.keyword_position, *exports.cells(now, True), row.queries if now else None]
            if compared:
                own += exports.cells(row.found["previous"] if row.found and known[1] else None, True)
        return own

    # As `_rows` leaves it out too.
    fair = sitepages.even(asked.periods or [])
    chosen = [f for f in _filters(given.filters) if fair or not f.on.endswith("_change")]
    sheet = tables.Sheet(
        "Pages",
        columns,
        (cells(row) for row in rows),
        exports.facts(site, asked.periods, ("Search", given.q.strip()), ("Filters", exports.filters(chosen))),
        exports.left_out(search),
    )
    return tables.answer(sheet, as_, site.name, "pages", exports.dated(asked.periods))


@router.get("/sites/{site_id}/pages/{page_id}/searches.csv", response={200: None})
def export_searches(
    request: HttpRequest, site_id: UUID, page_id: UUID, range: Range = "28", type: Source = Source.WEB
):
    """Every search that showed a page, not only those the page's panel has room for."""
    return _export_searches(request, site_id, page_id, range, type, "csv")


@router.get("/sites/{site_id}/pages/{page_id}/searches.xlsx", response={200: None})
def export_searches_to_excel(
    request: HttpRequest, site_id: UUID, page_id: UUID, range: Range = "28", type: Source = Source.WEB
):
    """The same, for Excel."""
    return _export_searches(request, site_id, page_id, range, type, "xlsx")


def _export_searches(
    request: HttpRequest, site_id: UUID, page_id: UUID, span: str, source: Source, as_: tables.Format
) -> HttpResponse:
    try:
        with query.answering():
            asked = _asked(request, site_id, span, "none")
            page = _page(asked.workspace, site_id, page_id)
            search = _search(asked, site_id)
            site = exports.site_of(asked.workspace, site_id)
            found, notes = [], exports.left_out(search)
            if source in sitepages.UNNAMED:
                raise query.Refused("Google gives no queries for this kind of search.")
            if asked.periods:
                periods = asked.periods[:1]
                said = sitepages.one(asked.workspace, site_id, page_id, periods, source, every=True)
                lacks = sitepages.queries_lack(asked.workspace, site_id, page_id, periods, source)
                if lacks == sitepages.days_in(periods):
                    notes = [exports.ABSENT]
                else:
                    found = said["searches"]
                    listed = {"missing": sorted(lacks), "partial": False}
                    notes = [*exports.left_out(search, listed), exports.RARE_ON_PAGE]
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    if search is None:
        raise HttpError(403, refusal(Action.MANAGE))
    placed = kinds.SOURCES[source].feed.position
    sheet = tables.Sheet(
        "Queries",
        [Column("Query"), *exports.figures(placed, False)],
        ([row["query"], *exports.cells(row, placed)] for row in found),
        exports.facts(site, asked.periods, ("Page", page.address), ("Search type", str(source.label))),
        notes,
    )
    return tables.answer(sheet, as_, site.name, "page queries", exports.dated(asked.periods))


@router.get("/sites/{site_id}/pages/{page_id}", response=PageOut)
def get_page(
    request: HttpRequest,
    site_id: UUID,
    page_id: UUID,
    range: Range = "28",
    compare: Compare = "previous",
    type: Source = Source.WEB,
):
    """A page's figures over time and its searches. Both empty without figures."""
    try:
        with query.answering():
            asked = _asked(request, site_id, range, compare)
            _page(asked.workspace, site_id, page_id)
            if asked.periods is None:
                return {"points": [], "searches": []}
            return sitepages.one(asked.workspace, site_id, page_id, asked.periods, type)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


def _page(workspace: Workspace, site_id: UUID, page_id: UUID) -> Page:
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page_id=page_id)
    page = Page.objects.in_workspace(workspace).filter(id=page_id).first()
    if page is None or not listed.exists():
        raise HttpError(404, PAGE_GONE)
    return page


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


# --- content scores -----------------------------------------------------------------------


class ScoreIn(Schema):
    # Left out for every page not scored yet.
    pages: list[UUID] | None = None


class ScoreStartIn(ScoreIn):
    # The most the person was told it could cost.
    agreed: Decimal


class ScoreCostOut(Schema):
    pages: int
    # Asked for, but with no target keyword to be scored for.
    without_keyword: int
    cost: float


def _to_score(request: HttpRequest, site_id: UUID, given: ScoreIn) -> tuple[Asked, list[scoring.Wanted], int]:
    """The pages that can be scored, as this person sees their keywords, and how many can't."""
    try:
        with query.answering():
            asked = _asked(request, site_id, "28", "previous")
            if not allowed(request, Action.SEE_ALL).allows(Action.CHANGE):
                raise HttpError(403, refusal(Action.CHANGE))
            rows = sitepages.everything(
                asked.workspace, site_id, None, asked.stand.last if asked.stand else None
            )
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    if given.pages is None:
        chosen = [row for row in rows if row.score is None]
    else:
        ids = set(given.pages)
        chosen = [row for row in rows if row.id in ids]
    chosen.sort(key=lambda row: row.address)
    pages = [scoring.Wanted(row.id, row.target.keyword) for row in chosen if row.target.keyword]
    return asked, pages, len(chosen) - len(pages)


@router.post("/sites/{site_id}/scores/cost", response=ScoreCostOut)
def cost_of_scoring(request: HttpRequest, site_id: UUID, payload: ScoreIn):
    """What scoring these pages could cost at most. Spends nothing."""
    asked, pages, without = _to_score(request, site_id, payload)
    most = scoring.estimate(asked.workspace, pages, *market(asked.workspace, site_id))
    return {"pages": len(pages), "without_keyword": without, "cost": most}


@router.post("/sites/{site_id}/scores", response={202: RunOut})
def score_pages(request: HttpRequest, site_id: UUID, payload: ScoreStartIn, over_budget: bool = False):
    """Score pages in the background, once the person has agreed to what it could cost."""
    asked, pages, _without = _to_score(request, site_id, payload)
    if not pages:
        raise HttpError(400, "None of those pages has a target keyword. Add one first.")
    try:
        job = scoring.start(
            asked.workspace,
            request.user,
            site_id,
            pages,
            *market(asked.workspace, site_id),
            agreed=payload.agreed,
            go_ahead=over_budget,
        )
    except scoring.Busy:
        raise HttpError(409, "Pages in this site are already being scored.") from None
    except scoring.NotAllowed:
        raise HttpError(403, refusal(Action.CHANGE)) from None
    except scoring.CostsMore:
        raise HttpError(409, "This could now cost more. Check the new cost and try again.") from None
    if job is None:
        raise HttpError(404, GONE)
    return Status(202, last_run(asked.workspace, site_id))


@router.post("/sites/{site_id}/scores/stop", response={204: None})
def stop_scoring(request: HttpRequest, site_id: UUID):
    """Stop the run. Pages already scored keep their scores."""
    place = allowed(request, Action.SEE_ALL)
    if not place.allows(Action.CHANGE):
        raise HttpError(403, refusal(Action.CHANGE))
    try:
        properties._site(place.workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    scoring.stop(place.workspace, site_id)
    return Status(204, None)
