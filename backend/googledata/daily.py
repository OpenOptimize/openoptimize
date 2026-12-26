"""Importing every property in use once a day, and saying when that isn't working. See
docs/decisions/0082.

Nobody is at the keyboard, so a daily import has nobody's authority but the workspace's: an
owner or admin started a first import and the switch is still on, and the Google connection is
still there. Turning the switch off or disconnecting ends one under way.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.db.models import Max
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job, Schedule

from . import connections, google
from .models import Property, SearchDay, SearchPart, SiteProperty
from .properties import BUSY, DAILY_JOB, MONTHS_MAX, Status, begin, first_day, google_today

# How long without a finished import before it is said.
QUIET = timedelta(days=3)

NOT_CONNECTED = (
    "Google isn't connected, so no new figures come in. Connect it again under Google Search Console."
)
NO_KEYS = (
    "This install has no Google keys, so no new figures come in. "
    "Whoever runs it has to put them back, as the Search Console guide says."
)
KEYS = (
    "Google refused this install's keys, so no new figures come in. "
    "Whoever runs it has to check them against the Search Console guide."
)
RECONNECT = (
    "Google no longer accepts the connection, so no new figures come in. "
    "Press Reconnect under Google Search Console."
)
STUCK = "No import has finished for {days} days. Open Search Console and press Import."
STILL_GOING = (
    "No import has finished for {days} days, and the one under way has brought nothing in lately. "
    "Open Search Console, press Stop, then Import. "
    "If that changes nothing, check the install's worker is running."
)


def run(job: Job) -> None:
    """Start today's import of a property, unless one is under way or it isn't wanted any more."""
    with jobs.leased(job):
        workspace_id, subject = job.workspace_id, job.payload.get("subject")
        found = (
            Property.objects.in_workspace(workspace_id)
            .select_for_update(no_key=True)
            .filter(id=subject)
            .first()
        )
        if found is not None and found.status not in BUSY and _wanted(workspace_id, found):
            oldest = first_day(google_today(), MONTHS_MAX)
            begin(job.workspace, found, max(found.since or oldest, oldest), None)
        jobs.finish(job)


def _wanted(workspace_id, found: Property) -> bool:
    """Read once the property is held, as the switch and its sites are changed holding it."""
    used = SiteProperty.objects.in_workspace(workspace_id).filter(property=found)
    switch = Schedule.objects.in_workspace(workspace_id).filter(kind=DAILY_JOB, subject=found.id, on=True)
    return used.exists() and switch.exists()


# --- what to say about it ----------------------------------------------------------------


def switches(workspace, property_ids) -> dict[UUID, Schedule]:
    rows = Schedule.objects.in_workspace(workspace).filter(kind=DAILY_JOB, subject__in=property_ids)
    return {row.subject: row for row in rows}


def warnings(workspace: Workspace, found: list[Property]) -> dict[UUID, str]:
    """What is keeping figures from coming in for each property, with what to do about it."""
    rows = switches(workspace, [p.id for p in found])
    connected = {level: connections.find(level, workspace) for level in connections.LEVELS}
    now = timezone.now()
    said: dict[UUID, str] = {}
    for p in found:
        # Nothing was ever asked for, or someone chose to have no more.
        if p.first_asked_at is None:
            continue
        row = rows.get(p.id)
        daily = row is not None and row.on
        connection = connected[p.level]
        if daily and not google.configured():
            said[p.id] = NO_KEYS
        elif daily and connection is None:
            said[p.id] = NOT_CONNECTED
        elif daily and connection.problem == connections.Problem.KEYS:
            said[p.id] = KEYS
        elif daily and connection.problem:
            said[p.id] = RECONNECT
        elif p.status == Status.FAILED:
            said[p.id] = p.error
        elif daily:
            quiet = now - (p.imported_at or p.first_asked_at)
            if quiet > QUIET and p.status in BUSY:
                last = _last_written(workspace, p)
                if last is None or now - last > QUIET:
                    said[p.id] = STILL_GOING.format(days=quiet.days)
            elif quiet > QUIET:
                said[p.id] = STUCK.format(days=quiet.days)
    return said


def next_try(p: Property, row: Schedule | None) -> datetime | None:
    """When figures are next asked for. The daily turn passes over a property still under way."""
    if p.status in BUSY:
        return p.waiting_until
    return row.due if row is not None and row.on else None


def _last_written(workspace, p: Property) -> datetime | None:
    """When the property last had a day of anything. A first import can take days and be well."""
    times = [
        model.objects.in_workspace(workspace).filter(property=p).aggregate(t=Max("imported"))["t"]
        for model in (SearchDay, SearchPart)
    ]
    return max((t for t in times if t is not None), default=None)
