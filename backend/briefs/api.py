"""The HTTP API. Signed-in routes work inside the caller's workspace; shared routes
work inside the one brief their link unlocks."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout, password_validation
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Avg, Count, Exists, F, OuterRef, Q
from django.db.models.functions import Greatest, Lower
from django.http import HttpRequest
from django.middleware.csrf import get_token
from django.utils import timezone
from ninja import NinjaAPI, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from ninja.utils import check_csrf
from pydantic import Field, StrictInt

from accounts import access, throttle
from accounts import api as people_api
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from accounts.setup import create_first_owner
from alerts import api as alerts_api
from analytics import api as analytics_api
from analytics import notfound_api, visits_api
from bing import api as bing_api
from bing import screen_api as bing_screen_api
from changes import api as changes_api
from changes import moves_api
from changes import pages_api as page_changes_api
from changes import tests_api as seo_tests_api
from changes import updates_api as search_updates_api
from config.middleware import addon_origin_allowed
from crawlers import api as crawlers_api
from crawlers import figures_api as crawler_figures_api
from engine import BUILDER_VERSION, ai_check, draftdoc, nlp, scorer
from engine.build import UNRESOLVED, leave_out
from engine.fetch import Blocked, added_address, page_key, web_url
from engine.serp import LOCATIONS
from engine.targets import problem_with, set_targets, targets_of
from engine.terms import clean_also
from filters import anonymized_api, brands_api, groups_api
from filters import api as filters_api
from googledata import adding_api, ideas_api, opportunities_api, overview_api, performance_api, sitepages_api
from googledata import api as google_api
from googledata import sites_api as search_console_api
from googleindex import api as google_index_api
from portfolio import api as portfolio_api
from portfolio import layout_api
from publishing import api as publishing_api
from publishing import holds as publish_holds
from reports import api as reports_api
from reports import following_api
from sharing import api as sharing_api
from sharing import brand as sharing_brand
from sharing import reports_api as sharing_reports
from sites import api as sites_api
from sites import icons as site_icons
from sites import inbound, links_api, scoring
from sites.models import Site, SitePage
from usage import api as usage_api
from usage import budget
from webvitals import api as web_vitals_api
from workspaces import api as workspaces_api

from . import aicheck, facts, groups, history, jobs, limits, links, linktokens, signals, uploads
from . import properties as page_properties
from .done import DoneIn, DoneOut, can_edit_draft, done_out, person_name
from .groups import GroupOut, SiteRef
from .models import (
    DESCRIPTION_MAX,
    SEO_TITLE_MAX,
    Brief,
    BriefTag,
    Draft,
    DraftVersion,
    Folder,
    Job,
    ShareLink,
    Tag,
    Upload,
)

api = NinjaAPI(title="OpenOptimize", version="1.9.0", docs_url=None, openapi_url=None)
private = Router(auth=django_auth)
shared = Router()

DEVICES = {"desktop", "mobile"}
LANGUAGES = {"en"}
MAX_TERM_LENGTH = 120
MAX_ADDRESS = 2048


# --- shapes -----------------------------------------------------------------


class UserOut(Schema):
    id: UUID
    email: str
    name: str


class WorkspaceOut(Schema):
    id: UUID
    name: str
    role: str


class SessionOut(Schema):
    setup_needed: bool
    user: UserOut | None = None
    workspace: WorkspaceOut | None = None


class ChooseWorkspaceIn(Schema):
    workspace: UUID


class GuestOut(Schema):
    id: UUID
    name: str
    email: str
    assigned: bool


class MyBriefOut(Schema):
    id: UUID
    keyword: str
    title: str
    status: str
    workspace_id: UUID
    workspace: str
    organisation: str
    updated: datetime


class SetupIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=200)
    workspace: str = Field(default="My workspace", min_length=1, max_length=120)


class LoginIn(Schema):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class MarketOut(Schema):
    code: str
    name: str


class MetaOut(Schema):
    builder: str
    scorer: str
    markets: list[MarketOut]
    search_ready: bool
    fallback_fetch_ready: bool
    language_ready: bool


class BriefIn(Schema):
    keyword: str = Field(min_length=1, max_length=120)
    country: str = "AU"
    language: str = "en"
    device: str = "desktop"
    also: list[str] = []
    choose_pages: bool = False
    # Grouping only, and optional: the folder to put the brief in and the tags it carries.
    folder: UUID | None = None
    tags: list[UUID] = []
    # The site the brief is written for. Never part of its build or score.
    site: UUID | None = None
    # The site's page the brief is for. Its live copy is brought into the empty draft.
    page: UUID | None = None


class PagesIn(Schema):
    urls: list[str]
    # Addresses of your own to read as well, for pages that are not in the list.
    added: list[str] = []
    # Addresses of your own to list without reading them, so they can be selected later.
    unticked: list[str] = []


class MoreKeywordsIn(Schema):
    # Some of the brief's `related` searches, to also cover.
    also: list[str]
    # The pages selected so far, so they are still selected once the search is done. Left out, the
    # selections stay as they are.
    urls: list[str] | None = None
    # Addresses of your own typed in so far, selected. They come back in the list.
    added: list[str] = []
    # The same, not selected.
    unticked: list[str] = []


class WeightsOut(Schema):
    coverage: float
    usage: float
    structure: float


class BriefRow(Schema):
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
    started: bool
    shared_with: str | None
    folder: GroupOut | None
    tags: list[GroupOut]
    site: SiteRef | None = None
    done: DoneOut | None = None
    created: datetime
    updated: datetime


class AiTickOut(Schema):
    label: Literal["covered", "contradicted", "missing"]
    quotes: list[str]


class AiCheckOut(Schema):
    """The last AI check: each fact's label by its text, and the revision it was made on."""

    ticks: dict[str, AiTickOut]
    model: str
    revision: int
    at: datetime


class AiPageOut(Schema):
    url: str
    coverage: float
    opening: float
    quotable: float


class AiWeightsOut(Schema):
    coverage: int
    opening: int
    quotable: int


class DraftOut(Schema):
    doc: dict
    seo_title: str
    description: str
    # The page's address and its other properties (decision 0054). Never part of the score.
    slug: str
    properties: page_properties.PropertiesOut
    revision: int
    score: int | None
    words: int
    scorer: str
    # The facts the writer says are covered, and those they say are not, by their text. Their say
    # beats the model's label in the AI search score. Never part of the content score.
    facts_ticked: list[str]
    facts_missing: list[str]
    # Set aside as not for this draft. They still count as not covered.
    facts_ignored: list[str]
    ai_check: AiCheckOut | None
    updated: datetime
    done: DoneOut | None = None


class DoneState(Schema):
    done: DoneOut | None


class WriterBriefOut(Schema):
    doc: dict
    revision: int


class BriefOut(BriefRow):
    max_upload_bytes: int
    # Each uploaded image's address for outside the app, by id: what an export or a copy carries.
    images: dict[str, str]
    # The brief's own images the draft shows or has chosen, by id, for anyone who can read it: what the
    # featured image can be. No address comes with them.
    draft_images: list[str]
    writer_brief: WriterBriefOut
    data: dict | None
    also: list[str]
    found: list[dict]
    related: list[str]
    pages: list[str]
    terms_added: list[str]
    draft: DraftOut
    ai_weights: AiWeightsOut
    # The ranking pages' parts of the AI search score. Null until the first check.
    ai_pages: list[AiPageOut] | None
    # Whether whoever is asking may start a check, which is paid for.
    can_check: bool
    # The address of the live page the brief is for, until there is something in the draft.
    bring_in: str | None


class TermsIn(Schema):
    off: list[str]
    added: list[str]


# Strict, so true and false are refused and not read as 1 and 0.
class RangeIn(Schema):
    min: StrictInt
    max: StrictInt


class TargetsIn(Schema):
    """Your own targets. One left out stays as it is. Null puts the ranking pages' own back."""

    words: StrictInt | None = Field(
        default=None, description="A word goal. A guide only: it never moves the score."
    )
    subheadings: RangeIn | None = None
    paragraphs: RangeIn | None = None
    images: RangeIn | None = None


class BriefPatch(Schema):
    target: int | None = Field(default=None, ge=1, le=100)
    # Blank clears the name, so the list shows the keyword again.
    title: str | None = Field(default=None, max_length=120)
    # Sent as null, the brief leaves its folder. Left out, it stays where it is.
    folder: UUID | None = None
    # The brief's whole set of tags. Left out, they stay as they are.
    tags: list[UUID] | None = None
    # Sent as null, the brief is written for no site. Left out, it stays as it is.
    site: UUID | None = None
    # The address of the live page the brief is for, which has to be one of its site's. Sent as null,
    # it is for none. Left out, it stays, unless the site changes to one without that page.
    page: str | None = Field(default=None, min_length=1, max_length=2048)


class BriefPage(Schema):
    items: list[BriefRow]
    total: int
    page: int
    page_size: int
    # Per state, for the current search. Ignores the state filter so the tabs can show them all.
    counts: dict[str, int]
    # Across the whole workspace, whatever the search or filter.
    stats: dict[str, int | None]


class UploadOut(Schema):
    id: UUID
    url: str
    # Where the image is seen outside the app by whoever sent it (decision 0041).
    outside: str
    name: str
    kind: str
    size: int


class DraftIn(Schema):
    doc: dict
    revision: int
    # Left out, they stay as they are: a client that only edits the text keeps them.
    seo_title: str | None = Field(default=None, max_length=SEO_TITLE_MAX)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX)
    # Likewise, and any key left out of `properties` or of its `featured` is kept (decision 0054).
    slug: str | None = None
    properties: page_properties.PropertiesIn | None = None


class EditorDraftIn(DraftIn):
    # An imported page is saved like any other text, so the editor says when it is one.
    source: Literal["import"] | None = None


class VersionLabelOut(Schema):
    what: str
    # Only on a version someone named.
    name: str = ""
    by: str
    link: bool
    at: datetime


class SavedByOut(Schema):
    """Who last saved the text, and how. `by` is blank on a draft from before history was kept."""

    at: datetime
    by: str
    link: bool
    via: str
    words: int
    score: int | None


class VersionOut(SavedByOut):
    id: UUID
    labels: list[VersionLabelOut]


class UnsavedOut(Schema):
    # The copy in History, for someone who can open it. `saved` says nothing was missing after all.
    id: UUID | None
    saved: bool


class VersionsOut(Schema):
    versions: list[VersionOut]
    more: bool
    now: SavedByOut
    # The share link that used most of links' room, once it is used up. Null until then.
    filled_by: str | None


class VersionFullOut(VersionOut):
    doc: dict
    seo_title: str
    description: str
    slug: str
    properties: page_properties.PropertiesOut
    facts_ticked: list[str]
    facts_missing: list[str]
    # What it was scored against has changed since.
    brief_changed: bool


class VersionNameIn(Schema):
    # Postgres refuses a NUL in text.
    name: str = Field(max_length=80, pattern=r"^[^\x00]*$")


class NameDraftIn(VersionNameIn):
    revision: int


Part = Literal["text", "seo_title", "description", "slug", "excerpt", "featured", "social", "facts"]


class RestoreIn(Schema):
    revision: int
    parts: list[Part] = Field(min_length=1, max_length=8)


class RestoredOut(DraftOut):
    # The version that holds what was there before, for an undo.
    kept: UUID


class FactTickIn(Schema):
    # A fact's text, as the brief's `ai.facts` gives it.
    fact: str = Field(max_length=facts.FACT_MAX)
    ticked: bool


class FactChoiceIn(Schema):
    # Every fact of one point of the score, so similar facts never disagree.
    facts: list[str] = Field(min_length=1, max_length=200)
    # Null takes the writer's say away, so the model's label stands again.
    choice: Literal["covered", "missing"] | None


class FactsTicked(Schema):
    facts_ticked: list[str]
    facts_missing: list[str]


class FactIgnoreIn(Schema):
    # Every fact of one point of the score, as in a choice.
    facts: list[str] = Field(min_length=1, max_length=200)
    ignored: bool


class FactsIgnored(Schema):
    facts_ignored: list[str]


class LinkSiteOut(Schema):
    # Null for a guest or through a share link: they can't open the site's own screens.
    id: UUID | None
    name: str
    home: str


class LinksOut(Schema):
    """The pages of the brief's site its draft could link to. The scorer finds the words, in the browser."""

    # `no_site`, `no_brief` before it is built, `unread` with no page of the site read, or `ready`.
    state: str
    site: LinkSiteOut | None
    # Pages read, and how many of those share a term with the brief. The best of them are in `targets`.
    read: int
    related: int
    targets: list[dict]
    # Every address of the draft's own page, and the page someone said it is for, if they did.
    own: list[str]
    page: str | None
    skipped: list[str]


