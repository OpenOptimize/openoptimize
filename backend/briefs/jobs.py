"""Background jobs kept in Postgres.

A worker claims the oldest queued row with SELECT ... FOR UPDATE SKIP LOCKED, so
any number of workers can run without handing out the same job twice
(see docs/decisions/0005).
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import cache

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from engine import ai_check, scorer
from engine import build as engine_build
from engine.extract import extract_draft_html, page_fields
from engine.fetch import fetch, page_key
from engine.targets import set_targets, targets_of

from . import aicheck, signals
from .models import IMPORTED_FROM_MAX, Brief, Draft, Job, WorkspaceQuerySet

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
# A brief takes a couple of minutes. A job still marked running after this was lost with its worker.
STALE_AFTER = timedelta(minutes=15)
# An import is done in well under a minute: its reads have 20 seconds between them.
IMPORT_STALE_AFTER = timedelta(minutes=2)
# Jobs someone is waiting on in the editor. The worker keeps threads for these alone,
# so they never wait behind a brief build (decision 0037).
QUICK_KINDS = ("import_page",)
# Checks for the AI search score. Someone is waiting on these too, but one that also checks the ranking
# pages can take minutes when the model is slow, and an import should not wait for that.
CHECK_KINDS = ("check_draft",)
# Sends to a website. Threads of their own: a slow site can hold one for minutes, and neither an
# import nor a brief build should wait for that.
SEND_KINDS = ("publish",)
# Looking up the icons of websites. A thread of its own: a brief that has just opened shows them within
# seconds, and a slow answer holds up nothing else.
ICON_KINDS = ("site_icons",)
# Looking for alerts once a site's data has come in (decision 0210), and telling people of them (0214, 0215).
# They only read figures, but a big site has a lot of those: with a thread of their own neither a brief nor
# the next import waits.
ALERT_KINDS = ("check_alerts", "tell_alerts", "tell_digest")
# Sending to webhooks. Someone else's server answers these, as slowly as it likes, and one workspace can
# have many: with a thread of their own a brief build never waits for them.
HOOK_KINDS = ("deliver_webhook",)
# Jobs that can run for an hour, reading a whole site. The worker keeps a thread for these
# alone, so a brief build never waits behind one (issue #259).
LONG_KINDS = (
    "index_site",
    "reread_site",
    "check_links",
    "import_search_console",
    "check_search_console",
    "refresh_provisional_search_days",
    "remove_search_console",
    "join_search_console",
    "import_analytics",
    "check_analytics",
    "remove_analytics",
    "import_bing",
)
# Scoring a site's pages builds a brief for each keyword, so many can take hours. A thread of its
# own, so neither a brief someone is waiting on nor a site read waits behind it.
SCORE_KINDS = ("score_pages",)
# Counting what crawlers asked for, a few times a minute for a site that sends it. A thread of its
# own, so it waits for nothing and nothing waits for it (docs/decisions/0185).
CRAWLER_KINDS = ("count_crawler_requests", "remove_crawler_log")
# Asking Google about each of a site's pages takes a second or two a page, thousands a day.
INSPECT_KINDS = ("check_google_index", "check_google_index_now", "read_google_sitemaps")
# Core Web Vitals wait most of the time, as Google allows so many requests a minute. A site with
# thousands of pages takes hours, and nothing else should wait behind it.
VITALS_KINDS = ("read_web_vitals",)
# Adding up every site's days for All sites (docs/decisions/0220). Seconds for most sites, and a minute or
# more for a huge one the first time, so on a thread of its own.
COUNT_KINDS = ("count_sites",)
# A finished import's page is only needed while the editor collects it.
KEEP_IMPORTS = timedelta(days=1)
# A job out of attempts whose failure cannot be written whole is tried again by every recovery
# pass. Once the first of those passes is this long ago, its failure is written without telling
# listeners, so the brief does not stay building and hold a build slot for good (decision 0038).
GIVE_UP_AFTER = timedelta(days=1)
# The fewest pages a brief can be built from.
MIN_PAGES = 3
# The longest keyword a brief takes, so a related search longer than this is not offered.
KEYWORD_MAX = 120
# What a rebuild can change, and so what a failed one puts back.
REBUILD_SETTINGS = ("pages", "pages_added", "terms_added", "terms_off")


class JobFailed(Exception):
    """A failure whose message is written for the person who started the job."""


class LeaseLost(Exception):
    """The job is no longer this attempt's: it was put back, failed or claimed again.

    The attempt stops without writing anything more.
    """


def enqueue(workspace: Workspace, kind: str, payload: dict) -> Job:
    return Job.objects.create(workspace=workspace, kind=kind, payload=payload)


def claim(kinds: tuple[str, ...] | None = None, skip: tuple[str, ...] = ()) -> Job | None:
    """Take the next job, of the given kinds if any, and of none of the kinds to `skip`. The
    queue is shared by every workspace, so this is not workspace-scoped."""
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
        if skip:
            queued = queued.exclude(kind__in=skip)
        # Briefs asked for many at once wait for those asked for on their own.
        job = queued.order_by(F("payload__batch").asc(nulls_first=True), "created").first()
        if job is None:
            return None
        job.status = Job.Status.RUNNING
        job.locked = timezone.now()
        job.attempts += 1
        job.save(update_fields=["status", "locked", "attempts"])
        return job


def requeue_stale(kinds: tuple[str, ...] | None = None) -> int:
    """Put back jobs whose worker died, or fail them once they are out of attempts.

    Each job in its own transaction: one job's locks never meet another's (docs/decisions/0038).
    """
    moved = 0
    now = timezone.now()
    stale = Job.objects.filter(
        Q(locked__lt=now - STALE_AFTER)
        | Q(
            kind__in=QUICK_KINDS + CHECK_KINDS + SEND_KINDS + ICON_KINDS, locked__lt=now - IMPORT_STALE_AFTER
        ),
        status=Job.Status.RUNNING,
    )
    if kinds is not None:
        stale = stale.filter(kind__in=kinds)
    # Found without locks, then each taken in its own transaction, workspace first (rule
    # 1 of decision 0040): a job's row locked before its workspace could deadlock a delete.
    for job_id, workspace_id in list(stale.order_by("created").values_list("id", "workspace_id")):
        try:
            with transaction.atomic():
                if not hold_workspace(workspace_id):
                    continue
                job = (
                    # The job's row only, as `claim` does: the workspace is already held, and
                    # an export holding it while it writes must not hide this job.
                    stale.select_for_update(skip_locked=True, of=("self",))
                    .select_related("workspace")
                    .filter(id=job_id)
                    .first()
                )
                if job is None:
                    continue  # another worker is recovering it, or it finished meanwhile
                if job.attempts < MAX_ATTEMPTS:
                    job.status = Job.Status.QUEUED
                    job.save(update_fields=["status"])
                else:
                    _fail(job, "The job stopped before it finished")
            # Counted once it has committed, not before.
            moved += 1
        except Exception:
            # Its failure could not be written whole, so none of it was: the job stays stale and
            # the next pass tries again, unless it has been failing for too long. The other stale
            # jobs are still recovered.
            try:
                if _give_up(stale, job_id, workspace_id, now):
                    moved += 1
                    continue
            except Exception:
                log.exception("Could not give up on job %s", job_id)
            log.exception("Could not recover job %s; it is tried again on the next pass", job_id)
    return moved


def _give_up(stale: WorkspaceQuerySet, job_id, workspace_id, now) -> bool:
    """Fail a job out of attempts whose failure has not been written whole for GIVE_UP_AFTER.

    The first pass that cannot write it notes when, in the job's result, which nothing reads
    while it runs. A later pass past the limit writes the failure without its settlement.
    """
    with transaction.atomic():
        if not hold_workspace(workspace_id):
            return False
        job = (
            stale.select_for_update(skip_locked=True, of=("self",))
            .select_related("workspace")
            .filter(id=job_id, attempts__gte=MAX_ATTEMPTS)
            .first()
        )
        if job is None:
            return False
        since = (job.result or {}).get("unsettled_since") if isinstance(job.result, dict) else None
        if since is None:
            _current(job).update(result={"unsettled_since": now.isoformat()})
            return False
        if datetime.fromisoformat(since) > now - GIVE_UP_AFTER:
            return False
        _fail(job, "The job stopped before it finished", settle=False)
    log.error("Job %s (%s) failed without telling its listeners: they could not be told", job.id, job.kind)
    return True


class Gone(Exception):
    """What a job was working on has been deleted, so the rest of its work is pointless."""


def run(job: Job) -> None:
    from usage import record

    handler = HANDLERS.get(job.kind)
    try:
        if handler is None:
            raise ValueError(f"No handler for job kind {job.kind!r}")
        # Every paid call the job makes is recorded against it, whatever way it ends.
        with record.recording(job):
            handler(job)
    except Gone:
        pass
    except LeaseLost:
        log.warning("Job %s (%s) attempt %s was replaced; it stops", job.id, job.kind, job.attempts)
        return
    except JobFailed as e:
        _fail_or_leave(job, str(e), shown=True)
        return
    except Exception as e:
        log.exception("Job %s (%s) failed", job.id, job.kind)
        _fail_or_leave(job, f"{type(e).__name__}")
        return
    # A handler that writes an outcome finishes its job in the same transaction (`finish`).
    if job.status != Job.Status.DONE:
        try:
            with leased(job):
                finish(job)
        except LeaseLost:
            return


def finish(job: Job) -> None:
    """Mark the job done and tell listeners, inside `leased` and the transaction that wrote the
    job's outcome. A crash then leaves all of it or none: a job whose results are visible is
    never run again, and no outcome is left without its webhook deliveries."""
    job.status = Job.Status.DONE
    job.finished = timezone.now()
    _current(job).update(status=job.status, finished=job.finished)
    _settled(job)


def _current(job: Job) -> WorkspaceQuerySet:
    """The job's row while this attempt still holds it: running, and not claimed again since."""
    return Job.objects.in_workspace(job.workspace).filter(
        id=job.id, attempts=job.attempts, status=Job.Status.RUNNING
    )


