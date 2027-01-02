"""The public API, for scripts and agents, and the owner's page for its tokens and webhooks.

`v1` is reached with an access token and acts inside the token's workspace only.
`automation` is the app's own, signed-in page where owners and admins make tokens and
webhooks. See docs/decisions/0033.

A token acts as the person who made it can act now (decision 0051): it reads only the
briefs they can read, and changes only what they can change. That is asked of `access`
on every request, so a token whose maker became a viewer can no longer change anything.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpRequest
from django.utils import timezone
from ninja import NinjaAPI, Query, Schema, Status
from ninja.errors import HttpError
from ninja.security import HttpBearer, django_auth
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.api import allowed, held
from briefs import aicheck, groups, history, jobs, links, uploads
from briefs import properties as page_properties
from briefs.api import (
    DEVICES,
    DONE,
    DONE_FILTER,
    LANGUAGES,
    MAX_ADDRESS,
    STATES,
    DraftIn,
    DraftOut,
    LinkSkipIn,
    LinksSkipped,
    MoreKeywordsIn,
    SavedOut,
    TargetsIn,
    _also,
    _draft,
    _lock_build_queue,
    _queue_more_keywords,
    _queue_selected_pages,
    _room_to_build,
    _save_draft,
    _set_done,
    _skip_link,
    _workspace_brief,
    change_targets,
    in_groups,
)
from briefs.done import DoneIn, DoneOut, can_edit_draft
from briefs.groups import GroupOut
from briefs.models import Brief, Draft, Folder, Tag
from briefs.properties import PropertiesOut
from engine import BUILDER_VERSION, scorer
from engine.serp import LOCATIONS
from publishing import choices, connect, times
from publishing import send as sending
from publishing.api import TermIn, said_plainly
from publishing.models import Publication, PublishAttempt, PublishConnection
from sites import api as sites_api
from usage import access as usage_access
from usage import budget
from usage.api import CostOut, brief_cost

from . import webhooks
from .alertsdata import router as alerts_router
from .allsites import router as all_sites_router
from .analyticsdata import router as analytics_router
from .bingdata import router as bing_router
from .changes import router as changes_router
from .crawlerdata import router as crawler_router
from .indexing import router as indexing_router
from .links import router as links_router
from .models import EVENTS, TOKEN_START, ApiToken, Webhook, WebhookDelivery, hash_token
from .reports import router as reports_router
from .searchdata import router as search_router
from .shapes import attempt_out, bearer_properties, full, publication_out, summary
from .sharingdata import router as sharing_router
from .sitegroups import router as groups_router

MAX_PAGE_SIZE = 200
BLOCK_TYPES = Literal["h1", "h2", "h3", "p", "li", "quote", "other", "image"]


class TokenAuth(HttpBearer):
    def authenticate(self, request: HttpRequest, token: str) -> ApiToken | None:
        if not token.startswith(TOKEN_START):
            return None
        row = (
            ApiToken.objects.select_related("workspace")
            .filter(token_hash=hash_token(token), revoked__isnull=True)
            .first()
        )
        # Access may have ended without the member-removed signal (decision 0033).
        if row is None or not access.has_access(row.created_by_id, row.workspace):
            return None
        now = timezone.now()
        if row.last_used is None or now - row.last_used > timedelta(minutes=1):
            ApiToken.objects.in_workspace(row.workspace).filter(id=row.id).update(last_used=now)
        return row


v1 = NinjaAPI(
    title="OpenOptimize API",
    version="1",
    description=(
        "Create briefs, read them, score drafts against them, send drafts to WordPress, query the "
        "Search Console figures of your sites, read the reports built on them and what changed, and see "
        "which of their pages are indexed, how fast people find them and which crawlers read them. Every "
        "request carries an access token made by a "
        "workspace owner or admin. A token acts inside its workspace only, and can do only what the "
        "person who made it can do there now."
    ),
    auth=TokenAuth(),
    urls_namespace="api_v1",
    docs_url=None,
    openapi_url="/openapi.json",
)
v1.add_router("", search_router)
v1.add_router("", analytics_router)
v1.add_router("", reports_router)
v1.add_router("", crawler_router)
v1.add_router("", links_router)
v1.add_router("", indexing_router)
v1.add_router("", groups_router)
v1.add_router("", bing_router)
v1.add_router("", alerts_router)
v1.add_router("", all_sites_router)
v1.add_router("", changes_router)
v1.add_router("", sharing_router)
automation = NinjaAPI(
    title="OpenOptimize automation settings",
    auth=django_auth,
    urls_namespace="automation",
    docs_url=None,
    openapi_url=None,
)


# --- shapes -----------------------------------------------------------------


class WorkspaceOut(Schema):
    id: UUID
    name: str


class TokenRef(Schema):
    id: UUID
    name: str
    prefix: str


class MeOut(Schema):
    workspace: WorkspaceOut
    token: TokenRef


class MarketOut(Schema):
    code: str
    name: str


class MetaOut(Schema):
    builder: str
    scorer: str
    markets: list[MarketOut]


class WeightsOut(Schema):
    coverage: float
    usage: float
    structure: float


class BriefSummary(Schema):
    id: UUID
    keyword: str
    title: str
    country: str
    language: str
    device: str
    status: str
    progress: str
    error: str
    target: int
    score: int | None
    weights: WeightsOut | None
    words: int
    folder: GroupOut | None = Field(description="The folder the brief is in, if any.")
    tags: list[GroupOut] = Field(description="The tags the brief carries.")
    done: DoneOut | None = Field(
        description="Set once the draft is marked done: when, by whom, and whether it was edited since."
    )
    created: datetime
    updated: datetime


class GroupRow(GroupOut):
    briefs: int = Field(description="How many briefs are in the folder or carry the tag.")


class TermOut(Schema):
    id: str
    term: str
    variants: list[str]
    tier: str
    weight: float
    min: int
    max: int


class FactOut(Schema):
    id: str
    text: str
    sources: list[str] = Field(description="The engines whose answers said it.")
    answers: int = Field(description="How many answers said it.")
    ticked: bool = Field(
        description="Whether the writer marked it as covered in the draft. "
        "It counts in the AI search score, not in the content score."
    )
    ignored: bool = Field(
        description="Whether someone set it aside as not for this draft. Leave it out of what you "
        "suggest. It still counts as not covered in the AI search score."
    )


class OriginalOut(Schema):
    min: int
    max: int | None = Field(
        default=None, description="Null where an older brief asked for a least number only."
    )


class WordGoalOut(Schema):
    goal: int
    original: OriginalOut = Field(description="The ranking pages' own usual range.")


class RangeOut(Schema):
    min: int
    max: int
    original: OriginalOut | None = Field(
        description="What the ranking pages gave. Null when they gave no range."
    )


class TargetsOut(Schema):
    words: WordGoalOut | None = Field(description="A guide only: it never moves the score.")
    subheadings: RangeOut | None
    paragraphs: RangeOut | None
    images: RangeOut | None


class BriefOut(BriefSummary):
    also: list[str]
    pages: list[str]
    found: list[dict] = Field(
        description="While the brief is `choosing`, the pages to pick from. `ticked` is there once a "
        "choice has been kept with them; until then `suggested` is the default choice."
    )
    pages_added: list[str] = Field(
        description="Addresses people added to the list themselves. "
        "`pages` says which of them the brief reads."
    )
    related: list[str] = Field(
        description="While the brief is `choosing`, the main keyword's related searches that it does "
        "not cover yet."
    )
    terms: list[TermOut]
    questions: list[str]
    words_guide: dict | None
    targets: TargetsOut = Field(
        description=(
            "The targets a person set in place of the ranking pages' own. Null where nobody did. A score "
            "against a changed range does not compare with the ranking pages' scores."
        )
    )
    facts: list[FactOut] = Field(
        description="Facts that at least two AI answers repeat for the keyword, with the writer's marks."
    )
    unanswered_engines: list[str] = Field(
        description=(
            "The engines that gave no usable answer when the brief was built, so no facts come from "
            "them. Google having no AI Mode answer for a search is not counted. Named as in a fact's "
            "`sources`."
        )
    )
    data: dict | None = Field(description="The whole brief as it was built, as the scorer reads it.")
    slug: str = Field(description="The draft's page address. Empty until someone sets one. Never scored.")
    properties: PropertiesOut | None = Field(
        description=(
            "The draft's excerpt, featured image and social sharing fields, "
            "with the image each mode comes to."
        )
    )
    cost: CostOut | None = Field(
        description=(
            "What the brief's builds and imports have cost in paid calls, in US dollars, split into "
            "search, AI answers and pages. Calls the cache answered cost nothing and are counted in "
            "`cached`. Null unless the token's maker can see usage (an owner)."
        )
    )


class BudgetStandingOut(Schema):
    month: str
    budget: float | None
    spent: float
    left: float | None
    estimate: float
    can_go_ahead: bool


class OverBudgetOut(Schema):
    detail: str
    budget: BudgetStandingOut


class BriefList(Schema):
    items: list[BriefSummary]
    total: int
    page: int
    page_size: int


class BriefIn(Schema):
    keyword: str = Field(min_length=1, max_length=120)
    country: str = "AU"
    language: str = "en"
    device: str = "desktop"
    also: list[str] = []
    choose_pages: bool = False
    folder: UUID | None = Field(default=None, description="A folder of this workspace to put the brief in.")
    tags: list[UUID] = Field(default=[], description="Tags of this workspace for the brief to carry.")


class PagesIn(Schema):
    urls: list[str]
    added: list[str] = Field(
        default=[], description="Addresses of your own to read as well, for pages `found` does not list."
    )
    unticked: list[str] = Field(
        default=[], description="Addresses of your own to list without reading them, to pick later."
    )


class BlockIn(Schema):
    type: BLOCK_TYPES
    text: str = ""


class ScoreIn(Schema):
    doc: dict | None = Field(default=None, description="A draft as Tiptap JSON, as the editor saves it.")
    blocks: list[BlockIn] | None = Field(
        default=None, description="A draft as a list of blocks, for text from elsewhere."
    )
    seo_title: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=1000)


class TermScore(Schema):
    id: str
    term: str
    count: int
    status: str
    min: int
    max: int


class ScoreOut(Schema):
    brief_id: UUID
    score: int
    scorer: str
    words: int
    coverage: float
    usage: float
    structure: float
    weights: WeightsOut
    terms: list[TermScore]
    checks: list[dict]
    actions: list[dict]


# --- helpers ----------------------------------------------------------------


def _token(request: HttpRequest) -> ApiToken:
    return request.auth


def _may(request: HttpRequest, action: Action, brief_id: UUID | None = None) -> None:
    """403 unless the token's maker may take this action now. A brief they can't read
    is 404, the same as one that doesn't exist."""
    token = _token(request)
    if brief_id is not None and not access.can(token.created_by_id, Action.READ, token.workspace, brief_id):
        raise HttpError(404, "Brief not found")
    if not access.can(token.created_by_id, action, token.workspace, brief_id):
        raise HttpError(403, "The person who made this token can't do that in this workspace")