class LinkPageOut(Schema):
    address: str
    title: str


class LinkPagesOut(Schema):
    """Pages of the brief's site found by their title or address, for a writer linking by hand."""

    pages: list[LinkPageOut]
    more: bool


class LinkSkipIn(Schema):
    # As `targets` gives it.
    address: str = Field(max_length=MAX_ADDRESS)
    skipped: bool


class LinksSkipped(Schema):
    skipped: list[str]


class CheckIn(Schema):
    # The draft as the writer sees it: an older one is refused, so nobody pays to check text that has gone.
    revision: int


class CheckOut(Schema):
    """A check running in the background. `checked` is true once the draft's own labels are saved;
    the ranking pages can still be going."""

    id: UUID
    status: str
    progress: str
    checked: bool
    error: str


class WriterBriefSaved(Schema):
    revision: int
    # Through a share link: what a writer's copy of each image in the saved document carries.
    images: dict[str, str] | None = None


class ImportIn(Schema):
    url: str = Field(max_length=MAX_ADDRESS)


class ImportOut(Schema):
    """An import running in the background. `html` and the page's own fields are set once it is done."""

    id: UUID
    status: str
    progress: str
    html: str | None
    title: str
    description: str
    slug: str
    # What the page says when it is shared, where that is not its title and description.
    social_title: str
    social_description: str
    error: str


class SavedOut(Schema):
    revision: int
    slug: str
    properties: page_properties.PropertiesOut
    # Through a share link: what a writer's copy of each image in the saved draft carries.
    images: dict[str, str] | None = None
    # Why the slug sent was not saved, when it wasn't. The rest was saved, and `slug` is the one kept.
    slug_note: str | None = None
    score: int | None
    weights: WeightsOut | None
    words: int
    scorer: str
    updated: datetime


class LinkIn(Schema):
    label: str = Field(default="", max_length=120)
    can_edit: bool = True
    can_edit_brief: bool = False


class LinkOut(Schema):
    id: UUID
    # None when the link has ended, or when the link key changed since it was made: such a link
    # still opens, but cannot be shown.
    token: str | None
    label: str
    can_edit: bool
    can_edit_brief: bool
    created: datetime
    revoked: datetime | None
    last_used: datetime | None
    # Empty once their account is gone.
    made_by: str
    brief_id: UUID
    keyword: str


class SharedOut(Schema):
    keyword: str
    country: str
    status: str
    # What a build under way is doing, as a read-only member sees it.
    progress: str
    target: int
    can_edit: bool
    can_edit_brief: bool
    label: str
    weights: WeightsOut | None
    data: dict | None
    draft: DraftOut
    ai_weights: AiWeightsOut
    ai_pages: list[AiPageOut] | None
    writer_brief: WriterBriefOut
    max_upload_bytes: int
    images: dict[str, str]


# --- helpers ----------------------------------------------------------------


def _workspace(request: HttpRequest, action: Action = Action.SEE) -> Workspace:
    """The request's workspace, if the person's role there allows `action`; else 403."""
    return people_api.allowed(request, action).workspace


def _allowed_on(request: HttpRequest, brief_id: UUID, action: Action) -> Workspace:
    """The workspace, if the person may take `action` on this brief. One they can't even read
    is 404, the same as one that doesn't exist; one they can read but not change is 403.
    It does not read the brief, so a route that locks it reads it once, under the lock."""
    place = people_api.place_of(request)
    if not place.can(Action.READ, brief_id):
        raise HttpError(404, "Brief not found")
    if action is not Action.READ and not place.can(action, brief_id):
        raise HttpError(403, people_api.refusal(action))
    return place.workspace


def _brief(request: HttpRequest, brief_id: UUID, action: Action = Action.READ, lock: bool = False) -> Brief:
    """The brief, if the person may take `action` on it (see `_allowed_on`)."""
    return _workspace_brief(_allowed_on(request, brief_id, action), brief_id, lock=lock)


def _workspace_brief(workspace: Workspace, brief_id: UUID, lock: bool = False) -> Brief:
    """The brief, or 404. With `lock`, its row is held for the caller's transaction, so a
    delete either finished first (404) or waits until the change is written."""
    if lock:
        # The brief alone: a draft joined into a locking query can come from before the wait.
        # Read after the lock, the draft is the one that goes with the brief now held.
        brief = Brief.objects.in_workspace(workspace).select_for_update().filter(id=brief_id).first()
    else:
        brief = Brief.objects.in_workspace(workspace).select_related("draft").filter(id=brief_id).first()
    if brief is None:
        raise HttpError(404, "Brief not found")
    return brief


def _shared_with(brief: Brief) -> str | None:
    """Who the brief is with: the label of its newest active link, if it has one."""
    # A link row from another workspace never counts, even if it points at this brief.
    active = [
        link for link in brief.links.all() if link.revoked is None and link.workspace_id == brief.workspace_id
    ]
    if not active:
        return None
    return max(active, key=lambda link: link.created).label or "Shared"


def _link_out(link: ShareLink) -> dict:
    return {
        "id": link.id,
        # An ended link is never sent again, so its token is never unsealed.
        "token": None if link.revoked else link.token,
        "label": link.label,
        "can_edit": link.can_edit,
        "can_edit_brief": link.can_edit_brief,
        "created": link.created,
        "revoked": link.revoked,
        "last_used": link.last_used,
        "made_by": link.created_by.name if link.created_by else "",
        "brief_id": link.brief_id,
        "keyword": link.brief.keyword,
    }


def _weights_of(brief: Brief) -> dict | None:
    raw = brief.weights_data if hasattr(brief, "weights_data") else (brief.data or {}).get("weights")
    return raw if isinstance(raw, dict) else None


def _row(brief: Brief) -> dict:
    draft = brief.draft
    return {
        "id": brief.id,
        "keyword": brief.keyword,
        "title": brief.title,
        "country": brief.country,
        "language": brief.language,
        "device": brief.device,
        "status": brief.status,
        "progress": brief.progress,
        "error": brief.error,
        "target": brief.target,
        "score": draft.score,
        "weights": _weights_of(brief),
        "words": draft.words,
        "started": draft.revision > 0,
        "shared_with": _shared_with(brief),
        **groups.grouping(brief),
        "done": done_out(draft),
        "created": brief.created,
        "updated": max(brief.updated, draft.updated),
    }


def _sites_hidden(out: dict, place) -> dict:
    """A guest is shown no site (decision 0053): sites are the workspace's, not the brief's."""
    if not place.allows(Action.SEE_ALL):
        out["site"] = None
    return out


def _full(brief: Brief, host: str, keyed: bool = True) -> dict:
    """`keyed` gives each image its address for outside the app, which works without signing
    in and doesn't end. Only for those who can change the brief: a viewer's or guest's copy
    keeps the in-app address, so their access ending ends what their copy shows."""
    return {
        **_row(brief),
        "data": brief.data,
        "draft": _draft(brief, host),
        "also": brief.also,
        # Only needed while pages are being picked.
        "found": brief.found if brief.status == Brief.Status.CHOOSING else [],
        "related": brief.related if brief.status == Brief.Status.CHOOSING else [],
        "pages": brief.pages,
        "terms_added": brief.terms_added,
        "ai_weights": brief.workspace.ai_split(),
        "ai_pages": aicheck.pages_of(brief),
        # `keyed` is whether they can change the brief, and so spend on it.
        "can_check": keyed and ai_check.ready(),
        "bring_in": brief.page.address
        if keyed and brief.page_id and not brief.draft.revision and jobs.importable(brief)
        else None,
        "max_upload_bytes": settings.MAX_UPLOAD_BYTES,
        "images": uploads.outside_addresses(brief) if keyed else {},
        "draft_images": page_properties.own_shown(brief, brief.draft, host),
        "writer_brief": _writer_brief(brief, host),
    }


# A draft or writer's brief saved before 1.2 can hold an image's full address, on any of
# this install's host names, and one saved since by another route can carry a key or a
# token. Each is sent at the address the draft keeps, which every page knows how to show.


def _draft(brief: Brief, host: str) -> dict:
    draft = brief.draft
    if draft.workspace_id != brief.workspace_id:
        # Never a draft of another workspace, whatever the row says.
        raise HttpError(404, "Brief not found")
    return {
        "doc": uploads.kept_doc(draft.doc, host, brief),
        "seo_title": draft.seo_title,
        "description": draft.description,
        "slug": draft.slug,
        "properties": page_properties.out(brief, draft, host),
        "revision": draft.revision,
        "score": draft.score,
        "words": draft.words,
        "scorer": draft.scorer,
        "facts_ticked": facts.ticked_of(brief.data, draft.facts_ticked),
        "facts_missing": facts.ticked_of(brief.data, draft.facts_missing),
        "facts_ignored": facts.ticked_of(brief.data, draft.facts_ignored),
        "ai_check": aicheck.check_of(brief, draft),
        "updated": draft.updated,
        "done": done_out(draft),
    }


def _writer_brief(brief: Brief, host: str) -> dict:
    return {"doc": uploads.kept_doc(brief.writer_brief, host, brief), "revision": brief.writer_brief_revision}


def _lock_build_queue(workspace: Workspace) -> None:
    # A slot is reserved until the brief and its job commit. Use a lock
    # that still allows other transactions to insert workspace-owned rows.
    Workspace.objects.select_for_update(no_key=True).get(id=workspace.id)


def _room_to_build(workspace: Workspace) -> None:
    in_flight = (
        Brief.objects.in_workspace(workspace)
        .filter(status__in=[Brief.Status.QUEUED, Brief.Status.BUILDING])
        # Built after every brief asked for on its own, so they hold none up (docs/decisions/0114).
        .exclude(id__in=jobs.in_batches(workspace))
        .count()
    )
    if in_flight >= settings.MAX_BRIEFS_IN_FLIGHT:
        raise HttpError(429, "A few briefs are still being built. Wait for one to finish.")


def _also(raw: list[str], keyword: str) -> list[str]:
    # As many as the person wants: each is one more search on their own key.
    also = clean_also(raw, keyword)
    if any(len(a) > jobs.KEYWORD_MAX for a in also):
        raise HttpError(400, "Keep each keyword under 120 characters")
    return also


def _require_csrf(request: HttpRequest) -> None:
    """Routes that sign someone in have no session to hang the usual check on."""
    if check_csrf(request, lambda: None):
        raise HttpError(403, "The page is out of date. Reload and try again.")


def _check_doc(doc: dict, what: str) -> None:
    if doc.get("type") != "doc":
        raise HttpError(400, "That is not a document")
    if len(json.dumps(doc, separators=(",", ":")).encode()) > settings.MAX_DRAFT_BYTES:
        raise HttpError(413, f"{what} too long to save")


def _score(brief: Brief, draft: Draft) -> None:
    """Score the draft as it is about to be saved. A brief with no data yet leaves it as it was."""
    if not brief.data:
        return
    try:
        result = scorer.score_doc(brief.data, draft.doc, draft.seo_title, draft.description)
    except scorer.ScorerError:
        # The old score and count belong to the old revision. No score is better than
        # one that does not match (docs/decisions/0038); the next save scores it again.
        draft.score, draft.words, draft.scorer = None, 0, ""
    else:
        draft.score = result["score"]
        draft.words = result["words"]
        draft.scorer = result["scorer"]