def heartbeat(job: Job) -> None:
    """Show this attempt is still alive, so a job that runs longer than STALE_AFTER is not
    handed to a second worker. Raises `LeaseLost` once the attempt no longer holds it."""
    if not _current(job).update(locked=timezone.now()):
        raise LeaseLost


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


def run_next(kinds: tuple[str, ...] | None = None, skip: tuple[str, ...] = ()) -> bool:
    job = claim(kinds, skip)
    if job is None:
        return False
    run(job)
    return True


def _fail_or_leave(job: Job, message: str, *, shown: bool = False) -> None:
    """Fail the job, or, if its failure cannot be written whole, leave it running for recovery."""
    try:
        _fail(job, message, shown=shown)
    except Exception:
        log.exception("Job %s (%s) could not be marked failed; recovery tries again", job.id, job.kind)


def _fail(job: Job, message: str, *, shown: bool = False, settle: bool = True) -> None:
    try:
        with leased(job):
            job.status = Job.Status.FAILED
            job.error = message[:500]
            job.finished = timezone.now()
            job.progress = ""
            # Only a message written for the person is shown to them.
            # What the job had already saved still stands, so its reader is still told of it.
            had = {"checked": True} if isinstance(job.result, dict) and job.result.get("checked") else {}
            job.result = ({**had, "error": job.error} if shown else had) or None
            fields = ("status", "error", "finished", "progress", "result")
            _current(job).update(**{field: getattr(job, field) for field in fields})
            handler = FAILURE_HANDLERS.get(job.kind)
            tell = handler(job) if handler is not None else None
            if job.kind in ("build_brief", "find_pages"):
                waiting = Brief.objects.in_workspace(job.workspace).filter(
                    id=job.payload.get("brief_id"), status__in=[Brief.Status.QUEUED, Brief.Status.BUILDING]
                )
                # The brief is read by everyone in the workspace, not only the person who asked.
                if shown and message == NO_ACCESS:
                    error = REQUESTER_LEFT
                else:
                    error = "Something went wrong building this brief. Try again."
                _keep_or_fail(waiting, job, error)
            if settle:
                _settled(job)
                if tell is not None:
                    tell()
    except LeaseLost:
        return