def _still(request: HttpRequest, action: Action, brief_id: UUID | None = None) -> None:
    """`_may` again, inside the write's transaction before any tenant row is locked, with
    the maker's membership held (see `access.held_can`)."""
    token = _token(request)
    if not access.held_can(token.created_by_id, action, token.workspace, brief_id):
        raise HttpError(403, "The person who made this token can't do that in this workspace")


def _brief(request: HttpRequest, brief_id: UUID, action: Action = Action.READ) -> Brief:
    _may(request, action, brief_id)
    return _workspace_brief(_token(request).workspace, brief_id)


def _full(brief: Brief, token: ApiToken, host: str = "") -> dict:
    # Cost is shown to those who may see usage, as in the app; the token acts as its maker.
    sees = usage_access.can_see_usage(usage_access.role(token.created_by_id, brief.workspace))
    return {**full(brief, host), "cost": brief_cost(brief.workspace, brief.id) if sees else None}


# --- v1 ---------------------------------------------------------------------


@v1.get("/me", response=MeOut, summary="The workspace and token in use")
def me(request: HttpRequest):
    token = _token(request)
    return {"workspace": token.workspace, "token": token}


@v1.get("/meta", response=MetaOut, summary="Versions and the countries briefs can be built for")
def meta(request: HttpRequest):
    return {
        "builder": BUILDER_VERSION,
        "scorer": scorer.version()["scorer"],
        "markets": [{"code": code, "name": name} for code, (_, name, _) in LOCATIONS.items()],
    }


@v1.get("/folders", response=list[GroupRow], summary="List the workspace's folders")
def list_folders(request: HttpRequest):
    _may(request, Action.SEE_ALL)
    return groups.listing(Folder, _token(request).workspace_id)


@v1.get("/tags", response=list[GroupRow], summary="List the workspace's tags")
def list_tags(request: HttpRequest):
    _may(request, Action.SEE_ALL)
    return groups.listing(Tag, _token(request).workspace_id)


