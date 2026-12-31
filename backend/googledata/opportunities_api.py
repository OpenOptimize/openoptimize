"""The Opportunities screen, for owners and admins as it is made of Search Console figures. See
docs/decisions/0114."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from sharing import tables
from sharing.tables import Column
from sites import api as sites_api
from sites import limits, optimizing, scoring
from sites.models import DismissedPage, Site, SitePage
from usage import budget

from . import exports, keywords, opportunities, query, sitepages
from .sitepages_api import (
    FIRST_UP,
    PAGE_SIZE,
    Asked,
    RowOut,
    RunOut,
    SearchOut,
    _asked,
    _filters,
    _row,
    _search,
    last_run,
    market,
)
from .sites_api import GONE

router = Router(auth=django_auth)

Why = Literal["losing", "close"]
REASONS = {"losing": "losing clicks", "close": "close to the top"}


class ListIn(Schema):
    q: str = ""
    # A list of `FilterIn`, as JSON.
    filters: str = "[]"
    why: Why | None = None
    # Left out, by potential clicks, or by impressions until those can be worked out.
    sort: (
        Literal["title", "keyword", "why", "potential", "score", "clicks", "impressions", "ctr", "position"]
        | None
    ) = None
    direction: Literal["asc", "desc"] | None = None
    # Whether titles are shown. By title is by address without them.
    titles: bool = True
    # Those someone took off the list, in place of the list.
    dismissed: bool = False
    page: int = 1


class EstimateOut(Schema):
    clicks: int
    lost: int
    impressions: int | None
    now: int | None
    position: float | None
    then: int | None


class OpportunityOut(RowOut):
    why: list[Why]
    # None with too little data in the site to say.
    estimate: EstimateOut | None


class OpportunitiesOut(Schema):
    rows: list[OpportunityOut]
    # How many match, how many there are, and how many of them were taken off the list.
    total: int
    all: int
    dismissed: int
    # How many pages the site has at all, and how many of those have no title yet.
    pages: int
    unread: int
    page: int
    page_size: int
    # The share of people who click on this site at position 3. None with too little data.
    rate: float | None
    cost: float
    cost_paid: float
    scoring: RunOut | None
    search: SearchOut


def _place(request: HttpRequest) -> Workspace:
    return allowed(request, Action.MANAGE).workspace


@dataclass(frozen=True)
class Listed:
    """The list as it is asked for: every page that matches, in order."""

    asked: Asked
    search: dict
    match: list[sitepages.Row]
    # How many are on it before they are narrowed, how many were taken off, and every page there is.
    listed: int
    dismissed: int
    rows: list[sitepages.Row]
    rate: float | None
    estimates: dict
    run: dict | None
    site: Site
    # As `sitepages.known` gives it.
    known: list[bool]


def _listed(request: HttpRequest, site_id: UUID, given: ListIn) -> Listed:
    workspace = _place(request)
    filters = _filters(given.filters)
    try:
        with query.answering():
            asked = _asked(request, site_id, "28", "previous")
            search = _search(asked, site_id) or {}
            # With the rows, so a run that has ended never comes beside a score from before it did.
            run = last_run(workspace, site_id)
            rows, rate, estimates = found(workspace, site_id, asked.periods, asked.stand.last)
            gone = set(
                DismissedPage.objects.in_workspace(workspace)
                .filter(site_id=site_id)
                .values_list("page_id", flat=True)
            )
            worth = [row for row in rows if row.why]
            listed = [row for row in worth if (row.id in gone) == given.dismissed]
            match = [row for row in listed if given.why is None or given.why in row.why]
            match = sitepages.narrowed(match, given.q, [sitepages.Filter(**f.dict()) for f in filters])
            site = exports.site_of(workspace, site_id)
            known = sitepages.known(workspace, site_id, asked.periods)
    except (query.Refused, sitepages.Refused) as e:
        raise HttpError(400, str(e)) from None
    sort = given.sort or ("potential" if rate is not None else "impressions")
    down = (given.direction or ("asc" if sort in (*FIRST_UP, "why") else "desc")) == "desc"
    match = sitepages.ordered(match, sitepages.shown_as(sort, given.titles), down)
    dismissed = sum(row.id in gone for row in worth)
    return Listed(asked, search, match, len(listed), dismissed, rows, rate, estimates, run, site, known)


@router.get("/sites/{site_id}/opportunities", response=OpportunitiesOut)
def list_opportunities(request: HttpRequest, site_id: UUID, given: Query[ListIn]):
    said = _listed(request, site_id, given)
    page = min(max(given.page, 1), max(1, -(-len(said.match) // PAGE_SIZE)))
    shown = said.match[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    return {
        "rows": out(said.asked.workspace, site_id, shown, said.estimates, said.known),
        "total": len(said.match),
        "all": said.listed,
        "dismissed": said.dismissed,
        "pages": len(said.rows),
        "unread": sum(not row.title for row in said.rows),
        "page": page,
        "page_size": PAGE_SIZE,
        "rate": said.rate,
        "cost": budget.estimate_build("build_brief", None) + budget.estimate_import(),
        "cost_paid": budget.estimate_import(),
        "scoring": said.run,
        "search": said.search,
    }


@router.get("/sites/{site_id}/opportunities.csv", response={200: None})
def export_opportunities(request: HttpRequest, site_id: UUID, given: Query[ListIn]):
    """The whole list, with its filters and in its order."""
    return _export(request, site_id, given, "csv")


@router.get("/sites/{site_id}/opportunities.xlsx", response={200: None})
def export_opportunities_to_excel(request: HttpRequest, site_id: UUID, given: Query[ListIn]):
    """The same, for Excel."""
    return _export(request, site_id, given, "xlsx")


def _export(request: HttpRequest, site_id: UUID, given: ListIn, as_: tables.Format) -> HttpResponse:
    said = _listed(request, site_id, given)
    periods = said.asked.periods
    compared = periods is not None and len(periods) > 1
    known = [*said.known, False]

    def cells(row: sitepages.Row) -> list:
        was = row.found["previous"] if row.found and known[1] else None
        before = exports.cells(was, True) if compared else []
        return [
            row.title,
            row.address,
            row.target.keyword,
            row.keyword_position,
            " and ".join(REASONS[why] for why in row.why).capitalize(),
            row.potential,
            row.score,
            *exports.cells(row.found if known[0] else None, True),
            *before,
        ]

    sheet = tables.Sheet(
        "Opportunities",
        [
            Column("Title"),
            Column("Address"),
            Column("Target keyword"),
            Column("Keyword position", "decimal"),
            Column("Why"),
            Column("Potential clicks", "count"),
            Column("Content score", "count"),
            *exports.figures(True, compared),
        ],
        (cells(row) for row in said.match),
        exports.facts(
            said.site,
            periods,
            ("List", "Dismissed pages" if given.dismissed else "Pages to optimize"),
            ("Why", REASONS[given.why].capitalize() if given.why else ""),
            ("Search", given.q.strip()),
            ("Filters", exports.filters(_filters(given.filters))),
        ),
        [*exports.left_out(said.search), exports.ESTIMATE if said.rate is not None else exports.NO_ESTIMATE],
    )
    return tables.answer(sheet, as_, said.site.name, "opportunities", exports.dated(periods))


def found(workspace, site_id, periods, last) -> tuple[list[sitepages.Row], float | None, dict]:
    """Every page of the site, judged by its limits."""
    rows = sitepages.everything(workspace, site_id, periods, last)
    site = Site.objects.in_workspace(workspace).get(id=site_id)
    missing = sitepages.left_out(workspace, site_id, periods)["missing"] if periods else []
    rate, estimates = opportunities.judge(workspace, site_id, rows, periods, limits.of(site), missing)
    return rows, rate, estimates


def out(workspace, site_id, rows: list[sitepages.Row], estimates: dict, known: list[bool]) -> list[dict]:
    wanted = {keywords.spelled(row.target.keyword) for row in rows}
    paid = scoring.paid_for(workspace, wanted, *market(workspace, site_id))
    return [{**_row(row, paid, known), "why": row.why, "estimate": estimates.get(row.id)} for row in rows]


# --- taking pages off the list ------------------------------------------------------------


class DismissIn(Schema):
    pages: list[UUID] = Field(min_length=1)
    # Put them back on it.
    back: bool = False


@router.post("/sites/{site_id}/opportunities/dismiss", response={204: None})
def dismiss_pages(request: HttpRequest, site_id: UUID, payload: DismissIn):
    """Pages no longer in the site are passed over: they are off the list already."""
    workspace = _place(request)
    with transaction.atomic():
        # The workspace, the site, then the pages, as every write that points at them.
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.MANAGE, workspace):
            raise HttpError(403, refusal(Action.MANAGE))
        try:
            sites_api.hold(workspace.id, site_id)
        except HttpError:
            raise HttpError(404, GONE) from None
        own = DismissedPage.objects.in_workspace(workspace).filter(site_id=site_id)
        if payload.back:
            own.filter(page_id__in=payload.pages).delete()
            return Status(204, None)
        listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page_id__in=payload.pages)
        for page_id in sorted(listed.values_list("page_id", flat=True), key=str):
            sites_api.page_held(workspace.id, site_id, page_id)
            own.get_or_create(workspace=workspace, site_id=site_id, page_id=page_id)
    return Status(204, None)


# --- starting work on several -------------------------------------------------------------


class OptimizeIn(Schema):
    pages: list[UUID] = Field(min_length=1)


class OptimizeStartIn(OptimizeIn):
    # The most the person was told it could cost.
    agreed: Decimal
    # The guest to give the briefs to.
    writer: UUID | None = None


class OptimizeCostOut(Schema):
    # How many need a brief, have one, and can't have one without a target keyword.
    to_build: int
    have_brief: int
    without_keyword: int
    cost: float


class OptimizedOut(Schema):
    built: int
    given: int


def _to_optimize(request: HttpRequest, site_id: UUID, pages: list[UUID]):
    try:
        with query.answering():
            asked = _asked(request, site_id, "28", "previous")
            if not allowed(request, Action.SEE_ALL).allows(Action.CHANGE):
                raise HttpError(403, refusal(Action.CHANGE))
            last = asked.stand.last if asked.stand else None
            rows = sitepages.everything(asked.workspace, site_id, None, last)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    chosen = [row for row in rows if row.id in set(pages)]
    # In the order they were given, which is the order they are built in.
    chosen.sort(key=lambda row: pages.index(row.id))
    have = [row.brief for row in chosen if row.brief]
    new = [row for row in chosen if not row.brief]
    wanted = [scoring.Wanted(row.id, row.target.keyword) for row in new if row.target.keyword]
    return asked.workspace, wanted, have, len(new) - len(wanted)


@router.post("/sites/{site_id}/optimise/cost", response=OptimizeCostOut)
def cost_of_optimizing(request: HttpRequest, site_id: UUID, payload: OptimizeIn):
    """What a brief for each of these pages could cost at most. Spends nothing."""
    workspace, wanted, have, without = _to_optimize(request, site_id, payload.pages)
    most = scoring.estimate(workspace, wanted, *market(workspace, site_id))
    return {"to_build": len(wanted), "have_brief": len(have), "without_keyword": without, "cost": most}


@router.post("/sites/{site_id}/optimise", response={202: OptimizedOut})
def optimize_pages(request: HttpRequest, site_id: UUID, payload: OptimizeStartIn, over_budget: bool = False):
    """Build a brief for each of these pages without one, once the person has agreed to the cost."""
    workspace, wanted, have, _without = _to_optimize(request, site_id, payload.pages)
    if not wanted and not (have and payload.writer):
        raise HttpError(400, "None of those pages needs a brief that can be built.")
    try:
        said = optimizing.start(
            workspace,
            request.user,
            site_id,
            wanted,
            have,
            *market(workspace, site_id),
            agreed=payload.agreed,
            go_ahead=over_budget,
            writer=payload.writer,
        )
    except optimizing.NoWriter:
        raise HttpError(404, "Guest not found") from None
    except scoring.NotAllowed:
        raise HttpError(403, refusal(Action.CHANGE)) from None
    except scoring.CostsMore:
        raise HttpError(409, "This could now cost more. Check the new cost and try again.") from None
    if said is None:
        raise HttpError(404, GONE)
    return Status(202, {"built": said.built, "given": said.given})