def _save_draft(
    brief: Brief,
    payload: DraftIn,
    link: ShareLink | None = None,
    *,
    host: str = "",
    by: By = None,
    allowed: Callable[[], bool] | None = None,
    saver: history.Saver,
    label: str | None = None,
) -> dict:
    """Store the draft and score it here, with the same scorer the browser runs.

    A save through a share link holds the link for the whole write (see `_lock`). `allowed` is
    asked again inside the write once the brief is held: a token revoked while the request
    waited changes nothing.
    """
    _check_doc(payload.doc, "The draft is")
    payload.doc = uploads.kept_doc(payload.doc, host, brief)
    with transaction.atomic():
        # A version kept below points at the workspace: held first, as `by` holds it for a person
        # (decision 0040, rule 1), or a workspace delete could deadlock with this save.
        if link is not None and not hold_workspace(brief.workspace_id):
            raise HttpError(404, "This link is no longer active")
        # The brief as it is now, locked before the draft (the order a rebuild takes), so the
        # score is never made against a brief a rebuild has since replaced.
        brief = _lock(brief, link, by)
        # Asked after the lock: a token revoked while this waited for a rebuild changes nothing.
        if allowed is not None and not allowed():
            raise HttpError(403, "This token can't change this draft")
        draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=brief).first()
        if draft is None:
            raise HttpError(404, "Brief not found")
        if payload.revision != draft.revision:
            raise HttpError(409, "This draft was changed somewhere else. Reload to get the latest.")
        before = history.copy_of(draft)
        draft.doc = payload.doc
        if payload.seo_title is not None:
            draft.seo_title = payload.seo_title
        if payload.description is not None:
            draft.description = payload.description
        slug_note = page_properties.apply(brief, draft, payload.slug, payload.properties)
        draft.revision += 1
        history.replacing(brief, before, draft, saver)
        # While a rebuild runs, the brief keeps the data it had, and that is what is shown and
        # kept if the rebuild fails. Scoring against it keeps the score with this revision; a
        # rebuild that succeeds rescores under the same locks.
        _score(brief, draft)
        draft.save()
        if label is not None:
            history.mark(brief, draft, label, saver)
        props = page_properties.out(brief, draft, host)
        return {
            "revision": draft.revision,
            "slug": draft.slug,
            "slug_note": slug_note,
            "properties": props,
            # Through a share link, read while the brief is still held, with the chosen featured
            # image among the images a writer's copy can show.
            "images": None
            if link is None
            else uploads.link_outside_addresses(
                link, uploads.used_in(host, payload.doc) | page_properties.chosen_ids(draft)
            ),
            "score": draft.score,
            "weights": _weights_of(brief),
            "words": draft.words,
            "scorer": draft.scorer,
            "updated": draft.updated,
        }


def _keep_unsaved(
    brief: Brief,
    payload: DraftIn,
    link: ShareLink | None = None,
    *,
    host: str,
    by: By = None,
    saver: history.Saver,
) -> dict:
    """Keep what a refused save would have written, beside the draft and never in it (decision 0130).
    Checked as a save is, and by the same locks."""
    _check_doc(payload.doc, "The draft is")
    payload.doc = uploads.kept_doc(payload.doc, host, brief)
    with transaction.atomic():
        if link is not None and not hold_workspace(brief.workspace_id):
            raise HttpError(404, "This link is no longer active")
        brief = _lock(brief, link, by)
        draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=brief).first()
        if draft is None:
            raise HttpError(404, "Brief not found")
        if not 0 <= payload.revision <= draft.revision:
            raise HttpError(400, "That is not a revision of this draft")
        mine = history.copy_of(draft)
        mine.doc, mine.revision = payload.doc, payload.revision
        if payload.seo_title is not None:
            mine.seo_title = payload.seo_title
        if payload.description is not None:
            mine.description = payload.description
        page_properties.apply(brief, mine, payload.slug, payload.properties)
        # A save that went through but whose answer was lost is refused the next time, with nothing missing.
        if history.fingerprint(mine) == history.fingerprint(draft):
            return {"id": None, "saved": True}
        _score(brief, mine)
        kept = history.keep_unsaved(brief, mine, saver)
        if kept is None:
            raise HttpError(413, "There is no room left to keep this")
        # A link is never told of History, which it can't open.
        return {"id": kept.id if link is None else None, "saved": False}


def _lock_facts(brief: Brief, wanted: list[str], link: ShareLink | None, by: By) -> tuple[Brief, Draft]:
    """The brief and its draft, held for a write about these facts, which the brief must still have."""
    # Brief, link, draft: the order every write takes (docs/decisions/0038).
    brief = _lock(brief, link, by)
    known = {f["text"] for f in facts.facts_of(brief.data)}
    if not known.issuperset(wanted):
        raise HttpError(409, "That fact is not in this brief any more. Reload to get the latest.")
    draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=brief).first()
    if draft is None:
        raise HttpError(404, "Brief not found")
    return brief, draft


def _choose_facts(
    brief: Brief, wanted: list[str], choice: str | None, link: ShareLink | None = None, by: By = None
) -> dict:
    """Save the writer's say on one fact, or on the facts of one point. Never the whole list, so two
    tabs choosing for different facts both stand, and a choice never waits on, or conflicts with, a
    save of the text.

    A choice through a share link holds the link for the whole write (see `_lock`).
    """
    with transaction.atomic():
        brief, draft = _lock_facts(brief, wanted, link, by)
        chosen = {f: c for f, c in aicheck.choices_of(brief.data, draft).items() if f not in wanted}
        if choice is not None:
            chosen |= dict.fromkeys(wanted, choice)
        # Choices for facts a rebuild dropped go with this write.
        draft.facts_ticked = [f for f in chosen if chosen[f] == "covered"]
        draft.facts_missing = [f for f in chosen if chosen[f] == "missing"]
        # In the brief's order, whatever order they were chosen in.
        draft.facts_ticked = facts.ticked_of(brief.data, draft.facts_ticked)
        draft.facts_missing = facts.ticked_of(brief.data, draft.facts_missing)
        draft.save(update_fields=["facts_ticked", "facts_missing", "updated"])
        return {"facts_ticked": draft.facts_ticked, "facts_missing": draft.facts_missing}


def _ignore_facts(
    brief: Brief, wanted: list[str], ignored: bool, link: ShareLink | None = None, by: By = None
) -> dict:
    """Set the facts of one point aside, or bring them back. The choices on them and the score stay
    as they are (decision 0090)."""
    with transaction.atomic():
        brief, draft = _lock_facts(brief, wanted, link, by)
        kept = [f for f in facts.ticked_of(brief.data, draft.facts_ignored) if f not in wanted]
        draft.facts_ignored = facts.ticked_of(brief.data, kept + wanted if ignored else kept)
        draft.save(update_fields=["facts_ignored", "updated"])
        return {"facts_ignored": draft.facts_ignored}


def _linkers(brief: Brief, *, figures: bool) -> dict:
    workspace = brief.workspace
    site = Site.objects.in_workspace(workspace).filter(id=brief.site_id).first() if brief.site_id else None
    if site is None:
        return {"state": "no_site", "matches": [], "read": 0, "listed": 0}
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site.id, page_id=brief.page_id)
    found = None
    if brief.page_id and listed.exists():
        found = inbound.find(workspace, site, brief.page_id)
    # A page not yet linkable (unread or noindex) is looked for by what the draft calls itself.
    if found is None or found.state == "not_listed":
        draft = brief.draft
        heading = draftdoc.title_of(draft.doc)
        said = {"title": draft.seo_title or heading or brief.keyword, "h1": heading, "keyword": brief.keyword}
        own = tuple(links._own(brief)) + ((brief.imported_from,) if brief.imported_from else ())
        found = inbound.find(workspace, site, None, said, own)
    return links_api.linkers(workspace, found, site.id, figures=figures)


def _links(brief: Brief, *, figures: bool, known: bool) -> dict:
    """`figures` is whether they may see Search Console's, and `known` whether they see the site itself."""
    # Read first: making the list holds the brief, and nothing of the draft is read after that.
    skipped = brief.draft.links_skipped
    try:
        found = links.of(brief)
    except scorer.ScorerError:
        raise HttpError(503, "The pages to link to could not be worked out. Try again.") from None
    site = found.site
    about = site and {"id": site.id if known else None, "name": site.name, "home": site.home}
    return {
        "state": found.state,
        "site": about,
        "read": found.read,
        "related": found.related,
        "targets": links.shown(found.targets, figures),
        "own": found.own,
        "page": brief.page.address if brief.page_id else None,
        "skipped": skipped,
    }


def _page_at(workspace: Workspace, site: UUID | None, address: str) -> UUID:
    """The site's page at this address, held as `sites_api.page_held` holds it, or a refusal."""
    page = links.page_at(workspace, address)
    if site is None or page is None:
        raise HttpError(400, "That page is not one of the site's. Reload and try again.")
    return sites_api.page_held(workspace.id, site, page)


def _find_pages(brief: Brief, asked: str, any_word: bool) -> dict:
    pages, more = links.find(brief, asked, any_word)
    return {"pages": pages, "more": more}


def _skip_link(
    brief: Brief,
    address: str,
    skipped: bool,
    link: ShareLink | None = None,
    by: By = None,
    allowed: Callable[[], bool] | None = None,
) -> dict:
    """Set a page aside so it is not suggested, or bring it back. One page at a time, as for facts."""
    with transaction.atomic():
        brief = _lock(brief, link, by)
        if allowed is not None and not allowed():
            raise HttpError(403, "This token can't change this draft")
        draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=brief).first()
        if draft is None:
            raise HttpError(404, "Brief not found")
        try:
            kept = links.skipping(brief, draft.links_skipped, address, skipped)
        except scorer.ScorerError:
            raise HttpError(503, "The scorer could not run. Try again.") from None
        if kept is None:
            raise HttpError(409, "That page is not one this draft could link to now.")
        draft.links_skipped = kept
        draft.save(update_fields=["links_skipped", "updated"])
        return {"skipped": kept}


def _set_done(
    brief: Brief,
    done: bool,
    *,
    person=None,
    link: ShareLink | None = None,
    allowed: Callable[[], bool] | None = None,
    revision: int | None = None,
    then: Callable | None = None,
):
    """Mark the draft done, or undo it. Marking a draft already done at this revision changes
    nothing; marking one edited since starts again from now.

    The workspace is held first, so the draft.done delivery is queued in this transaction
    (decision 0040, rule 1). The draft is written by an update, so its last-edited time is
    left alone: marking it done is not an edit. `allowed` is asked again with the workspace held,
    before the brief is locked, so someone removed or demoted meanwhile, or a token revoked,
    changes nothing. `then` reads the answer from the locked brief, still inside the transaction.
    """
    with transaction.atomic():
        if not hold_workspace(brief.workspace_id):
            raise HttpError(404, "This link is no longer active" if link is not None else "Brief not found")
        # Before the brief is locked: asking holds the person's membership (decision 0040).
        if allowed is not None and not allowed():
            raise HttpError(403, "You can't change this draft")
        brief = _lock(brief, link)
        draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=brief).first()
        if draft is None:
            raise HttpError(404, "Brief not found")
        rows = Draft.objects.in_workspace(brief.workspace).filter(id=draft.id)
        if done and revision is not None and revision != draft.revision:
            raise HttpError(409, "This draft was changed somewhere else. Reload to get the latest.")
        if done and brief.status != Brief.Status.READY:
            raise HttpError(409, "This brief is not ready yet")
        shared = link is not None
        brief.draft = draft
        if not done:
            rows.update(done_at=None, done_revision=None, done_by_name="", done_by_link_label=None)
            draft.done_at = draft.done_revision = draft.done_by_link_label = None
            draft.done_by_name = ""
        elif draft.done_at is None or draft.done_revision != draft.revision:
            changes = {
                "done_at": timezone.now(),
                "done_revision": draft.revision,
                "done_by_name": "" if link is not None else person_name(person),
                "done_by_link_label": None if link is None else link.label,
            }
            rows.update(**changes)
            history.mark(
                brief,
                draft,
                history.Label.DONE,
                history.Saver.person(person) if link is None else history.Saver.link(link),
            )
            for name, value in changes.items():
                setattr(draft, name, value)
            signals.draft_done.send(sender=Draft, brief=brief)
        if then is not None:
            return then(brief)
        return {"done": done_out(draft, shared)}


def _save_writer_brief(
    brief: Brief, payload: DraftIn, link: ShareLink | None = None, *, host: str = "", by: By = None
) -> dict:
    """Store the writer's brief. It is instructions, not content: it is never scored.

    A save through a share link holds the link for the whole write (see `_lock`).
    """
    _check_doc(payload.doc, "The instructions are")
    payload.doc = uploads.kept_doc(payload.doc, host, brief)
    with transaction.atomic():
        locked = _lock(brief, link, by)
        if payload.revision != locked.writer_brief_revision:
            raise HttpError(409, "The instructions were changed somewhere else. Reload to get the latest.")
        locked.writer_brief = payload.doc
        locked.writer_brief_revision += 1
        locked.save(update_fields=["writer_brief", "writer_brief_revision", "updated"])
        return {"revision": locked.writer_brief_revision}


# --- session ----------------------------------------------------------------


@api.get("/session", response=SessionOut)
def session(request: HttpRequest):
    get_token(request)  # hands the page its CSRF cookie
    if not request.user.is_authenticated:
        return {"setup_needed": settings.SETUP_IN_BROWSER and not User.objects.exists()}
    return people_api.session_out(request)


@private.post("/session/workspace", response=SessionOut)
def choose_workspace(request: HttpRequest, payload: ChooseWorkspaceIn):
    """Work in another workspace this login can open, such as a guest's in another
    organization. The session remembers it."""
    workspace = Workspace.objects.filter(id=payload.workspace).first()
    if workspace is None or not access.has_access(request.user.pk, workspace):
        raise HttpError(404, "Workspace not found")
    access.choose(request, workspace)
    return people_api.session_out(request)


