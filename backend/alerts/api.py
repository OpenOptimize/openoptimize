"""The Alerts screens, for owners and admins, as alerts are made of a site's figures. See
docs/decisions/0212."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Case, Count, Q, QuerySet, Value, When
from django.db.models.fields.json import KT
from django.http import HttpRequest
from django.utils import timezone
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import ValidationError

from accounts import access, mail
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from googledata import keywords, ownalerts, query, sitepages
from googledata.sitepages_api import RowOut, _row, market
from googledata.sites_api import GONE
from publicapi.models import Webhook
from sites import scoring
from sites.models import Site
from usage import budget

from . import changes, registry, runs, tell
from .models import OWN_NAME_MAX, Alert, Destination, OwnAlert, SiteCheck

router = Router(auth=django_auth)

PAGE_SIZE = 50
# How many of the pages or searches behind an alert the list names.
NAMED = 3
ALERT_GONE = "That alert isn’t here any more."
S = Alert.Status


class FigureOut(Schema):
    name: str
    now: float | None
    before: float | None
    unit: str


class AlertRowOut(Schema):
    id: UUID
    site: UUID
    check: str
    severity: Literal["look", "watch", "good"]
    status: Literal["open", "resolved", "dismissed", "snoozed"]
    title: str
    what: str
    # The one that says most in a line. None when it has none.
    figure: FigureOut | None
    # The day it began in the data, the day it was first found in, and the newest. Few checks can tell the
    # first of these: for the others it is the same as the second.
    began: date | None
    since: date | None
    day: date | None
    # When it was first said, and last changed.
    created: datetime
    changed: datetime
    # Empty when it changed by itself.
    changed_by: str
    snoozed_until: datetime | None
    # The check no longer finds it, so it can't be opened again.
    over: bool
    returned: int
    # The first few of what is behind it, what kind they are, and how many there are.
    names: list[str]
    kind: Literal["page", "search", "other", ""]
    items_total: int


class ListIn(Schema):
    site: UUID | None = None
    status: Literal["open", "resolved", "dismissed", "snoozed"] = "open"
    severity: Literal["look", "watch", "good"] | None = None
    check: str = ""
    page: int = 1


class WaitingOut(Schema):
    site: UUID
    title: str
    why: str


class ListOut(Schema):
    rows: list[AlertRowOut]
    total: int
    page: int
    page_size: int
    # How many there are of each status, whatever else is chosen.
    counts: dict[str, int]
    # The checks that have alerts here, by name.
    checks: dict[str, str]
    # For one site, the newest day any check has answered for.
    checked: date | None
    # The checks that can't answer yet.
    waiting: list[WaitingOut]


class ItemOut(Schema):
    kind: Literal["page", "search", "other"]
    name: str
    figures: list[FigureOut]
    # The site's own page, while it is still one.
    page: RowOut | None


class PointOut(Schema):
    day: date
    value: float | None


class SeriesOut(Schema):
    name: str
    unit: str
    points: list[PointOut]


class AlertOut(AlertRowOut):
    figures: list[FigureOut]
    items: list[ItemOut]
    series: SeriesOut | None
    notes: list[str]
    # How the check decides, and its title. Empty for one that no longer exists.
    about: str
    check_title: str
    cost: float
    cost_paid: float


class CountOut(Schema):
    site: UUID
    look: int
    watch: int
    good: int


# --- reading ------------------------------------------------------------------------------


def _place(request: HttpRequest) -> Workspace:
    return allowed(request, Action.MANAGE).workspace


def _site(workspace: Workspace, site_id: UUID) -> Site:
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise HttpError(404, GONE)
    return site


def of_status(alerts: QuerySet[Alert], status: str) -> QuerySet[Alert]:
    """One whose snooze has ended is open, whether or not its check has run since."""
    due = Q(status=S.SNOOZED, snoozed_until__lte=timezone.now())
    if status == S.OPEN:
        return alerts.filter(Q(status=S.OPEN) | due)
    if status == S.SNOOZED:
        return alerts.filter(status=S.SNOOZED).exclude(due)
    return alerts.filter(status=status)


def _status(alert: Alert) -> str:
    ended = alert.snoozed_until is not None and alert.snoozed_until <= timezone.now()
    return S.OPEN if alert.status == S.SNOOZED and ended else alert.status


def _line(alert: Alert) -> dict[str, Any]:
    by = alert.changed_by
    status = _status(alert)
    return {
        "id": alert.id,
        "site": alert.site_id,
        "check": alert.check_name,
        "severity": alert.severity,
        "status": status,
        "title": alert.title,
        "what": alert.what,
        # One that can be compared says more than how many pages there are, which the title says.
        "figure": next((f for f in alert.figures if f["before"] is not None), None),
        "began": alert.began,
        "since": alert.since,
        "day": alert.day,
        "created": alert.created,
        "changed": alert.changed,
        "changed_by": (by.name or by.email) if by else "",
        "snoozed_until": alert.snoozed_until if status == S.SNOOZED else None,
        "over": alert.over is not None,
        "returned": alert.returned,
        "items_total": alert.items_total,
    }


@router.get("/alerts", response=ListOut)
def list_alerts(request: HttpRequest, given: Query[ListIn]):
    """Of one site or all of them. Open ones by how serious they are, then newest first. The others by
    when they changed."""
    workspace = _place(request)
    every = Alert.objects.in_workspace(workspace)
    if given.site is not None:
        every = every.filter(site=_site(workspace, given.site))
    of = {status: of_status(every, status) for status in S.values}
    rows = of[given.status]
    if given.severity:
        rows = rows.filter(severity=given.severity)
    if given.check:
        rows = rows.filter(check_name=given.check)
    if given.status == S.OPEN:
        rank = Case(*[When(severity=s, then=Value(n)) for n, s in enumerate(registry.Severity.values)])
        rows = rows.order_by(rank, "-created", "id")
    else:
        rows = rows.order_by("-changed", "id")
    total = rows.count()
    page = min(max(given.page, 1), max(1, -(-total // PAGE_SIZE)))
    # The pages and points behind each are for the alert itself, and can be long.
    shown = rows.select_related("changed_by").defer("items", "series", "members", "left", "notes")
    named = {f"name_{n}": KT(f"items__{n}__name") for n in range(NAMED)}
    shown = shown.annotate(**named, kind=KT("items__0__kind"))
    names = every.order_by().values_list("check_name", flat=True).distinct()
    checked, waiting = _standing(workspace, given.site)
    return {
        "rows": [
            {
                **_line(a),
                "names": [name for n in range(NAMED) if (name := getattr(a, f"name_{n}"))],
                "kind": a.kind or "",
            }
            for a in shown[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        ],
        "total": total,
        "page": page,
        "page_size": PAGE_SIZE,
        "counts": {status: found.count() for status, found in of.items()},
        "checks": {name: registry.CHECKS[name].title for name in names if name in registry.CHECKS},
        "checked": checked,
        "waiting": waiting,
    }


def _standing(workspace: Workspace, site_id: UUID | None) -> tuple[date | None, list[dict]]:
    rows = SiteCheck.objects.in_workspace(workspace)
    if site_id is not None:
        rows = rows.filter(site_id=site_id)
    on = [(c, row) for row in rows if (c := registry.CHECKS.get(row.check_name)) and runs.is_on(c, row)]
    days = [row.day for _, row in on if row.day]
    # Sites have days of their own, so there is none to give for all of them.
    return max(days, default=None) if site_id else None, [
        {"site": row.site_id, "title": check.title, "why": row.unsure}
        for check, row in sorted(on, key=lambda pair: list(registry.CHECKS).index(pair[0].name))
        if row.unsure
    ]


@router.get("/alerts/counts", response=list[CountOut])
def count_alerts(request: HttpRequest):
    """How many are open for each site that has any, for the menu."""
    workspace = _place(request)
    rows = of_status(Alert.objects.in_workspace(workspace), S.OPEN).order_by()
    return rows.values("site").annotate(
        **{s: Count("id", filter=Q(severity=s)) for s in registry.Severity.values}
    )


# --- changing -----------------------------------------------------------------------------


class MarkIn(Schema):
    alerts: list[UUID] = Field(min_length=1, max_length=500)
    status: Literal["open", "resolved", "dismissed", "snoozed"]
    # For a snooze.
    until: datetime | None = None


class MarkedOut(Schema):
    changed: int


@contextmanager
def _changing(request: HttpRequest) -> Iterator[Workspace]:
    """The workspace and the person's place in it held, as every change to alerts needs."""
    workspace = _place(request)
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.MANAGE, workspace):
            raise HttpError(403, refusal(Action.MANAGE))
        yield workspace


