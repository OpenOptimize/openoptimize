"""A site's Search Console properties and their import, for owners and admins. See
docs/decisions/0071."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace
from sites.models import Site

from . import connections, figures, joining, pages, properties, upkeep
from .models import SiteProperty

router = Router(auth=django_auth)

CHANGED = (
    "Someone changed this site's properties or the Google connection since you opened this. "
    "Close this and look again."
)
HISTORY_CHANGED = (
    "This history isn't what you were shown: it has changed, or a site uses it again. "
    "Nothing was deleted. Close this and look again."
)
HISTORY_GONE = "There is nothing kept for that property any more. Close this and look again."
NOT_CONFIRMED = "Type the property's name exactly as it is shown. Nothing was deleted."
BEING_DELETED = (
    "What was imported for that property is still being deleted. "
    "Choose it again once it is gone from Kept Search Console history."
)
GONE = "That site no longer exists. Reload and try again."


class PropertyIn(Schema):
    level: Literal["organisation", "workspace"]
    site_url: str = Field(min_length=1, max_length=2000)


class SeenIn(Schema):
    id: UUID
    level: Literal["organisation", "workspace"]


class ChooseIn(Schema):
    properties: list[PropertyIn]
    # The ones the person was shown, so a list changed since is never overwritten.
    seen: list[SeenIn]


class ImportIn(Schema):
    months: int = Field(ge=1, le=properties.MONTHS_MAX)


class PartOut(Schema):
    """One kind of the figures besides web pages and searches (docs/decisions/0081)."""

    source: str
    # Empty when Google wouldn't say which days the source has.
    kind: str
    days: int
    # How many it would have if none were missing: Google gives some kinds for fewer days.
    of: int
    first: date | None
    last: date | None
    capped: int
    # On how many days its pages add up to far less than Google's own total.
    short: int
    # Why Google gave none when last asked, or empty.
    why: Literal["", "refused", "no-answer"]


class ProvisionalOut(Schema):
    first: date
    last: date


class HistoryOut(Schema):
    """Every day there are figures of any kind for."""

    days: int
    first: date
    last: date
    # Each kind of each day, to tell whether anything came in since this was read.
    parts: int


class KeptOut(HistoryOut):
    """What is held for a property no site uses."""

    id: UUID
    site_url: str
    # What to type to delete it.
    name: str
    deleting: bool


class EraseIn(Schema):
    name: str
    # What the person was shown, so nothing more than that is ever deleted.
    days: int
    first: date
    last: date
    parts: int


class PropertyOut(Schema):
    id: UUID
    level: str
    site_url: str
    status: str
    error: str
    stage: Literal["", "web", "rest"]
    # Days of this stage.
    days_total: int
    days_done: int
    waiting_until: datetime | None
    # The newest day Google had final figures for, when last asked.
    final_until: date | None
    imported_at: datetime | None
    parts: list[PartOut]
    # Whether new days come in by themselves, and when that is next looked at.
    automatic: bool
    # Whether what is under way is the automatic import, which one started by hand takes over from.
    by_itself: bool
    next_due: datetime | None
    # How many other sites use it, and so share that switch.
    shared: int
    # What is held of web search: how many days, from when to when, and how many Google cut short.
    days: int
    first: date | None
    last: date | None
    capped: int
    # On how many its pages add up to far less than Google's own total, and how many were imported
    # when pages were asked for by country, which leaves out rare searches (docs/decisions/0088).
    short: int
    partial: int
    # The newest days, with figures Google can still change. In none of the counts above.
    provisional: ProvisionalOut | None
    # Everything held for it, web search or not.
    history: HistoryOut | None


class AutomaticIn(Schema):
    property_id: UUID
    on: bool


class WarningOut(Schema):
    """What is keeping figures from coming in for one of a site's properties."""

    site_id: UUID
    site_url: str
    message: str
    imported_at: datetime | None
    next_due: datetime | None
    under_way: bool


class SearchConsoleOut(Schema):
    # Whether any Google account is connected that this workspace can use.
    connected: bool
    # Whether new figures are still to be joined to pages.
    joining: bool
    # Whether provisional figures are about to be read.
    refreshing: bool
    # Whether there is history no site uses, which can be chosen without asking Google.
    kept: bool
    properties: list[PropertyOut]


