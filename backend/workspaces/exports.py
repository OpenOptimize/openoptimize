"""Workspace exports as background jobs on the Postgres queue. See docs/decisions/0040.

Locks, always taken in this order so two of them never wait on each other:
the workspace row (`FOR KEY SHARE` here, `FOR UPDATE` by delete), then the
requester's membership or the job row, then the export row.
"""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import cast

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job

from . import archive
from .delete import Mixed, check_constraints
from .models import ExportPart, WorkspaceExport

log = logging.getLogger(__name__)

JOB_KIND = "export_workspace"
# Each part is one row. Small enough to hold in memory while it is written or sent.
PART_SIZE = 8 * 1024 * 1024
FAILED = "The export could not be made. Try again."
NO_LONGER = "Not made: the person who asked for it can no longer export this workspace."
MAKING = (WorkspaceExport.Status.QUEUED, WorkspaceExport.Status.BUILDING)


class Incomplete(Exception):
    """The archive's parts changed while it was being sent."""


class NotOwner(Exception):
    """The person asking is no longer an owner or admin of the workspace."""


def _lifetime() -> timedelta:
    return timedelta(hours=settings.EXPORT_HOURS)


@contextmanager
def _snapshot() -> Iterator[None]:
    """A transaction that reads every table as it stood at one moment. Inside an
    outer transaction (as in most tests) it can only take part in that one."""
    outer = connection.in_atomic_block
    with transaction.atomic():
        if not outer:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        yield


def start(workspace: Workspace, user: User) -> WorkspaceExport | None:
    """Queue an export for this person, or hand back the one of theirs still being made.
    None when the workspace has just been deleted."""
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            return None
        # Two requests from one person at once queue one export: the second waits here
        # for the first to commit, then finds it. Checked again once held: another
        # owner or admin may have removed or demoted this one while the request waited.
        if not access.allows(access.held_role(user.pk, workspace), Action.MANAGE):
            raise NotOwner
        mine = WorkspaceExport.objects.in_workspace(workspace).filter(requested_by=user)
        running = mine.filter(status__in=MAKING).first()
        if running is not None:
            return running
        export = WorkspaceExport.objects.create(workspace=workspace, requested_by=user)
        jobs.enqueue(workspace, JOB_KIND, {"export_id": str(export.id)})
    return export


def run(job: Job) -> None:
    purge_expired(job.workspace)
    rows = WorkspaceExport.objects.in_workspace(job.workspace)
    export_id = job.payload.get("export_id")
    made = _build(job, rows, export_id)
    if made is not None:
        # A newer archive replaces this person's older ones, and only older ones: two
        # exports finishing close together must not each remove the other. Outside the
        # snapshot: the list page may have purged one meanwhile, and the snapshot would
        # take that as a conflict and fail the whole export. The export and its job are
        # already settled, so a failure here changes neither: housekeeping removes what
        # was left (see `_superseded`).
        try:
            replace_older(job.workspace_id, *made)
        except Exception:
            log.exception("Archives older than export %s were not removed; housekeeping will", export_id)


def replace_older(workspace_id, requested_by, created) -> int:
    """Delete this person's finished archives older than `created`. Safe to repeat, and
    safe to run late: it never reaches an archive made after the one that replaces them."""
    older = WorkspaceExport.objects.filter(
        workspace_id=workspace_id, requested_by_id=requested_by, created__lt=created
    ).exclude(status__in=MAKING)
    return _remove(workspace_id, older.values_list("id", flat=True))


def _build(job: Job, rows, export_id):
    """Make the archive and mark it ready. Once it is, who asked for it and when."""
    with tempfile.TemporaryFile() as tmp, _snapshot():
        if not hold_workspace(job.workspace_id):
            return None  # deleted while it waited
        # Holding the job's row is the lease. The stale-job sweep skips locked rows, so
        # however long the archive takes, no second worker is given this job while
        # this one is alive. If it dies, its connection and the lock go with it.
        mine = Job.objects.select_for_update().filter(
            id=job.id, workspace_id=job.workspace_id, attempts=job.attempts, status=Job.Status.RUNNING
        )
        if mine.values_list("id", flat=True).first() is None:
            return None  # this attempt was given up and handed on
        export = rows.select_for_update().filter(id=export_id, status__in=MAKING).first()
        if export is None:
            return None  # deleted, or made by an earlier attempt
        # The person who asked must still be allowed to: one demoted or removed since gets
        # no archive made, not just none they can download.
        workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
        if not access.can(export.requested_by_id, Action.MANAGE, workspace):
            # Failed the usual way, so the job and the export settle in one transaction.
            raise jobs.JobFailed(NO_LONGER)
        # Only now, with the job held: an attempt that lost it changes nothing.
        rows.filter(id=export.id).update(status=WorkspaceExport.Status.BUILDING, error="")
        made = timezone.now()
        name = archive.write(workspace, tmp, made)
        size = tmp.tell()
        tmp.seek(0)
        parts = ExportPart.objects.in_workspace(workspace)
        parts.filter(export_id=export.id).delete()
        number = 0
        while chunk := tmp.read(PART_SIZE):
            parts.create(workspace=workspace, export_id=export.id, number=number, data=chunk)
            number += 1
        now = timezone.now()
        rows.filter(id=export.id).update(
            status=WorkspaceExport.Status.READY,
            file_name=f"{name}.zip",
            size=size,
            finished=now,
            expires=now + _lifetime(),
        )
        # The job is done in the same transaction that makes the archive ready (decision
        # 0038, rule 5): a crash or a later error leaves both or neither.
        jobs.finish(job)
        return export.requested_by_id, export.created


