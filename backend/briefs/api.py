"""The HTTP API. Signed-in routes work inside the caller's workspace; shared routes
work inside the one brief their link unlocks."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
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
from ninja import NinjaAPI, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from ninja.utils import check_csrf
from pydantic import Field

from accounts import access, throttle
from accounts import api as people_api
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from accounts.setup import create_first_owner
from engine import BUILDER_VERSION, scorer
from engine.build import UNRESOLVED, leave_out
from engine.fetch import Blocked, web_url
from engine.serp import LOCATIONS
from engine.terms import clean_also
from workspaces import api as workspaces_api

from . import groups, jobs, limits, linktokens, uploads
from .groups import GroupOut
from .models import (
    DESCRIPTION_MAX,
    SEO_TITLE_MAX,
    Brief,
    BriefTag,
    Draft,
    Folder,
    Job,
    ShareLink,
    Tag,
    Upload,
)

api = NinjaAPI(title="OpenOptimize", version="1.2.0", docs_url=None, openapi_url=None)
private = Router(auth=django_auth)
shared = Router()

DEVICES = {"desktop", "mobile"}
LANGUAGES = {"en"}
MAX_TERM_LENGTH = 120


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


class PagesIn(Schema):
    urls: list[str]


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
    created: datetime
    updated: datetime


class DraftOut(Schema):
    doc: dict
    seo_title: str
    description: str
    revision: int
    score: int | None
    words: int
    scorer: str
    updated: datetime


class WriterBriefOut(Schema):
    doc: dict
    revision: int


class BriefOut(BriefRow):
    max_upload_bytes: int
    # Each uploaded image's address for outside the app, by id: what an export or a copy carries.
    images: dict[str, str]
    writer_brief: WriterBriefOut
    data: dict | None
    also: list[str]
    found: list[dict]
    pages: list[str]
    terms_added: list[str]
    draft: DraftOut


class TermsIn(Schema):
    off: list[str]
    added: list[str]


class BriefPatch(Schema):
    target: int | None = Field(default=None, ge=1, le=100)
    # Blank clears the name, so the list shows the keyword again.
    title: str | None = Field(default=None, max_length=120)
    # Sent as null, the brief leaves its folder. Left out, it stays where it is.
    folder: UUID | None = None
    # The brief's whole set of tags. Left out, they stay as they are.
    tags: list[UUID] | None = None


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


class WriterBriefSaved(Schema):
    revision: int
    # Through a share link: what a writer's copy of each image in the saved document carries.
    images: dict[str, str] | None = None


class ImportIn(Schema):
    url: str = Field(max_length=2048)


class ImportOut(Schema):
    """An import running in the background. `html` is set once it is done."""

    id: UUID
    status: str
    progress: str
    html: str | None
    error: str


class SavedOut(Schema):
    revision: int
    # Through a share link: what a writer's copy of each image in the saved draft carries.
    images: dict[str, str] | None = None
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
    brief_id: UUID
    keyword: str


class SharedOut(Schema):
    keyword: str
    country: str
    status: str
    target: int
    can_edit: bool
    can_edit_brief: bool
    label: str
    weights: WeightsOut | None
    data: dict | None
    draft: DraftOut
    writer_brief: WriterBriefOut
    max_upload_bytes: int
    images: dict[str, str]


# --- helpers ----------------------------------------------------------------


def _workspace(request: HttpRequest, action: Action = Action.SEE) -> Workspace:
    """The request's workspace, if the person's role there allows `action`; else 403."""
    return people_api.allowed(request, action).workspace


def _brief(request: HttpRequest, brief_id: UUID, action: Action = Action.READ, lock: bool = False) -> Brief:
    """The brief, if the person may take `action` on it. One they can't even read is 404,
    the same as one that doesn't exist; one they can read but not change is 403."""
    place = people_api.place_of(request)
    if not place.can(Action.READ, brief_id):
        raise HttpError(404, "Brief not found")
    if action is not Action.READ and not place.can(action, brief_id):
        raise HttpError(403, people_api.refusal(action))
    return _workspace_brief(place.workspace, brief_id, lock=lock)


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
        "created": brief.created,
        "updated": max(brief.updated, draft.updated),
    }