@api.post("/setup", response=SessionOut)
def setup(request: HttpRequest, payload: SetupIn):
    """Create the first account, its organization and workspace. Works once."""
    _require_csrf(request)
    if not settings.SETUP_IN_BROWSER:
        raise HttpError(403, "Setup in the browser is turned off. Run create_owner on the server.")
    email = payload.email.strip().lower()
    try:
        validate_email(email)
        password_validation.validate_password(payload.password)
    except ValidationError as e:
        raise HttpError(400, " ".join(e.messages)) from e
    account = create_first_owner(email, payload.password, payload.name.strip(), payload.workspace.strip())
    if account is None:
        raise HttpError(409, "OpenOptimize is already set up. Sign in instead.")
    user, workspace = account
    login(request, user)
    access.choose(request, workspace)
    return people_api.session_out(request, user)


@api.post("/login", response=SessionOut)
def sign_in(request: HttpRequest, payload: LoginIn):
    _require_csrf(request)
    email = payload.email.strip().lower()
    try:
        attempt = throttle.begin(request, email)
    except throttle.TooManyAttempts as e:
        raise HttpError(429, e.message) from e
    user = authenticate(request, username=email, password=payload.password)
    if user is None:
        raise HttpError(400, "That email and password do not match")
    attempt.succeeded()
    with transaction.atomic():
        # The account is held while it signs in, so a workspace delete that would remove
        # it either finishes first, and this sign-in fails as a wrong password would, or
        # waits and then ends the new session (decision 0040).
        held = get_user_model().objects.select_for_update().filter(id=user.id, is_active=True).first()
        if held is None:
            raise HttpError(400, "That email and password do not match")
        login(request, held, backend=getattr(user, "backend", None))
    return people_api.session_out(request, held)


@private.post("/logout", response={204: None})
def sign_out(request: HttpRequest):
    logout(request)
    return Status(204, None)


@private.get("/meta", response=MetaOut)
def meta(request: HttpRequest):
    return {
        "builder": BUILDER_VERSION,
        "scorer": scorer.version()["scorer"],
        "markets": [{"code": code, "name": name} for code, (_, name, _) in LOCATIONS.items()],
        "search_ready": bool(os.environ.get("DATAFORSEO_LOGIN") and os.environ.get("DATAFORSEO_PASSWORD")),
        "fallback_fetch_ready": bool(os.environ.get("FIRECRAWL_API_KEY")),
        "language_ready": nlp.ready(),
    }


# --- briefs -----------------------------------------------------------------


# What the list's state filter means. Queued and building are one state to the person.
STATES = {
    "building": [Brief.Status.QUEUED, Brief.Status.BUILDING],
    "choosing": [Brief.Status.CHOOSING],
    "ready": [Brief.Status.READY],
    "failed": [Brief.Status.FAILED],
}
# Done is not a build state: a ready brief whose draft was marked done. It is under All and Ready too.
DONE = "done"
DONE_FILTER = Q(status=Brief.Status.READY, draft__done_at__isnull=False)
SORTS = {"updated", "created", "keyword", "score"}
MAX_PAGE_SIZE = 200
# The folder filter's value for briefs in no folder.
NO_FOLDER = "none"


def _uuid_or_400(value: str, what: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as e:
        raise HttpError(400, f"Unknown {what}") from e


def in_groups(rows, workspace: Workspace, folder: str = "", tag: str = ""):
    """Narrow briefs to a folder (or to none) and to a tag, inside the workspace.

    A folder or tag of another workspace matches nothing: no brief here points at one."""
    if folder == NO_FOLDER:
        # In none of this workspace's folders, as the rows show it: a folder of another
        # workspace (from a bad import) is shown as none.
        rows = rows.exclude(folder__workspace=workspace)
    elif folder:
        # The folder's own workspace too: a row a bad import tied to another workspace's
        # folder must not answer to that folder's id.
        rows = rows.filter(folder_id=_uuid_or_400(folder, "folder"), folder__workspace=workspace)
    if tag:
        tagged = BriefTag.objects.in_workspace(workspace).filter(
            tag_id=_uuid_or_400(tag, "tag"), tag__workspace=workspace
        )
        rows = rows.filter(id__in=tagged.values("brief_id"))
    return rows


@private.get("/briefs", response=BriefPage)
def list_briefs(
    request: HttpRequest,
    q: str = "",
    state: str = "",
    sort: str = "updated",
    direction: str = "",
    page: int = 1,
    page_size: int = 50,
    folder: str = "",
    tag: str = "",
):
    if state and state not in STATES and state != DONE:
        raise HttpError(400, "Unknown state")
    if sort not in SORTS:
        raise HttpError(400, "Unknown sort")
    if direction not in {"", "asc", "desc"}:
        raise HttpError(400, "Unknown direction")
    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)

    place = people_api.allowed(request, Action.SEE)
    workspace = place.workspace
    # A guest's list is the briefs assigned to them; everyone else's is the workspace's.
    everything = place.visible(Brief.objects.in_workspace(workspace))
    searched = in_groups(everything, workspace, folder, tag)
    term = " ".join(q.split())
    if term:
        searched = searched.filter(Q(keyword__icontains=term) | Q(title__icontains=term))
    if state == DONE:
        filtered = searched.filter(DONE_FILTER)
    else:
        filtered = searched.filter(status__in=STATES[state]) if state else searched

    # Names and dates read best A to Z and newest first; the person can flip either.
    descending = (direction or ("asc" if sort == "keyword" else "desc")) == "desc"
    key = {
        "updated": Greatest("updated", "draft__updated"),
        "created": F("created"),
        "keyword": Lower("keyword"),
        "score": F("draft__score"),
    }[sort]
    order = key.desc(nulls_last=True) if descending else key.asc(nulls_last=True)

    total = filtered.count()
    start = (page - 1) * page_size
    rows = list(
        filtered.select_related("draft")
        .prefetch_related("links")
        .annotate(weights_data=F("data__weights"))
        .defer("data", "found", "writer_brief", "draft__doc")
        .order_by(order, "-created", "id")[start : start + page_size]
    )
    groups.attach(rows, workspace.id)

    by_status = dict(searched.order_by().values_list("status").annotate(n=Count("id")))
    counts = {"all": sum(by_status.values())}
    for name, statuses in STATES.items():
        counts[name] = sum(by_status.get(s, 0) for s in statuses)
    counts[DONE] = searched.filter(DONE_FILTER).count()

    shared = ShareLink.objects.in_workspace(workspace).filter(brief=OuterRef("pk"), revoked__isnull=True)
    ready = everything.filter(status=Brief.Status.READY)
    stats = everything.aggregate(
        briefs=Count("id"),
        at_target=Count("id", filter=Q(status=Brief.Status.READY, draft__score__gte=F("target"))),
        with_writer=Count("id", filter=Q(Exists(shared))),
    )
    average = ready.filter(draft__score__isnull=False).aggregate(a=Avg("draft__score"))["a"]
    stats["average_score"] = None if average is None else round(average)
    return {
        "items": [_sites_hidden(_row(b), place) for b in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "counts": counts,
        "stats": stats,
    }


@private.post("/briefs", response={201: BriefOut})
def create_brief(request: HttpRequest, payload: BriefIn, over_budget: bool = False):
    """`over_budget` is the go-ahead, from someone allowed to give it, for a build the
    monthly budget asked about."""
    workspace = _workspace(request, Action.CHANGE)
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
        _still((request.user.pk, Action.CHANGE), workspace)
        _lock_build_queue(workspace)
        groups.hold_all(workspace.id, payload.folder, payload.tags)
        # A brief that names no site is written for the default site; null means none.
        if "site" in payload.model_fields_set:
            sites_api.hold(workspace.id, payload.site)
            site = payload.site
        else:
            site = sites_api.default_held(workspace.id)
        page = sites_api.page_held(workspace.id, site, payload.page) if payload.page else None
        _room_to_build(workspace)
        # A keyword a page was scored for is already paid for.
        paid = not also and not payload.choose_pages and payload.device == "desktop"
        if not (paid and scoring.kept(workspace, keyword, payload.country, payload.language)):
            budget.guard(workspace, request.user.pk, budget.estimate_build(kind, also), over_budget)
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
            page_id=page,
            created_by=request.user,
        )
        if payload.tags:
            groups.set_tags(brief, payload.tags)
        Draft.objects.create(workspace=workspace, brief=brief)
        jobs.enqueue(workspace, jobs.kind_for(brief), jobs.build_payload(brief, request.user.pk))
        # Answered before the commit: once it lands, a worker or a delete can change the brief.
        return Status(201, _full(brief, request.get_host()))


@private.get("/briefs/{brief_id}", response=BriefOut)
def get_brief(request: HttpRequest, brief_id: UUID):
    brief = _brief(request, brief_id)
    place = people_api.place_of(request)
    keyed = place.can(Action.CHANGE, brief_id)
    return _sites_hidden(_full(brief, request.get_host(), keyed=keyed), place)


@private.patch("/briefs/{brief_id}", response=BriefOut)
def update_brief(request: HttpRequest, brief_id: UUID, payload: BriefPatch):
    workspace = _allowed_on(request, brief_id, Action.CHANGE)
    move = "folder" in payload.model_fields_set
    resite = "site" in payload.model_fields_set
    repage = "page" in payload.model_fields_set
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), workspace, brief_id)
        # New tag rows point at the workspace, so it is held first (decision 0040), then the
        # folder, tags and site, then the brief (decision 0038).
        if payload.tags is not None and not hold_workspace(workspace.id):
            raise HttpError(404, "Brief not found")
        try:
            groups.hold_all(workspace.id, payload.folder if move else None, payload.tags)
            sites_api.hold(workspace.id, payload.site if resite else None)
            # The page is held before the brief too, so its site is read ahead of the lock.
            site = page = None
            if repage and payload.page:
                site = payload.site if resite else _workspace_brief(workspace, brief_id).site_id
                page = _page_at(workspace, site, payload.page)
        except HttpError:
            # A brief that is not there is a 404, whatever folder, tag or site was sent with it.
            if not Brief.objects.in_workspace(workspace).filter(id=brief_id).exists():
                raise HttpError(404, "Brief not found") from None
            raise
        brief = _workspace_brief(workspace, brief_id, lock=True)
        fields = []
        if payload.target is not None:
            brief.target = payload.target
            fields.append("target")
        if payload.title is not None:
            brief.title = " ".join(payload.title.split())
            fields.append("title")
        if fields or (not move and not resite and not repage and payload.tags is None):
            fields.append("updated")
        # Filing a brief is not an edit to it, so it leaves "Last edited" alone.
        if move:
            brief.folder_id = payload.folder
            fields.append("folder")
        if resite:
            brief.site_id = payload.site
            fields.append("site")
            if payload.site and brief.page_id and not repage:
                listed = SitePage.objects.in_workspace(workspace).filter(site_id=payload.site)
                if not listed.filter(page_id=brief.page_id).exists():
                    brief.page_id = None
                    fields.append("page")
        if repage:
            if page and brief.site_id != site:
                raise HttpError(409, "The brief's site was changed somewhere else. Reload and try again.")
            brief.page_id = page
            fields.append("page")
        brief.save(update_fields=fields)
        if payload.tags is not None:
            groups.set_tags(brief, payload.tags)
        # Answered under the lock, so the draft read with it is the one that goes with this brief.
        return _full(brief, request.get_host())


