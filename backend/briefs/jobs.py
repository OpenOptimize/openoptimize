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
            Job.objects.select_for_update(skip_locked=True)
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


def run(job: Job) -> None:
    handler = HANDLERS.get(job.kind)
    try:
        if handler is None:
            raise ValueError(f"No handler for job kind {job.kind!r}")
        handler(job)
    except Exception as e:
        log.exception("Job %s (%s) failed", job.id, job.kind)
        _fail(job, f"{type(e).__name__}")
        return
    # Only the attempt that still owns the job marks it done; a superseded one changes nothing.
    if _owned(job).update(status=Job.Status.DONE, finished=timezone.now()):
        job.status = Job.Status.DONE
        _settled(job)


def _owned(job: Job):
    """The job's row, if this attempt still owns it.

    A worker that stalled past STALE_AFTER has its job put back and run again. Its attempt
    number then no longer matches, so whatever it finishes later is dropped.
    """
    return Job.objects.in_workspace(job.workspace).filter(
        id=job.id, status=Job.Status.RUNNING, attempts=job.attempts
    )


def run_next() -> bool:
    job = claim()
    if job is None:
        return False
    run(job)
    return True


@transaction.atomic
def _fail(job: Job, message: str) -> None:
    # The job before the brief, as in publication and stale recovery.
    if not _owned(job).select_for_update().exists():
        return
    job.status = Job.Status.FAILED
    job.error = message[:500]
    job.finished = timezone.now()
    job.save(update_fields=["status", "error", "finished"])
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
    # The draft in the same query, so a listener never pairs this brief with a later build's score.
    brief = (
        Brief.objects.in_workspace(job.workspace)
        .select_related("draft")
        .filter(id=job.payload.get("brief_id"))
        .first()
    )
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
    """Score the stored draft against the brief as it now is, so lists show a score that matches it.

    Locks the brief and then its draft, the order a draft save takes, and scores the rows as
    they are under the locks. A save cannot then land a score made against another version of
    the brief, and the score always belongs to the draft revision it is stored on.
    """
    with transaction.atomic():
        current = Brief.objects.in_workspace(brief.workspace).select_for_update().filter(id=brief.id).first()
        if current is None or not current.data:
            return
        draft = Draft.objects.in_workspace(brief.workspace).select_for_update().filter(brief=current).first()
        if draft is None:
            return
        try:
            result = scorer.score_doc(current.data, draft.doc, draft.seo_title, draft.description)
        except scorer.ScorerError:
            # The old score was made against the brief as it was, perhaps with other weights.
            # No score is better than one that does not match; the next save scores it again.
            draft.score, draft.scorer = None, ""
        else:
            draft.score, draft.words, draft.scorer = result["score"], result["words"], result["scorer"]
        # Only the score fields, so the draft's last-changed time stays the writer's.
        draft.save(update_fields=["score", "words", "scorer"])


def kind_for(brief: Brief) -> str:
    """The job a brief needs next: the search on its own while pages are still to be picked."""
    return "find_pages" if brief.choose_pages and not brief.pages else "build_brief"


def find_pages(job: Job) -> None:
    """Run the search and stop, so the person can pick which results the brief reads."""
    mine = Brief.objects.in_workspace(job.workspace).filter(id=job.payload["brief_id"])
    brief = mine.first()
    if brief is None:
        return  # deleted while it waited
    mine.update(status=Brief.Status.BUILDING, progress="Searching", error="")
    try:
        found = engine_build.find_pages(
            brief.keyword, brief.country, brief.language, brief.device, also=brief.also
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
        # A brief with many keywords can take longer than STALE_AFTER. Each step
        # shows the job is alive, so it is not handed to a second worker.
        if _owned(job).update(locked=timezone.now()):
            Brief.objects.in_workspace(job.workspace).filter(id=brief.id).update(progress=message[:200])

    Brief.objects.in_workspace(job.workspace).filter(id=brief.id).update(
        status=Brief.Status.BUILDING, progress="Starting", error=""
    )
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
        )
    except engine_build.BuildError as e:
        with transaction.atomic():
            if _owned(job).select_for_update().exists():
                # The builder's own messages are written for the person reading them.
                _keep_or_fail(Brief.objects.in_workspace(job.workspace).filter(id=brief.id), job, str(e))
        return
    # One transaction, so nobody reads the new brief beside the old brief's score.
    with transaction.atomic():
        # The job, then the brief, then the draft (in `rescore`): the order stale recovery and
        # a draft save take. A superseded attempt publishes nothing: the attempt that replaced
        # it was built from the workspace as it is now.
        if not _owned(job).select_for_update().exists():
            return
        current = Brief.objects.in_workspace(job.workspace).select_for_update().filter(id=brief.id).first()
        if current is None:
            return  # deleted while it was built
        Brief.objects.in_workspace(job.workspace).filter(id=brief.id).update(
            status=Brief.Status.READY,
            data=data,
            builder=data.get("builder", ""),
            progress="",
            updated=timezone.now(),
        )
        # The brief as it was under the lock, not as this worker first read it.
        if current.data:
            rescore(brief)


HANDLERS: dict[str, Callable[[Job], None]] = {"build_brief": build_brief, "find_pages": find_pages}
FAILURE_HANDLERS: dict[str, Callable[[Job], None]] = {}