@v1.get("/briefs", response=BriefList, summary="List briefs, newest first")
def list_briefs(
    request: HttpRequest,
    q: str = "",
    state: str = "",
    page: int = 1,
    page_size: int = 50,
    folder: str = Query("", description="A folder's id, or `none` for briefs in no folder."),
    tag: str = Query("", description="A tag's id."),
):
    if state and state not in STATES and state != DONE:
        raise HttpError(400, "Unknown state")
    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    token = _token(request)
    workspace = token.workspace
    rows = access.visible_briefs(token.created_by_id, workspace, Brief.objects.in_workspace(workspace))
    rows = in_groups(rows, workspace, folder, tag)
    term = " ".join(q.split())
    if term:
        rows = rows.filter(Q(keyword__icontains=term) | Q(title__icontains=term))
    if state == DONE:
        rows = rows.filter(DONE_FILTER)
    elif state:
        rows = rows.filter(status__in=STATES[state])
    start = (page - 1) * page_size
    items = list(
        rows.select_related("draft")
        .annotate(weights_data=F("data__weights"))
        .defer("data", "found", "writer_brief", "draft__doc")
        .order_by("-created", "id")[start : start + page_size]
    )
    groups.attach(items, workspace.id)
    return {"items": [summary(b) for b in items], "total": rows.count(), "page": page, "page_size": page_size}


@v1.post("/briefs", response={201: BriefOut, 409: OverBudgetOut}, summary="Start a brief")
def create_brief(request: HttpRequest, payload: BriefIn, over_budget: bool = False):
    """The same as New brief in the app. It searches, so it costs what a brief costs on your keys.

    The brief is built in the background: read it again, or have a webhook tell you, until
    its status is `ready`, `choosing` or `failed`.

    When the workspace has a monthly budget and this build could take the month over it, the
    answer is 409 with the estimate and what is left. Send it again with `over_budget=true` to
    go ahead; only a token made by someone who is still an owner can (403 otherwise).
    """
    _may(request, Action.CHANGE)
    token = _token(request)
    workspace = token.workspace
    keyword = " ".join(payload.keyword.split())
    if not keyword:
        raise HttpError(400, "Enter a keyword")
    if payload.country not in LOCATIONS:
        raise HttpError(400, "That country is not available yet")
    if payload.language not in LANGUAGES:
        raise HttpError(400, "Only English is available in this release")
    if payload.device not in DEVICES:
        raise HttpError(400, "Choose desktop or mobile")
    also = _also(payload.also, keyword)
    kind = "find_pages" if payload.choose_pages else "build_brief"
    with transaction.atomic():
        _still(request, Action.CHANGE)
        _lock_build_queue(workspace)
        groups.hold_all(workspace.id, payload.folder, payload.tags)
        # The API can't choose a site, so a brief made through it is written for the default.
        site = sites_api.default_held(workspace.id)
        _room_to_build(workspace)
        budget.guard(workspace, token.created_by_id, budget.estimate_build(kind, also), over_budget)
        brief = Brief.objects.create(
            workspace=workspace,
            keyword=keyword,
            country=payload.country,
            language=payload.language,
            device=payload.device,
            also=also,
            choose_pages=payload.choose_pages,
            folder_id=payload.folder,
            site_id=site,
            created_by=token.created_by,
        )
        if payload.tags:
            groups.set_tags(brief, payload.tags)
        Draft.objects.create(workspace=workspace, brief=brief)
        # The token's creator is the person who asked: the job checks their access again when it runs.
        jobs.enqueue(
            workspace, jobs.kind_for(brief), jobs.build_payload(brief, token.created_by_id, token_id=token.id)
        )
        # Answered before the commit: once it lands, a worker or a delete can change the brief.
        return Status(201, _full(_workspace_brief(workspace, brief.id), token, request.get_host()))


@v1.get("/briefs/{brief_id}", response=BriefOut, summary="Read a brief, its status and its terms")
def get_brief(request: HttpRequest, brief_id: UUID):
    return _full(_brief(request, brief_id), _token(request), request.get_host())


@v1.post(
    "/briefs/{brief_id}/pages",
    response={200: BriefOut, 409: OverBudgetOut},
    summary="Choose the pages a brief reads",
)
def choose_pages(request: HttpRequest, brief_id: UUID, payload: PagesIn, over_budget: bool = False):
    """While a brief is `choosing`, pick from its `found` pages and start the build.

    On a `ready` brief, pick from its competitors and it is rebuilt. As in the app. The
    monthly budget asks first as it does when a brief is started.
    """
    _may(request, Action.CHANGE, brief_id)
    token = _token(request)
    workspace = token.workspace
    with transaction.atomic():
        _still(request, Action.CHANGE, brief_id)
        _lock_build_queue(workspace)
        brief = _workspace_brief(workspace, brief_id, lock=True)
        _queue_selected_pages(
            brief,
            payload.urls,
            token.created_by_id,
            added=payload.added,
            unticked=payload.unticked,
            over_budget=over_budget,
            token_id=token.id,
        )
        return _full(brief, token, request.get_host())


@v1.patch("/briefs/{brief_id}/targets", response=BriefOut, summary="Set your own targets for a brief")
def patch_targets(request: HttpRequest, brief_id: UUID, payload: TargetsIn):
    """A word goal, and ranges for subheadings, paragraphs and images. The draft is scored again at once.

    A target left out stays as it is. Null puts the ranking pages' own back.
    """
    _may(request, Action.CHANGE, brief_id)
    token = _token(request)
    with transaction.atomic():
        _still(request, Action.CHANGE, brief_id)
        brief = change_targets(token.workspace, brief_id, payload)
        return _full(brief, token, request.get_host())


@v1.post(
    "/briefs/{brief_id}/also",
    response={200: BriefOut, 409: OverBudgetOut},
    summary="Also cover related searches",
)
def cover_more(request: HttpRequest, brief_id: UUID, payload: MoreKeywordsIn, over_budget: bool = False):
    """While a brief is `choosing`, also cover some of its `related` searches. Each costs one more search.

    The brief goes back to `choosing` with their results added to `found`. Send the pages you
    have picked so far as `urls` to have them kept as `ticked`. If a search fails, the brief is
    `choosing` again with what it had, and `error` says why. The monthly budget asks first as it
    does when a brief is started.
    """
    _may(request, Action.CHANGE, brief_id)
    token = _token(request)
    workspace = token.workspace
    with transaction.atomic():
        _still(request, Action.CHANGE, brief_id)
        _lock_build_queue(workspace)
        brief = _workspace_brief(workspace, brief_id, lock=True)
        _queue_more_keywords(brief, payload, token.created_by_id, over_budget=over_budget, token_id=token.id)
        return _full(brief, token, request.get_host())


