"""Background jobs kept in Postgres.

A worker claims the oldest queued row with SELECT ... FOR UPDATE SKIP LOCKED, so
any number of workers can run without handing out the same job twice
(see docs/decisions/0005).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from functools import cache

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import User, Workspace, hold_workspace, workspace_for
from engine import build as engine_build
from engine import scorer
from engine.extract import extract_draft_html
from engine.fetch import fetch

from . import signals
from .models import Brief, Draft, Job, WorkspaceQuerySet

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
# A brief takes a couple of minutes. A job still marked running after this was lost with its worker.
STALE_AFTER = timedelta(minutes=15)
# An import is done in well under a minute: its reads have 20 seconds between them.
IMPORT_STALE_AFTER = timedelta(minutes=2)
# Jobs someone is waiting on in the editor. The worker keeps threads for these alone,
# so they never wait behind a brief build (decision 0037).
QUICK_KINDS = ("import_page",)
# A finished import's page is only needed while the editor collects it.
KEEP_IMPORTS = timedelta(days=1)
# The fewest pages a brief can be built from.
MIN_PAGES = 3
# What a rebuild can change, and so what a failed one puts back.
REBUILD_SETTINGS = ("pages", "terms_added", "terms_off")


class JobFailed(Exception):
    """A failure whose message is written for the person who started the job."""


class LeaseLost(Exception):
    """The job is no longer this attempt's: it was put back, failed or claimed again.

    The attempt stops without writing anything more.
    """


def enqueue(workspace: Workspace, kind: str, payload: dict) -> Job:
    return Job.objects.create(workspace=workspace, kind=kind, payload=payload)


def claim(kinds: tuple[str, ...] | None = None) -> Job | None:
    """Take the next job, of the given kinds if any. The queue is shared by every
    workspace, so this is not workspace-scoped."""
    with transaction.atomic():
        queued = (
            # The workspace is read now, so a job whose workspace is deleted while it runs
            # still knows which workspace to look in, and finds nothing there.
            Job.objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("workspace")
            .filter(status=Job.Status.QUEUED, run_after__lte=timezone.now())
        )
        if kinds is not None:
            queued = queued.filter(kind__in=kinds)
        job = queued.order_by("created").first()
        if job is None:
            return None
        job.status = Job.Status.RUNNING
        job.locked = timezone.now()
        job.attempts += 1
        job.save(update_fields=["status", "locked", "attempts"])
        return job


def requeue_stale(kinds: tuple[str, ...] | None = None) -> int:
    """Put back jobs whose worker died, or fail them once they are out of attempts."""
    moved = 0
    now = timezone.now()
    stale = Job.objects.filter(
        Q(locked__lt=now - STALE_AFTER) | Q(kind__in=QUICK_KINDS, locked__lt=now - IMPORT_STALE_AFTER),
        status=Job.Status.RUNNING,
    )
    if kinds is not None:
        stale = stale.filter(kind__in=kinds)
    # Found without locks, then each taken in its own transaction, workspace first (rule
    # 1 of decision 0040): a job's row locked before its workspace could deadlock a delete.
    for job_id, workspace_id in list(stale.values_list("id", "workspace_id")):
        with transaction.atomic():
            if not hold_workspace(workspace_id):
                continue
            job = (
                stale.select_for_update(skip_locked=True)
                .select_related("workspace")
                .filter(id=job_id)
                .first()
            )
            if job is None:
                continue  # taken, finished or put back meanwhile
            if job.attempts < MAX_ATTEMPTS:
                job.status = Job.Status.QUEUED
                job.save(update_fields=["status"])
            else:
                _fail(job, "The job stopped before it finished")
            moved += 1
    return moved


class Gone(Exception):
    """What a job was working on has been deleted, so the rest of its work is pointless."""


def run(job: Job) -> None:
    handler = HANDLERS.get(job.kind)
    try:
        if handler is None:
            raise ValueError(f"No handler for job kind {job.kind!r}")
        handler(job)
    except Gone:
        pass
    except LeaseLost:
        log.warning("Job %s (%s) attempt %s was replaced; it stops", job.id, job.kind, job.attempts)
        return
    except JobFailed as e:
        _fail(job, str(e), shown=True)
        return
    except Exception as e:
        log.exception("Job %s (%s) failed", job.id, job.kind)
        _fail(job, f"{type(e).__name__}")
        return
    try:
        with leased(job):
            job.status = Job.Status.DONE
            job.finished = timezone.now()
            _current(job).update(status=job.status, finished=job.finished)
    except LeaseLost:
        return
    _settled(job)


def _current(job: Job) -> WorkspaceQuerySet:
    """The job's row while this attempt still holds it: running, and not claimed again since."""
    return Job.objects.in_workspace(job.workspace).filter(
        id=job.id, attempts=job.attempts, status=Job.Status.RUNNING
    )


@contextmanager
def leased(job: Job) -> Iterator[None]:
    """Write as this attempt, only while it still holds the job.

    An attempt that stalled past the stale limit may wake after the job was put
    back, failed or claimed again. The job's row stays locked until the writes
    are done, so it cannot be taken in between.
    """
    with transaction.atomic():
        # The workspace before the job's row (decision 0040, rule 1). A workspace deleted
        # meanwhile took the job with it.
        if not hold_workspace(job.workspace_id) or not _current(job).select_for_update().exists():
            raise LeaseLost
        yield


def run_next(kinds: tuple[str, ...] | None = None) -> bool:
    job = claim(kinds)
    if job is None:
        return False
    run(job)
    return True


