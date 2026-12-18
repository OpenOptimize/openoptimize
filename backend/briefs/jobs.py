"""Background jobs kept in Postgres.

A worker claims the oldest queued row with SELECT ... FOR UPDATE SKIP LOCKED, so
any number of workers can run without handing out the same job twice
(see docs/decisions/0005).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import Workspace
from engine import build as engine_build
from engine import scorer

from . import signals
from .models import Brief, Draft, Job, WorkspaceQuerySet

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
# A brief takes a couple of minutes. A job still marked running after this was lost with its worker.
STALE_AFTER = timedelta(minutes=15)
# The fewest pages a brief can be built from.
MIN_PAGES = 3
# What a rebuild can change, and so what a failed one puts back.
REBUILD_SETTINGS = ("pages", "terms_added", "terms_off")


def enqueue(workspace: Workspace, kind: str, payload: dict) -> Job:
    return Job.objects.create(workspace=workspace, kind=kind, payload=payload)


def claim() -> Job | None:
    """Take the next job. The queue is shared by every workspace, so this is not workspace-scoped."""
    with transaction.atomic():
        job = (
            # The workspace is read now, so a job whose workspace is deleted while it runs
            # still knows which workspace to look in, and finds nothing there.
            Job.objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("workspace")
            .filter(status=Job.Status.QUEUED, run_after__lte=timezone.now())
            .order_by("created")
            .first()
        )
        if job is None:
            return None
        job.status = Job.Status.RUNNING
        job.locked = timezone.now()
        job.attempts += 1
        job.save(update_fields=["status", "locked", "attempts"])
        return job


def requeue_stale() -> int:
    """Put back jobs whose worker died, or fail them once they are out of attempts."""
    moved = 0
    with transaction.atomic():
        stale = Job.objects.select_for_update(skip_locked=True).filter(
            status=Job.Status.RUNNING, locked__lt=timezone.now() - STALE_AFTER
        )
        for job in stale:
            if job.attempts < MAX_ATTEMPTS:
                job.status = Job.Status.QUEUED
                job.save(update_fields=["status"])
            else:
                _fail(job, "The job stopped before it finished")
            moved += 1
    return moved


class Gone(Exception):
    """What a job was working on has been deleted, so the rest of its work is pointless."""


def _attempt(job: Job):
    """This job's row while this attempt still owns it: running, in its own workspace,
    and not handed to another worker since. An attempt that lost the job changes nothing."""
    return Job.objects.filter(
        id=job.id, workspace_id=job.workspace_id, attempts=job.attempts, status=Job.Status.RUNNING
    )


def run(job: Job) -> None:
    handler = HANDLERS.get(job.kind)
    try:
        if handler is None:
            raise ValueError(f"No handler for job kind {job.kind!r}")
        handler(job)
    except Gone:
        pass
    except Exception as e:
        log.exception("Job %s (%s) failed", job.id, job.kind)
        _fail(job, f"{type(e).__name__}")
        return
    # An update, not a save: the job's workspace may have been deleted while it ran.
    if not _attempt(job).update(status=Job.Status.DONE, finished=timezone.now()):
        return
    job.status = Job.Status.DONE
    _settled(job)


def run_next() -> bool:
    job = claim()
    if job is None:
        return False
    run(job)
    return True


@transaction.atomic
def _fail(job: Job, message: str) -> None:
    if not _attempt(job).update(status=Job.Status.FAILED, error=message[:500], finished=timezone.now()):
        return
    job.status = Job.Status.FAILED
    job.error = message[:500]
    handler = FAILURE_HANDLERS.get(job.kind)
    if handler is not None:
        handler(job)
    if job.kind in ("build_brief", "find_pages"):
        waiting = Brief.objects.in_workspace(job.workspace).filter(
            id=job.payload.get("brief_id"), status__in=[Brief.Status.QUEUED, Brief.Status.BUILDING]
        )
        _keep_or_fail(waiting, job, "Something went wrong building this brief. Try again.")
    _settled(job)


def _settled(job: Job) -> None:
    """Tell listeners, such as webhooks, how a brief stands now that its job is over."""
    if job.kind not in ("build_brief", "find_pages"):
        return
    brief = Brief.objects.in_workspace(job.workspace).filter(id=job.payload.get("brief_id")).first()
    if brief is None:
        return
    # A listener that breaks must not undo or fail the build it is told about.
    for receiver, outcome in signals.brief_settled.send_robust(sender=Brief, brief=brief):
        if isinstance(outcome, Exception):
            log.error("Listener %r failed for brief %s", receiver, brief.id, exc_info=outcome)


def _keep_or_fail(briefs: WorkspaceQuerySet, job: Job, error: str) -> None:
    """A brief that was being rebuilt keeps the brief it had; a first build fails."""
    # `previous` holds the settings the rebuild changed, as they were before it.
    previous = {k: v for k, v in job.payload.get("previous", {}).items() if k in REBUILD_SETTINGS}
    briefs.filter(data__isnull=False).update(
        status=Brief.Status.READY, error=error[:500], progress="", **previous
    )
    briefs.filter(data__isnull=True).update(status=Brief.Status.FAILED, error=error[:500], progress="")


def rescore(brief: Brief) -> None:
    """Score the stored draft against the brief as it now is, so lists show a score that matches it."""
    draft = Draft.objects.in_workspace(brief.workspace).filter(brief=brief).first()
    if draft is None or not brief.data:
        return
    try:
        result = scorer.score_doc(brief.data, draft.doc, draft.seo_title, draft.description)
    except scorer.ScorerError:
        return  # The score stays as it was and is refreshed on the next save.
    # Only the score fields: the draft itself may have been saved since it was read.
    Draft.objects.in_workspace(brief.workspace).filter(id=draft.id).update(
        score=result["score"], words=result["words"], scorer=result["scorer"]
    )


def kind_for(brief: Brief) -> str:
    """The job a brief needs next: the search on its own while pages are still to be picked."""
    return "find_pages" if brief.choose_pages and not brief.pages else "build_brief"


def _still_wanted(rows):
    """A check the builder runs before each search and paid page read. The brief, or
    its whole workspace, may have been deleted: then stop, rather than pay for nothing."""

    def check() -> None:
        if not rows.exists():
            raise Gone

    return check


def find_pages(job: Job) -> None:
    """Run the search and stop, so the person can pick which results the brief reads."""
    mine = Brief.objects.in_workspace(job.workspace).filter(id=job.payload["brief_id"])
    brief = mine.first()
    if brief is None:
        return  # deleted while it waited
    if not mine.update(status=Brief.Status.BUILDING, progress="Searching", error=""):
        return  # deleted since it was read
    try:
        found = engine_build.find_pages(
            brief.keyword,
            brief.country,
            brief.language,
            brief.device,
            also=brief.also,
            still_wanted=_still_wanted(mine),
        )
    except engine_build.BuildError as e:
        mine.update(status=Brief.Status.FAILED, error=str(e)[:500], progress="")
        return
    if sum(1 for f in found if f["choosable"]) < MIN_PAGES:
        mine.update(
            status=Brief.Status.FAILED,
            error=f"The search found too few pages. A brief needs at least {MIN_PAGES}.",
            progress="",
        )
        return
    mine.update(status=Brief.Status.CHOOSING, found=found, progress="", updated=timezone.now())


def build_brief(job: Job) -> None:
    brief = (
        Brief.objects.in_workspace(job.workspace)
        .select_related("workspace")
        .filter(id=job.payload["brief_id"])
        .first()
    )
    if brief is None:
        return  # deleted while it waited

    def progress(message: str) -> None:
        if not Brief.objects.in_workspace(job.workspace).filter(id=brief.id).update(progress=message[:200]):
            # The brief, or its whole workspace, was deleted. Stop before the next
            # search or page fetch, which would cost money for nothing.
            raise Gone
        # A brief with many keywords can take longer than STALE_AFTER. Each step
        # shows the job is alive, so it is not handed to a second worker.
        Job.objects.in_workspace(job.workspace).filter(id=job.id).update(locked=timezone.now())

    if (
        not Brief.objects.in_workspace(job.workspace)
        .filter(id=brief.id)
        .update(status=Brief.Status.BUILDING, progress="Starting", error="")
    ):
        return  # deleted since it was read
    try:
        data = engine_build.build(
            brief.keyword,
            brief.country,
            brief.language,
            brief.device,
            weights=brief.workspace.score_weights(),
            progress=progress,
            only=brief.pages or None,
            also=brief.also,
            add=brief.terms_added,
            off=brief.terms_off,
            still_wanted=_still_wanted(Brief.objects.in_workspace(job.workspace).filter(id=brief.id)),
        )
    except engine_build.BuildError as e:
        # The builder's own messages are written for the person reading them.
        _keep_or_fail(Brief.objects.in_workspace(job.workspace).filter(id=brief.id), job, str(e))
        return
    saved = (
        Brief.objects.in_workspace(job.workspace)
        .filter(id=brief.id)
        .update(
            status=Brief.Status.READY,
            data=data,
            builder=data.get("builder", ""),
            progress="",
            updated=timezone.now(),
        )
    )
    if saved and brief.data:
        brief.data = data
        rescore(brief)


HANDLERS: dict[str, Callable[[Job], None]] = {"build_brief": build_brief, "find_pages": find_pages}
# Tidying the worker does every few minutes, such as deleting expired exports.
HOUSEKEEPING: list[Callable[[], object]] = []
HOUSEKEEPING_EVERY = timedelta(minutes=5)
FAILURE_HANDLERS: dict[str, Callable[[Job], None]] = {}