@v1.put("/briefs/{brief_id}/done", response=BriefSummary, summary="Mark a brief's draft done, or undo it")
def set_done(request: HttpRequest, brief_id: UUID, payload: DoneIn):
    """Marking it done again after an edit starts it from now. Done never changes the score."""
    token = _token(request)
    brief = _brief(request, brief_id)
    if not can_edit_draft(token.created_by_id, token.workspace, brief_id):
        raise HttpError(403, "This token can't change this draft")
    return _set_done(
        brief,
        payload.done,
        person=token.created_by,
        # Asked again with the workspace held, before the brief is locked: a token revoked, or its
        # owner removed or demoted, while this waited.
        allowed=lambda: (
            ApiToken.objects.filter(id=token.id, revoked__isnull=True).exists()
            and can_edit_draft(token.created_by_id, token.workspace, brief_id, held=True)
        ),
        then=summary,
    )


@v1.get(
    "/briefs/{brief_id}/draft",
    response=DraftOut,
    summary="Read a brief's draft with its SEO title, meta description, slug and properties",
)
def get_draft(request: HttpRequest, brief_id: UUID):
    """The draft as the editor saves it. `properties` holds the excerpt and the featured image,
    with `featured.resolved` saying which image "first" or "chosen" comes to, and `social`, what
    a shared link shows. A blank `social` field uses the SEO title, meta description or featured
    image. None of the page fields is part of the score except the SEO title and meta description."""
    brief = _brief(request, brief_id)
    shown = _draft(brief, request.get_host())
    return {**shown, "properties": bearer_properties(shown["properties"])}


@v1.put(
    "/briefs/{brief_id}/draft",
    response=SavedOut,
    summary="Save a brief's draft, its SEO title, meta description, slug and properties",
)
def save_draft(request: HttpRequest, brief_id: UUID, payload: DraftIn):
    """Saves the draft and scores it, as the editor does. Send the `revision` you read: a draft
    changed since is refused with 409. Any of `seo_title`, `description`, `slug` or `properties`
    (or a key inside it) left out is kept as it is; an empty string clears it. `featured.image`
    and `social.image.image` are upload ids of this brief and go only with the mode `chosen`."""
    token = _token(request)
    with page_properties.naming_refusals(payload.slug, payload.properties):
        brief = _brief(request, brief_id, Action.WRITE)
        saved = _save_draft(
            brief,
            payload,
            host=request.get_host(),
            by=(token.created_by_id, Action.WRITE),
            # Asked again in the write, with the token's row held: a revoke waits for this save to
            # land, and one that landed first is seen here. (The maker's role is held by `by`.)
            allowed=lambda: (
                ApiToken.objects.select_for_update().filter(id=token.id, revoked__isnull=True).exists()
            ),
            saver=history.Saver.person(token.created_by, history.Via.API),
        )
    return {**saved, "properties": bearer_properties(saved["properties"])}


@v1.get("/uploads/{upload_id}", summary="An image of a brief's draft", response={200: None})
def get_upload(request: HttpRequest, upload_id: UUID):
    """The image a featured image's `resolved.url` points at, for a token that may read its brief."""
    token = _token(request)
    upload = uploads.for_member(token.workspace, upload_id)
    if upload is not None:
        _may(request, Action.READ, upload.brief_id)
    return uploads.serve(upload)


@v1.post("/briefs/{brief_id}/score", response=ScoreOut, summary="Score a draft against a brief")
def score_draft(request: HttpRequest, brief_id: UUID, payload: ScoreIn):
    """Scores the draft you send with the same scorer as the editor. Nothing is saved."""
    brief = _brief(request, brief_id)
    if brief.status != Brief.Status.READY or not brief.data:
        raise HttpError(409, "This brief is not ready yet")
    if (payload.doc is None) == (payload.blocks is None):
        raise HttpError(400, "Send the draft as either doc or blocks")
    if payload.doc is not None and payload.doc.get("type") != "doc":
        raise HttpError(400, "That is not a document")
    sent = payload.doc if payload.doc is not None else [b.dict() for b in payload.blocks]
    if len(json.dumps(sent, separators=(",", ":")).encode()) > settings.MAX_DRAFT_BYTES:
        raise HttpError(413, "The draft is too long to score")
    try:
        if payload.doc is not None:
            result = scorer.score_doc(brief.data, payload.doc, payload.seo_title, payload.description)
        else:
            result = scorer.score_blocks(brief.data, sent, payload.seo_title, payload.description)
    except scorer.ScorerError as e:
        raise HttpError(503, "The scorer could not run. Try again.") from e
    terms = {t["id"]: t for t in brief.data["terms"]}
    return {
        "brief_id": brief.id,
        "score": result["score"],
        "scorer": result["scorer"],
        "words": result["words"],
        "coverage": result["coverage"],
        "usage": result["usage"],
        "structure": result["structure"],
        "weights": result["weights"],
        "terms": [
            {
                "id": t["id"],
                "term": terms[t["id"]]["term"],
                "count": t["count"],
                "status": t["status"],
                "min": terms[t["id"]]["min"],
                "max": terms[t["id"]]["max"],
            }
            for t in result["terms"]
            if t["id"] in terms
        ],
        "checks": result["checks"],
        "actions": result["actions"],
    }


class AiParts(Schema):
    coverage: float | None = Field(description="Share of what AI answers say, by weight. Null until checked.")
    opening: float
    quotable: float


class AiWeights(Schema):
    coverage: int
    opening: int
    quotable: int


class AiPoint(Schema):
    text: str
    answers: int = Field(description="How many AI answers said it.")
    answers_the_question: bool = Field(description="It counts three times as much as the others.")
    state: Literal["covered", "contradicted", "copied", "missing"] = Field(
        description="`copied` is a fact pasted word for word with others, which earns nothing."
    )
    by: Literal["writer", "model"] | None = Field(description="Whose say the state is.")
    gain: float = Field(description="Points still to be had from it.")
    ignored: bool = Field(
        description="Whether someone set it aside as not for this draft. Leave it out of what you "
        "suggest. It still counts in the score as its state says."
    )


class AiCheck(Schema):
    id: str
    name: str
    found: str
    fix: str
    gain: float


class AiWarning(Schema):
    fact: str
    quote: str


class AiAverageOut(Schema):
    score: int
    pages: int