def _fail(job: Job, message: str, *, shown: bool = False) -> None:
    try:
        with leased(job):
            job.status = Job.Status.FAILED
            job.error = message[:500]
            job.finished = timezone.now()
            job.progress = ""
            # Only a message written for the person is shown to them.
            job.result = {"error": job.error} if shown else None
            fields = ("status", "error", "finished", "progress", "result")
            _current(job).update(**{field: getattr(job, field) for field in fields})
            handler = FAILURE_HANDLERS.get(job.kind)
            if handler is not None:
                handler(job)
            if job.kind in ("build_brief", "find_pages"):
                waiting = Brief.objects.in_workspace(job.workspace).filter(
                    id=job.payload.get("brief_id"), status__in=[Brief.Status.QUEUED, Brief.Status.BUILDING]
                )
                _keep_or_fail(waiting, job, "Something went wrong building this brief. Try again.")
    except LeaseLost:
        return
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

    home = threading.get_ident()

    def check() -> None:
        try:
            if not rows.exists():
                raise Gone
        finally:
            # A search runs on a thread of its own, which opens its own connection.
            if threading.get_ident() != home:
                connection.close()

    return check


def find_pages(job: Job) -> None:
    """Run the search and stop, so the person can pick which results the brief reads."""
    mine = Brief.objects.in_workspace(job.workspace).filter(id=job.payload["brief_id"])
    brief = mine.first()
    if brief is None:
        return  # deleted while it waited
    # Every write checks first that no newer attempt has taken the job.
    with leased(job):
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
        with leased(job):
            mine.update(status=Brief.Status.FAILED, error=str(e)[:500], progress="")
        return
    if sum(1 for f in found if f["choosable"]) < MIN_PAGES:
        with leased(job):
            mine.update(
                status=Brief.Status.FAILED,
                error=f"The search found too few pages. A brief needs at least {MIN_PAGES}.",
                progress="",
            )
        return
    with leased(job):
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
        # Every write checks first that no newer attempt has taken the job.
        with leased(job):
            if (
                not Brief.objects.in_workspace(job.workspace)
                .filter(id=brief.id)
                .update(progress=message[:200])
            ):
                # The brief, or its whole workspace, was deleted. Stop before the next
                # search or page fetch, which would cost money for nothing.
                raise Gone
            # A brief with many keywords can take longer than STALE_AFTER. Each step
            # shows this attempt is alive, so it is not handed to a second worker.
            _current(job).update(locked=timezone.now())

    with leased(job):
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
        with leased(job):
            _keep_or_fail(Brief.objects.in_workspace(job.workspace).filter(id=brief.id), job, str(e))
        return
    with leased(job):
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


NOT_EMPTY = "Open a ready brief with an empty draft to import a page."
NO_ACCESS = "You no longer have access to this brief."
UNREADABLE = "We couldn’t read that page. Check that it’s public and try again."
TOO_LONG = "That page is too long to import."


def importable(brief: Brief) -> bool:
    """A ready brief whose draft has nothing in it yet (decision 0034)."""
    nodes = brief.draft.doc.get("content", [])
    return (
        brief.status == Brief.Status.READY
        and isinstance(nodes, list)
        and all(
            isinstance(node, dict)
            and node.get("type") in ("heading", "paragraph")
            and not node.get("content")
            for node in nodes
        )
    )


def enqueue_import(brief: Brief, url: str, user: User) -> Job:
    # The page each import made is only kept until the editor has had time to collect it.
    # A newer import of the same brief, from another tab, leaves an uncollected one alone.
    Job.objects.in_workspace(brief.workspace).filter(
        kind="import_page",
        status__in=[Job.Status.DONE, Job.Status.FAILED],
        finished__lt=timezone.now() - KEEP_IMPORTS,
    ).delete()
    return enqueue(
        brief.workspace,
        "import_page",
        {"brief_id": str(brief.id), "url": url, "user_id": str(user.pk)},
    )


def _still_allowed(job: Job) -> bool:
    """Whether the person who asked for the import may still work in the job's workspace."""
    user = User.objects.filter(pk=job.payload.get("user_id"), is_active=True).first()
    return user is not None and workspace_for(user) == job.workspace


def import_page(job: Job) -> None:
    """Read a published page and keep its main content for the editor to collect."""

    def progress(message: str) -> None:
        with leased(job):
            _current(job).update(progress=message, locked=timezone.now())

    # Membership may have ended while the job waited; it must not spend on their behalf.
    if not _still_allowed(job):
        raise JobFailed(NO_ACCESS)
    # The brief may have been deleted, filled in or rebuilt while the job waited.
    brief = (
        Brief.objects.in_workspace(job.workspace)
        .select_related("draft")
        .filter(id=job.payload["brief_id"])
        .first()
    )
    if brief is None or not importable(brief):
        raise JobFailed(NOT_EMPTY)
    progress("Reading the page")
    # Keep the extract used to judge the plain fetch so the editor gets that same content.
    extract = cache(extract_draft_html)
    source = fetch(
        job.payload["url"],
        usable=lambda html, url: bool(extract(html, url)),
        for_import=True,
    )
    progress("Taking out the main content")
    html = extract(source.html, source.final_url or source.url) if source.html else None
    if not html:
        raise JobFailed(UNREADABLE)
    if len(html.encode("utf-8")) > settings.MAX_DRAFT_BYTES:
        raise JobFailed(TOO_LONG)
    with leased(job):
        _current(job).update(result={"html": html}, progress="")


HANDLERS: dict[str, Callable[[Job], None]] = {
    "build_brief": build_brief,
    "find_pages": find_pages,
    "import_page": import_page,
}
# Tidying the worker does every few minutes, such as deleting expired exports.
HOUSEKEEPING: list[Callable[[], object]] = []
HOUSEKEEPING_EVERY = timedelta(minutes=5)
FAILURE_HANDLERS: dict[str, Callable[[Job], None]] = {}
