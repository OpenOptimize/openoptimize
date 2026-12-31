"""Reading alerts the same way wherever they are listed: the app, the public API and the weekly summary."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from django.db.models import Case, Q, QuerySet, Value, When
from django.utils import timezone

from accounts.models import Workspace

from . import registry, runs
from .models import Alert, SiteCheck

S = Alert.Status


def of_status(alerts: QuerySet[Alert], status: str) -> QuerySet[Alert]:
    """One whose snooze has ended is open, whether or not its check has run since."""
    due = Q(status=S.SNOOZED, snoozed_until__lte=timezone.now())
    if status == S.OPEN:
        return alerts.filter(Q(status=S.OPEN) | due)
    if status == S.SNOOZED:
        return alerts.filter(status=S.SNOOZED).exclude(due)
    return alerts.filter(status=status)


def status_of(alert: Alert) -> str:
    ended = alert.snoozed_until is not None and alert.snoozed_until <= timezone.now()
    return S.OPEN if alert.status == S.SNOOZED and ended else alert.status


def ordered(alerts: QuerySet[Alert], status: str) -> QuerySet[Alert]:
    """Open ones by how serious they are, then newest first. The others by when they changed."""
    if status != S.OPEN:
        return alerts.order_by("-changed", "id")
    rank = Case(*[When(severity=s, then=Value(n)) for n, s in enumerate(registry.Severity.values)])
    return alerts.order_by(rank, "-created", "id")


def standing(workspace: Workspace, site_id: UUID | None) -> tuple[date | None, list[dict]]:
    """For one site, the newest day of figures any check has answered for. Then the checks that can't answer
    yet."""
    rows = SiteCheck.objects.in_workspace(workspace)
    if site_id is not None:
        rows = rows.filter(site_id=site_id)
    on = [(c, row) for row in rows if (c := registry.CHECKS.get(row.check_name)) and runs.is_on(c, row)]
    # One that looks each time says the import was looked at, not the figures.
    days = [row.day for check, row in on if row.day and not check.every_look]
    # Sites have days of their own, so there is none to give for all of them.
    return max(days, default=None) if site_id else None, [
        {"site": row.site_id, "title": check.title, "why": row.unsure}
        for check, row in sorted(on, key=lambda pair: list(registry.CHECKS).index(pair[0].name))
        if row.unsure
    ]