class AiScoreOut(Schema):
    brief_id: UUID
    score: int | None = Field(description="Out of 100. Null with the reason in `why`.")
    why: Literal["language", "no_facts", "few_facts", "unchecked"] | None
    scorer: str
    weights: AiWeights
    parts: AiParts = Field(description="Each part's share, 0 to 1.")
    checked_at: datetime | None = Field(description="When the facts were last checked.")
    model: str | None = Field(description="The small model that labeled the facts.")
    out_of_date: bool = Field(
        description="The draft was saved again, or the brief gained a fact, after the last check."
    )
    points: list[AiPoint]
    checks: list[AiCheck]
    warnings: list[AiWarning] = Field(description="Lines of the draft that disagree with AI answers.")
    ranking_pages: AiAverageOut | None = Field(description="The ranking pages' average, once checked.")


@v1.get("/briefs/{brief_id}/ai-score", response=AiScoreOut, summary="Read the draft's AI search score")
def ai_score(request: HttpRequest, brief_id: UUID):
    """How much of what AI answers say the saved draft covers, and how easy it is to read and quote.
    Separate from the content score. It reads the last check made in the app and never starts one."""
    brief = _brief(request, brief_id)
    if brief.status != Brief.Status.READY or not brief.data:
        raise HttpError(409, "This brief is not ready yet")
    draft = brief.draft
    checked = aicheck.check_of(brief, draft)
    try:
        result = aicheck.score_of(brief, draft)
        average = scorer.ai_average(aicheck.pages_of(brief) or [], brief.workspace.ai_split())
    except scorer.ScorerError as e:
        raise HttpError(503, "The scorer could not run. Try again.") from e
    aside = set(draft.facts_ignored)
    return {
        "brief_id": brief.id,
        **{k: result[k] for k in ("score", "why", "scorer", "weights", "checks", "warnings")},
        "parts": {k: result[k] for k in ("coverage", "opening", "quotable")},
        "checked_at": checked["at"] if checked else None,
        "model": checked["model"] if checked else None,
        "out_of_date": aicheck.out_of_date(brief, draft, checked),
        "points": [
            {
                "text": p["lead"],
                "answers": p["answers"],
                "answers_the_question": p["direct"],
                "state": p["state"],
                "by": p["by"],
                "gain": p["gain"],
                "ignored": not aside.isdisjoint(p["facts"]),
            }
            for p in result["points"]
        ],
        "ranking_pages": average,
    }


# --- internal links ----------------------------------------------------------


class LinkPlaceOut(Schema):
    words: str = Field(description="The words in the draft that would carry the link.")
    sentence: str = Field(description="The sentence they are in. A very long one is cut, with `…`.")
    block: str = Field(description="What they are in: `p`, `h2`, `li`, `quote`, or `other`, as in a table.")


class LinkPageOut(Schema):
    address: str
    title: str
    state: Literal["good", "check", "no_words", "linked", "skipped"] = Field(
        description="`good`: the draft has the page's own words. `check`: it only has a term of the "
        "brief, or a few words, also in the page's title, main heading or target keyword, "
        "so read the sentence first. `no_words`: nothing in the draft fits yet. "
        "`linked`: the draft links to it. `skipped`: someone set it aside."
    )
    terms: list[str] = Field(description="The brief's terms the page is about: why it is listed.")
    competes: bool = Field(description="The page's target keyword is the brief's, so the two may compete.")
    place: str | None = Field(description="The best place, or where the link is. A key of `places`.")
    places: list[str] = Field(description="Every place it could go, in reading order. Keys of `places`.")
    phrase: str | None = Field(
        description="What was looked for in the draft. For `no_words`, a few words to try writing, or null."
    )
    source: str | None = Field(
        description="Where the phrase came from: `keyword` (the page's target keyword), `title`, `h1`, "
        "`h2`, `slug`, `search` (Search Console), `term` (words the page uses often) or `other` "
        "(a search, when the person who made the token may not see Search Console figures). "
        "Null for a term of the brief."
    )
    impressions: int | None = Field(
        description="How often the page was shown for the phrase, if it is a search and the person who "
        "made the token may see Search Console figures."
    )


class DraftLinksOut(Schema):
    brief_id: UUID
    revision: int = Field(description="The draft's revision. Send it when you add a link.")
    state: Literal["no_site", "no_brief", "unread", "ready"] = Field(
        description="`no_site`: the brief has no site. `no_brief`: it is not built yet. `unread`: no page "
        "of its site has been read."
    )
    site: str | None = Field(description="The name of the brief's site.")
    read: int = Field(description="How many of the site's pages have been read.")
    related: int = Field(description="How many of those share a term with the brief. The best 500 are given.")
    pages: list[LinkPageOut] = Field(description="Most related first.")
    places: dict[str, LinkPlaceOut] = Field(description="Each place once, as many pages can share one.")


class LinkAddIn(Schema):
    address: str = Field(max_length=MAX_ADDRESS, description="As `pages` gives it.")
    revision: int = Field(description="The draft's revision when you read the places.")
    place: str | None = Field(
        default=None,
        max_length=60,
        description="One of the page's `places`. Left out, the best. A `check` page needs one.",
    )


class LinkAddedOut(Schema):
    revision: int
    score: int | None = Field(description="A link never changes it.")
    words: int
    address: str
    place: LinkPlaceOut


def _links(request: HttpRequest, brief: Brief) -> tuple[links.Links, list[dict]]:
    """The brief's links, and its targets as the maker of the token may see them."""
    token = _token(request)
    try:
        found = links.of(brief)
    except scorer.ScorerError as e:
        raise HttpError(503, "The scorer could not run. Try again.") from e
    return found, links.shown(found.targets, access.can(token.created_by_id, Action.MANAGE, token.workspace))


@v1.get("/briefs/{brief_id}/links", response=DraftLinksOut, summary="List the pages a draft could link to")
def get_links(request: HttpRequest, brief_id: UUID):
    """The pages of the brief's site that share its terms, with every place in the saved draft each could
    be linked from. No AI is used, so the same draft gives the same list. Nothing is changed."""
    brief = _brief(request, brief_id)
    draft = brief.draft
    found, targets = _links(request, brief)
    try:
        listed = scorer.links_in(targets, draft.doc, draft.links_skipped) if targets else {}
    except scorer.ScorerError as e:
        raise HttpError(503, "The scorer could not run. Try again.") from e
    seen = {(t["address"], p["text"]): p.get("impressions") for t in targets for p in t["phrases"]}
    return {
        "brief_id": brief.id,
        "revision": draft.revision,
        "state": found.state,
        "site": None if found.site is None else found.site.name,
        "read": found.read,
        "related": found.related,
        "pages": [
            {**page, "impressions": seen.get((page["address"], page["phrase"]))}
            for page in listed.get("pages", [])
        ],
        "places": listed.get("places", {}),
    }