@router.post("/alerts/mark", response=MarkedOut)
def mark_alerts(request: HttpRequest, payload: MarkIn):
    """Resolve, dismiss or snooze several at once, or open them again."""
    until = payload.until
    if until is not None and timezone.is_naive(until):
        until = timezone.make_aware(until)
    with _changing(request) as workspace:
        try:
            changed = changes.mark(workspace, request.user, payload.alerts, payload.status, until)
        except changes.Gone:
            raise HttpError(404, ALERT_GONE) from None
        except changes.Refused as e:
            raise HttpError(400, str(e)) from None
    return {"changed": changed}


# --- one alert ---------------------------------------------------------------------------


# After the addresses above, which it would otherwise take.
@router.get("/alerts/{alert_id}", response=AlertOut)
def get_alert(request: HttpRequest, alert_id: UUID):
    workspace = _place(request)
    alert = Alert.objects.in_workspace(workspace).filter(id=alert_id).select_related("changed_by").first()
    if alert is None:
        raise HttpError(404, ALERT_GONE)
    pages = _pages(workspace, alert.site_id, {UUID(i["page"]) for i in alert.items if i["page"]})
    check = registry.CHECKS.get(alert.check_name)
    return {
        **_line(alert),
        "figures": alert.figures,
        "items": [{**i, "page": pages.get(UUID(i["page"])) if i["page"] else None} for i in alert.items],
        "names": [i["name"] for i in alert.items[:NAMED]],
        "kind": alert.items[0]["kind"] if alert.items else "",
        "series": alert.series if alert.series.get("points") else None,
        "notes": alert.notes,
        "about": check.about if check else "",
        "check_title": check.title if check else "",
        "cost": budget.estimate_build("build_brief", None) + budget.estimate_import(),
        "cost_paid": budget.estimate_import(),
    }