class AvailableProperty(Schema):
    level: str
    site_url: str
    covers: bool
    # What is already held for it, when no site uses it.
    history: HistoryOut | None


class AvailableOut(Schema):
    properties: list[AvailableProperty]
    # What is wrong with a connection that couldn't be asked, by level.
    problems: dict[str, str]


class PropertySite(Schema):
    id: UUID
    name: str


class WorkspaceProperty(Schema):
    level: str
    site_url: str
    # False for one a site uses that no connected account could be seen to read just now.
    readable: bool
    sites: list[PropertySite]


class WorkspacePropertiesOut(Schema):
    properties: list[WorkspaceProperty]
    # What is wrong with a connection that couldn't be asked, by level.
    problems: dict[str, str]


class FiguresOut(Schema):
    # Over the newest days held, both ends included. Nothing until a day is imported.
    first: date | None = None
    last: date | None = None
    clicks: int = 0
    impressions: int = 0


class UnmatchedOut(Schema):
    address: str
    clicks: int
    impressions: int
    position: float
    why: Literal["not-a-page", "left-out", "leads-elsewhere", "not-yet", "no-clicks"]


class UnmatchedPage(Schema):
    total: int
    # Addresses in the site's properties that are outside its scopes: counted, not listed.
    outside: int
    rows: list[UnmatchedOut]


def _manage(request: HttpRequest) -> Workspace:
    return allowed(request, Action.MANAGE).workspace


def _out(workspace: Workspace, site_id: UUID) -> dict:
    try:
        site = properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    rows = properties.of_site(workspace, site.id)
    held = properties.stored(workspace, [p.id for p in rows])
    parts = properties.parts(workspace, [p.id for p in rows])
    switches = upkeep.switches(workspace, [p.id for p in rows])
    history = properties.history(workspace, [p.id for p in rows])
    early = figures.provisional_span(workspace, [p.id for p in rows])
    users = properties.user_counts(workspace, [p.id for p in rows])
    empty = {"n": 0, "first": None, "last": None, "capped": 0, "short": 0, "partial": 0}
    return {
        "connected": any(connections.find(level, workspace) for level in connections.LEVELS),
        "joining": properties.joining(workspace),
        "refreshing": properties.refreshing(workspace, [p.id for p in rows]),
        "kept": any(not p["deleting"] for p in properties.kept(workspace)),
        "properties": [
            {
                "id": p.id,
                "level": p.level,
                "site_url": p.site_url,
                "status": p.status,
                "error": p.error,
                "stage": p.stage,
                "parts": parts.get(p.id, []),
                "automatic": (on := (s := switches.get(p.id)) is not None and s.on),
                "next_due": s.due if on else None,
                "by_itself": p.by_itself,
                "shared": users.get(p.id, 1) - 1,
                "days_total": p.days_total,
                "days_done": p.days_done,
                "waiting_until": p.waiting_until,
                "final_until": p.final_until,
                "imported_at": p.imported_at,
                "days": (h := held.get(p.id, empty))["n"],
                "first": h["first"],
                "last": h["last"],
                "capped": h["capped"],
                "short": h["short"],
                "partial": h["partial"],
                "provisional": early.get(p.id),
                "history": history.get(p.id),
            }
            for p in rows
        ],
    }


def _change(request: HttpRequest, site_id: UUID, change, *args) -> dict:
    workspace = _manage(request)
    try:
        change(workspace, request.user.pk, site_id, *args)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except properties.Changed:
        raise HttpError(409, CHANGED) from None
    except properties.BeingDeleted:
        raise HttpError(409, BEING_DELETED) from None
    except properties.NotReadable:
        raise HttpError(400, "The connected Google account can't read that property.") from None
    return _out(workspace, site_id)


@router.get("/sites/{site_id}/search-console", response=SearchConsoleOut)
def search_console(request: HttpRequest, site_id: UUID):
    return _out(_manage(request), site_id)