# Why a link can't be added, by what the scorer says.
_REFUSED = {
    "unknown": (404, "That page is not one this draft could link to"),
    "linked": (409, "The draft already links to that page"),
    "skipped": (409, "That page was skipped. Bring it back first."),
    "no_words": (409, "The draft has no words to link to that page. Add some, then read the links again."),
    "choose": (409, "That page is only a loose fit. Read its sentences, then send the place to use."),
    "place": (409, "That page can't be linked from there. Read the links again."),
}


@v1.post("/briefs/{brief_id}/links", response=LinkAddedOut, summary="Link to a page from a draft")
def add_link(request: HttpRequest, brief_id: UUID, payload: LinkAddIn):
    """Puts a link on words already in the draft and saves it. The words stay as they are. A draft changed
    since the `revision` you send is refused with 409. To take a link out, save the draft without it."""
    token = _token(request)
    brief = _brief(request, brief_id, Action.WRITE)
    draft = brief.draft
    if payload.revision != draft.revision:
        raise HttpError(409, "This draft was changed somewhere else. Read the links again.")
    _, targets = _links(request, brief)
    try:
        made = scorer.add_link(targets, draft.doc, draft.links_skipped, payload.address, payload.place)
    except scorer.ScorerError as e:
        raise HttpError(503, "The scorer could not run. Try again.") from e
    if "refused" in made:
        raise HttpError(*_REFUSED[made["refused"]])

    def allowed() -> bool:
        # The brief is held by now, as it is for a skip, which doesn't change the revision.
        now = Draft.objects.in_workspace(brief.workspace).filter(brief=brief)
        if now.values_list("links_skipped", flat=True).first() != draft.links_skipped:
            raise HttpError(409, "The skipped pages were changed somewhere else. Read the links again.")
        # As when a draft is saved: a token revoked while this waited changes nothing.
        return ApiToken.objects.select_for_update().filter(id=token.id, revoked__isnull=True).exists()

    saved = _save_draft(
        brief,
        DraftIn(doc=made["doc"], revision=payload.revision),
        host=request.get_host(),
        by=(token.created_by_id, Action.WRITE),
        allowed=allowed,
        saver=history.Saver.person(token.created_by, history.Via.API),
    )
    place = {key: made[key] for key in ("words", "sentence", "block")}
    return {
        **{k: saved[k] for k in ("revision", "score", "words")},
        "address": payload.address,
        "place": place,
    }


@v1.put(
    "/briefs/{brief_id}/links/skipped",
    response=LinksSkipped,
    summary="Skip a page a draft could link to, or bring it back",
)
def skip_link(request: HttpRequest, brief_id: UUID, payload: LinkSkipIn):
    """A skipped page is not suggested for this draft, in the app or here. Only that page is changed."""
    token = _token(request)
    brief = _brief(request, brief_id, Action.WRITE)
    return _skip_link(
        brief,
        payload.address,
        payload.skipped,
        by=(token.created_by_id, Action.WRITE),
        allowed=lambda: (
            ApiToken.objects.select_for_update().filter(id=token.id, revoked__isnull=True).exists()
        ),
    )


# --- WordPress --------------------------------------------------------------


class ConnectionSite(Schema):
    id: UUID
    name: str


class ConnectionType(Schema):
    type: str
    name: str


class ConnectionOut(Schema):
    id: UUID
    name: str
    site: ConnectionSite | None = Field(description="The site it belongs to in OpenOptimize.")
    address: str = Field(description="Where WordPress is.")
    seo_plugin: str = Field(description="Where the SEO title and meta description go. `none` if nowhere.")
    suspended: bool = Field(description="Nothing can be sent until someone reconnects it.")
    reason: str = Field(description="Why it is suspended. Empty if it isn't.")
    post_types: list[ConnectionType] = Field(description="What a draft can be sent as.")
    time_zone: str = Field(description="The site's own. Every `date` is by its clock.")
    can_publish_live: bool = Field(description="Whether this token may publish, or change a live post.")


class PublicationSettings(Schema):
    post_type: str
    status: str
    date: str | None = Field(description="When it goes live, if the status is `future`, by the site's clock.")
    categories: list[TermIn]
    tags: list[TermIn]


class PublicationSettingsIn(Schema):
    """Only what is given is changed."""

    post_type: str | None = Field(default=None, max_length=60, description="One of the connection's types.")
    status: Literal["draft", "pending", "future", "publish", "private"] | None = Field(
        default=None,
        description="As WordPress names them. `future` is scheduled, and needs a `date`. The last three "
        "need a connection that lets API tokens publish live.",
    )
    date: str | None = Field(
        default=None,
        pattern=times.WALL_PATTERN,
        description="By the site's clock: `2027-01-05T09:00`.",
    )
    categories: list[TermIn] | None = Field(
        default=None, max_length=100, description="As WordPress has them: its id and name for each."
    )
    tags: list[TermIn] | None = Field(default=None, max_length=100)


class FoundPostOut(Schema):
    id: int
    type: str
    title: str
    status: str
    slug: str
    by: Literal["source", "near", "slug"] = Field(
        description="How it was found: `source` is the page the draft was brought in from, `near` is one "
        "at that address but for what follows the `?`, which can be another page, `slug` is a "
        "post or page with the slug the draft would ask for."
    )


class WasNowOut(Schema):
    was: str
    now: str = Field(description="What it would be.")


class ConflictOut(Schema):
    why: Literal["changed", "unsure", "trashed", "deleted", "live", "exists", "unchecked"] = Field(
        description="`exists`: a first send found a post there this draft may be meant for. `unchecked`: "
        "the site couldn't be looked through for one."
    )
    detail: str
    link: str
    keeps_versions: bool = Field(
        description="Whether WordPress has an old version of the post to go back to."
    )
    found: FoundPostOut | None = Field(
        default=None, description="The post that is there already. Given only when `why` is `exists`."
    )
    choices: list[dict] = Field(
        description="What can be done: send again with one of these as the body. Empty if a token "
        "may do none. After `unchecked`, the one without `as_new` tries the same again."
    )
    moves: WasNowOut | None = Field(
        default=None,
        description="From where to where the address of a published or private post would change if you "
        "update it. If the draft's slug has changed again by then, you are asked again.",
    )
    status_change: WasNowOut | None = Field(
        default=None, description="The post's status, and the one updating it would give it."
    )
    replaces: list[str] = Field(
        default=[], description="What updating it writes over: the fields this draft has filled in."
    )


