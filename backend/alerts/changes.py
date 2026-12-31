"""What people change: which checks are on, their limits, and what becomes of an alert. See
docs/decisions/0210.

Call each inside a transaction that already holds the workspace and the person's membership
(`access.held_can`). Locks: the site, the check's row, then alerts in id order, as a run does.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.utils import timezone
from pydantic import ValidationError

from accounts.models import User, Workspace

from . import registry, runs
from .models import Alert, SiteCheck


class Gone(Exception):
    """The site, or every alert named, no longer exists."""


class Refused(ValueError):
    """It can't be saved. The message says why."""


def checked(check: registry.Check, limits: dict) -> dict:
    """What to store for these limits: only those that aren't the usual ones."""
    if unknown := sorted(set(limits) - set(check.settings.model_fields)):
        raise Refused(f"{check.title} has no setting called {', '.join(unknown)}.")
    try:
        found = check.settings(**limits)
    except ValidationError as e:
        first = e.errors()[0]
        named = check.settings.model_fields.get(str(first["loc"][0])) if first["loc"] else None
        what = f"{named.title}: " if named is not None and named.title else ""
        raise Refused(f"{what}{first['msg']}") from None
    usual = check.settings().model_dump(mode="json")
    return {name: value for name, value in found.model_dump(mode="json").items() if value != usual[name]}


def save(workspace: Workspace, site_id: UUID, name: str, on: bool, limits: dict) -> SiteCheck:
    """Turn a check on or off for a site, with its limits. Off ends its alerts. On, or with other
    limits, it answers again from the data already here."""
    check = registry.CHECKS[name]
    stored = checked(check, limits)
    if not runs.hold_site(workspace.id, site_id):
        raise Gone
    rows = SiteCheck.objects.in_workspace(workspace).filter(site_id=site_id, check_name=name)
    row = rows.select_for_update().first()
    if row is None:
        row = SiteCheck(workspace=workspace, site_id=site_id, check_name=name)
    before = runs.is_on(check, row), row.limits
    row.on = None if on == check.on else on
    row.limits = stored
    if before != (on, stored):
        row.day, row.unsure = None, ""
        if on:
            runs.queue(workspace, [site_id], check.source)
        else:
            now = timezone.now()
            for alert in runs.live(workspace, site_id, name).select_for_update().order_by("id"):
                runs.end(alert, now)
                alert.save()
    row.save()
    return row


def mark(
    workspace: Workspace,
    user: User,
    alert_ids: list[UUID],
    status: str,
    until: datetime | None = None,
) -> int:
    """Resolve, dismiss, snooze or open again. Says how many there were. An alert whose problem is over
    can't be opened again or snoozed: there is nothing left to come back to."""
    now = timezone.now()
    S = Alert.Status
    if status == S.SNOOZED and (until is None or until <= now):
        raise Refused("Choose a later day to be reminded.")
    rows = Alert.objects.in_workspace(workspace).filter(id__in=alert_ids)
    held = list(rows.select_for_update().order_by("id"))
    if not held:
        raise Gone
    changed = 0
    for alert in held:
        if alert.over is not None and status in (S.OPEN, S.SNOOZED):
            continue
        runs.become(alert, status, now, user, until if status == S.SNOOZED else None)
        alert.save()
        changed += 1
    return changed
