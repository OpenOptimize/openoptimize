"""A site's Google Analytics properties and their import, for owners and admins. See
docs/decisions/0141."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace
from googledata import connections, google

from . import figures, properties, upkeep
from .models import SiteAnalytics

router = Router(auth=django_auth)

GONE = "That site no longer exists. Reload and try again."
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
    "Choose it again once it is gone from Kept Google Analytics history."
)
NOT_READABLE = "No connected Google account can read that property."


class HistoryOut(Schema):
    """Every day there are figures of any kind for."""

    days: int
    first: date
    last: date
    # Each kind of each day, to tell whether anything came in since this was read.
    parts: int


class PartOut(Schema):
    """One way the figures are split, and on how many of its days Google gave less than all."""

    kind: str
    days: int
    first: date | None
    last: date | None
    sampled: int
    held_back: int
    rolled_up: int
    # Days whose revenue the account wasn't allowed to see, so it is unknown.
    revenue_hidden: int
    # Why Google gives none just now, or empty.
    why: Literal["", "refused", "no-answer"]


class PropertyOut(Schema):
    id: UUID
    number: str
    name: str
    # Its days are days there. Empty until it is first read.
    zone: str
    currency: str
    status: str
    error: str
    days_total: int
    days_done: int
    waiting_until: datetime | None
    imported_at: datetime | None
    # Whether it is read again by itself, and when that is next.
    automatic: bool
    next_due: datetime | None
    # Whether what is under way is the automatic import, which one started by hand takes over from.
    by_itself: bool
    # How many other sites use it.
    shared: int
    # The first day Google has anything for.
    since: date | None
    history: HistoryOut | None
    parts: list[PartOut]


class KeptOut(HistoryOut):
    """What is held for a property no site uses."""

    id: UUID
    number: str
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


class AutomaticIn(Schema):
    property_id: UUID
    on: bool


class WarningOut(Schema):
    """What is wrong with the figures of one of a site's properties."""

    site_id: UUID
    # As Google numbers it: two can have one name.
    number: str
    name: str
    message: str
    # False when new figures come in all the same.
    stops: bool
    imported_at: datetime | None
    next_due: datetime | None
    under_way: bool


class AnalyticsOut(Schema):
    # Whether any Google account is connected that this workspace can use.
    connected: bool
    # Whether there is history no site uses, which can be chosen without asking Google.
    kept: bool
    properties: list[PropertyOut]


class AvailableProperty(Schema):
    number: str
    name: str
    # The Google Analytics account it is in, to tell two of one name apart. Empty when not known.
    in_account: str
    # What is already held for it, when no site uses it.
    history: HistoryOut | None


class ApiNeeded(Schema):
    """One of Google's APIs that the install's Google project has to have on."""

    name: str
    about: str
    # None when Google didn't say.
    on: bool | None
    link: str


class AccountProblem(Schema):
    """An account that couldn't be asked, and why."""

    email: str
    problem: str
    # For "api-off": each API that is needed, and whether it is on.
    apis: list[ApiNeeded] = []


class AvailableOut(Schema):
    properties: list[AvailableProperty]
    problems: list[AccountProblem]


class PropertySite(Schema):
    id: UUID
    name: str


class WorkspaceProperty(Schema):
    number: str
    name: str
    in_account: str
    # False for one a site uses that no connected account could be seen to read just now.
    readable: bool
    sites: list[PropertySite]


class WorkspacePropertiesOut(Schema):
    properties: list[WorkspaceProperty]
    problems: list[AccountProblem]


class ChooseIn(Schema):
    # By Google's number for each.
    properties: list[str] = Field(max_length=200)
    # The ones the person was shown, so a list changed since is never overwritten.
    seen: list[UUID]


class SummaryOut(Schema):
    """Over the newest days held, both ends included. Nothing until a day is imported."""

    first: date | None = None
    last: date | None = None
    sessions: int = 0
    # Visits on the site's host for which Google names no page. In none of the figures.
    nowhere: int = 0
    # Days of these that aren't in, or not for every property. Unknown, and not 0.
    missing: int = 0


def _manage(request: HttpRequest) -> Workspace:
    return allowed(request, Action.MANAGE).workspace