class PostOut(Schema):
    id: int
    status: str
    link: str
    slug: str = Field(description="WordPress can give another than the one asked for.")
    date: str | None = Field(description="When it goes live, if it is scheduled, by the site's clock.")
    sent_at: datetime | None


class PublicationOut(Schema):
    id: UUID
    brief_id: UUID
    connection_id: UUID
    settings: PublicationSettings
    sending: bool
    progress: str
    conflict: ConflictOut | None = Field(description="Set while the last send waits for a choice.")
    post: PostOut | None = Field(description="The post as WordPress last gave it. Null until one is sent.")


class AttemptOut(Schema):
    id: UUID
    publication_id: UUID
    action: Literal["create", "update"]
    status: Literal["sending", "sent", "failed", "conflict"]
    post_status: str = Field(description="The status WordPress gave the post.")
    link: str
    error: str = Field(description="Why nothing was sent, if it wasn't.")
    left_out: dict = Field(
        description="What to look over in a post that was sent. `seo` names fields the site didn't keep, "
        "or has no plugin for if `seo_nowhere` is there: `title`, `description`, `social_title`, "
        "`social_description` or `social_image`. "
        "`adopted` means an earlier try had made the post, so nothing was written this time, and `older` "
        "that it lacks changes made to the draft since."
    )
    created: datetime
    finished: datetime | None


class PublicationWithAttempts(PublicationOut):
    attempts: list[AttemptOut] = Field(description="Every send, newest first, up to 50.")


class SendIn(Schema):
    """All optional. The first send makes a post, and later ones update it."""

    settings: PublicationSettingsIn | None = Field(
        default=None,
        description="Changes how the post is filed before it is sent, as the PUT does. Kept only if the "
        "send is accepted.",
    )
    revision: int | None = Field(
        default=None,
        ge=0,
        description="The draft revision you read. A draft someone has changed since is refused with 409. "
        "Give it with `live`, so nothing you haven't seen goes live.",
    )

    live: bool = Field(
        default=False,
        description="Needed to publish or schedule, or to change a post that is live or scheduled.",
    )
    overwrite: str = Field(
        default="",
        max_length=64,
        description="Write over a post changed in WordPress, or one that was there already: the value the "
        "conflict gave. It covers the version found then, and not a later one.",
    )
    as_new: bool = Field(
        default=False,
        description="Make a new post and leave the old one, after a conflict or on a first send. It "
        "starts as a draft if it would have gone live, or if the old one is still there. On a first "
        "send it is always a draft, and no post already there is looked for.",
    )


ATTEMPTS = 50


def _manages(token: ApiToken) -> bool:
    return access.can(token.created_by_id, Action.MANAGE, token.workspace)


@v1.get("/connections", response=list[ConnectionOut], summary="List the connected WordPress sites")
def list_connections(request: HttpRequest):
    """They are connected on screen, by an owner or admin. Passwords are never given."""
    _may(request, Action.CHANGE)
    token = _token(request)
    manages = _manages(token)
    rows = PublishConnection.objects.in_workspace(token.workspace).filter(removed__isnull=True)
    found = []
    for row in rows.select_related("site").order_by("name", "id"):
        why = connect.stopped(row, token.workspace)
        found.append(
            {
                "id": row.id,
                "name": row.name,
                "site": row.site,
                "address": row.address,
                "seo_plugin": row.seo_plugin_used,
                "suspended": bool(why),
                "reason": sending.STOPPED[why] if why else "",
                "post_types": row.post_types,
                "time_zone": row.time_zone,
                "can_publish_live": row.tokens_publish_live
                and sending.may_go_live(row, manages)
                and sending.can_publish(row, "post"),
            }
        )
    return found


@v1.get(
    "/briefs/{brief_id}/publications",
    response=list[PublicationOut],
    summary="Read where a brief is sent, and how each post stands",
)
def list_publications(request: HttpRequest, brief_id: UUID):
    brief = _brief(request, brief_id, Action.CHANGE)
    rows = Publication.objects.in_workspace(brief.workspace).filter(brief_id=brief.id)
    return [publication_out(row) for row in rows.select_related("connection").order_by("created", "id")]


@v1.put(
    "/briefs/{brief_id}/publications/{connection_id}",
    response=PublicationOut,
    summary="Choose a connection for a brief, and how the post is filed",
)
def set_publication(
    request: HttpRequest, brief_id: UUID, connection_id: UUID, payload: PublicationSettingsIn
):
    """Nothing is sent. The slug, excerpt, images and social fields are the draft's own."""
    _may(request, Action.CHANGE, brief_id)
    token = _token(request)
    wanted = payload.dict(exclude_unset=True, exclude_none=True)
    with transaction.atomic():
        _still(request, Action.CHANGE, brief_id)
        with said_plainly():
            row = choices.keep(
                token.workspace, brief_id, connection_id, wanted, manages=_manages(token), by_token=True
            )
            return publication_out(row)


@v1.post(
    "/briefs/{brief_id}/publications/{connection_id}/send",
    response={202: AttemptOut},
    summary="Send a brief's draft to WordPress",
)
def send_publication(request: HttpRequest, brief_id: UUID, connection_id: UUID, payload: SendIn):
    """It is sent in the background: read the publication, or have a webhook tell you, until the
    attempt's `status` is `sent`, `failed` or `conflict`.

    A `conflict` means the post isn't as the last send left it, or that a first send found one there
    this draft may be meant for (`exists`), or couldn't tell (`unchecked`). Nothing was written. The
    publication's `conflict` says why, and lists what you can do: send again with one of its
    `choices` as the body.

    Nothing goes live, and no live or scheduled post changes, unless `live` is true and the
    connection lets API tokens publish live (403 otherwise).
    """
    _may(request, Action.CHANGE, brief_id)
    token = _token(request)
    asked = payload.dict(exclude={"settings"})
    if payload.settings is not None:
        asked["settings"] = payload.settings.dict(exclude_unset=True, exclude_none=True)
    with transaction.atomic():
        _still(request, Action.CHANGE, brief_id)
        with said_plainly():
            row = sending.start(
                token.workspace,
                token.created_by,
                brief_id,
                connection_id,
                manages=_manages(token),
                token_id=token.id,
                **asked,
            )
        return Status(202, attempt_out(_attempts(row).first()))


def _attempts(row: Publication):
    rows = PublishAttempt.objects.in_workspace(row.workspace).filter(publication=row)
    return rows.defer("sent").order_by("-created", "-id")


