"""Looking for new days of every property in use a few times a day, and saying when that isn't
working. See docs/decisions/0082.

Google makes days final at no fixed time, and not every kind of search together. So each look
asks which days are final, one light request for each source, and reads only those not held.

Nobody is at the keyboard, so an automatic import has nobody's authority but the workspace's: an
owner or admin started a first import and the switch is still on, and the Google connection is
still there. Turning the switch off or disconnecting ends one under way.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import UUID

from django.db.models import Max
from django.utils import timezone

from accounts.models import Workspace
from alerts import runs as alerts
from alerts.registry import CannotSay
from briefs import jobs
from briefs.models import Job, Schedule

from . import connections, figures, google
from .models import Kind, Property, SearchDay, SearchPart, SiteProperty
from .properties import (
    BUSY,
    CHECK_JOB,
    MONTHS_MAX,
    SOURCE,
    Status,
    begin,
    first_day,
    google_today,
    of_site,
    users_of,
)

EVERY = timedelta(hours=6)
# How long without a finished import before it is said.
QUIET = timedelta(days=3)
# How far behind Google's newest final day can be before it is said. It is usually two or three
# days, and has been longer. Only for a property with figures on most days: a quiet site has none
# for weeks, and nothing is wrong.
LATE = timedelta(days=10)
MOST_DAYS = 20, timedelta(days=28)

NOT_CONNECTED = (
    "Google isn't connected, so no new figures come in. Connect it again in Settings → Integrations."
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
    "Press Reconnect in Settings → Integrations."
)
STUCK = "No import has finished for {days} days. Open Search Console and press Import."
BEHIND = (
    "Google has given no final figures since {day}, much longer than usual. Imports are working. "
    "See whether Search Console itself shows newer days."
)
STILL_GOING = (
    "No import has finished for {days} days, and the one under way has brought nothing in lately. "
    "Open Search Console, press Stop, then Import. "
    "If that changes nothing, check the install's worker is running."
)


def run(job: Job) -> None:
    """Look for new days of a property, unless one is under way or it isn't wanted any more."""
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
        elif found is not None and _wanted(workspace_id, found):
            # One under way queues these when it ends, and one that is stuck never does.
            alerts.queue(job.workspace, users_of(workspace_id, [found.id]), SOURCE, brought=False)
        jobs.finish(job)


def newest_day(workspace: Workspace, site_id: UUID) -> date | None:
    """What checks for alerts go by. A property only just chosen has its figures still to come."""
    properties = of_site(workspace, site_id)
    # It reads the newest day first, so the ones before that can be missing.
    if any(p.imported_at and p.status in BUSY and p.stage == Property.Stage.WEB for p in properties):
        raise CannotSay("An import is under way.")
    day = figures.whole_until(workspace, site_id)
    if day is None and any(p.imported_at is None for p in properties):
        raise CannotSay("The first import hasn't finished.")
    return day


def _wanted(workspace_id, found: Property) -> bool:
    """Read once the property is held, as the switch and its sites are changed holding it."""
    used = SiteProperty.objects.in_workspace(workspace_id).filter(property=found)
    switch = Schedule.objects.in_workspace(workspace_id).filter(kind=CHECK_JOB, subject=found.id, on=True)
    return used.exists() and switch.exists()


# --- what to say about it ----------------------------------------------------------------


def switches(workspace, property_ids) -> dict[UUID, Schedule]:
    rows = Schedule.objects.in_workspace(workspace).filter(kind=CHECK_JOB, subject__in=property_ids)
    return {row.subject: row for row in rows}


def warnings(workspace: Workspace, found: list[Property]) -> dict[UUID, str]:
    """What is keeping figures from coming in for each property, with what to do about it."""
    rows = switches(workspace, [p.id for p in found])
    connected = {level: connections.reader(level, workspace) for level in connections.LEVELS}
    now = timezone.now()
    said: dict[UUID, str] = {}
    for p in found:
        # Nothing was ever asked for, or someone chose to have no more.
        if p.first_asked_at is None:
            continue
        row = rows.get(p.id)
        on = row is not None and row.on
        connection = connected[p.level]
        if on and not google.configured():
            said[p.id] = NO_KEYS
        elif on and connection is None:
            said[p.id] = NOT_CONNECTED
        elif on and connection.problem == connections.Problem.KEYS:
            said[p.id] = KEYS
        elif on and connection.problem:
            said[p.id] = RECONNECT
        elif p.status == Status.FAILED or (on and p.error):
            # One stopped or waiting its turn after a failure has put nothing right yet.
            said[p.id] = p.error
        elif on:
            quiet = now - (p.imported_at or p.first_asked_at)
            if quiet > QUIET and p.status in BUSY:
                last = _last_written(workspace, p)
                if last is None or now - last > QUIET:
                    said[p.id] = STILL_GOING.format(days=quiet.days)
            elif quiet > QUIET:
                said[p.id] = STUCK.format(days=quiet.days)
            elif p.status == Status.DONE and _behind(workspace, p):
                said[p.id] = BEHIND.format(day=f"{p.final_until.day} {p.final_until:%B}")
    return said


def _behind(workspace, p: Property) -> bool:
    """Whether Google is well overdue with a day. One that is only late is nobody's fault, and
    comes in by itself."""
    last = p.final_until
    if last is None or google_today() - last <= LATE:
        return False
    enough, span = MOST_DAYS
    days = SearchDay.objects.in_workspace(workspace).filter(property=p, day__gt=last - span, day__lte=last)
    return days.count() >= enough


def next_try(p: Property, row: Schedule | None) -> datetime | None:
    """When figures are next asked for. The on turn passes over a property still under way."""
    if p.status in BUSY:
        return p.waiting_until
    return row.due if row is not None and row.on else None


def _last_written(workspace, p: Property) -> datetime | None:
    """When the property last had a day of anything. A first import can take days and be well.
    Totals don't count: they come with the list of days, whatever becomes of the rest."""
    days = SearchDay.objects.in_workspace(workspace).filter(property=p)
    parts = SearchPart.objects.in_workspace(workspace).filter(property=p).exclude(kind=Kind.TOTAL)
    times = [rows.aggregate(t=Max("imported"))["t"] for rows in (days, parts)]
    return max((t for t in times if t is not None), default=None)