def _full(brief: Brief, host: str) -> dict:
    return {
        **_row(brief),
        "data": brief.data,
        "draft": _draft(brief, host),
        "also": brief.also,
        # Only needed while pages are being picked.
        "found": brief.found if brief.status == Brief.Status.CHOOSING else [],
        "pages": brief.pages,
        "terms_added": brief.terms_added,
        "max_upload_bytes": settings.MAX_UPLOAD_BYTES,
        "images": uploads.outside_addresses(brief),
        "writer_brief": _writer_brief(brief, host),
    }


# A draft or writer's brief saved before 1.2 can hold an image's full address, on any of
# this install's host names, and one saved since by another route can carry a key or a
# token. Each is sent at the address the draft keeps, which every page knows how to show.


def _draft(brief: Brief, host: str) -> dict:
    draft = brief.draft
    return {
        "doc": uploads.kept_doc(draft.doc, host, brief),
        "seo_title": draft.seo_title,
        "description": draft.description,
        "revision": draft.revision,
        "score": draft.score,
        "words": draft.words,
        "scorer": draft.scorer,
        "updated": draft.updated,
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
        .count()
    )
    if in_flight >= settings.MAX_BRIEFS_IN_FLIGHT:
        raise HttpError(429, "A few briefs are still being built. Wait for one to finish.")


def _also(raw: list[str], keyword: str) -> list[str]:
    # As many as the person wants: each is one more search on their own key.
    also = clean_also(raw, keyword)
    if any(len(a) > 120 for a in also):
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
        raise HttpError(413, f"The {what} is too long to save")


def _save_draft(brief: Brief, payload: DraftIn, link: ShareLink | None = None, *, host: str = "") -> dict:
    """Store the draft and score it here, with the same scorer the browser runs.

    A save through a share link holds the link for the whole write (see `_lock`).
    """
    _check_doc(payload.doc, "draft")
    payload.doc = uploads.kept_doc(payload.doc, host, brief)
    with transaction.atomic():
        # The brief as it is now, locked before the draft (the order a rebuild takes), so the
        # score is never made against a brief a rebuild has since replaced.
        brief = _lock(brief, link)
        draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=brief).first()
        if draft is None:
            raise HttpError(404, "Brief not found")
        if payload.revision != draft.revision:
            raise HttpError(409, "This draft was changed somewhere else. Reload to get the latest.")
        draft.doc = payload.doc
        if payload.seo_title is not None:
            draft.seo_title = payload.seo_title
        if payload.description is not None:
            draft.description = payload.description
        draft.revision += 1
        # While a rebuild runs, the brief keeps the data it had, and that is what is shown and
        # kept if the rebuild fails. Scoring against it keeps the score with this revision; a
        # rebuild that succeeds rescores under the same locks.
        if brief.data:
            try:
                result = scorer.score_doc(brief.data, payload.doc, draft.seo_title, draft.description)
            except scorer.ScorerError:
                # The old score and count belong to the old revision. No score is better than
                # one that does not match (docs/decisions/0038); the next save scores it again.
                draft.score, draft.words, draft.scorer = None, 0, ""
            else:
                draft.score = result["score"]
                draft.words = result["words"]
                draft.scorer = result["scorer"]
        draft.save()
        return {
            "revision": draft.revision,
            "score": draft.score,
            "weights": _weights_of(brief),
            "words": draft.words,
            "scorer": draft.scorer,
            "updated": draft.updated,
        }


