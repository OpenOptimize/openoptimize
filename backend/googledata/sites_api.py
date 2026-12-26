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

from . import connections, joining, pages, properties

router = Router(auth=django_auth)

CHANGED = (
    "Someone changed this site's properties or the Google connection since you opened this. "
    "Close this and look again."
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
    first: date | None
    last: date | None
    capped: int
    # Why Google gave none when last asked, or empty.
    why: Literal["", "refused", "no-answer"]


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
    # What is held of web search: how many days, from when to when, and how many Google cut short.
    days: int
    first: date | None
    last: date | None
    capped: int


class SearchConsoleOut(Schema):
    # Whether any Google account is connected that this workspace can use.
    connected: bool
    # Whether new figures are still to be joined to pages.
    joining: bool
    properties: list[PropertyOut]


class AvailableProperty(Schema):
    level: str
    site_url: str
    covers: bool


class AvailableOut(Schema):
    properties: list[AvailableProperty]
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
    empty = {"n": 0, "first": None, "last": None, "capped": 0}
    return {
        "connected": any(connections.find(level, workspace) for level in connections.LEVELS),
        "joining": properties.joining(workspace),
        "properties": [
            {
                "id": p.id,
                "level": p.level,
                "site_url": p.site_url,
                "status": p.status,
                "error": p.error,
                "stage": p.stage,
                "parts": parts.get(p.id, []),
                "days_total": p.days_total,
                "days_done": p.days_done,
                "waiting_until": p.waiting_until,
                "final_until": p.final_until,
                "imported_at": p.imported_at,
                "days": (h := held.get(p.id, empty))["n"],
                "first": h["first"],
                "last": h["last"],
                "capped": h["capped"],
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