def _pages(workspace: Workspace, site_id: UUID, wanted: set[UUID]) -> dict[UUID, dict]:
    """The site's own rows for them, so each can be optimized. Their figures are in the alert."""
    if not wanted:
        return {}
    try:
        with query.answering():
            last = sitepages.standing(workspace, site_id).last
            rows = [row for row in sitepages.everything(workspace, site_id, None, last) if row.id in wanted]
    except query.Refused:
        # The alert still says which pages they are. They just can't be optimized from it.
        return {}
    spelled = {keywords.spelled(row.target.keyword) for row in rows}
    paid = scoring.paid_for(workspace, spelled, *market(workspace, site_id))
    return {row.id: _row(row, paid) for row in rows}


# --- settings -----------------------------------------------------------------------------


class LimitOut(Schema):
    name: str
    title: str
    value: Any
    usual: Any
    least: float | None
    most: float | None
    whole: bool


class CheckOut(Schema):
    name: str
    title: str
    about: str
    # Where its data comes from, such as Search Console.
    source: str
    on: bool
    limits: list[LimitOut]
    # Why it can't answer. Empty when it can.
    unsure: str
    day: date | None


class CheckIn(Schema):
    on: bool
    limits: dict[str, Any] = {}


def _check(check: registry.Check, row: SiteCheck | None) -> dict[str, Any]:
    usual = check.settings().model_dump(mode="json")
    fields = check.settings.model_json_schema()["properties"]
    stored = row.limits if row else {}
    on = runs.is_on(check, row)
    return {
        "name": check.name,
        "title": check.title,
        "about": check.about,
        "source": registry.SOURCES[check.source].title,
        "on": on,
        "limits": [
            {
                "name": name,
                "title": said.get("title", name),
                "value": stored.get(name, usual[name]),
                "usual": usual[name],
                # A bound that is itself too far is left for the check to refuse.
                "least": said.get("minimum"),
                "most": said.get("maximum"),
                "whole": said.get("type") == "integer",
            }
            for name, said in fields.items()
        ],
        "unsure": row.unsure if row and on else "",
        "day": row.day if row and on else None,
    }


