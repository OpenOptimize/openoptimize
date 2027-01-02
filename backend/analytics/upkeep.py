"""Reading each property in use again a few times a day, saying when that isn't working, and deleting
what is kept once someone asks for that by name. See docs/decisions/0142.

What an automatic import reads is up to `importing.wanted`: the newest days each time, and the older
ones Google can still change once a day. It has nobody's authority but the workspace's, as the
Search Console one does (`googledata.upkeep`).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.db.models import Max
from django.utils import timezone

from accounts.models import Workspace
from alerts import runs as alerts
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googledata import connections, google
from googledata.importing import REMOVE_AGAIN, _delete, _delete_some

from .importing import NO_ACCESS, reader
from .models import (
    FIGURES,
    AnalyticsGap,
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    AnalyticsSource,
    SiteAnalytics,
)
from .properties import BUSY, CHECK_JOB, IMPORT_JOB, REMOVE_JOB, SOURCE, Status, begin, user_counts, users_of

EVERY = timedelta(hours=6)
# How long without a finished import before it is said.
QUIET = timedelta(days=3)

NOT_CONNECTED = (
    "Google Analytics isn't connected, so no new data is imported. "
    "Connect it again in Settings → Integrations."
)
NO_KEYS = (
    "This server has no Google keys, so no new data is imported. "
    "Ask the person who runs this server to add them again. See the guide."
)
KEYS = (
    "Google refused this server's keys, so no new data is imported. "
    "Whoever runs it has to check them against the guide."
)
RECONNECT = (
    "Google no longer accepts the account this is read with, so no new data is imported. "
    "Press Reconnect in Settings → Integrations."
)
STUCK = "No import has finished for {days} days. Open Analytics on this site and press Import."
STILL_GOING = (
    "No import has finished for {days} days, and the one under way has brought nothing in lately. "
    "Open Analytics on this site, press Stop, then Import. "
    "If that changes nothing, check the server's worker is running."
)
HIDDEN = (
    "Revenue isn't known: no connected account is allowed to see it. Everything else is imported. "
    "To fill it in, connect an account that can see revenue."
)


def run(job: Job) -> None:
    """Import a property again, unless one is under way or it isn't wanted any more."""
    with jobs.leased(job):
        workspace_id, subject = job.workspace_id, job.payload.get("subject")
        rows = AnalyticsProperty.objects.in_workspace(workspace_id).select_for_update(no_key=True)
        found = rows.filter(id=subject).first()
        if found is not None and found.status not in BUSY and _wanted(workspace_id, found):
            begin(job.workspace, found, None)
        elif found is not None and _wanted(workspace_id, found):
            # One under way queues these when it ends, and one that is stuck never does.
            alerts.queue(job.workspace, users_of(workspace_id, [found.id]), SOURCE, brought=False)
        jobs.finish(job)


def _wanted(workspace_id, found: AnalyticsProperty) -> bool:
    """Read once the property is held, as the switch and its sites are changed holding it."""
    used = SiteAnalytics.objects.in_workspace(workspace_id).filter(property=found)
    switch = Schedule.objects.in_workspace(workspace_id).filter(kind=CHECK_JOB, subject=found.id, on=True)
    return found.deleting is None and used.exists() and switch.exists()


# --- what to say about it ----------------------------------------------------------------


def switches(workspace, property_ids) -> dict[UUID, Schedule]:
    rows = Schedule.objects.in_workspace(workspace).filter(kind=CHECK_JOB, subject__in=property_ids)
    return {row.subject: row for row in rows}


def warnings(workspace: Workspace, found: list[AnalyticsProperty]) -> dict[UUID, tuple[str, bool]]:
    """What is wrong with each property's figures, with what to do about it, and whether it keeps new
    ones from coming in."""
    rows = switches(workspace, [p.id for p in found])
    said: dict[UUID, tuple[str, bool]] = {}
    for p in found:
        row = rows.get(p.id)
        on = row is not None and row.on
        if message := _stopped(workspace, p, on):
            said[p.id] = message, True
        elif on and _hidden(workspace, p):
            said[p.id] = HIDDEN, False
    return said