def _settled(job: Job) -> None:
    """Tell listeners, such as webhooks, how a brief stands now that its job is over.

    Runs inside the transaction that finishes the job, holding the job and the brief, so the
    brief it reports is the one this job left. A listener's work is part of the outcome: if
    it fails, the whole transaction does, and nothing of the outcome is left without it.
    """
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
    # Not `send_robust`: a webhook delivery that failed to be queued would be lost for good.
    signals.brief_settled.send(sender=Brief, brief=brief)


def _keep_or_fail(briefs: WorkspaceQuerySet, job: Job, error: str) -> None:
    """A brief that was being rebuilt keeps the brief it had; a first build fails.

    One that was searching for more keywords goes back to choosing, with the pages, the selections
    and the keywords it had (decision 0101).
    """
    if _adds_keywords(job):
        briefs.update(
            status=Brief.Status.CHOOSING,
            also=job.payload["previous"]["also"],
            error=f"The extra search did not work, so no pages were added. {error}"[:500],
            progress="",
        )
        return
    # `previous` holds the settings the rebuild changed, as they were before it.
    previous = {k: v for k, v in job.payload.get("previous", {}).items() if k in REBUILD_SETTINGS}
    briefs.filter(data__isnull=False).update(
        status=Brief.Status.READY, error=error[:500], progress="", **previous
    )
    briefs.filter(data__isnull=True).update(status=Brief.Status.FAILED, error=error[:500], progress="")


