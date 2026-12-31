"""Content ideas, the second list of the Opportunities screen, for owners and admins as it is made
of Search Console figures. See docs/decisions/0115."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import refusal
from accounts.models import Workspace, hold_workspace
from sharing import tables
from sharing.tables import Column
from sites import api as sites_api
from sites import optimizing, scoring
from sites.models import DismissedIdea, Site
from usage import budget

from . import exports, ideas, keywords, performance, query, sitepages
from .models import Source
from .opportunities_api import _place
from .sitepages_api import PAGE_SIZE, Asked, SearchOut, _asked, _search, market
from .sites_api import GONE

router = Router(auth=django_auth)

Keyword = Annotated[str, Field(min_length=1, max_length=ideas.LONGEST)]


class ListIn(Schema):
    q: str = ""
    sort: Literal["query", "impressions", "position"] = "impressions"
    direction: Literal["asc", "desc"] | None = None
    # Those someone took off the list, in place of the list.
    dismissed: bool = False
    page: int = 1


class IdeaOut(Schema):
    keyword: str
    impressions: int
    position: float
    # What Google shows for it now, and which of the site's pages that is, if it is one.
    address: str
    page: UUID | None
    title: str
    brief: UUID | None
    # A brief for it costs nothing more.
    paid: bool


class IdeasOut(Schema):
    rows: list[IdeaOut]
    total: int
    all: int
    dismissed: int
    # How many pages the site has at all.
    pages: int
    page: int
    page_size: int
    cost: float
    search: SearchOut


@dataclass(frozen=True)
class Listed:
    """The list as it is asked for: every idea that matches, in order, and those to show."""

    workspace: Workspace
    site: Site
    asked: Asked
    search: dict
    match: list[ideas.Idea]
    # How many are on it before they are narrowed, and how many were taken off.
    listed: int
    dismissed: int
    pages: int
    page: int
    rows: list[dict]


def _listed(request: HttpRequest, site_id: UUID, given: ListIn, *, every: bool = False) -> Listed:
    workspace = _place(request)
    try:
        with query.answering():
            asked = _asked(request, site_id, "28", "none")
            search = _search(asked, site_id) or {}
            last = asked.stand.last if asked.stand else None
            rows = sitepages.everything(workspace, site_id, None, last)
            site = exports.site_of(workspace, site_id)
            ending = site.title_suffix
            found = ideas.found(workspace, site_id, asked.periods[0], rows, ending) if asked.periods else []
            own = DismissedIdea.objects.in_workspace(workspace).filter(site_id=site_id)
            gone = set(own.values_list("keyword", flat=True))
            listed = [idea for idea in found if (idea.keyword in gone) == given.dismissed]
            words = keywords.spelled(given.q).split()
            match = [idea for idea in listed if all(word in idea.keyword for word in words)]
            _sort(match, given)
            page = min(max(given.page, 1), max(1, -(-len(match) // PAGE_SIZE)))
            shown = match if every else match[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
            at, pages = {}, {}
            if shown:
                screen = performance.Asked(Source.WEB, asked.periods[:1])
                at = performance.page_for(workspace, site_id, screen, [i.keyword for i in shown])
                pages = performance.pages_at(workspace, site_id, list(at.values()))
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    titles = {row.id: row.title for row in rows}

    def out(idea: ideas.Idea) -> dict:
        address = at.get(idea.keyword, "")
        page_id = pages.get(address)
        return {
            "keyword": idea.keyword,
            "impressions": idea.impressions,
            "position": idea.position,
            "address": address,
            "page": page_id,
            "title": titles.get(page_id, "") if page_id else "",
            "brief": idea.brief,
        }

    dismissed = sum(idea.keyword in gone for idea in found)
    told = [out(idea) for idea in shown]
    return Listed(workspace, site, asked, search, match, len(listed), dismissed, len(rows), page, told)


@router.get("/sites/{site_id}/ideas", response=IdeasOut)
def list_ideas(request: HttpRequest, site_id: UUID, given: Query[ListIn]):
    said = _listed(request, site_id, given)
    wanted = {row["keyword"] for row in said.rows}
    paid = scoring.paid_for(said.workspace, wanted, *market(said.workspace, site_id))
    return {
        "rows": [{**row, "paid": row["keyword"] in paid} for row in said.rows],
        "total": len(said.match),
        "all": said.listed,
        "dismissed": said.dismissed,
        "pages": said.pages,
        "page": said.page,
        "page_size": PAGE_SIZE,
        "cost": budget.estimate_build("build_brief", None),
        "search": said.search,
    }


@router.get("/sites/{site_id}/ideas.csv", response={200: None})
def export_ideas(request: HttpRequest, site_id: UUID, given: Query[ListIn]):
    """The whole list, with its search and in its order."""
    return _export(request, site_id, given, "csv")


@router.get("/sites/{site_id}/ideas.xlsx", response={200: None})
def export_ideas_to_excel(request: HttpRequest, site_id: UUID, given: Query[ListIn]):
    """The same, for Excel."""
    return _export(request, site_id, given, "xlsx")


def _export(request: HttpRequest, site_id: UUID, given: ListIn, as_: tables.Format) -> HttpResponse:
    said = _listed(request, site_id, given, every=True)
    notes = exports.left_out(said.search)
    if periods := said.asked.periods:
        # They come from the queries, which can lack other days than the pages do.
        screen = performance.Asked(Source.WEB, periods[:1])
        try:
            with query.answering():
                found = performance.table(
                    said.workspace, site_id, screen, performance.Listed("queries"), 1, 0
                )
        except query.Refused as e:
            raise HttpError(400, str(e)) from None
        notes = [n for n in exports.left_out(said.search, found) if n != exports.SOME] + [exports.RARE_IDEAS]
    sheet = tables.Sheet(
        "Content ideas",
        [
            Column("Query"),
            Column("Impressions", "count"),
            Column("Position", "decimal"),
            Column("Shown now"),
            Column("Title"),
            Column("Has a brief"),
        ],
        (
            [
                r["keyword"],
                r["impressions"],
                r["position"],
                r["address"],
                r["title"],
                "Yes" if r["brief"] else "No",
            ]
            for r in said.rows
        ),
        exports.facts(
            said.site,
            said.asked.periods,
            ("List", "Dismissed ideas" if given.dismissed else "Content ideas"),
            ("Search", given.q.strip()),
        ),
        notes,
    )
    return tables.answer(sheet, as_, said.site.name, "content ideas", exports.dated(said.asked.periods))


def _sort(found: list[ideas.Idea], given: ListIn) -> None:
    """They come in with the most shown first, which settles a tie."""
    down = (given.direction or ("desc" if given.sort == "impressions" else "asc")) == "desc"
    name = "keyword" if given.sort == "query" else given.sort
    found.sort(key=lambda idea: getattr(idea, name), reverse=down)


class IdeasIn(Schema):
    ideas: list[Keyword] = Field(min_length=1)


class DismissIn(IdeasIn):
    # Put them back on the list.
    back: bool = False


class StartIn(IdeasIn):
    # The most the person was told it could cost.
    agreed: Decimal


class CostOut(Schema):
    to_build: int
    have_brief: int
    cost: float


class StartedOut(Schema):
    built: int


@router.post("/sites/{site_id}/ideas/dismiss", response={204: None})
def dismiss_ideas(request: HttpRequest, site_id: UUID, payload: DismissIn):
    workspace = _place(request)
    texts = sorted({keywords.spelled(text) for text in payload.ideas} - {""})
    with transaction.atomic():
        # The workspace, then the site, as every write that points at them.
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.MANAGE, workspace):
            raise HttpError(403, refusal(Action.MANAGE))
        try:
            sites_api.hold(workspace.id, site_id)
        except HttpError:
            raise HttpError(404, GONE) from None
        own = DismissedIdea.objects.in_workspace(workspace).filter(site_id=site_id)
        if payload.back:
            own.filter(keyword__in=texts).delete()
        else:
            for text in texts:
                own.get_or_create(workspace=workspace, site_id=site_id, keyword=text)
    return Status(204, None)


def _here(request: HttpRequest, site_id: UUID):
    workspace = _place(request)
    if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
        raise HttpError(404, GONE)
    return workspace


@router.post("/sites/{site_id}/ideas/cost", response=CostOut)
def cost_of_ideas(request: HttpRequest, site_id: UUID, payload: IdeasIn):
    """What a brief for each of these could cost at most. Spends nothing."""
    workspace = _here(request, site_id)
    asked = {keywords.spelled(text) for text in payload.ideas} - {""}
    wanted = optimizing.without_brief(workspace, site_id, sorted(asked))
    most = optimizing.cost_of_new(workspace, wanted, *market(workspace, site_id))
    return {"to_build": len(wanted), "have_brief": len(asked) - len(wanted), "cost": most}


@router.post("/sites/{site_id}/ideas/briefs", response={202: StartedOut})
def build_ideas(request: HttpRequest, site_id: UUID, payload: StartIn, over_budget: bool = False):
    """Build a brief for each of these the site has none for, once the person has agreed to the cost."""
    workspace = _here(request, site_id)
    texts = [text for text in map(keywords.spelled, payload.ideas) if text]
    try:
        built = optimizing.start_new(
            workspace,
            request.user,
            site_id,
            texts,
            *market(workspace, site_id),
            agreed=payload.agreed,
            go_ahead=over_budget,
        )
    except scoring.NotAllowed:
        raise HttpError(403, refusal(Action.CHANGE)) from None
    except scoring.CostsMore:
        raise HttpError(409, "This could now cost more. Check the new cost and try again.") from None
    if built is None:
        raise HttpError(404, GONE)
    return Status(202, {"built": built})