@router.get("/sites/{site_id}/alerts/checks", response=list[CheckOut])
def list_checks(request: HttpRequest, site_id: UUID):
    workspace = _place(request)
    site = _site(workspace, site_id)
    rows = {r.check_name: r for r in SiteCheck.objects.in_workspace(workspace).filter(site=site)}
    return [_check(check, rows.get(check.name)) for check in registry.CHECKS.values() if check.listed]


@router.put("/sites/{site_id}/alerts/checks/{name}", response=CheckOut)
def change_check(request: HttpRequest, site_id: UUID, name: str, payload: CheckIn):
    check = registry.CHECKS.get(name)
    if check is None or not check.listed:
        raise HttpError(404, "There is no such check.")
    with _changing(request) as workspace:
        try:
            row = changes.save(workspace, site_id, name, payload.on, payload.limits)
        except changes.Gone:
            raise HttpError(404, GONE) from None
        except changes.Refused as e:
            raise HttpError(400, str(e)) from None
    return _check(check, row)


# --- your own -----------------------------------------------------------------------------

OWN_GONE = "That alert isn’t set up any more."
OWN_BROKEN = "What this watches can’t be read any more. Edit it to set it again."


class OwnIn(Schema):
    # Left empty, it is called what the rule says.
    name: str = Field(default="", max_length=OWN_NAME_MAX, pattern=r"^[^\x00]*$")
    severity: Literal["look", "watch", "good"] = "look"
    on: bool = True
    rule: ownalerts.Rule


class OwnOut(Schema):
    id: UUID
    name: str
    severity: str
    on: bool
    # None for one saved before the rules for rules changed, which has to be set again.
    rule: ownalerts.Rule | None
    # The rule in words.
    sentence: str
    # Its alert, while there is one that isn't over.
    alert: UUID | None


class TimeOut(Schema):
    first: date
    last: date


class DayOut(Schema):
    day: date
    now: float | None
    before: float | None
    # None when some of the days it needs aren't known.
    holds: bool | None


class TriedOut(Schema):
    sentence: str
    unit: str
    # Each alert there would have been.
    times: list[TimeOut]
    # The last 90 days, oldest first.
    days: list[DayOut]
    # How many of them nothing can be said about.
    unknown: int
    # No impressions at all match the filters.
    empty: bool
    notes: list[str]


def _own(rows: list[OwnAlert]) -> list[dict[str, Any]]:
    subjects = {ownalerts.subject(own): own.id for own in rows}
    live = Alert.objects.filter(check_name=ownalerts.NAME, subject__in=subjects, over=None)
    live = live.filter(workspace__in={own.workspace_id for own in rows})
    alerts = {subjects[subject]: id_ for subject, id_ in live.values_list("subject", "id")}
    found = []
    for own in rows:
        try:
            rule = ownalerts.Rule(**own.rule)
        except ValidationError:
            rule = None
        found.append(
            {
                "id": own.id,
                "name": own.name,
                "severity": own.severity,
                "on": own.on,
                "rule": rule,
                "sentence": ownalerts.sentence(rule) if rule else OWN_BROKEN,
                "alert": alerts.get(own.id),
            }
        )
    return found