@private.post("/briefs/{brief_id}/duplicate", response={201: BriefOut})
def duplicate_brief(request: HttpRequest, brief_id: UUID):
    """Copy a built brief with an empty draft. It never searches or fetches, so it costs nothing."""
    source = _brief(request, brief_id, Action.CHANGE)
    if source.status != Brief.Status.READY or not source.data:
        raise HttpError(409, "Only a finished brief can be duplicated")
    with transaction.atomic():
        # The workspace first (decision 0040, rule 1). The copy's rows point at it and at the
        # person, and Postgres locks both at commit: without this, a workspace delete holding
        # the workspace and waiting for the person deadlocks with the commit.
        if not hold_workspace(source.workspace_id):
            raise HttpError(404, "Brief not found")
        _still((request.user.pk, Action.CHANGE), source.workspace, source.id)
        # The copy keeps the folder, tags and site that still exist, held before it is made. All
        # three are read in one statement, so the copy never mixes the source's filing from
        # before a change with any of it from after.
        source_folder, source_tags, source_site = groups.snapshot(source)
        folder = None
        if source_folder and groups.hold(Folder, source.workspace_id, [source_folder]):
            folder = source_folder
        tags = groups.hold(Tag, source.workspace_id, source_tags)
        site = sites_api.still_there(source.workspace_id, source_site)
        # The source held, in the order every write takes (brief, then its tags, then its draft), so
        # a delete of it cannot land between reading it and copying its images. Everything below
        # is copied from this locked row (decision 0038, lock then read). The folder, tags and site
        # were held before the brief (that is their place in the order), so if a filing or site
        # change landed since, the copy would mix two states of the source: ask to try again.
        locked = Brief.objects.in_workspace(source.workspace).select_for_update().filter(id=source.id).first()
        if locked is None:
            raise HttpError(404, "Brief not found")
        if locked.status != Brief.Status.READY or not locked.data:
            raise HttpError(409, "Only a finished brief can be duplicated")
        if groups.snapshot(locked) != (source_folder, source_tags, source_site):
            raise HttpError(409, "This brief changed while it was being copied. Try again.")
        source = locked
        copy = Brief.objects.create(
            workspace=source.workspace,
            keyword=source.keyword,
            title=f"{source.title or source.keyword} (copy)"[:120],
            country=source.country,
            language=source.language,
            device=source.device,
            status=Brief.Status.READY,
            data=source.data,
            builder=source.builder,
            ai_pages=source.ai_pages,
            also=source.also,
            choose_pages=source.choose_pages,
            found=source.found,
            pages=source.pages,
            pages_added=source.pages_added,
            terms_added=source.terms_added,
            terms_off=source.terms_off,
            target=source.target,
            folder_id=folder,
            site_id=site,
            created_by=request.user,
        )
        if tags:
            groups.set_tags(copy, sorted(tags))
        source_draft = (
            Draft.objects.in_workspace(source.workspace).select_for_update().filter(brief=source).first()
        )
        if source_draft is None:
            raise HttpError(404, "Brief not found")
        # The copy's images are its own, so they load through its links and outlive the source.
        host = request.get_host()
        moved: dict[UUID, UUID] = {}
        also = page_properties.chosen_ids(source_draft)
        copy.writer_brief = uploads.copied_into(
            copy, source, source.writer_brief, host, request.user, also=also, moved=moved
        )
        copy.save(update_fields=["writer_brief"])
        # The marks travel with the copy: they are the writer's notes on the same facts. So do the
        # page's properties (decision 0054): a chosen featured image is copied as the copy's own.
        Draft.objects.create(
            workspace=source.workspace,
            brief=copy,
            facts_ticked=facts.ticked_of(source.data, source_draft.facts_ticked),
            facts_missing=facts.ticked_of(source.data, source_draft.facts_missing),
            facts_ignored=facts.ticked_of(source.data, source_draft.facts_ignored),
            links_skipped=source_draft.links_skipped,
            **page_properties.copied_into(source_draft, source.workspace_id, moved),
        )
        return Status(201, _full(copy, request.get_host()))


@private.delete("/briefs/{brief_id}", response={204: None})
def delete_brief(request: HttpRequest, brief_id: UUID):
    brief = _brief(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), brief.workspace, brief.id)
        # Django's cascade deletes the draft and links before the brief, the reverse of the
        # order every write takes (brief, link, draft). Taking the locks in that order first means
        # a delete waits for a save or rebuild instead of deadlocking with it. The brief comes
        # first: once it is locked no new link can be added, so the links read next are all of them.
        locked = Brief.objects.in_workspace(brief.workspace).select_for_update().filter(id=brief.id).first()
        if locked is None:
            return Status(204, None)
        list(
            ShareLink.objects.in_workspace(brief.workspace)
            .select_for_update()
            .filter(brief=locked)
            .order_by("id")
            .values_list("id", flat=True)
        )
        # Its tags go with it, in one statement: lock them by id first, after the links.
        tagged = BriefTag.objects.in_workspace(brief.workspace)
        held = list(
            tagged.select_for_update().filter(brief=locked).order_by("id").values_list("id", flat=True)
        )
        # Django's cascade follows the foreign key into any workspace. A row another workspace
        # holds on this brief (only a bad import makes one) is not this delete's to take.
        if held_elsewhere(brief.workspace, [locked.id]):
            raise HttpError(409, "Another workspace still uses this brief. Nothing was deleted.")
        gone = tagged.filter(id__in=held)
        gone._raw_delete(gone.db)
        draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=locked).first()
        if draft is not None and (draft.featured_upload_id or draft.social_upload_id):
            # Deleting a chosen image would otherwise reset the draft's mode in a statement of its
            # own, after the draft's delete: the draft goes with the brief, so let go of it here.
            Draft.objects.in_workspace(brief.workspace).filter(id=draft.id).update(
                featured_upload=None, social_upload=None
            )
        # Its versions go the way its tags did.
        versions = DraftVersion.objects.in_workspace(brief.workspace)
        held = list(
            versions.select_for_update().filter(brief=locked).order_by("id").values_list("id", flat=True)
        )
        gone = versions.filter(id__in=held)
        gone._raw_delete(gone.db)
        # The cascade deletes several uploads in one statement, in no set order: lock them by id
        # first. None can be added meanwhile, since the brief is held.
        images = Upload.objects.in_workspace(brief.workspace)
        found = list(images.filter(brief=locked).values_list("id", flat=True))
        held = list(
            images.select_for_update().filter(id__in=found).order_by("id").values_list("id", flat=True)
        )
        publish_holds.hold_for_briefs(brief.workspace, [locked.id], held)
        access.hold_assignments(brief.workspace, [locked.id])
        locked.delete()
    return Status(204, None)


def held_elsewhere(workspace: Workspace, brief_ids) -> bool:
    """Whether any row a delete of these briefs would cascade to belongs to another workspace."""
    return (
        access.assigned_elsewhere(workspace, brief_ids)
        or publish_holds.held_elsewhere(workspace, brief_ids)
        or any(
            model._base_manager.filter(brief_id__in=brief_ids).exclude(workspace_id=workspace.id).exists()
            for model in (BriefTag, Draft, DraftVersion, ShareLink, Upload)
        )
    )


@private.put("/briefs/{brief_id}/terms", response=BriefOut)
def set_terms(request: HttpRequest, brief_id: UUID, payload: TermsIn, over_budget: bool = False):
    """Leave terms out of a built brief, or add your own.

    Leaving a term out or bringing it back takes effect at once. A change to
    the added terms needs the pages, so the brief is rebuilt.
    """
    workspace = _allowed_on(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), workspace, brief_id)
        _lock_build_queue(workspace)
        brief = _workspace_brief(workspace, brief_id, lock=True)
        if brief.status != Brief.Status.READY or not brief.data:
            raise HttpError(409, "This brief is not ready for its terms to be changed")
        if any(len(t) > MAX_TERM_LENGTH for t in [*payload.off, *payload.added]):
            raise HttpError(400, f"A term can be at most {MAX_TERM_LENGTH} characters")
        added = clean_also(payload.added, brief.keyword)
        off = list(dict.fromkeys(payload.off))
        previous = {"terms_added": brief.terms_added, "terms_off": brief.terms_off}
        brief.terms_off, brief.error = off, ""
        if added != brief.terms_added:
            _room_to_build(workspace)
            estimate = budget.estimate_build("build_brief", brief.also, len(brief.pages))
            budget.guard(workspace, request.user.pk, estimate, over_budget)
            brief.terms_added, brief.status = added, Brief.Status.QUEUED
            brief.save(update_fields=["terms_added", "terms_off", "status", "error", "updated"])
            jobs.enqueue(
                workspace, "build_brief", jobs.build_payload(brief, request.user.pk, previous=previous)
            )
            return _full(brief, request.get_host())
        brief.data = leave_out(brief.data, off)
        brief.save(update_fields=["data", "terms_off", "error", "updated"])
        # Still inside the transaction, holding the build queue and the brief, so no rebuild can
        # publish between the score and this answer.
        jobs.rescore(brief)
        # `rescore` stores the score on its own copy of the draft; answer with that one.
        brief.draft.refresh_from_db()
        return _full(brief, request.get_host())


def change_targets(workspace: Workspace, brief_id: UUID, payload: TargetsIn) -> Brief:
    """Set or put back a brief's own targets and score its draft against them. For a caller
    that holds a transaction and has asked whether this person may change the brief."""
    _lock_build_queue(workspace)
    brief = _workspace_brief(workspace, brief_id, lock=True)
    if brief.status != Brief.Status.READY or not brief.data:
        raise HttpError(409, "This brief is not ready for its targets to be changed")
    changes = payload.dict(exclude_unset=True)
    problem = problem_with(changes)
    if problem:
        raise HttpError(400, problem)
    brief.data = set_targets(brief.data, {**targets_of(brief.data), **changes})
    brief.save(update_fields=["data", "updated"])
    jobs.rescore(brief)
    # `rescore` stores the score on its own copy of the draft; answer with that one.
    brief.draft.refresh_from_db()
    return brief


@private.patch("/briefs/{brief_id}/targets", response=BriefOut)
def patch_targets(request: HttpRequest, brief_id: UUID, payload: TargetsIn):
    """Set your own word goal and ranges for headings, paragraphs and images (decision 0097)."""
    workspace = _allowed_on(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), workspace, brief_id)
        return _full(change_targets(workspace, brief_id, payload), request.get_host())


@private.post("/briefs/{brief_id}/retry", response=BriefOut)
def retry_brief(request: HttpRequest, brief_id: UUID, over_budget: bool = False):
    workspace = _allowed_on(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), workspace, brief_id)
        _lock_build_queue(workspace)
        brief = _workspace_brief(workspace, brief_id, lock=True)
        if brief.status != Brief.Status.FAILED:
            raise HttpError(409, "Only a brief that failed can be tried again")
        _room_to_build(workspace)
        estimate = budget.estimate_build(jobs.kind_for(brief), brief.also, len(brief.pages))
        budget.guard(workspace, request.user.pk, estimate, over_budget)
        brief.status, brief.error, brief.progress = Brief.Status.QUEUED, "", ""
        brief.save(update_fields=["status", "error", "progress", "updated"])
        jobs.enqueue(workspace, jobs.kind_for(brief), jobs.build_payload(brief, request.user.pk))
        return _full(brief, request.get_host())


@private.post("/briefs/{brief_id}/pages", response=BriefOut)
def choose_pages(request: HttpRequest, brief_id: UUID, payload: PagesIn, over_budget: bool = False):
    """Pick which of the search results the brief reads, and start the build.

    Before the first build the choice is from the search results; on a built
    brief it is from every result the brief lists, and the brief is rebuilt.
    """
    workspace = _allowed_on(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), workspace, brief_id)
        _lock_build_queue(workspace)
        brief = _workspace_brief(workspace, brief_id, lock=True)
        _queue_selected_pages(
            brief,
            payload.urls,
            request.user.pk,
            added=payload.added,
            unticked=payload.unticked,
            over_budget=over_budget,
        )
        return _full(brief, request.get_host())


def _picked_pages(offered: list[str], urls: list[str], added: list[str]) -> tuple[list[str], list[str]]:
    """The pages picked from a list, with the addresses a person typed in, and which of those are new to it.

    One the list already has, however it is written, is picked there and not added again."""
    if not set(urls) <= set(offered):
        raise HttpError(400, "Choose from the pages in the list")
    known = {page_key(url): url for url in reversed(offered)}
    picked, new = list(urls), []
    for text in added:
        if len(text) > MAX_ADDRESS:
            raise HttpError(
                400,
                f"“{text.strip()[:100]}…” is too long. An address can have up to {MAX_ADDRESS:,} characters.",
            )
        try:
            url = added_address(text)
        except Blocked as e:
            raise HttpError(
                400,
                f"“{text.strip()[:100]}” can’t be added. "
                "Enter a public web address starting with http:// or https://.",
            ) from e
        if page_key(url) not in known:
            known[page_key(url)] = url
            new.append(url)
        picked.append(known[page_key(url)])
    return list(dict.fromkeys(picked)), new


def _added_page(url: str, keyword: str, *, ticked: bool = True) -> dict:
    """An added address as a row of `found`. It has no place in the results, so its rank is 0."""
    return {
        "keyword": keyword,
        "rank": 0,
        "url": url,
        "domain": urlsplit(url).hostname or "",
        "title": "",
        "note": None,
        "suggested": True,
        "choosable": True,
        "ticked": ticked,
        "added": True,
    }


def _keep_choice(brief: Brief, urls: list[str], typed: list[str], spare: list[str]) -> None:
    """Write what was selected on the pages to choose from, with the addresses new to them."""
    brief.found = [{**f, "ticked": f["choosable"] and f["url"] in urls} for f in brief.found]
    brief.found += [_added_page(url, brief.keyword) for url in typed]
    brief.found += [_added_page(url, brief.keyword, ticked=False) for url in spare]