def failed(job: Job) -> None:
    # A failure written for the person (`JobFailed`) is shown as it is; any other gets the
    # plain message.
    error = (job.result or {}).get("error") or FAILED
    WorkspaceExport.objects.in_workspace(job.workspace).filter(
        id=job.payload.get("export_id"), status__in=MAKING
    ).update(status=WorkspaceExport.Status.FAILED, error=error, finished=timezone.now())


def _expired(now) -> Q:
    return (
        Q(expires__lte=now)
        | Q(status=WorkspaceExport.Status.FAILED, created__lte=now - _lifetime())
        | _superseded()
    )


def _superseded() -> Q:
    """A finished archive with a newer ready one from the same person, which replaced it.
    Normally removed as the newer one finishes; this catches any that step missed."""
    newer = WorkspaceExport.objects.filter(
        workspace_id=OuterRef("workspace_id"),
        requested_by_id=OuterRef("requested_by_id"),
        status=WorkspaceExport.Status.READY,
        created__gt=OuterRef("created"),
    )
    return Q(Exists(newer)) & ~Q(status__in=MAKING)


def purge_expired(workspace: Workspace | None = None) -> int:
    """Delete archives past their time. With no workspace this is the worker's housekeeping:
    it finds which workspaces have any, by id alone, then clears each on its own."""
    now = timezone.now()
    if workspace is None:
        found = (
            WorkspaceExport.objects.filter(_expired(now))
            .values_list("workspace_id", flat=True)
            .order_by()
            .distinct()
        )
        return sum(_purge(workspace_id, now) for workspace_id in list(found))
    return _purge(workspace.id, now)


def _purge(workspace_id, now) -> int:
    rows = WorkspaceExport.objects.filter(workspace_id=workspace_id).filter(_expired(now))
    return _remove(workspace_id, rows.values_list("id", flat=True))


def _remove(workspace_id, export_ids) -> int:
    """Delete these archives of this workspace, each in its own transaction, by the rules
    of decision 0040: the workspace held first, then rows deleted by their own workspace
    id with no cascade. An archive that another workspace's rows point at is left alone."""
    removed = 0
    for export_id in list(export_ids):
        try:
            with transaction.atomic():
                if not hold_workspace(workspace_id):
                    return removed
                for model, column in ((ExportPart, "export_id"), (WorkspaceExport, "id")):
                    rows = model._base_manager.filter(workspace_id=workspace_id, **{column: export_id})
                    rows._raw_delete(rows.db)
                check_constraints()
        except Mixed:
            log.warning("Export %s is tied to another workspace's rows; it was not deleted", export_id)
            continue
        removed += 1
    return removed


def _downloadable(workspace: Workspace, user: User, export_id) -> WorkspaceExport | None:
    """The export, if it is this person's own, ready and not past its time, and they are
    an owner or admin now. Read in the download's own snapshot, so at that one moment the person
    was both an owner or admin and entitled to that archive."""
    if not access.can(user.pk, Action.MANAGE, workspace):
        return None
    return (
        WorkspaceExport.objects.in_workspace(workspace)
        .filter(
            id=export_id,
            requested_by=user,
            status=WorkspaceExport.Status.READY,
            expires__gt=timezone.now(),
        )
        .first()
    )


def download(workspace: Workspace, user: User, export_id) -> tuple[WorkspaceExport, Iterator[bytes]] | None:
    """The export and its bytes, or None if it is not this person's to download.

    The export is found inside the snapshot its bytes are read from, so nothing can
    replace or purge it between the check and the first byte: a download that is
    allowed is sent whole. The snapshot stays open until the bytes are all sent.
    """
    chunks = _send(workspace, user, export_id)
    export = next(chunks)
    if not isinstance(export, WorkspaceExport):
        chunks.close()
        return None
    return export, cast(Iterator[bytes], chunks)


def _send(workspace: Workspace, user: User, export_id) -> Iterator[WorkspaceExport | bytes | None]:
    with _snapshot():
        export = _downloadable(workspace, user, export_id)
        yield export
        if export is None:
            return
        parts = ExportPart.objects.in_workspace(workspace).filter(export_id=export.id)
        sent = 0
        for number, part_id in enumerate(parts.order_by("number").values_list("id", flat=True)):
            data = parts.filter(id=part_id, number=number).values_list("data", flat=True).first()
            if data is None:
                raise Incomplete(f"Part {number} of export {export.id} is missing")
            sent += len(data)
            yield bytes(data)
        if sent != export.size:
            raise Incomplete(f"Export {export.id} has {sent} bytes, not {export.size}")