def _choose_again(briefs: WorkspaceQuerySet, brief: Brief, error: engine_build.TooFewPages) -> None:
    """Back to choosing after a first build that could read too few of the pages picked: trying
    the same ones again would fail again (decision 0104). Each says why it could not be read."""
    found = [{**f, "note": error.unread.get(f["url"], f["note"])} for f in brief.found]
    briefs.update(
        status=Brief.Status.CHOOSING,
        found=found,
        pages=[],
        pages_added=[],
        error=str(error)[:500],
        progress="",
    )


def _adds_keywords(job: Job) -> bool:
    """Whether a page search is for keywords added while the pages were being chosen."""
    return job.kind == "find_pages" and "previous" in job.payload


def _with_results(before: list[dict], new: list[dict]) -> list[dict]:
    """The pages listed `before`, with those more searches found, and the choice written on each.

    A page listed before stays selected or not, as it was. A new one starts selected if a build
    would read it by default. An address a person added that a search now lists becomes that
    result, selected or not as it was.
    """
    same = {page_key(f["url"]): f["url"] for f in reversed(new) if f["choosable"]}
    added = [f for f in before if f.get("added")]
    chosen = {same[key]: f.get("ticked", True) for f in added if (key := page_key(f["url"])) in same}
    rows = [f for f in before if not f.get("added")]
    rows += [{**f, "ticked": chosen[f["url"]]} if f["url"] in chosen else f for f in new]
    rows += [f for f in added if page_key(f["url"]) not in same]
    return [{**f, "ticked": f["choosable"] and f.get("ticked", f["suggested"])} for f in rows]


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
        if draft is None or draft.revision == 0:
            return  # nobody has written in it: it stays unscored and "Not started"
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


def build_payload(
    brief: Brief, user_id: uuid.UUID, *, previous: dict | None = None, token_id: uuid.UUID | None = None
) -> dict:
    """What a build or page search job carries: its brief, and who asked for it.

    The person is the one signed in, or an API token's creator. The job asks again, when it
    runs, whether they still have access, so a job queued before they lost it spends nothing.
    A token is named too, so what it spends is shown against it (decision 0050).
    """
    payload: dict = {"brief_id": str(brief.id), "user_id": str(user_id)}
    if token_id is not None:
        payload["token_id"] = str(token_id)
    if previous is not None:
        payload["previous"] = previous
    return payload


def in_batches(workspace) -> list[str]:
    """The briefs still to be built of those asked for many at once."""
    waiting = Job.objects.in_workspace(workspace).filter(
        kind="build_brief", status__in=[Job.Status.QUEUED, Job.Status.RUNNING], payload__batch=True
    )
    return list(waiting.values_list("payload__brief_id", flat=True))


def _check_requester(job: Job) -> None:
    """Fail a build or page search whose requester has lost access, before it spends anything.

    Jobs queued before builds recorded who asked carry no one, and run as they always did.
    A plain read outside any transaction, so it takes no lock (decision 0040).
    """
    if "user_id" in job.payload and not _still_allowed(job):
        raise JobFailed(NO_ACCESS)


def kind_for(brief: Brief) -> str:
    """The job a brief needs next: the search on its own while pages are still to be picked."""
    return "find_pages" if brief.choose_pages and not brief.pages else "build_brief"


def _still_wanted(rows):
    """A check the builder runs before each search and paid page read. The brief, or
    its whole workspace, may have been deleted: then stop, rather than pay for nothing."""

    def check() -> None:
        if not rows.exists():
            raise Gone

    return on_own_connection(check)