def _queue_selected_pages(
    brief: Brief,
    selected_urls: list[str],
    user_id: UUID,
    *,
    added: list[str] | None = None,
    unticked: list[str] | None = None,
    over_budget: bool = False,
    token_id: UUID | None = None,
) -> None:
    if brief.status == Brief.Status.CHOOSING:
        rows = [f for f in brief.found if f["choosable"]]
    elif brief.status == Brief.Status.READY and brief.data:
        rows = [c for c in brief.data["competitors"] if c["excluded"] != UNRESOLVED]
    else:
        raise HttpError(409, "This brief is not ready for its pages to be chosen")
    offered = [r["url"] for r in rows]
    urls, typed = _picked_pages(offered, selected_urls, added or [])
    _, spare = _picked_pages([*offered, *typed], [], unticked or [])
    if len(urls) < jobs.MIN_PAGES:
        raise HttpError(400, f"Choose at least {jobs.MIN_PAGES} pages")
    _room_to_build(brief.workspace)
    estimate = budget.estimate_build("build_brief", brief.also, len(urls))
    budget.guard(brief.workspace, user_id, estimate, over_budget)
    # If the rebuild fails, the brief keeps what it had and these go back.
    previous = {"pages": brief.pages, "pages_added": brief.pages_added}
    # Those no longer selected stay listed, to be selected again.
    brief.pages_added = [r["url"] for r in rows if r.get("added")] + typed + spare
    if brief.status == Brief.Status.CHOOSING:
        # Kept until the brief is built: with too few pages it could read, these are chosen again.
        _keep_choice(brief, urls, typed, spare)
    brief.pages, brief.status, brief.error = urls, Brief.Status.QUEUED, ""
    brief.save(update_fields=["pages", "pages_added", "status", "found", "error", "updated"])
    jobs.enqueue(
        brief.workspace,
        "build_brief",
        jobs.build_payload(brief, user_id, previous=previous, token_id=token_id),
    )


@private.post("/briefs/{brief_id}/also", response=BriefOut)
def cover_more(request: HttpRequest, brief_id: UUID, payload: MoreKeywordsIn, over_budget: bool = False):
    """While the pages are being chosen, also cover some of the related searches. Each is
    searched, then the brief is back to choosing with their results added."""
    workspace = _allowed_on(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), workspace, brief_id)
        _lock_build_queue(workspace)
        brief = _workspace_brief(workspace, brief_id, lock=True)
        _queue_more_keywords(brief, payload, request.user.pk, over_budget=over_budget)
        return _full(brief, request.get_host())


def _queue_more_keywords(
    brief: Brief,
    payload: MoreKeywordsIn,
    user_id: UUID,
    *,
    over_budget: bool = False,
    token_id: UUID | None = None,
) -> None:
    if brief.status != Brief.Status.CHOOSING:
        raise HttpError(409, "Keywords can only be added while the pages are being chosen")
    more = clean_also(payload.also, brief.keyword)
    if not more:
        raise HttpError(400, "Choose at least one related search")
    if any(k not in brief.related for k in more):
        raise HttpError(400, "Choose from the related searches in the list")
    if payload.urls is not None or payload.added or payload.unticked:
        offered = [f["url"] for f in brief.found if f["choosable"]]
        kept = [f["url"] for f in brief.found if f["choosable"] and f.get("ticked", f["suggested"])]
        urls, typed = _picked_pages(offered, kept if payload.urls is None else payload.urls, payload.added)
        _, spare = _picked_pages([*offered, *typed], [], payload.unticked)
        # Kept with the results, so they are there after the search, a failed one or a reload.
        _keep_choice(brief, urls, typed, spare)
    _room_to_build(brief.workspace)
    budget.guard(brief.workspace, user_id, budget.estimate_searches(len(more)), over_budget)
    previous = {"also": brief.also}
    brief.also, brief.status, brief.error = [*brief.also, *more], Brief.Status.QUEUED, ""
    brief.save(update_fields=["also", "found", "status", "error", "updated"])
    jobs.enqueue(
        brief.workspace,
        "find_pages",
        jobs.build_payload(brief, user_id, previous=previous, token_id=token_id),
    )


@private.put("/briefs/{brief_id}/draft", response=SavedOut)
def save_draft(request: HttpRequest, brief_id: UUID, payload: EditorDraftIn):
    with page_properties.naming_refusals(payload.slug, payload.properties):
        brief = _brief(request, brief_id, Action.WRITE)
        return _save_draft(
            brief,
            payload,
            host=request.get_host(),
            by=(request.user.pk, Action.WRITE),
            saver=history.Saver.person(request.user),
            label=history.Label.IMPORTED if payload.source == "import" else None,
        )


@private.post("/briefs/{brief_id}/draft/unsaved", response=UnsavedOut)
def keep_unsaved(request: HttpRequest, brief_id: UUID, payload: DraftIn):
    """Keep what a save refused as stale would have written. The draft is not changed."""
    with page_properties.naming_refusals(payload.slug, payload.properties):
        return _keep_unsaved(
            _brief(request, brief_id, Action.WRITE),
            payload,
            host=request.get_host(),
            by=(request.user.pk, Action.WRITE),
            saver=history.Saver.person(request.user),
        )


# Earlier versions (decisions 0128 and 0129). Only people who can change the brief: a guest, a viewer or a
# share link would see text taken out before they were let in, and who else has worked on it.

VERSIONS_SHOWN = 100


def _saved_by(row: Draft | DraftVersion, at: datetime) -> dict:
    return {
        "at": at,
        "by": row.saved_by_name,
        "link": row.saved_link is not None,
        "via": row.saved_via,
        "words": row.words,
        "score": row.score,
    }


def _version_out(version: DraftVersion) -> dict:
    return {"id": version.id, "labels": version.labels, **_saved_by(version, history.shown_at(version))}


def _version(brief: Brief, version_id: UUID, lock: bool = False) -> DraftVersion:
    rows = history.kept_of(brief)
    version = (rows.select_for_update() if lock else rows).filter(id=version_id).first()
    if version is None:
        raise HttpError(404, "That version is no longer here")
    return version


@private.get("/briefs/{brief_id}/versions", response=VersionsOut)
def list_versions(request: HttpRequest, brief_id: UUID, key: bool = False, before: UUID | None = None):
    """Newest first. `key` leaves out those kept by themselves, and `before` goes on from a version."""
    brief = _brief(request, brief_id, Action.CHANGE)
    rows = history.kept_of(brief)
    if key:
        rows = rows.exclude(labels=[])
    if before is not None:
        last = _version(brief, before)
        rows = rows.filter(Q(created__lt=last.created) | Q(created=last.created, id__lt=last.id))
    found = list(rows.defer("doc")[: VERSIONS_SHOWN + 1])
    draft = brief.draft
    return {
        "versions": [_version_out(version) for version in found[:VERSIONS_SHOWN]],
        "more": len(found) > VERSIONS_SHOWN,
        "now": _saved_by(draft, draft.saved_at or draft.updated),
        "filled_by": history.link_filling(brief, draft),
    }


@private.post("/briefs/{brief_id}/versions", response={201: VersionOut})
def name_draft(request: HttpRequest, brief_id: UUID, payload: NameDraftIn):
    """Keep the draft as it is now under a name."""
    name = payload.name.strip()
    if not name:
        raise HttpError(400, "Give this version a name")
    brief = _brief(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        brief, draft = _hold_draft(brief, (request.user.pk, Action.CHANGE))
        if payload.revision != draft.revision:
            raise HttpError(409, "This draft was changed somewhere else. Reload to get the latest.")
        version = history.name_draft(brief, draft, name, history.Saver.person(request.user))
        if version is None:
            raise HttpError(400, "There is nothing in the draft to keep yet")
        return Status(201, _version_out(version))


@private.get("/briefs/{brief_id}/versions/{version_id}", response=VersionFullOut)
def get_version(request: HttpRequest, brief_id: UUID, version_id: UUID):
    brief = _brief(request, brief_id, Action.CHANGE)
    version = _version(brief, version_id)
    held = history.held_in(brief, version)
    host = request.get_host()
    return {
        **_version_out(version),
        "doc": uploads.kept_doc(held.doc, host, brief),
        "seo_title": held.seo_title,
        "description": held.description,
        "slug": held.slug,
        "properties": page_properties.out(brief, held, host),
        "facts_ticked": held.facts_ticked,
        "facts_missing": held.facts_missing,
        "brief_changed": history.brief_changed(brief, version),
    }


@private.put("/briefs/{brief_id}/versions/{version_id}/name", response=VersionOut)
def name_version(request: HttpRequest, brief_id: UUID, version_id: UUID, payload: VersionNameIn):
    """Name a version, or take its name away when blank."""
    brief = _brief(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        brief = _lock(brief, by=(request.user.pk, Action.CHANGE))
        version = _version(brief, version_id, lock=True)
        history.rename(version, payload.name.strip(), history.Saver.person(request.user))
        return _version_out(version)


@private.post("/briefs/{brief_id}/versions/{version_id}/restore", response=RestoredOut)
def restore_version(request: HttpRequest, brief_id: UUID, version_id: UUID, payload: RestoreIn):
    """Put parts of a version back as a new save, keeping the draft as it was first. All or nothing."""
    brief = _brief(request, brief_id, Action.CHANGE)
    host = request.get_host()
    with transaction.atomic():
        brief, draft = _hold_draft(brief, (request.user.pk, Action.CHANGE))
        if payload.revision != draft.revision:
            raise HttpError(409, "This draft was changed somewhere else. Reload to get the latest.")
        version = _version(brief, version_id)
        kept = history.restore(brief, draft, version, payload.parts, history.Saver.person(request.user))
        # A key or token that has been made since is taken out, as from any text saved.
        draft.doc = uploads.kept_doc(draft.doc, host, brief)
        draft.revision += 1
        _score(brief, draft)
        draft.save()
        brief.draft = draft
        return {**_draft(brief, host), "kept": kept.id}


def _hold_draft(brief: Brief, by: tuple[UUID, Action]) -> tuple[Brief, Draft]:
    """The brief and then its draft, held for a write."""
    brief = _lock(brief, by=by)
    draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=brief).first()
    if draft is None:
        raise HttpError(404, "Brief not found")
    return brief, draft


@private.put("/briefs/{brief_id}/draft/facts", response=FactsTicked)
def tick_fact(request: HttpRequest, brief_id: UUID, payload: FactTickIn):
    brief = _brief(request, brief_id, Action.WRITE)
    choice = "covered" if payload.ticked else None
    return _choose_facts(brief, [payload.fact], choice, by=(request.user.pk, Action.WRITE))


@private.put("/briefs/{brief_id}/draft/facts/choice", response=FactsTicked)
def choose_facts(request: HttpRequest, brief_id: UUID, payload: FactChoiceIn):
    """Say a fact is covered or missing, whatever the last check said, or take that back."""
    brief = _brief(request, brief_id, Action.WRITE)
    return _choose_facts(brief, payload.facts, payload.choice, by=(request.user.pk, Action.WRITE))


@private.put("/briefs/{brief_id}/draft/facts/ignored", response=FactsIgnored)
def ignore_facts(request: HttpRequest, brief_id: UUID, payload: FactIgnoreIn):
    """Set a fact aside as not for this draft, or bring it back. The score does not change."""
    brief = _brief(request, brief_id, Action.WRITE)
    return _ignore_facts(brief, payload.facts, payload.ignored, by=(request.user.pk, Action.WRITE))


@private.get("/briefs/{brief_id}/link-targets", response=LinksOut)
def get_link_targets(request: HttpRequest, brief_id: UUID):
    brief = _brief(request, brief_id)
    place = people_api.place_of(request)
    return _links(brief, figures=place.allows(Action.MANAGE), known=place.allows(Action.SEE_ALL))


@private.get("/briefs/{brief_id}/linkers", response=links_api.LinkersOut)
def get_linkers(request: HttpRequest, brief_id: UUID):
    """The site's pages that could link to this draft. For those who can see the whole workspace,
    as the links are added on the website, not here."""
    brief = _brief(request, brief_id)
    place = people_api.place_of(request)
    if not place.allows(Action.SEE_ALL):
        raise HttpError(404, links_api.NO_PAGE)
    return _linkers(brief, figures=place.allows(Action.MANAGE))


@private.get("/briefs/{brief_id}/link-pages", response=LinkPagesOut)
def find_link_pages(
    request: HttpRequest, brief_id: UUID, q: str = Query("", max_length=1000), any_word: bool = False
):
    return _find_pages(_brief(request, brief_id, Action.WRITE), q, any_word)


@private.put("/briefs/{brief_id}/draft/links-skipped", response=LinksSkipped)
def skip_link(request: HttpRequest, brief_id: UUID, payload: LinkSkipIn):
    brief = _brief(request, brief_id, Action.WRITE)
    return _skip_link(brief, payload.address, payload.skipped, by=(request.user.pk, Action.WRITE))


def _check_out(job: Job) -> dict:
    result = job.result or {}
    failed = job.status == Job.Status.FAILED
    return {
        "id": job.id,
        "status": job.status,
        "progress": job.progress,
        "checked": job.status == Job.Status.DONE or result.get("checked") is True,
        "error": (result.get("error") or jobs.CHECK_FAILED) if failed else "",
    }


@private.post("/briefs/{brief_id}/draft/check", response={202: CheckOut})
def check_draft(request: HttpRequest, brief_id: UUID, payload: CheckIn, over_budget: bool = False):
    """Have a small model say which facts the saved draft covers. Each check is paid for, so it
    takes the role that builds and imports do, and never runs by itself."""
    brief = _brief(request, brief_id, Action.CHANGE)
    if payload.revision != brief.draft.revision:
        raise HttpError(409, "This draft was changed somewhere else. Reload to get the latest.")
    if not ai_check.ready():
        raise HttpError(409, "AI checks need a DataForSEO login on this install.")
    try:
        why = aicheck.why_not(brief, brief.draft)
    except scorer.ScorerError as e:
        raise HttpError(503, "The scorer could not run. Try again.") from e
    if why is not None:
        raise HttpError(409, why)
    estimate = budget.estimate_check(aicheck.fact_count(brief), aicheck.pages_to_check(brief))
    budget.guard(brief.workspace, request.user.pk, estimate, over_budget)
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), brief.workspace, brief.id)
        job = jobs.enqueue_check(brief, request.user)
    return Status(202, _check_out(job))