def _out(workspace: Workspace, site_id: UUID) -> dict:
    try:
        site = properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    rows = properties.of_site(workspace, site.id)
    ids = [p.id for p in rows]
    users, held = properties.user_counts(workspace, ids), properties.history(workspace, ids)
    parts = properties.parts(workspace, rows)
    switches = upkeep.switches(workspace, ids)
    plain = (
        "id", "number", "name", "zone", "currency", "status", "error", "days_total", "days_done",
        "waiting_until", "imported_at", "by_itself", "since",
    )  # fmt: skip
    return {
        "connected": bool(connections.accounts(google.ANALYTICS, workspace)),
        "kept": any(not p["deleting"] for p in properties.kept(workspace)),
        "properties": [
            {
                **{name: getattr(p, name) for name in plain},
                "automatic": (on := (s := switches.get(p.id)) is not None and s.on),
                "next_due": s.due if on else None,
                "shared": users.get(p.id, 1) - 1,
                "history": held.get(p.id),
                "parts": parts[p.id],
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
        raise HttpError(400, NOT_READABLE) from None
    return _out(workspace, site_id)


@router.get("/sites/{site_id}/analytics", response=AnalyticsOut)
def site_analytics(request: HttpRequest, site_id: UUID):
    return _out(_manage(request), site_id)


@router.get("/sites/{site_id}/analytics/available", response=AvailableOut)
def available(request: HttpRequest, site_id: UUID):
    """The properties the connected accounts can read. Asks Google."""
    try:
        found, problems = properties.available(_manage(request), request.user.pk, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    return {"properties": found, "problems": problems}


@router.put("/sites/{site_id}/analytics", response=AnalyticsOut)
def choose(request: HttpRequest, site_id: UUID, payload: ChooseIn):
    """Choose the site's properties. One never imported starts importing."""
    return _change(request, site_id, properties.choose, payload.properties, payload.seen)


@router.post("/sites/{site_id}/analytics/import", response=AnalyticsOut)
def start_import(request: HttpRequest, site_id: UUID):
    return _change(request, site_id, properties.start)


@router.post("/sites/{site_id}/analytics/stop", response=AnalyticsOut)
def stop_import(request: HttpRequest, site_id: UUID):
    return _change(request, site_id, properties.stop)


@router.post("/sites/{site_id}/analytics/automatic", response=AnalyticsOut)
def set_automatic(request: HttpRequest, site_id: UUID, payload: AutomaticIn):
    """Have one of the site's properties read again by itself, or no more."""
    return _change(request, site_id, properties.set_automatic, payload.property_id, payload.on)


@router.get("/sites/{site_id}/analytics/summary", response=SummaryOut)
def summary(request: HttpRequest, site_id: UUID):
    workspace = _manage(request)
    try:
        properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    return figures.summary(workspace, site_id) or {}


@router.get("/analytics/sites", response=list[UUID])
def sites_with_properties(request: HttpRequest):
    """The sites that take figures from any property, whatever the install's keys are now."""
    links = SiteAnalytics.objects.in_workspace(_manage(request))
    return list(links.values_list("site_id", flat=True).distinct().order_by("site_id"))


@router.get("/analytics/properties", response=WorkspacePropertiesOut)
def workspace_properties(request: HttpRequest):
    """The properties the connected accounts can read, and which sites use each. Asks Google."""
    try:
        found, problems = properties.everywhere(_manage(request), request.user.pk)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    return {"properties": found, "problems": problems}


@router.get("/analytics/kept", response=list[KeptOut])
def kept(request: HttpRequest):
    """What was imported for properties no site uses any more."""
    return properties.kept(_manage(request))


@router.post("/analytics/kept/{kept_id}/delete", response=list[KeptOut])
def erase(request: HttpRequest, kept_id: UUID, payload: EraseIn):
    """Delete the history of a property no site uses, for good."""
    workspace = _manage(request)
    seen = payload.dict(exclude={"name"})
    try:
        properties.erase(workspace, request.user.pk, kept_id, payload.name, seen)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except properties.Gone:
        raise HttpError(404, HISTORY_GONE) from None
    except properties.Changed:
        raise HttpError(409, HISTORY_CHANGED) from None
    except properties.NotConfirmed:
        raise HttpError(400, NOT_CONFIRMED) from None
    return properties.kept(workspace)


@router.get("/analytics/warnings", response=list[WarningOut])
def warnings(request: HttpRequest):
    """What is wrong with the figures, for each site it matters to."""
    workspace = _manage(request)
    links = SiteAnalytics.objects.in_workspace(workspace).select_related("property")
    links = list(links.order_by("property__name", "property_id", "site_id"))
    said = upkeep.warnings(workspace, list({link.property_id: link.property for link in links}.values()))
    switches = upkeep.switches(workspace, list(said))
    return [
        {
            "site_id": link.site_id,
            "number": p.number,
            "name": properties.name_of(p),
            "message": said[p.id][0],
            "stops": said[p.id][1],
            "imported_at": p.imported_at,
            "under_way": p.status in properties.BUSY,
            "next_due": upkeep.next_try(p, switches.get(p.id)),
        }
        for link in links
        if (p := link.property).id in said
    ]
