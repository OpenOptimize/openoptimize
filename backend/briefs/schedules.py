"""Work that comes round again by itself: a row for each thing to do, and when it is next due.
See docs/decisions/0082.

The worker looks every few minutes (`tick`, one of its housekeeping tasks) and queues an
ordinary job for each row that is due. What the job does, and whether it should still do it,
is up to its handler: this only says when.

Anything can use it: add how often its kind of job comes round to `EVERY`, a handler to
`jobs.HANDLERS`, and call `add`. The job's payload names the row's `subject`.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from accounts.models import Workspace, hold_workspace

from . import jobs
from .models import Schedule

log = logging.getLogger(__name__)

# How often each kind of job comes round.
EVERY: dict[str, timedelta] = {}


def first_due(kind: str, subject: UUID, now: datetime) -> datetime:
    """A moment within the first round, always the same one for the same thing, so many things
    added together don't all come due together."""
    every = EVERY[kind]
    seconds = int(every.total_seconds())
    offset = int(hashlib.sha256(f"{kind} {subject}".encode()).hexdigest(), 16) % seconds
    due = datetime.fromtimestamp(now.timestamp() // seconds * seconds + offset, tz=now.tzinfo)
    return due if due > now else due + every


def next_due(due: datetime, every: timedelta, now: datetime) -> datetime:
    """The first turn after now, at the same time of day. Those missed meanwhile are gone: the
    one being queued now stands for all of them."""
    missed = max(0, (now - due) // every)
    return due + every * (missed + 1)


def add(workspace: Workspace, kind: str, subject: UUID) -> None:
    """Have the job come round. One already there is left as it is, switched off included."""
    Schedule.objects.in_workspace(workspace).get_or_create(
        kind=kind,
        subject=subject,
        defaults={"workspace_id": workspace.id, "due": first_due(kind, subject, timezone.now())},
    )


def switch(workspace: Workspace, kind: str, subject: UUID, on: bool) -> None:
    """Turn it on or off. Turned on again, it starts from its next turn, not one it missed."""
    due = first_due(kind, subject, timezone.now())
    row, made = Schedule.objects.in_workspace(workspace).get_or_create(
        kind=kind, subject=subject, defaults={"workspace_id": workspace.id, "due": due, "on": on}
    )
    if not made and row.on != on:
        Schedule.objects.in_workspace(workspace).filter(id=row.id).update(on=on, due=due)


def is_on(workspace_id: UUID, kind: str, subject: UUID) -> bool:
    return Schedule.objects.in_workspace(workspace_id).filter(kind=kind, subject=subject, on=True).exists()


def drop(workspace_id: UUID, kind: str, subject: UUID) -> None:
    Schedule.objects.in_workspace(workspace_id).filter(kind=kind, subject=subject).delete()


def tick() -> int:
    """Queue a job for everything due. Safe beside other workers: a row is moved to its next turn
    in the transaction that queues its job, and one another worker holds is left to it."""
    due = Schedule.objects.filter(on=True, kind__in=EVERY, due__lte=timezone.now())
    queued = 0
    for row_id, workspace_id in list(due.order_by("due").values_list("id", "workspace_id")):
        try:
            queued += _queue(due, row_id, workspace_id)
        except Exception:
            # It stays due, so the next look tries again. The others aren't held up, nor the worker.
            log.exception("Could not queue what schedule %s is for", row_id)
    return queued


def _queue(due, row_id: UUID, workspace_id: UUID) -> bool:
    with transaction.atomic():
        # The workspace first (rule 1 of decision 0040).
        # Never waited for: this runs on the thread that builds briefs.
        if not hold_workspace(workspace_id, wait=False):
            return False
        row = (
            due.select_for_update(skip_locked=True, of=("self",))
            .select_related("workspace")
            .filter(id=row_id)
            .first()
        )
        if row is None:
            return False
        now = timezone.now()
        Schedule.objects.in_workspace(workspace_id).filter(id=row.id).update(
            due=next_due(row.due, EVERY[row.kind], now)
        )
        # One still waiting for its turn stands for this one too, as when no worker of its kind ran.
        waiting = jobs.Job.objects.in_workspace(workspace_id).filter(
            kind=row.kind, status=jobs.Job.Status.QUEUED, payload__subject=str(row.subject)
        )
        if waiting.exists():
            return False
        jobs.enqueue(row.workspace, row.kind, {"subject": str(row.subject)})
        return True