@v1.get(
    "/publications/{publication_id}",
    response=PublicationWithAttempts,
    summary="Read a publication and its attempts",
)
def get_publication(request: HttpRequest, publication_id: UUID):
    token = _token(request)
    rows = Publication.objects.in_workspace(token.workspace).select_related("connection")
    row = rows.filter(id=publication_id).first()
    if row is None:
        raise HttpError(404, "Publication not found")
    _may(request, Action.CHANGE, row.brief_id)
    return {**publication_out(row), "attempts": [attempt_out(one) for one in _attempts(row)[:ATTEMPTS]]}


# --- automation (the owner's page) -----------------------------------------


class TokenOut(Schema):
    id: UUID
    name: str
    prefix: str
    created: datetime
    created_by: str
    last_used: datetime | None
    revoked: datetime | None


class TokenIn(Schema):
    name: str = Field(min_length=1, max_length=120)


class MadeToken(Schema):
    token: TokenOut
    secret: str


class DeliveryAttemptOut(Schema):
    number: int
    at: datetime
    response_code: int | None
    error: str


class DeliveryOut(Schema):
    id: UUID
    event: str
    brief_id: UUID | None
    status: str
    attempts: int
    history: list[DeliveryAttemptOut]
    response_code: int | None
    error: str
    created: datetime
    last_attempt: datetime | None
    next_attempt: datetime | None


class WebhookOut(Schema):
    id: UUID
    url: str
    events: list[str]
    created: datetime
    revoked: datetime | None
    last_delivery: DeliveryOut | None


class WebhookIn(Schema):
    url: str = Field(min_length=1, max_length=500)
    events: list[str] = Field(default_factory=lambda: ["brief.ready", "brief.failed"])


class MadeWebhook(Schema):
    webhook: WebhookOut
    secret: str


class AutomationOut(Schema):
    can_manage: bool
    base_url: str
    tokens: list[TokenOut]
    webhooks: list[WebhookOut]


def _token_out(token: ApiToken) -> dict:
    person = token.created_by
    return {
        "id": token.id,
        "name": token.name,
        "prefix": token.prefix,
        "created": token.created,
        "created_by": "" if person is None else (person.name or person.email),
        "last_used": token.last_used,
        "revoked": token.revoked,
    }


def _webhook_out(hook: Webhook) -> dict:
    last = WebhookDelivery.objects.in_workspace(hook.workspace).filter(webhook=hook).first()
    return {
        "id": hook.id,
        "url": hook.url,
        "events": hook.events,
        "created": hook.created,
        "revoked": hook.revoked,
        "last_delivery": last,
    }


@automation.get("", response=AutomationOut)
def overview(request: HttpRequest):
    place = allowed(request, Action.SEE)
    workspace = place.workspace
    base = request.build_absolute_uri("/").rstrip("/")
    if not place.allows(Action.MANAGE):
        return {"can_manage": False, "base_url": base, "tokens": [], "webhooks": []}
    tokens = ApiToken.objects.in_workspace(workspace).select_related("created_by")
    hooks = Webhook.objects.in_workspace(workspace).select_related("workspace")
    return {
        "can_manage": True,
        "base_url": base,
        "tokens": [_token_out(t) for t in tokens],
        "webhooks": [_webhook_out(h) for h in hooks],
    }


@automation.post("/tokens", response={201: MadeToken})
def make_token(request: HttpRequest, payload: TokenIn):
    with transaction.atomic():
        workspace = held(request, Action.MANAGE)
        name = " ".join(payload.name.split())
        if not name:
            raise HttpError(400, "Give the token a name")
        token, secret = ApiToken.issue(workspace, name, request.user)
    return Status(201, {"token": _token_out(token), "secret": secret})


@automation.delete("/tokens/{token_id}", response={204: None})
def revoke_token(request: HttpRequest, token_id: UUID):
    changed = (
        ApiToken.objects.in_workspace(allowed(request, Action.MANAGE).workspace)
        .filter(id=token_id, revoked__isnull=True)
        .update(revoked=timezone.now())
    )
    if not changed:
        raise HttpError(404, "Token not found")
    return Status(204, None)


def _hook(request: HttpRequest, hook_id: UUID) -> Webhook:
    hook = (
        Webhook.objects.in_workspace(allowed(request, Action.MANAGE).workspace)
        .select_related("workspace")
        .filter(id=hook_id)
        .first()
    )
    if hook is None:
        raise HttpError(404, "Webhook not found")
    return hook


@automation.post("/webhooks", response={201: MadeWebhook})
def make_webhook(request: HttpRequest, payload: WebhookIn):
    with transaction.atomic():
        workspace = held(request, Action.MANAGE)
        url = payload.url.strip()
        try:
            webhooks.check_url(url)
        except webhooks.Refused as e:
            raise HttpError(400, str(e)) from e
        events = list(dict.fromkeys(payload.events))
        # None at all is fine: Alerts can send to one of its own accord (decision 0214).
        if any(e not in EVENTS for e in events):
            raise HttpError(400, "Unknown event")
        secret = Webhook.new_secret()
        hook = Webhook.objects.create(
            workspace=workspace, url=url, events=events, secret=secret, created_by=request.user
        )
    return Status(201, {"webhook": _webhook_out(hook), "secret": secret})


@automation.delete("/webhooks/{hook_id}", response={204: None})
def turn_off_webhook(request: HttpRequest, hook_id: UUID):
    hook = _hook(request, hook_id)
    webhooks.disable(hook.workspace, Webhook.objects.in_workspace(hook.workspace).filter(id=hook.id))
    return Status(204, None)


@automation.post("/webhooks/{hook_id}/test", response={202: DeliveryOut})
def test_webhook(request: HttpRequest, hook_id: UUID):
    hook = _hook(request, hook_id)
    if not webhooks.may_test(hook.workspace_id):
        raise HttpError(429, webhooks.TOO_MANY_TESTS)
    deliveries = webhooks.queue_event(hook.workspace, "ping", None, only=hook)
    if not deliveries:
        raise HttpError(409, "This webhook is turned off")
    (delivery,) = deliveries
    return Status(202, delivery)


@automation.get("/webhooks/{hook_id}/deliveries", response=list[DeliveryOut])
def list_deliveries(request: HttpRequest, hook_id: UUID):
    hook = _hook(request, hook_id)
    return list(WebhookDelivery.objects.in_workspace(hook.workspace).filter(webhook=hook)[:50])


@v1.exception_handler(budget.OverBudget)
def over_budget(request: HttpRequest, error: budget.OverBudget):
    return v1.create_response(request, error.out(), status=403 if error.refused else 409)
