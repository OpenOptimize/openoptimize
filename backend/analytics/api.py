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

from . import figures, properties
from .models import SiteAnalytics

router = Router(auth=django_auth)

GONE = "That site no longer exists. Reload and try again."
CHANGED = (
    "Someone changed this site's properties or the Google connection since you opened this. "
    "Close this and look again."
)
BEING_DELETED = "What was imported for that property is still being deleted. Choose it again once it is gone."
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
    # Whether what is under way is the automatic import, which one started by hand takes over from.
    by_itself: bool
    # How many other sites use it.
    shared: int
    # The first day Google has anything for.
    since: date | None
    history: HistoryOut | None
    parts: list[PartOut]


class AnalyticsOut(Schema):
    # Whether any Google account is connected that this workspace can use.
    connected: bool
    properties: list[PropertyOut]


class AvailableProperty(Schema):
    number: str
    name: str
    # The Google Analytics account it is in, to tell two of one name apart. Empty when not known.
    in_account: str
    # What is already held for it, when no site uses it.
    history: HistoryOut | None


class AccountProblem(Schema):
    """An account that couldn't be asked, and why."""

    email: str
    problem: str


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
    plain = (
        "id", "number", "name", "zone", "currency", "status", "error", "days_total", "days_done",
        "waiting_until", "imported_at", "by_itself", "since",
    )  # fmt: skip
    return {
        "connected": bool(connections.accounts(google.ANALYTICS, workspace)),
        "properties": [
            {
                **{name: getattr(p, name) for name in plain},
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