def _save_writer_brief(
    brief: Brief, payload: DraftIn, link: ShareLink | None = None, *, host: str = ""
) -> dict:
    """Store the writer's brief. It is instructions, not content: it is never scored.

    A save through a share link holds the link for the whole write (see `_lock`).
    """
    _check_doc(payload.doc, "writer's brief")
    payload.doc = uploads.kept_doc(payload.doc, host, brief)
    with transaction.atomic():
        locked = _lock(brief, link)
        if payload.revision != locked.writer_brief_revision:
            raise HttpError(409, "The writer's brief was changed somewhere else. Reload to get the latest.")
        locked.writer_brief = payload.doc
        locked.writer_brief_revision += 1
        locked.save(update_fields=["writer_brief", "writer_brief_revision", "updated"])
        return {"revision": locked.writer_brief_revision}


# --- session ----------------------------------------------------------------


@api.get("/session", response=SessionOut)
def session(request: HttpRequest):
    get_token(request)  # hands the page its CSRF cookie
    if not request.user.is_authenticated:
        return {"setup_needed": not User.objects.exists()}
    return people_api.session_out(request)


@private.post("/session/workspace", response=SessionOut)
def choose_workspace(request: HttpRequest, payload: ChooseWorkspaceIn):
    """Work in another workspace this login can open, such as a guest's in another
    organisation. The session remembers it."""
    workspace = Workspace.objects.filter(id=payload.workspace).first()
    if workspace is None or not access.has_access(request.user.pk, workspace):
        raise HttpError(404, "Workspace not found")
    access.choose(request, workspace)
    return people_api.session_out(request)


@api.post("/setup", response=SessionOut)
def setup(request: HttpRequest, payload: SetupIn):
    """Create the first account, its organisation and workspace. Works once."""
    _require_csrf(request)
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
    }


# --- briefs -----------------------------------------------------------------


# What the list's state filter means. Queued and building are one state to the person.
STATES = {
    "building": [Brief.Status.QUEUED, Brief.Status.BUILDING],
    "choosing": [Brief.Status.CHOOSING],
    "ready": [Brief.Status.READY],
    "failed": [Brief.Status.FAILED],
}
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
    if state and state not in STATES:
        raise HttpError(400, "Unknown state")
    if sort not in SORTS:
        raise HttpError(400, "Unknown sort")
    if direction not in {"", "asc", "desc"}:
        raise HttpError(400, "Unknown direction")
    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)

    workspace = _workspace(request)
    # A guest's list is the briefs assigned to them; everyone else's is the workspace's.
    everything = access.visible_briefs(request.user.pk, workspace, Brief.objects.in_workspace(workspace))
    searched = in_groups(everything, workspace, folder, tag)
    term = " ".join(q.split())
    if term:
        searched = searched.filter(Q(keyword__icontains=term) | Q(title__icontains=term))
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
        "items": [_row(b) for b in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "counts": counts,
        "stats": stats,
    }