def on_own_connection(check: Callable[[], None]) -> Callable[[], None]:
    """`check`, for the builder to call from any of its threads: a search runs on a thread of its
    own, which opens its own connection and has to close it."""
    home = threading.get_ident()

    def checked() -> None:
        try:
            check()
        finally:
            if threading.get_ident() != home:
                connection.close()

    return checked


def find_pages(job: Job) -> None:
    """Run the search and stop, so the person can pick which results the brief reads."""
    _check_requester(job)
    mine = Brief.objects.in_workspace(job.workspace).filter(id=job.payload["brief_id"])
    brief = mine.first()
    if brief is None:
        return  # deleted while it waited
    # Every write checks first that no newer attempt has taken the job.
    more = [k for k in brief.also if k not in job.payload["previous"]["also"]] if _adds_keywords(job) else []
    searching = (
        f"Searching for {len(more)} more keyword{'' if len(more) == 1 else 's'}" if more else "Searching"
    )
    with leased(job):
        if not mine.update(status=Brief.Status.BUILDING, progress=searching, error=""):
            return  # deleted since it was read
    try:
        where = (brief.country, brief.language, brief.device)
        wanted = _still_wanted(mine)
        if more:
            # The brief holds what the earlier searches found, with the selections: only these are new.
            results = [f for f in brief.found if not f.get("added")]
            new = engine_build.find_more_pages(more, results, *where, still_wanted=wanted)
            pages = _with_results(brief.found, new)
            related = [r for r in brief.related if r not in more]
        else:
            found = engine_build.find_pages(brief.keyword, *where, also=brief.also, still_wanted=wanted)
            pages, related = found.pages, [r for r in found.related if len(r) <= KEYWORD_MAX]
    except engine_build.BuildError as e:
        with leased(job):
            _keep_or_fail(mine, job, str(e))
            finish(job)
        return
    # With too few to build from, the person can still add pages of their own.
    with leased(job):
        mine.update(
            status=Brief.Status.CHOOSING,
            found=pages,
            related=related,
            progress="",
            updated=timezone.now(),
        )
        finish(job)


def build_brief(job: Job) -> None:
    from sites import scoring
    from usage import record

    _check_requester(job)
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
        # What it has spent so far, in a transaction of its own, so Usage keeps up.
        record.flush()

    with leased(job):
        if (
            not Brief.objects.in_workspace(job.workspace)
            .filter(id=brief.id)
            .update(status=Brief.Status.BUILDING, progress="Starting", error="")
        ):
            return  # deleted since it was read
    # A change of terms promises the same pages and no new search. Only `previous` tells it from
    # the other rebuilds, which buy again what is no longer saved.
    saved = brief.data if "terms_added" in job.payload.get("previous", {}) else None
    try:
        # Already built, and paid for, to score a page: used as it is (docs/decisions/0112).
        data = scoring.kept_for(brief) or engine_build.build(
            brief.keyword,
            brief.country,
            brief.language,
            brief.device,
            weights=brief.workspace.score_weights(),
            progress=progress,
            only=brief.pages or (engine_build.pages_read(saved) if saved else None),
            saved=saved,
            added=brief.pages_added,
            also=brief.also,
            add=brief.terms_added,
            off=brief.terms_off,
            still_wanted=_still_wanted(Brief.objects.in_workspace(job.workspace).filter(id=brief.id)),
        )
    except engine_build.BuildError as e:
        # The builder's own messages are written for the person reading them.
        with leased(job):
            if isinstance(e, engine_build.TooFewPages) and brief.found and not brief.data:
                _choose_again(Brief.objects.in_workspace(job.workspace).filter(id=brief.id), brief, e)
            else:
                _keep_or_fail(Brief.objects.in_workspace(job.workspace).filter(id=brief.id), job, str(e))
            finish(job)
        return
    # One transaction, so nobody reads the new brief beside the old brief's score. The job, then
    # the brief, then the draft (in `rescore`): the order stale recovery and a draft save take. A
    # replaced attempt publishes nothing; the attempt that replaced it read the workspace as it is now.
    with leased(job):
        current = Brief.objects.in_workspace(job.workspace).select_for_update().filter(id=brief.id).first()
        if current is None:
            return  # deleted while it was built
        # Targets someone set are kept, now beside what the new pages gave (decision 0097).
        if targets := targets_of(current.data):
            data = set_targets(data, targets)
        Brief.objects.in_workspace(job.workspace).filter(id=brief.id).update(
            status=Brief.Status.READY,
            data=data,
            builder=data.get("builder", ""),
            found=[],
            related=[],
            progress="",
            updated=timezone.now(),
        )
        # Also scores a draft saved during a first build; `rescore` leaves an untouched one alone.
        rescore(brief)
        finish(job)