@router.get("/sites/{site_id}/alerts/own", response=list[OwnOut])
def list_own(request: HttpRequest, site_id: UUID):
    workspace = _place(request)
    site = _site(workspace, site_id)
    rows = OwnAlert.objects.in_workspace(workspace).filter(site=site)
    return _own(list(rows.order_by("created", "id")))


@router.post("/sites/{site_id}/alerts/own/try", response=TriedOut)
def try_own(request: HttpRequest, site_id: UUID, rule: ownalerts.Rule):
    """How often it would have fired in the last 90 days. Saves nothing."""
    workspace = _place(request)
    site = _site(workspace, site_id)
    try:
        look = ownalerts.look_at(workspace, site)
        with query.answering():
            judged = ownalerts.judge(look, rule)
    except (registry.CannotSay, query.Refused) as e:
        raise HttpError(400, str(e)) from None
    return {
        "sentence": ownalerts.sentence(rule),
        "unit": ownalerts.UNITS[rule.metric],
        "times": ownalerts.times(judged.days),
        "days": judged.days,
        "unknown": sum(day.holds is None for day in judged.days),
        "empty": judged.impressions == 0,
        "notes": ownalerts.notes(rule),
    }


def _save_own(request: HttpRequest, site_id: UUID, own_id: UUID | None, given: OwnIn) -> dict[str, Any]:
    with _changing(request) as workspace:
        try:
            own = ownalerts.save(workspace, site_id, own_id, given.name, given.severity, given.on, given.rule)
        except changes.Gone:
            raise HttpError(404, OWN_GONE if own_id else GONE) from None
    return _own([own])[0]


@router.post("/sites/{site_id}/alerts/own", response={201: OwnOut})
def add_own(request: HttpRequest, site_id: UUID, payload: OwnIn):
    return Status(201, _save_own(request, site_id, None, payload))


@router.put("/sites/{site_id}/alerts/own/{own_id}", response=OwnOut)
def change_own(request: HttpRequest, site_id: UUID, own_id: UUID, payload: OwnIn):
    return _save_own(request, site_id, own_id, payload)


@router.delete("/sites/{site_id}/alerts/own/{own_id}", response={204: None})
def remove_own(request: HttpRequest, site_id: UUID, own_id: UUID):
    with _changing(request) as workspace:
        try:
            ownalerts.remove(workspace, site_id, own_id)
        except changes.Gone:
            raise HttpError(404, OWN_GONE) from None
    return Status(204, None)


# --- where alerts go ---------------------------------------------------------------------


class DestinationOut(Schema):
    id: UUID
    all_sites: bool
    kind: str
    person: UUID | None
    webhook: UUID | None
    # The person's email, what the Slack address is called, or the webhook's address.
    title: str
    name: str
    levels: list[str]
    on: bool
    when: str
    hour: int
    weekday: int
    zone: str
    digest: bool
    sent: datetime | None
    # Why nothing goes there now, or why the last message didn't.
    problem: str


class PersonOut(Schema):
    id: UUID
    email: str


class HookOut(Schema):
    id: UUID
    url: str


class DestinationsOut(Schema):
    places: list[DestinationOut]
    # What a new one can be: those who can see alerts, and the webhooks that are on.
    people: list[PersonOut]
    webhooks: list[HookOut]
    mail: bool