@private.post("/briefs", response={201: BriefOut})
def create_brief(request: HttpRequest, payload: BriefIn):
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
    with transaction.atomic():
        _lock_build_queue(workspace)
        groups.hold_all(workspace.id, payload.folder, payload.tags)
        _room_to_build(workspace)
        brief = Brief.objects.create(
            workspace=workspace,
            keyword=keyword,
            country=payload.country,
            language=payload.language,
            device=payload.device,
            also=also,
            choose_pages=payload.choose_pages,
            folder_id=payload.folder,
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
    return _full(_brief(request, brief_id), request.get_host())


@private.patch("/briefs/{brief_id}", response=BriefOut)
def update_brief(request: HttpRequest, brief_id: UUID, payload: BriefPatch):
    workspace = _brief(request, brief_id, Action.CHANGE).workspace
    move = "folder" in payload.model_fields_set
    with transaction.atomic():
        # New tag rows point at the workspace, so it is held first (decision 0040), then the
        # folder and tags, then the brief (decision 0038).
        if payload.tags is not None and not hold_workspace(workspace.id):
            raise HttpError(404, "Brief not found")
        try:
            groups.hold_all(workspace.id, payload.folder if move else None, payload.tags)
        except HttpError:
            # A brief that is not there is a 404, whatever folder or tag was sent with it.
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
        if fields or (not move and payload.tags is None):
            fields.append("updated")
        # Filing a brief is not an edit to it, so it leaves "Last edited" alone.
        if move:
            brief.folder_id = payload.folder
            fields.append("folder")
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
        # The copy keeps the folder and tags that still exist, held before it is made. Both are
        # read in one statement, so the copy never mixes the source's folder from before a
        # filing change with its tags from after it.
        source_folder, source_tags = groups.snapshot(source)
        folder = None
        if source_folder and groups.hold(Folder, source.workspace_id, [source_folder]):
            folder = source_folder
        tags = groups.hold(Tag, source.workspace_id, source_tags)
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
            also=source.also,
            choose_pages=source.choose_pages,
            found=source.found,
            pages=source.pages,
            terms_added=source.terms_added,
            terms_off=source.terms_off,
            target=source.target,
            folder_id=folder,
            created_by=request.user,
        )
        if tags:
            groups.set_tags(copy, sorted(tags))
        # The copy's images are its own, so they load through its links and outlive the source.
        host = request.get_host()
        copy.writer_brief = uploads.copied_into(copy, source, source.writer_brief, host, request.user)
        copy.save(update_fields=["writer_brief"])
        Draft.objects.create(workspace=source.workspace, brief=copy)
        return Status(201, _full(copy, request.get_host()))


@private.delete("/briefs/{brief_id}", response={204: None})
def delete_brief(request: HttpRequest, brief_id: UUID):
    brief = _brief(request, brief_id, Action.CHANGE)
    with transaction.atomic():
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
        # Django's cascade follows the foreign key into any workspace. A tag link another
        # workspace holds on this brief (only a bad import makes one) is not this delete's to take.
        elsewhere = BriefTag._base_manager.filter(brief_id=locked.id).exclude(workspace_id=brief.workspace_id)
        if elsewhere.exists():
            raise HttpError(409, "Another workspace still uses this brief. Nothing was deleted.")
        gone = tagged.filter(id__in=held)
        gone._raw_delete(gone.db)
        Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=locked).first()
        # The cascade deletes several uploads in one statement, in no set order: lock them by id first.
        list(
            Upload.objects.in_workspace(brief.workspace)
            .select_for_update()
            .filter(brief=locked)
            .order_by("id")
            .values_list("id", flat=True)
        )
        locked.delete()
    return Status(204, None)


@private.put("/briefs/{brief_id}/terms", response=BriefOut)
def set_terms(request: HttpRequest, brief_id: UUID, payload: TermsIn):
    """Leave terms out of a built brief, or add your own.

    Leaving a term out or bringing it back takes effect at once. A change to
    the added terms needs the pages, so the brief is rebuilt.
    """
    workspace = _brief(request, brief_id, Action.CHANGE).workspace
    with transaction.atomic():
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


@private.post("/briefs/{brief_id}/retry", response=BriefOut)
def retry_brief(request: HttpRequest, brief_id: UUID):
    workspace = _brief(request, brief_id, Action.CHANGE).workspace
    with transaction.atomic():
        _lock_build_queue(workspace)
        brief = _workspace_brief(workspace, brief_id, lock=True)
        if brief.status != Brief.Status.FAILED:
            raise HttpError(409, "Only a brief that failed can be tried again")
        _room_to_build(workspace)
        brief.status, brief.error, brief.progress = Brief.Status.QUEUED, "", ""
        brief.save(update_fields=["status", "error", "progress", "updated"])
        jobs.enqueue(workspace, jobs.kind_for(brief), jobs.build_payload(brief, request.user.pk))
        return _full(brief, request.get_host())