def _stopped(workspace: Workspace, p: AnalyticsProperty, on: bool) -> str:
    if p.first_asked_at is None:
        return ""
    account = reader(p, workspace=workspace)
    if on and not google.configured():
        return NO_KEYS
    if on and account is None:
        return NOT_CONNECTED
    if on and account.problem == connections.Problem.KEYS:
        return KEYS
    if on and account.problem:
        return RECONNECT
    # One stopped or waiting its turn after a failure has put nothing right yet.
    if p.status == Status.FAILED or (on and p.error):
        return p.error or NO_ACCESS
    now = timezone.now()
    quiet = now - (p.imported_at or p.first_asked_at)
    if p.status in BUSY and now - (_began(p) or p.first_asked_at) <= QUIET:
        return ""
    if not on or quiet <= QUIET:
        return ""
    if p.status not in BUSY:
        return STUCK.format(days=quiet.days)
    # A first import can take days and be well, as long as something comes in.
    parts = AnalyticsPart.objects.in_workspace(workspace).filter(property=p)
    last = parts.aggregate(t=Max("imported"))["t"]
    return STILL_GOING.format(days=quiet.days) if last is None or now - last > QUIET else ""


def _began(p: AnalyticsProperty) -> datetime | None:
    """When the import under way did. It hands over from one job to the next."""
    rows = Job.objects.in_workspace(p.workspace_id).filter(kind=IMPORT_JOB, payload__run=str(p.run))
    began = rows.values_list("payload__began", flat=True).first()
    return datetime.fromisoformat(began) if began else None


def _hidden(workspace: Workspace, p: AnalyticsProperty) -> bool:
    """Whether the account it was last read with isn't shown revenue. Another that might be is tried
    first each time, so it was either no better or can't read the property."""
    accounts = {a.id: a for a in connections.accounts(google.ANALYTICS, workspace)}
    account = accounts.get(p.account)
    return account is not None and connections.revision(account) in p.blind


def next_try(p: AnalyticsProperty, row: Schedule | None) -> datetime | None:
    """When figures are next asked for. The turn passes over a property still under way."""
    if p.status in BUSY:
        return p.waiting_until
    return row.due if row is not None and row.on else None


# --- deleting ----------------------------------------------------------------------------


def remove(job: Job) -> None:
    """Delete a property someone asked to have deleted, a day at a time so no transaction runs for
    minutes. Nothing else is a reason to: not that no site uses it, nor that it can't be read."""
    workspace_id, property_id = job.workspace_id, job.payload.get("property_id")
    while True:
        with jobs.leased(job):
            rows = AnalyticsProperty.objects.in_workspace(workspace_id)
            row = rows.select_for_update().filter(id=property_id).first()
            if row is None or row.deleting is None or user_counts(workspace_id, [property_id]):
                jobs.finish(job)
                return
            if row.run is not None:
                rows.filter(id=row.id).update(run=None, status=Status.STOPPED)
            parts = AnalyticsPart.objects.in_workspace(workspace_id).filter(property=row)
            days = list(parts.order_by("day").values_list("day", flat=True).distinct()[:2])
            for model in FIGURES if days else ():
                _delete(model, workspace_id, property_id=row.id, day=days[0])
            # The last one stays until everything else is gone, so it is listed as being deleted.
            if len(days) > 1:
                _delete(AnalyticsPart, workspace_id, property_id=row.id, day=days[0])
            elif not any(_delete_some(m, workspace_id, row.id) for m in (AnalyticsSource, AnalyticsPlace)):
                _delete(AnalyticsPart, workspace_id, property_id=row.id)
                _delete(AnalyticsGap, workspace_id, property_id=row.id)
                schedules.drop(workspace_id, CHECK_JOB, row.id)
                _delete(AnalyticsProperty, workspace_id, id=row.id)
                jobs.finish(job)
                return
        jobs.heartbeat(job)


def remove_failed(job: Job) -> None:
    """Nobody sees a removal, so one that failed is tried again until nothing is left."""
    following = jobs.enqueue(job.workspace, REMOVE_JOB, job.payload)
    Job.objects.in_workspace(job.workspace_id).filter(id=following.id).update(
        run_after=timezone.now() + REMOVE_AGAIN
    )