class DestinationIn(Schema):
    all_sites: bool = False
    kind: Literal["email", "slack", "webhook"]
    person: UUID | None = None
    webhook: UUID | None = None
    # A Slack address. Left out when changing one, it keeps the one it has.
    address: str = Field("", max_length=600)
    name: str = Field("", max_length=OWN_NAME_MAX)
    # None of them, for a weekly summary alone.
    levels: list[Literal["look", "watch", "good"]]
    on: bool = True
    when: Literal["now", "daily", "weekly"] = "now"
    hour: int = Field(8, ge=0, le=23)
    weekday: int = Field(0, ge=0, le=6)
    zone: str = Field("UTC", max_length=64)
    # A summary of each week, on that day at that hour.
    digest: bool = False


class TestedOut(Schema):
    # What went wrong. Empty when it went.
    problem: str


PLACE_GONE = "This was deleted."


def _destination(to: Destination) -> dict[str, Any]:
    K = Destination.Kind
    if to.kind == K.EMAIL:
        title = to.person.email if to.person else ""
    elif to.kind == K.WEBHOOK:
        title = to.webhook.url if to.webhook else ""
    else:
        title = to.name or "Slack"
    kept = ("id", "kind", "name", "levels", "on", "when", "hour", "weekday", "zone", "digest", "sent")
    return {name: getattr(to, name) for name in kept} | {
        "all_sites": to.site_id is None,
        "person": to.person_id,
        "webhook": to.webhook_id,
        "title": title,
        "problem": tell.stopped(to) or to.problem,
    }


def _destinations(workspace: Workspace, site: Site) -> QuerySet[Destination]:
    rows = Destination.objects.in_workspace(workspace).filter(Q(site=site) | Q(site=None))
    return rows.select_related("person", "webhook", "workspace", "site")


@router.get("/sites/{site_id}/alerts/places", response=DestinationsOut)
def list_places(request: HttpRequest, site_id: UUID):
    workspace = _place(request)
    site = _site(workspace, site_id)
    hooks = Webhook.objects.in_workspace(workspace).filter(revoked=None).order_by("created", "id")
    return {
        "places": [_destination(to) for to in _destinations(workspace, site).order_by("created", "id")],
        "people": tell.people(workspace),
        "webhooks": list(hooks),
        "mail": settings.MAIL_CONFIGURED,
    }


def _save_place(
    request: HttpRequest, site_id: UUID, place_id: UUID | None, given: DestinationIn
) -> dict[str, Any]:
    base = mail.install_address(request)
    with _changing(request) as workspace:
        try:
            to = tell.save(workspace, site_id, place_id, given.dict(), request.user, base)
        except changes.Gone:
            raise HttpError(404, PLACE_GONE if place_id else GONE) from None
        except changes.Refused as e:
            raise HttpError(400, str(e)) from None
    return _destination(to)


@router.post("/sites/{site_id}/alerts/places", response={201: DestinationOut})
def add_place(request: HttpRequest, site_id: UUID, payload: DestinationIn):
    return Status(201, _save_place(request, site_id, None, payload))


@router.put("/sites/{site_id}/alerts/places/{place_id}", response=DestinationOut)
def change_place(request: HttpRequest, site_id: UUID, place_id: UUID, payload: DestinationIn):
    return _save_place(request, site_id, place_id, payload)


@router.delete("/sites/{site_id}/alerts/places/{place_id}", response={204: None})
def remove_place(request: HttpRequest, site_id: UUID, place_id: UUID):
    with _changing(request) as workspace:
        try:
            tell.remove(workspace, site_id, place_id)
        except changes.Gone:
            raise HttpError(404, PLACE_GONE) from None
    return Status(204, None)


@router.post("/sites/{site_id}/alerts/places/{place_id}/test", response=TestedOut)
def test_place(request: HttpRequest, site_id: UUID, place_id: UUID):
    """Send a test message there now."""
    workspace = _place(request)
    to = _destinations(workspace, _site(workspace, site_id)).filter(id=place_id).first()
    if to is None:
        raise HttpError(404, PLACE_GONE)
    return {"problem": tell.test(to)}