@private.get("/briefs/{brief_id}/draft/check/{job_id}", response=CheckOut)
def check_status(request: HttpRequest, brief_id: UUID, job_id: UUID):
    brief = _brief(request, brief_id)
    job = (
        Job.objects.in_workspace(brief.workspace)
        .filter(id=job_id, kind="check_draft", payload__brief_id=str(brief.id))
        .first()
    )
    if job is None:
        raise HttpError(404, "Check not found")
    return _check_out(job)


IMPORT_FAILED = "We couldn’t import that page. Try again."


def _import_out(job: Job) -> dict:
    result = job.result or {}
    failed = job.status == Job.Status.FAILED
    # One read by the version before had none.
    fields = result.get("fields") or {}
    return {
        "id": job.id,
        "status": job.status,
        "progress": job.progress,
        "html": result.get("html") if job.status == Job.Status.DONE else None,
        # Cut to what a draft can hold, so a page with too much never stops the save.
        "title": fields.get("title", "")[:SEO_TITLE_MAX],
        "description": fields.get("description", "")[:DESCRIPTION_MAX],
        "slug": fields.get("slug", ""),
        "social_title": fields.get("social_title", "")[:SEO_TITLE_MAX],
        "social_description": fields.get("social_description", "")[:DESCRIPTION_MAX],
        "error": (result.get("error") or IMPORT_FAILED) if failed else "",
    }


@private.put("/briefs/{brief_id}/done", response=DoneState)
def set_done(request: HttpRequest, brief_id: UUID, payload: DoneIn):
    workspace = _allowed_on(request, brief_id, Action.READ)
    if not can_edit_draft(request.user.id, workspace, brief_id):
        raise HttpError(403, "You can't change this draft")
    return _set_done(
        _workspace_brief(workspace, brief_id),
        payload.done,
        person=request.user,
        allowed=lambda: can_edit_draft(request.user.id, workspace, brief_id, held=True),
        revision=payload.revision,
    )


@private.post("/briefs/{brief_id}/draft/import", response={202: ImportOut})
def import_draft(request: HttpRequest, brief_id: UUID, payload: ImportIn, over_budget: bool = False):
    """Start reading a page in the background, so a slow page never holds a web worker."""
    brief = _brief(request, brief_id, Action.CHANGE)
    if not jobs.importable(brief):
        raise HttpError(409, jobs.NOT_EMPTY)
    try:
        address = web_url(payload.url.strip(), standard_ports=True)
        if address.userinfo:
            raise Blocked("Address contains credentials")
    except Blocked as e:
        raise HttpError(400, "Enter a public web address starting with http:// or https://.") from e
    budget.guard(brief.workspace, request.user.pk, budget.estimate_import(), over_budget)
    with transaction.atomic():
        # The workspace and membership held, and the role asked again, before the old jobs
        # are cleared and this one queued: a workspace deleted or a role lowered meanwhile
        # answers 404 or 403, never a job for a workspace that is gone.
        _still((request.user.pk, Action.CHANGE), brief.workspace, brief.id)
        job = jobs.enqueue_import(brief, str(address.copy_with(fragment=None)), request.user)
    return Status(202, _import_out(job))


@private.get("/briefs/{brief_id}/draft/import/{job_id}", response=ImportOut)
def import_status(request: HttpRequest, brief_id: UUID, job_id: UUID):
    brief = _brief(request, brief_id)
    job = (
        Job.objects.in_workspace(brief.workspace)
        .filter(id=job_id, kind="import_page", payload__brief_id=str(brief.id))
        .first()
    )
    if job is None:
        raise HttpError(404, "Import not found")
    return _import_out(job)


@private.put("/briefs/{brief_id}/writer-brief", response=WriterBriefSaved)
def save_writer_brief(request: HttpRequest, brief_id: UUID, payload: DraftIn):
    brief = _brief(request, brief_id, Action.WRITE)
    return _save_writer_brief(brief, payload, host=request.get_host(), by=(request.user.pk, Action.WRITE))


# --- images -----------------------------------------------------------------


@private.post("/briefs/{brief_id}/uploads", response={201: UploadOut})
def upload_image(request: HttpRequest, brief_id: UUID):
    brief = _brief(request, brief_id, Action.WRITE)
    keyed = False

    def hold() -> None:
        nonlocal keyed
        # Decided with the membership held, before any tenant row: the address handed back
        # is the one the role allows as the image is stored, and nothing after the commit
        # can turn a stored image into an error.
        keyed = access.held_can(request.user.pk, Action.CHANGE, brief.workspace, brief_id)
        _lock(brief, by=(request.user.pk, Action.WRITE))

    # The brief before the quota lock, the order a shared upload takes.
    upload = uploads.store(request, brief, request.user, hold=hold)
    outside = uploads.outside_address(upload.id, upload.key) if keyed else uploads.address(upload.id)
    return Status(201, uploads.out(upload, outside))


@private.get("/uploads/{upload_id}")
def get_upload(request: HttpRequest, upload_id: UUID):
    place = people_api.place_of(request)
    upload = uploads.for_member(place.workspace, upload_id)
    # A guest sees the images of their own briefs only.
    if upload is not None and not place.can(Action.READ, upload.brief_id):
        upload = None
    return uploads.serve(upload)


@api.get("/uploads/{upload_id}/{key}")
def get_outside_upload(request: HttpRequest, upload_id: UUID, key: str):
    return uploads.serve(uploads.for_outside(upload_id, key))


@api.get("/uploads/{upload_id}/{link_id}/{key}")
def get_link_outside_upload(request: HttpRequest, upload_id: UUID, link_id: UUID, key: str):
    return uploads.serve(uploads.for_link_outside(upload_id, link_id, key))


# --- share links ------------------------------------------------------------


@private.get("/briefs/{brief_id}/links", response=list[LinkOut])
def list_links(request: HttpRequest, brief_id: UUID):
    # A link opens the brief for writing to whoever holds it, so only those who may
    # change the brief see them.
    brief = _brief(request, brief_id, Action.CHANGE)
    links = (
        ShareLink.objects.in_workspace(brief.workspace)
        .filter(brief=brief)
        .select_related("brief", "created_by")
    )
    return [_link_out(link) for link in links]


def _revision_of(brief: Brief) -> int:
    """The draft's revision, with the brief held so no save can move it."""
    drafts = Draft.objects.in_workspace(brief.workspace).filter(brief=brief)
    return drafts.values_list("revision", flat=True).first() or 0