@private.post("/briefs/{brief_id}/pages", response=BriefOut)
def choose_pages(request: HttpRequest, brief_id: UUID, payload: PagesIn):
    """Pick which of the search results the brief reads, and start the build.

    Before the first build the choice is from the search results; on a built
    brief it is from every result the brief lists, and the brief is rebuilt.
    """
    workspace = _brief(request, brief_id, Action.CHANGE).workspace
    with transaction.atomic():
        _lock_build_queue(workspace)
        brief = _workspace_brief(workspace, brief_id, lock=True)
        _queue_selected_pages(brief, payload.urls, request.user.pk)
        return _full(brief, request.get_host())


def _queue_selected_pages(brief: Brief, selected_urls: list[str], user_id: UUID) -> None:
    if brief.status == Brief.Status.CHOOSING:
        offered = {f["url"] for f in brief.found if f["choosable"]}
    elif brief.status == Brief.Status.READY and brief.data:
        offered = {c["url"] for c in brief.data["competitors"] if c["excluded"] != UNRESOLVED}
    else:
        raise HttpError(409, "This brief is not ready for its pages to be chosen")
    urls = list(dict.fromkeys(selected_urls))
    if any(u not in offered for u in urls):
        raise HttpError(400, "Choose from the pages in the list")
    if len(urls) < jobs.MIN_PAGES:
        raise HttpError(400, f"Choose at least {jobs.MIN_PAGES} pages")
    _room_to_build(brief.workspace)
    # If the rebuild fails, the brief keeps what it had and these go back.
    previous = brief.pages
    brief.pages, brief.status, brief.found, brief.error = urls, Brief.Status.QUEUED, [], ""
    brief.save(update_fields=["pages", "status", "found", "error", "updated"])
    jobs.enqueue(
        brief.workspace, "build_brief", jobs.build_payload(brief, user_id, previous={"pages": previous})
    )


@private.put("/briefs/{brief_id}/draft", response=SavedOut)
def save_draft(request: HttpRequest, brief_id: UUID, payload: DraftIn):
    return _save_draft(_brief(request, brief_id, Action.WRITE), payload, host=request.get_host())


IMPORT_FAILED = "We couldn’t import that page. Try again."


def _import_out(job: Job) -> dict:
    result = job.result or {}
    failed = job.status == Job.Status.FAILED
    return {
        "id": job.id,
        "status": job.status,
        "progress": job.progress,
        "html": result.get("html") if job.status == Job.Status.DONE else None,
        "error": (result.get("error") or IMPORT_FAILED) if failed else "",
    }


@private.post("/briefs/{brief_id}/draft/import", response={202: ImportOut})
def import_draft(request: HttpRequest, brief_id: UUID, payload: ImportIn):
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
    return _save_writer_brief(_brief(request, brief_id, Action.WRITE), payload, host=request.get_host())


# --- images -----------------------------------------------------------------


@private.post("/briefs/{brief_id}/uploads", response={201: UploadOut})
def upload_image(request: HttpRequest, brief_id: UUID):
    brief = _brief(request, brief_id, Action.WRITE)
    # The brief before the quota lock, the order a shared upload takes.
    upload = uploads.store(request, brief, request.user, hold=lambda: _lock(brief))
    return Status(201, uploads.out(upload, uploads.outside_address(upload.id, upload.key)))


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
    links = ShareLink.objects.in_workspace(brief.workspace).filter(brief=brief).select_related("brief")
    return [_link_out(link) for link in links]