NOT_EMPTY = "Open a ready brief with an empty draft to import a page."
NO_ACCESS = "You no longer have access to this brief."
REQUESTER_LEFT = "The person who started this build no longer has access. Try again."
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
    _clear_finished(brief.workspace, "import_page")
    return enqueue(
        brief.workspace,
        "import_page",
        {"brief_id": str(brief.id), "url": url, "user_id": str(user.pk)},
    )


def enqueue_check(brief: Brief, user: User) -> Job:
    """Queue a check of the brief's draft, or give the one already going for it. Called in a
    transaction, with the draft and its brief as the budget was asked about them."""
    asked = {
        "brief_id": str(brief.id),
        "user_id": str(user.pk),
        "revision": brief.draft.revision,
        "pages": aicheck.pages_to_check(brief),
        "for": aicheck.made_from(brief),
    }
    with connection.cursor() as cursor:
        # Two presses at once would each find none going.
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"check {brief.id}"])
    going = (
        Job.objects.in_workspace(brief.workspace)
        .filter(
            kind="check_draft",
            payload__brief_id=str(brief.id),
            status__in=[Job.Status.QUEUED, Job.Status.RUNNING],
        )
        .order_by("-created")
        .first()
    )
    if going is not None:
        # One still waiting checks the draft as it is now, for whoever pressed last. One that has
        # started, even since it was looked up, is only for the draft and the facts it was asked about.
        # An interrupted one put back in the queue may have saved labels, but not for this draft.
        same = all(going.payload.get(k) == asked[k] for k in ("revision", "for"))
        kept = {} if same else {"result": None}
        waiting = Job.objects.filter(id=going.id, status=Job.Status.QUEUED).update(payload=asked, **kept)
        if waiting or same:
            return going
    _clear_finished(brief.workspace, "check_draft")
    return enqueue(brief.workspace, "check_draft", asked)


def _clear_finished(workspace: Workspace, kind: str) -> None:
    expired = Job.objects.in_workspace(workspace).filter(
        kind=kind,
        status__in=[Job.Status.DONE, Job.Status.FAILED],
        finished__lt=timezone.now() - KEEP_IMPORTS,
    )
    with transaction.atomic():
        # Locked in id order first: a DELETE takes its rows in whatever order the scan finds them.
        gone = list(expired.select_for_update().order_by("id").values_list("id", flat=True))
        expired.filter(id__in=gone).delete()


def _still_allowed(job: Job) -> bool:
    """Whether the person who asked for the job may still change its brief: builds and
    imports both change it, and may spend on their behalf."""
    return access.can(job.payload.get("user_id"), Action.CHANGE, job.workspace, job.payload.get("brief_id"))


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

    def still_wanted() -> None:
        # Checked again right before paying: the workspace, the brief or the person's
        # membership may have gone while the plain read ran.
        wanted = Brief.objects.in_workspace(job.workspace).filter(id=job.payload["brief_id"])
        if not wanted.exists():
            raise Gone
        # Losing access fails the import, as it does before the read (decision 0037).
        if not _still_allowed(job):
            raise JobFailed(NO_ACCESS)

    source = fetch(
        job.payload["url"],
        usable=lambda html, url: bool(extract(html, url)),
        for_import=True,
        before_paying=still_wanted,
    )
    progress("Taking out the main content")
    html = extract(source.html, source.final_url or source.url) if source.html else None
    if not html:
        raise JobFailed(UNREADABLE)
    if len(html.encode("utf-8")) > settings.MAX_DRAFT_BYTES:
        raise JobFailed(TOO_LONG)
    fields = page_fields(source.html, source.final_url or source.url)
    with leased(job):
        _current(job).update(result={"html": html, "fields": fields}, progress="")
        # Where the draft came from, so that sending it can offer to update that page.
        address = source.final_url or source.url
        mine = Brief.objects.in_workspace(job.workspace).filter(id=job.payload["brief_id"])
        mine.update(imported_from=address if len(address) <= IMPORTED_FROM_MAX else "")
        finish(job)


