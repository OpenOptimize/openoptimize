"""Workspace exports as background jobs on the Postgres queue. See docs/decisions/0040."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import User, Workspace
from briefs import jobs
from briefs.models import Job

from . import archive
from .models import ExportPart, WorkspaceExport

JOB_KIND = "export_workspace"
# Each part is one row. Small enough to hold in memory while it is written or sent.
PART_SIZE = 8 * 1024 * 1024
FAILED = "The export could not be made. Try again."


def _lifetime() -> timedelta:
    return timedelta(hours=settings.EXPORT_HOURS)


def start(workspace: Workspace, user: User) -> WorkspaceExport:
    """Queue an export for this person, or hand back the one of theirs still being made."""
    with transaction.atomic():
        mine = WorkspaceExport.objects.in_workspace(workspace).select_for_update().filter(requested_by=user)
        running = mine.filter(
            status__in=[WorkspaceExport.Status.QUEUED, WorkspaceExport.Status.BUILDING]
        ).first()
        if running is not None:
            return running
        export = WorkspaceExport.objects.create(workspace=workspace, requested_by=user)
        jobs.enqueue(workspace, JOB_KIND, {"export_id": str(export.id)})
    return export


def run(job: Job) -> None:
    purge_expired()
    rows = WorkspaceExport.objects.in_workspace(job.workspace)
    export = rows.filter(id=job.payload.get("export_id")).first()
    if export is None or export.status == WorkspaceExport.Status.READY:
        return  # deleted while it waited, or a second run of a job that finished
    rows.filter(id=export.id).update(status=WorkspaceExport.Status.BUILDING, error="")
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
    made = timezone.now()
    with tempfile.TemporaryFile() as tmp:
        name = archive.write(workspace, tmp, made)
        size = tmp.tell()
        tmp.seek(0)
        with transaction.atomic():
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
            # A newer archive replaces this person's older one: there is no reason to keep two copies.
            rows.filter(requested_by_id=export.requested_by_id).exclude(id=export.id).filter(
                status__in=[WorkspaceExport.Status.READY, WorkspaceExport.Status.FAILED]
            ).delete()


def failed(job: Job) -> None:
    WorkspaceExport.objects.in_workspace(job.workspace).filter(
        id=job.payload.get("export_id"),
        status__in=[WorkspaceExport.Status.QUEUED, WorkspaceExport.Status.BUILDING],
    ).update(status=WorkspaceExport.Status.FAILED, error=FAILED, finished=timezone.now())


def _expired(now) -> Q:
    return Q(expires__lte=now) | Q(status=WorkspaceExport.Status.FAILED, created__lte=now - _lifetime())


def purge_expired(workspace: Workspace | None = None) -> int:
    """Delete archives past their time. With no workspace this is the worker's housekeeping,
    like claiming jobs, and covers every workspace."""
    rows = (
        WorkspaceExport.objects.all()
        if workspace is None
        else WorkspaceExport.objects.in_workspace(workspace)
    )
    deleted, _ = rows.filter(_expired(timezone.now())).only("id").delete()
    return deleted


def downloadable(workspace: Workspace, user: User, export_id) -> WorkspaceExport | None:
    """The export, if it is this person's own, ready and not past its time."""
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


def stream(export: WorkspaceExport) -> Iterator[bytes]:
    """The archive's bytes, one part at a time."""
    parts = ExportPart.objects.in_workspace(export.workspace).filter(export_id=export.id)
    for part_id in parts.order_by("number").values_list("id", flat=True):
        data = parts.filter(id=part_id).values_list("data", flat=True).first()
        if data is not None:
            yield bytes(data)