@private.post("/briefs/{brief_id}/links", response={201: LinkOut})
def create_link(request: HttpRequest, brief_id: UUID, payload: LinkIn):
    brief = _brief(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        # The workspace first (decision 0040, rule 1): the new link's row key-shares it, and
        # taking that after the brief could deadlock a workspace delete.
        if not hold_workspace(brief.workspace_id):
            raise HttpError(404, "Brief not found")
        # A brief being deleted is locked; wait for it and answer 404 rather than fail the insert.
        brief = _lock(brief, by=(request.user.pk, Action.CHANGE))
        link = ShareLink.objects.create(
            workspace=brief.workspace,
            brief=brief,
            label=payload.label.strip(),
            can_edit=payload.can_edit,
            # Changing the instructions is a step past writing the draft, never instead of it.
            can_edit_brief=payload.can_edit and payload.can_edit_brief,
            history_from=_revision_of(brief),
            created_by=request.user,
        )
        return Status(201, _link_out(link))


@private.get("/links", response=list[LinkOut])
def list_all_links(request: HttpRequest):
    workspace = _workspace(request, Action.CHANGE)
    # The brief too: a link row that names another workspace's brief must not show its keyword.
    links = (
        ShareLink.objects.in_workspace(workspace)
        .filter(brief__workspace=workspace)
        .select_related("brief", "created_by")
        .defer("brief__data")
    )
    return [_link_out(link) for link in links]


@private.delete("/links/{link_id}", response={204: None})
def revoke_link(request: HttpRequest, link_id: UUID):
    workspace = _workspace(request, Action.CHANGE)
    with transaction.atomic():
        _still((request.user.pk, Action.CHANGE), workspace)
        changed = (
            ShareLink.objects.in_workspace(workspace)
            .filter(id=link_id, revoked__isnull=True)
            .update(revoked=timezone.now())
        )
    if not changed:
        raise HttpError(404, "Link not found")
    return Status(204, None)


# --- guests -----------------------------------------------------------------


@private.get("/briefs/{brief_id}/guests", response=list[GuestOut])
def list_guests(request: HttpRequest, brief_id: UUID):
    """The workspace's guests, and which of them this brief is assigned to."""
    brief = _brief(request, brief_id, Action.CHANGE)
    return people_api.guests_of(brief.workspace, brief.id)


@private.put("/briefs/{brief_id}/guests/{user_id}", response=list[GuestOut])
def assign_guest(request: HttpRequest, brief_id: UUID, user_id: UUID):
    brief = _brief(request, brief_id, Action.CHANGE)
    workspace = brief.workspace
    if not people_api.assign_guest(
        workspace, request.user.pk, user_id, lambda: _workspace_brief(workspace, brief_id, lock=True)
    ):
        raise HttpError(404, "Guest not found")
    return people_api.guests_of(workspace, brief.id)


@private.delete("/briefs/{brief_id}/guests/{user_id}", response=list[GuestOut])
def unassign_guest(request: HttpRequest, brief_id: UUID, user_id: UUID):
    brief = _brief(request, brief_id, Action.CHANGE)
    workspace = brief.workspace
    people_api.unassign_guest(workspace, request.user.pk, brief.id, user_id)
    return people_api.guests_of(workspace, brief.id)


@private.get("/my-briefs", response=list[MyBriefOut])
def my_briefs(request: HttpRequest):
    """The briefs assigned to this login as a guest, in every organization it is in."""
    found = []
    for workspace, role in access.workspaces_of(request.user.pk):
        if role != access.GUEST:
            continue
        mine = access.given_to(request.user.pk, workspace, Brief.objects.in_workspace(workspace))
        organisation = workspace.organisation.name
        for brief in mine.select_related("draft").defer("data", "found", "writer_brief", "draft__doc"):
            found.append(
                {
                    "id": brief.id,
                    "keyword": brief.keyword,
                    "title": brief.title,
                    "status": brief.status,
                    "workspace_id": workspace.id,
                    "workspace": workspace.name,
                    "organisation": organisation,
                    "updated": max(brief.updated, brief.draft.updated),
                }
            )
    return sorted(found, key=lambda b: b["updated"], reverse=True)


By = tuple[UUID, Action] | None


def _still(by: tuple[UUID, Action], workspace: Workspace, brief_id: UUID | None = None) -> None:
    """Ask again, inside a write's transaction and before any tenant row is locked, whether
    the person may still take this action. The access check at the start of a route is a
    plain read; a demotion, removal or unassignment that lands while the write waits for a
    lock is seen here, or waits for the write (see `access.held_can`)."""
    user_id, action = by
    if access.held_can(user_id, action, workspace, brief_id):
        return
    if brief_id is not None and not access.can(user_id, Action.READ, workspace, brief_id):
        raise HttpError(404, "Brief not found")
    raise HttpError(403, people_api.refusal(action))


def _lock(brief: Brief, link: ShareLink | None = None, by: By = None) -> Brief:
    """Lock the brief, then the link a write came through, inside the write's transaction.

    Every write that holds more than one of these rows takes them in one order: brief, link,
    draft (docs/decisions/0038). A brief deleted meanwhile answers 404, not an error. A
    signed-in write passes `by`, who it is and what they do, to be asked again first.
    """
    if by is not None:
        _still(by, brief.workspace, brief.id)
    locked = Brief.objects.in_workspace(brief.workspace).select_for_update().filter(id=brief.id).first()
    if locked is None:
        raise HttpError(404, "This link is no longer active" if link is not None else "Brief not found")
    if link is not None:
        _hold(link)
    return locked


def _hold(link: ShareLink) -> None:
    """Lock the link's row and check it again, inside the write's transaction.

    Revoking updates the same row, so it waits for a write already holding the link,
    and a write that starts after a revoke sees it. Once revoke answers, no request
    through the link can still land. Taken through `_lock`, after the brief and before the draft.
    """
    can_edit = (
        ShareLink.objects.in_workspace(link.workspace)
        .select_for_update()
        .filter(id=link.id, revoked__isnull=True)
        .values_list("can_edit", flat=True)
        .first()
    )
    if can_edit is None:
        raise HttpError(404, "This link is no longer active")
    if not can_edit:
        raise HttpError(403, "This link is view only")


def _link(request: HttpRequest, token: str, kind: str) -> ShareLink:
    """A share link is its own proof of access, to one brief, until it is revoked.

    Only the link's own small row is read before its limit is counted, so a refused
    request never reads the brief or the draft. A token that does not work counts
    against the address instead.
    """
    link = (
        ShareLink.objects.select_related("workspace")
        .filter(token_hash=linktokens.hash_token(token), revoked__isnull=True)
        .first()
    )
    if link is None:
        limits.miss(request)
        raise HttpError(404, "This link is no longer active")
    limits.by_link(link.id, kind)
    now = timezone.now()
    if link.last_used is None or now - link.last_used > timedelta(minutes=1):
        ShareLink.objects.in_workspace(link.workspace).filter(id=link.id).update(last_used=now)
    return link


def _linked_brief(link: ShareLink) -> Brief:
    """The link's brief, read only after the link's limit is counted.

    A link, its brief and the brief's draft share a workspace. A row that disagrees opens nothing.
    """
    brief = (
        Brief.objects.in_workspace(link.workspace)
        .select_related("draft")
        .filter(id=link.brief_id)
        .filter(Q(draft__isnull=True) | Q(draft__workspace=link.workspace))
        .first()
    )
    if brief is None:
        raise HttpError(404, "This link is no longer active")
    brief.workspace = link.workspace
    return brief


@private.get("/briefs/{brief_id}/site-icons", response=sites_api.IconsOut)
def brief_site_icons(request: HttpRequest, brief_id: UUID):
    brief = _brief(request, brief_id)
    hosts = site_icons.of_brief(brief)
    # The brief's own site, for the search preview. A guest is not told which it is.
    if brief.site_id and access.can(request.user.pk, Action.SEE_ALL, brief.workspace):
        hosts += filter(None, [site_icons.host_of(brief.site.home)])
    return site_icons.wanted(brief.workspace, hosts)


@shared.get("/{token}/site-icons", response=sites_api.IconsOut)
def shared_site_icons(request: HttpRequest, token: str):
    # A count of its own: an open brief asks for icons again and again while they are looked up.
    brief = _linked_brief(_link(request, token, "icons"))
    return site_icons.wanted(brief.workspace, site_icons.of_brief(brief, shared=True))


@shared.get("/{token}", response=SharedOut)
def get_shared(request: HttpRequest, token: str):
    link = _link(request, token, "read")
    brief = _linked_brief(link)
    return {
        "keyword": brief.keyword,
        "country": brief.country,
        "status": brief.status,
        # Only of a build under way: nothing left from an earlier one goes out through a link.
        "progress": brief.progress if brief.status in (Brief.Status.QUEUED, Brief.Status.BUILDING) else "",
        "target": brief.target,
        "can_edit": link.can_edit,
        "can_edit_brief": link.can_edit_brief,
        "label": link.label,
        "weights": _weights_of(brief),
        "data": brief.data,
        "draft": {**_draft(brief, request.get_host()), "done": done_out(brief.draft, shared=True)},
        "ai_weights": brief.workspace.ai_split(),
        "ai_pages": aicheck.pages_of(brief),
        "writer_brief": _writer_brief(brief, request.get_host()),
        "max_upload_bytes": settings.MAX_UPLOAD_BYTES,
        # What a writer's copy carries: never the link's token, and only while the link is live.
        "images": uploads.link_outside_addresses(
            link,
            uploads.used_in(request.get_host(), brief.draft.doc, brief.writer_brief)
            | page_properties.chosen_ids(brief.draft),
        ),
    }


@shared.put("/{token}/draft", response=SavedOut)
def save_shared_draft(request: HttpRequest, token: str, payload: DraftIn):
    link = _link(request, token, "save")
    with page_properties.naming_refusals(payload.slug, payload.properties):
        if not link.can_edit:
            raise HttpError(403, "This link is view only")
        # Only a name for how it came: anyone can send this header, so nothing is allowed by it.
        docs = addon_origin_allowed(request.headers.get("Origin", ""))
        saver = history.Saver.link(link, history.Via.DOCS if docs else history.Via.LINK)
        return _save_draft(_linked_brief(link), payload, link, host=request.get_host(), saver=saver)


@shared.post("/{token}/draft/unsaved", response=UnsavedOut)
def keep_shared_unsaved(request: HttpRequest, token: str, payload: DraftIn):
    link = _link(request, token, "save")
    with page_properties.naming_refusals(payload.slug, payload.properties):
        if not link.can_edit:
            raise HttpError(403, "This link is view only")
        saver = history.Saver.link(link)
        return _keep_unsaved(_linked_brief(link), payload, link, host=request.get_host(), saver=saver)


@shared.put("/{token}/draft/facts", response=FactsTicked)
def tick_shared_fact(request: HttpRequest, token: str, payload: FactTickIn):
    link = _link(request, token, "save")
    if not link.can_edit:
        raise HttpError(403, "This link is view only")
    # Checked again under the link's lock inside the write: a link made view only meanwhile marks nothing.
    return _choose_facts(_linked_brief(link), [payload.fact], "covered" if payload.ticked else None, link)


@shared.put("/{token}/draft/facts/choice", response=FactsTicked)
def choose_shared_facts(request: HttpRequest, token: str, payload: FactChoiceIn):
    link = _link(request, token, "save")
    if not link.can_edit:
        raise HttpError(403, "This link is view only")
    return _choose_facts(_linked_brief(link), payload.facts, payload.choice, link)


@shared.put("/{token}/draft/facts/ignored", response=FactsIgnored)
def ignore_shared_facts(request: HttpRequest, token: str, payload: FactIgnoreIn):
    link = _link(request, token, "save")
    if not link.can_edit:
        raise HttpError(403, "This link is view only")
    return _ignore_facts(_linked_brief(link), payload.facts, payload.ignored, link)


@shared.get("/{token}/link-targets", response=LinksOut)
def get_shared_link_targets(request: HttpRequest, token: str):
    return _links(_linked_brief(_link(request, token, "read")), figures=False, known=False)


@shared.get("/{token}/link-pages", response=LinkPagesOut)
def find_shared_link_pages(
    request: HttpRequest, token: str, q: str = Query("", max_length=1000), any_word: bool = False
):
    link = _link(request, token, "read")
    if not link.can_edit:
        raise HttpError(403, "This link is view only")
    return _find_pages(_linked_brief(link), q, any_word)


@shared.put("/{token}/draft/links-skipped", response=LinksSkipped)
def skip_shared_link(request: HttpRequest, token: str, payload: LinkSkipIn):
    link = _link(request, token, "save")
    if not link.can_edit:
        raise HttpError(403, "This link is view only")
    return _skip_link(_linked_brief(link), payload.address, payload.skipped, link)


@shared.put("/{token}/done", response=DoneState)
def set_shared_done(request: HttpRequest, token: str, payload: DoneIn):
    link = _link(request, token, "save")
    if not link.can_edit:
        raise HttpError(403, "This link is view only")
    return _set_done(_linked_brief(link), payload.done, link=link, revision=payload.revision)


@shared.put("/{token}/writer-brief", response=WriterBriefSaved)
def save_shared_writer_brief(request: HttpRequest, token: str, payload: DraftIn):
    link = _link(request, token, "save")
    if not (link.can_edit and link.can_edit_brief):
        raise HttpError(403, "This link cannot change the instructions")
    saved = _save_writer_brief(_linked_brief(link), payload, link, host=request.get_host())
    return {**saved, "images": _shown_through(link, request, payload.doc)}


def _shown_through(link: ShareLink, request: HttpRequest, doc: dict) -> dict[str, str]:
    """A writer's copy of each image a saved document shows. An image put back after the page
    loaded, such as one taken out and pasted in again, is among them, so its copy works too."""
    return uploads.link_outside_addresses(link, uploads.used_in(request.get_host(), doc))


@shared.post("/{token}/uploads", response={201: UploadOut})
def upload_shared_image(request: HttpRequest, token: str):
    link = _link(request, token, "upload")
    if not link.can_edit:
        raise HttpError(403, "This link is view only")
    brief = _linked_brief(link)
    upload = uploads.store(request, brief, hold=lambda: _lock(brief, link))
    # What leaves through a link stops loading when the link is revoked, and carries no token.
    return Status(201, uploads.out(upload, uploads.link_outside_address(upload.id, link.id, upload.key)))


@shared.get("/{token}/uploads/{upload_id}")
def get_shared_upload(request: HttpRequest, token: str, upload_id: UUID):
    return uploads.serve(uploads.for_link(_link(request, token, "image"), upload_id))


@api.exception_handler(limits.TooManyRequests)
def too_many_requests(request: HttpRequest, error: limits.TooManyRequests):
    response = api.create_response(request, {"detail": error.message}, status=429)
    response["Retry-After"] = str(error.retry_after)
    return response


@api.exception_handler(budget.OverBudget)
def over_budget(request: HttpRequest, error: budget.OverBudget):
    return api.create_response(request, error.out(), status=403 if error.refused else 409)


api.add_router("", private)
api.add_router("/shared", shared)
api.add_router("", people_api.people)
api.add_router("/access", people_api.links)
api.add_router("", workspaces_api.router)
api.add_router("", groups.router)
api.add_router("", usage_api.router)
api.add_router("", sites_api.router)
api.add_router("", google_api.router)
api.add_router("", search_console_api.router)
api.add_router("", analytics_api.router)
api.add_router("", notfound_api.router)
api.add_router("", visits_api.router)
api.add_router("", adding_api.router)
api.add_router("", sitepages_api.router)
api.add_router("", links_api.router)
api.add_router("", google_index_api.router)
api.add_router("", web_vitals_api.router)
api.add_router("", filters_api.router)
api.add_router("", brands_api.router)
api.add_router("", anonymized_api.router)
api.add_router("", groups_api.router)
api.add_router("", performance_api.router)
api.add_router("", opportunities_api.router)
api.add_router("", ideas_api.router)
api.add_router("", overview_api.router)
api.add_router("", reports_api.router)
api.add_router("", following_api.router)
api.add_router("", bing_api.router)
api.add_router("", bing_screen_api.router)
api.add_router("", alerts_api.router)
api.add_router("", portfolio_api.router)
api.add_router("", layout_api.router)
api.add_router("", sharing_api.router)
api.add_router("", sharing_reports.router)
api.add_router("", sharing_brand.router)
api.add_router("", sharing_api.stopping)
api.add_router("/view", sharing_api.visitors)
api.add_router("", changes_api.router)
api.add_router("", page_changes_api.router)
api.add_router("", seo_tests_api.router)
api.add_router("", moves_api.router)
api.add_router("", search_updates_api.router)
api.add_router("/publishing", publishing_api.router)
api.add_router("", crawlers_api.router)
api.add_router("", crawler_figures_api.router)
api.add_router("/crawler-logs", crawlers_api.sending)