@router.get("/sites/{site_id}/search-console/available", response=AvailableOut)
def available(request: HttpRequest, site_id: UUID):
    """The properties the connected accounts can read. Asks Google."""
    try:
        found, problems = properties.available(_manage(request), request.user.pk, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    return {"properties": found, "problems": problems}


@router.put("/sites/{site_id}/search-console", response=SearchConsoleOut)
def choose(request: HttpRequest, site_id: UUID, payload: ChooseIn):
    wanted = [(p.level, p.site_url) for p in payload.properties]
    return _change(request, site_id, properties.choose, wanted, [(p.id, p.level) for p in payload.seen])


@router.post("/sites/{site_id}/search-console/import", response=SearchConsoleOut)
def start_import(request: HttpRequest, site_id: UUID, payload: ImportIn):
    return _change(request, site_id, properties.start, payload.months)


@router.post("/sites/{site_id}/search-console/stop", response=SearchConsoleOut)
def stop_import(request: HttpRequest, site_id: UUID):
    return _change(request, site_id, properties.stop)


@router.post("/sites/{site_id}/search-console/automatic", response=SearchConsoleOut)
def set_automatic(request: HttpRequest, site_id: UUID, payload: AutomaticIn):
    """Have new days of one of the site's properties come in by themselves, or no more."""
    return _change(request, site_id, properties.set_automatic, payload.property_id, payload.on)


@router.get("/search-console/properties", response=WorkspacePropertiesOut)
def workspace_properties(request: HttpRequest):
    """The properties the connected accounts can read, and which sites use each. Asks Google."""
    try:
        found, problems = properties.everywhere(_manage(request), request.user.pk)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    return {"properties": found, "problems": problems}


@router.get("/search-console/kept", response=list[KeptOut])
def kept(request: HttpRequest):
    """What was imported for properties no site uses any more."""
    return properties.kept(_manage(request))


@router.post("/search-console/kept/{property_id}/delete", response=list[KeptOut])
def erase(request: HttpRequest, property_id: UUID, payload: EraseIn):
    """Delete the history of a property no site uses, for good."""
    workspace = _manage(request)
    seen = payload.dict(exclude={"name"})
    try:
        properties.erase(workspace, request.user.pk, property_id, payload.name, seen)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except properties.Gone:
        raise HttpError(404, HISTORY_GONE) from None
    except properties.Changed:
        raise HttpError(409, HISTORY_CHANGED) from None
    except properties.NotConfirmed:
        raise HttpError(400, NOT_CONFIRMED) from None
    return properties.kept(workspace)


@router.get("/search-console/sites", response=list[UUID])
def searched(request: HttpRequest):
    """The sites with a property, whose figures can be read whether or not Google can."""
    links = SiteProperty.objects.in_workspace(_manage(request))
    return links.values_list("site_id", flat=True).distinct().order_by("site_id")


@router.get("/search-console/warnings", response=list[WarningOut])
def warnings(request: HttpRequest):
    """What is keeping figures from coming in, for each site it matters to."""
    workspace = _manage(request)
    found = properties.in_use(workspace)
    said = upkeep.warnings(workspace, found)
    switches = upkeep.switches(workspace, list(said))
    return [
        {
            "site_id": site_id,
            "site_url": p.site_url,
            "message": said[p.id],
            "imported_at": p.imported_at,
            "under_way": p.status in properties.BUSY,
            "next_due": upkeep.next_try(p, switches.get(p.id)),
        }
        for p in sorted(found, key=lambda p: p.site_url)
        if p.id in said
        for site_id in properties.users_of(workspace, [p.id])
    ]


def _site(workspace: Workspace, site_id: UUID) -> Site:
    try:
        return properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None


@router.get("/sites/{site_id}/search-console/figures", response=FiguresOut)
def site_figures(request: HttpRequest, site_id: UUID):
    """The site's clicks and impressions over the last 28 days held."""
    workspace = _manage(request)
    return pages.summary(workspace, _site(workspace, site_id).id) or {}


@router.get("/sites/{site_id}/search-console/unmatched", response=UnmatchedPage)
def unmatched(request: HttpRequest, site_id: UUID, offset: int = Query(0, ge=0)):
    """Addresses Google shows for the site that match none of its pages, 50 at a time."""
    workspace = _manage(request)
    site = _site(workspace, site_id)
    return pages.unmatched(workspace, site.id, joining.rules_of(workspace.id, site), offset, 50)