CHECK_FAILED = "We couldn’t check the draft. Try again in a minute."
CHECK_MOVED = "The draft changed before the check started, so nothing was checked. Check it again."
CHECK_REBUILT = "The brief was rebuilt during the check. Check the draft again."


class _Rebuilt(Exception):
    """The brief was rebuilt while its ranking pages were being checked."""


def check_draft(job: Job) -> None:
    """Have the small model say which facts the draft covers, then, once per brief, the ranking pages."""
    from usage import record

    if not _still_allowed(job):
        raise JobFailed(NO_ACCESS)
    mine = Brief.objects.in_workspace(job.workspace).filter(id=job.payload["brief_id"])
    brief = mine.select_related("draft").first()
    if brief is None:
        return  # deleted while it waited
    made_from = aicheck.made_from(brief)
    revision = brief.draft.revision
    # An attempt that was cut short had saved the draft's labels. Only the pages are left, whatever the
    # draft says now, unless the brief they were for has gone.
    labeled = (job.result or {}).get("checked") is True
    if labeled:
        if brief.status != Brief.Status.READY or made_from != job.payload.get("for"):
            return
    elif aicheck.why_not(brief, brief.draft) is not None:
        raise JobFailed(CHECK_FAILED)  # rebuilt or emptied while it waited
    elif revision != job.payload["revision"]:
        # Only the text and the pages that were agreed to are sent and paid for.
        raise JobFailed(CHECK_MOVED)

    def before_send() -> None:
        # What follows is paid for, and this shows the attempt is alive.
        if not mine.exists():
            raise Gone
        if not _still_allowed(job):
            raise JobFailed(NO_ACCESS)
        heartbeat(job)
        # A second attempt finds the replies in the cache, so what they cost has to be written by now.
        record.flush()

    def progress(message: str) -> None:
        with leased(job):
            _current(job).update(progress=message, locked=timezone.now())

    if not labeled:
        progress("Checking the draft")
        try:
            ticks = aicheck.check(brief, {"doc": brief.draft.doc}, before_send)
        except (ai_check.CheckError, scorer.ScorerError) as e:
            log.warning("Job %s could not check a draft: %s", job.id, e)
            raise JobFailed(CHECK_FAILED) from e
        record.flush()
        checked = {
            "ticks": ticks,
            "model": ai_check.MODEL,
            "revision": revision,
            "at": timezone.now().isoformat(),
        }
        with leased(job):
            # The job, the brief, then the draft: the order every write takes (decision 0038).
            now = mine.select_for_update().first()
            if now is None:
                return
            if aicheck.made_from(now) != made_from:
                # The labels are for facts the brief no longer has, and so would the pages' be.
                raise JobFailed(CHECK_REBUILT)
            drafts = Draft.objects.in_workspace(job.workspace).filter(brief_id=brief.id)
            draft = drafts.select_for_update().first()
            if draft is None:
                return
            if (draft.ai_check or {}).get("revision", -1) <= revision:
                # By an update, so the draft's last-changed time stays the writer's.
                drafts.update(ai_check=checked)
            # Told apart from the pages below, so the editor can show the draft's result at once.
            job.result = {"checked": True}
            _current(job).update(result=job.result)
    if job.payload["pages"] and aicheck.pages_of(brief) is None:
        progress("Checking the ranking pages")

        def before_page() -> None:
            before_send()
            now = mine.first()
            if now is None or aicheck.made_from(now) != made_from:
                raise _Rebuilt

        try:
            pages = aicheck.check_pages(brief, before_page, job.payload["pages"])
        except _Rebuilt:
            return  # the average would be for facts or pages the brief no longer has
        except (Gone, LeaseLost, JobFailed):
            raise
        except Exception:
            # The draft's own result is saved: an odd page must not turn it into a failure.
            log.exception("Job %s could not check the ranking pages", job.id)
            return
        if pages is not None:
            with leased(job):
                mine.update(ai_pages=pages)
                finish(job)


HANDLERS: dict[str, Callable[[Job], None]] = {
    "check_draft": check_draft,
    "build_brief": build_brief,
    "find_pages": find_pages,
    "import_page": import_page,
}
# Tidying the worker does every few minutes, such as deleting expired exports.
HOUSEKEEPING: list[Callable[[], object]] = []
HOUSEKEEPING_EVERY = timedelta(minutes=5)
# Each can return how to tell its own listeners how the job ended.
FAILURE_HANDLERS: dict[str, Callable[[Job], Callable[[], None] | None]] = {}
