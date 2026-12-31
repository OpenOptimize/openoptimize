"""The public API's alerts (docs/decisions/0216). Read only, by a token whose maker is an owner or an
admin, as alerts are made of a site's figures."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from accounts import mail
from accounts.access import Action
from accounts.models import Workspace
from alerts import reading, registry, runs, wording
from alerts.models import Alert, SiteCheck
from sites.models import Site

from .searchdata import _site, _workspace

router = Router()

Status = Literal["open", "resolved", "dismissed", "snoozed"]
Severity = Literal["look", "watch", "good"]


class AlertsIn(Schema):
    site: UUID | None = Field(default=None, description="One site's. Left out, every site's.")
    status: Status = "open"
    severity: Severity | None = Field(
        default=None, description="`look` (Needs a look), `watch` (Watch) or `good` (Good news)."
    )
    check: str = Field(default="", description="One check's, by its `check` name.")
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=1_000_000)


class FigureRow(Schema):
    name: str
    now: float | None = Field(description="Null when it isn't known. That is not 0.")
    before: float | None = Field(description="What it is compared with. Null when nothing is.")
    unit: str = Field(description="`%`, `position` (lower is better) or empty.")


class AlertRow(Schema):
    id: UUID
    site: UUID
    site_name: str
    check: str
    check_title: str
    severity: Severity
    status: Status
    title: str
    what: str = Field(description="What changed, in a sentence or two.")
    figures: list[FigureRow]
    began: date | None = Field(description="The day it began in the data, if the check can tell.")
    since: date | None = Field(description="The day of data it was first found in.")
    day: date | None = Field(description="The newest day of data it was found in.")
    created: datetime
    changed: datetime = Field(description="When its status last changed.")
    over: bool = Field(description="The check no longer finds it.")
    behind: int = Field(description="How many pages or searches are behind it.")
    url: str = Field(description="Where to see it in the app.")


class AlertsOut(Schema):
    total: int
    counts: dict[str, int] = Field(description="How many of each status, whatever else is chosen.")
    checked: date | None = Field(
        description="For one site, the newest day of data any check has looked at. Null means none has."
    )
    alerts: list[AlertRow]
    notes: list[str] = Field(description="What this list can't tell you, in words.")


class BehindRow(Schema):
    kind: Literal["page", "search", "other"]
    name: str
    figures: list[FigureRow]


class PointRow(Schema):
    day: date
    value: float | None


class SeriesRow(Schema):
    name: str
    unit: str
    points: list[PointRow]


class AlertFull(AlertRow):
    items: list[BehindRow] = Field(description="What is behind it. Up to 200 are kept.")
    series: SeriesRow | None = Field(description="Its figure by day, where the check keeps one.")
    about: str = Field(description="How the check decides.")
    notes: list[str] = Field(description="What to know before using these figures, in words.")


def _row(alert: Alert, base: str) -> dict:
    check = registry.CHECKS.get(alert.check_name)
    status = reading.status_of(alert)
    more = "" if status == Alert.Status.OPEN else f"&status={status}"
    return {
        "id": alert.id,
        "site": alert.site_id,
        "site_name": alert.site.name,
        "check": alert.check_name,
        "check_title": check.title if check else "",
        "severity": alert.severity,
        "status": status,
        "title": alert.title,
        "what": alert.what,
        "figures": alert.figures,
        "began": alert.began,
        "since": alert.since,
        "day": alert.day,
        "created": alert.created,
        "changed": alert.changed,
        "over": alert.over is not None,
        "behind": alert.items_total,
        "url": wording.alerts_url(base, alert.site_id, f"?open={alert.id}{more}"),
    }


@router.get("/alerts", response=AlertsOut, summary="List alerts")
def list_alerts(request: HttpRequest, given: Query[AlertsIn]):
    """What has changed on a site, or on all of them, by rules over its stored figures. Open ones come most
    serious first, then newest. The others come by when their status changed.

    An empty list doesn't mean nothing changed: `notes` says which checks are off or can't answer yet."""
    # Left out in silence, a filter spelled wrong would give the answer to another question.
    if unknown := sorted(set(request.GET) - set(AlertsIn.model_fields)):
        raise HttpError(422, f"There is no filter called {', '.join(unknown)[:200]}.")
    if given.site is None:
        workspace, site = _workspace(request, Action.MANAGE), None
    else:
        workspace, site = _site(request, given.site)
    every = Alert.objects.in_workspace(workspace)
    if site is not None:
        every = every.filter(site=site)
    rows = reading.of_status(every, given.status)
    if given.severity:
        rows = rows.filter(severity=given.severity)
    if given.check:
        rows = rows.filter(check_name=given.check)
    shown = reading.ordered(rows, given.status).select_related("site")
    shown = shown.defer("items", "series", "members", "left", "notes")
    base = mail.install_address(request)
    checked, waiting = reading.standing(workspace, site.id if site else None)
    return {
        "total": rows.count(),
        "counts": {s: reading.of_status(every, s).count() for s in Alert.Status.values},
        "checked": checked,
        "alerts": [_row(a, base) for a in shown[given.offset : given.offset + given.limit]],
        "notes": _missing(workspace, site, checked, waiting),
    }


def _missing(workspace: Workspace, site: Site | None, checked: date | None, waiting: list[dict]) -> list[str]:
    """What keeps a list from being all there is to say."""
    sites = Site.objects.in_workspace(workspace)
    names = {s.id: s.name for s in ([site] if site else sites.order_by("name", "id"))}
    notes = []
    if site is not None and checked is None:
        notes.append("No check has looked at this site yet, so an empty list says nothing about it.")
    for wait in waiting:
        where = "" if site else f" for {names.get(wait['site'], 'a site')}"
        notes.append(f"“{wait['title']}” can't answer yet{where}: {wait['why']}")
    rows = {(r.site_id, r.check_name): r for r in SiteCheck.objects.in_workspace(workspace)}
    listed = [c for c in registry.CHECKS.values() if c.listed]
    for site_id, name in names.items():
        off = [c.title for c in listed if not runs.is_on(c, rows.get((site_id, c.name)))]
        if off:
            where = "" if site else f" for {name}"
            notes.append(f"Turned off{where}, so never listed: {', '.join(off)}.")
    return notes


@router.get("/alerts/{alert_id}", response=AlertFull, summary="Read an alert")
def get_alert(request: HttpRequest, alert_id: UUID):
    """One alert, with the pages or searches behind it, its figure by day and how the check decides."""
    workspace = _workspace(request, Action.MANAGE)
    alert = Alert.objects.in_workspace(workspace).filter(id=alert_id).select_related("site").first()
    if alert is None:
        raise HttpError(404, "Alert not found")
    check = registry.CHECKS.get(alert.check_name)
    notes = list(alert.notes)
    if alert.items_total > len(alert.items):
        notes.append(f"{len(alert.items)} of the {alert.items_total} behind it are kept.")
    return {
        **_row(alert, mail.install_address(request)),
        "items": alert.items,
        "series": alert.series if alert.series.get("points") else None,
        "about": check.about if check else "",
        "notes": notes,
    }