@private.post("/briefs/{brief_id}/links", response={201: LinkOut})
def create_link(request: HttpRequest, brief_id: UUID, payload: LinkIn):
    brief = _brief(request, brief_id, Action.CHANGE)
    with transaction.atomic():
        # The workspace first (decision 0040, rule 1): the new link's row key-shares it, and
        # taking that after the brief could deadlock a workspace delete.
        if not hold_workspace(brief.workspace_id):
            raise HttpError(404, "Brief not found")
        # A brief being deleted is locked; wait for it and answer 404 rather than fail the insert.
        brief = _lock(brief)
        link = ShareLink.objects.create(
            workspace=brief.workspace,
            brief=brief,
            label=payload.label.strip(),
            can_edit=payload.can_edit,
            # Changing the instructions is a step past writing the draft, never instead of it.
            can_edit_brief=payload.can_edit and payload.can_edit_brief,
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
        .select_related("brief")
        .defer("brief__data")
    )
    return [_link_out(link) for link in links]


@private.delete("/links/{link_id}", response={204: None})
def revoke_link(request: HttpRequest, link_id: UUID):
    changed = (
        ShareLink.objects.in_workspace(_workspace(request, Action.CHANGE))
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
        workspace, user_id, lambda: _workspace_brief(workspace, brief_id, lock=True)
    ):
        raise HttpError(404, "Guest not found")
    return people_api.guests_of(workspace, brief.id)


@private.delete("/briefs/{brief_id}/guests/{user_id}", response=list[GuestOut])
def unassign_guest(request: HttpRequest, brief_id: UUID, user_id: UUID):
    brief = _brief(request, brief_id, Action.CHANGE)
    workspace = brief.workspace
    people_api.unassign_guest(workspace, brief.id, user_id)
    return people_api.guests_of(workspace, brief.id)


@private.get("/my-briefs", response=list[MyBriefOut])
def my_briefs(request: HttpRequest):
    """The briefs assigned to this login as a guest, in every organisation it is in."""
    found = []
    for workspace, role in access.workspaces_of(request.user.pk):
        if role != access.GUEST:
            continue
        mine = access.visible_briefs(request.user.pk, workspace, Brief.objects.in_workspace(workspace))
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


def _lock(brief: Brief, link: ShareLink | None = None) -> Brief:
    """Lock the brief, then the link a write came through, inside the write's transaction.

    Every write that holds more than one of these rows takes them in one order: brief, link,
    draft (docs/decisions/0038). A brief deleted meanwhile answers 404, not an error.
    """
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


@shared.get("/{token}", response=SharedOut)
def get_shared(request: HttpRequest, token: str):
    link = _link(request, token, "read")
    brief = _linked_brief(link)
    return {
        "keyword": brief.keyword,
        "country": brief.country,
        "status": brief.status,
        "target": brief.target,
        "can_edit": link.can_edit,
        "can_edit_brief": link.can_edit_brief,
        "label": link.label,
        "weights": _weights_of(brief),
        "data": brief.data,
        "draft": _draft(brief, request.get_host()),
        "writer_brief": _writer_brief(brief, request.get_host()),
        "max_upload_bytes": settings.MAX_UPLOAD_BYTES,
        # What a writer's copy carries: never the link's token, and only while the link is live.
        "images": uploads.link_outside_addresses(
            link, uploads.used_in(request.get_host(), brief.draft.doc, brief.writer_brief)
        ),
    }


@shared.put("/{token}/draft", response=SavedOut)
def save_shared_draft(request: HttpRequest, token: str, payload: DraftIn):
    link = _link(request, token, "save")
    if not link.can_edit:
        raise HttpError(403, "This link is view only")
    saved = _save_draft(_linked_brief(link), payload, link, host=request.get_host())
    return {**saved, "images": _shown_through(link, request, payload.doc)}


@shared.put("/{token}/writer-brief", response=WriterBriefSaved)
def save_shared_writer_brief(request: HttpRequest, token: str, payload: DraftIn):
    link = _link(request, token, "save")
    if not (link.can_edit and link.can_edit_brief):
        raise HttpError(403, "This link cannot change the writer's brief")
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


api.add_router("", private)
api.add_router("/shared", shared)
api.add_router("", people_api.people)
api.add_router("/access", people_api.links)
api.add_router("", workspaces_api.router)
api.add_router("", groups.router)
