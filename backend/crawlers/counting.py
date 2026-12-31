"""Counting what came in, and clearing out what has been kept long enough. See docs/decisions/0185.

One job at a time writes a log's figures, a batch in each transaction: its requests go in, the
day's totals go up and the batch goes, or none of that happens. A batch can then be tried again
without counting anything twice.
"""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from urllib.parse import unquote
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F, Min
from django.utils import timezone

from accounts.models import Workspace, hold_workspace
from alerts import runs
from briefs import jobs
from briefs.models import Job
from sites.models import PageUrl

from .checking import check, forget_answers
from .logs import COUNT_JOB, CUT_OFF, REMOVE_JOB, wake
from .models import (
    MANY,
    Check,
    CrawledAddress,
    CrawlerDay,
    CrawlerLog,
    CrawlerPageDay,
    CrawlerRequest,
    LogBatch,
    LogDay,
    LogUpload,
)
from .taking import Request, address_digest, bare_query, is_page

# As `alerting` names it for the alerts, which imports this app's figures.
SOURCE = "crawlers"
log_error = logging.getLogger(__name__)

# How many addresses one log can have. A real site never gets near it. Something passing itself off
# as a crawler and asking for made-up ones could, and the rest are counted together.
ADDRESSES_MAX = 2_000_000
BATCH = 2_000
CLEAR = 20_000
# How long before a batch that couldn't be counted is tried again, and how many times it is: about an hour.
RETRY = timedelta(minutes=5)
TRIES = 12
# How long one job counts before the next site has its turn. What is left goes behind those waiting.
TURN_SECONDS = 60
# A job counts what comes in within seconds. What still waits after this long has none.
FORGOTTEN = timedelta(minutes=3)
# How long an IP address waits for its crawler to be checked. A batch still there after that, because
# the worker was stopped, is counted without.
ADDRESSES_KEPT = timedelta(days=1)
# How long one pass of clearing out may take, as other things wait for it.
CLEAR_SECONDS = 10
STOPPED = "Reading stopped part way. Add the file again: nothing is counted twice."
# How long before clearing out a deleted site that failed is tried again.
AGAIN = timedelta(hours=1)


def turn(log_id: UUID) -> None:
    """Until the transaction ends, nobody else counts this log or clears it out."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"crawler log {log_id}"])


def run(job: Job) -> None:
    until, over = time.monotonic() + TURN_SECONDS, False
    while _count_next(job, over):
        jobs.heartbeat(job)
        over = time.monotonic() > until


def _count_next(job: Job, over: bool) -> bool:
    """Count one batch, or finish the job when none is due or its turn is over."""
    workspace_id, log_id = job.workspace_id, job.payload.get("subject")
    due = LogBatch.objects.in_workspace(workspace_id).filter(log_id=log_id).order_by("id")
    ahead = due.filter(due__lte=timezone.now()).first()
    # Other servers are asked, so before anything is held.
    states = _checked(ahead) if ahead is not None and not over else []
    jobs.heartbeat(job)
    with jobs.leased(job):
        turn(log_id)
        log = CrawlerLog.objects.in_workspace(workspace_id).filter(id=log_id, site__isnull=False).first()
        batches = LogBatch.objects.in_workspace(workspace_id).filter(log_id=log_id)
        batch = batches.filter(due__lte=timezone.now()).order_by("id").first() if log else None
        if log is None or batch is None:
            _settle(workspace_id, log_id)
        if log is None or batch is None or over:
            # One that comes in from here on waits for this job's row (`logs.wake`), finds it done and
            # queues its own.
            jobs.finish(job)
            later = batches.aggregate(at=Min("due"))["at"] if log else None
            if later is not None:
                wake(job.workspace, log_id, later - timezone.now())
            return False
        if ahead is None or batch.id != ahead.id:
            return True  # it came in, or another worker counted that one, since
        mine = batches.filter(id=batch.id)
        try:
            with transaction.atomic():
                said = _count(
                    log,
                    [Request(*row) for row in batch.rows],
                    states,
                    batch.received,
                    sent=batch.upload_id is None,
                )
        except Exception:
            log_error.exception("Could not count a batch of crawler requests")
            if batch.tries + 1 < TRIES:
                mine.update(tries=F("tries") + 1, due=timezone.now() + RETRY)
                return True
            said = {"lost": len(batch.rows)}
            lost = CrawlerLog.objects.in_workspace(workspace_id).filter(id=log.id)
            lost.update(lost=F("lost") + len(batch.rows))
        if batch.upload_id is not None and any(said.values()):
            _said(batch, said)
        mine.delete()
    return True


def _checked(batch: LogBatch) -> list[str]:
    """Whether each came from the crawler it names. A fault of ours here loses no request."""
    try:
        return check([Request(*row) for row in batch.rows])
    except Exception:
        log_error.exception("Could not check a batch of crawler requests")
        return [Check.NONE] * len(batch.rows)


def run_failed(job: Job) -> None:
    """Try again in a while. Whatever is waiting is still there."""
    wake(job.workspace, job.payload.get("subject"), RETRY)


def _settle(workspace_id, log_id) -> None:
    """Files read to the end with nothing of theirs left waiting are done."""
    rows = LogUpload.objects.in_workspace(workspace_id).filter(
        log_id=log_id, status=LogUpload.Status.COUNTING
    )
    waiting = LogBatch.objects.in_workspace(workspace_id).filter(upload__isnull=False, log_id=log_id)
    done = False
    for upload in rows.exclude(id__in=waiting.values("upload_id")).select_for_update(of=("self",)):
        if lost := upload.found.get("lost"):
            upload.error = f"{upload.error} {lost:,} of its requests couldn't be counted.".strip()
        upload.status = LogUpload.Status.FAILED if upload.error else LogUpload.Status.DONE
        upload.save(update_fields=["status", "error"])
        done = True
    site = CrawlerLog.objects.in_workspace(workspace_id).filter(id=log_id).values_list("site_id", flat=True)
    if done and (site_id := site.first()) is not None:
        # It can hold days that were answered for already.
        runs.queue(Workspace.objects.get(id=workspace_id), [site_id], SOURCE, anew=True)


def _said(batch: LogBatch, said: dict[str, int]) -> None:
    """Add what was found on counting to what was found on reading. The reader still writes its own
    side of it, so they are kept apart."""
    rows = LogUpload.objects.in_workspace(batch.workspace_id).select_for_update().filter(id=batch.upload_id)
    upload = rows.first()
    if upload is not None:
        found = upload.found | {key: upload.found.get(key, 0) + n for key, n in said.items()}
        rows.update(found=found)


# --- one batch -------------------------------------------------------------------------------


def _count(
    log: CrawlerLog, requests: list[Request], states: list[str], received: datetime, *, sent: bool
) -> dict[str, int]:
    """Count these, and say how many came before or were too late. The caller has its turn."""
    own = {"workspace_id": log.workspace_id, "log_id": log.id}
    days = _open_days(own, {_day(r) for r in requests})
    if sent:
        LogDay.objects.in_workspace(log.workspace_id).filter(log=log, day__in=days, sent=False).update(
            sent=True
        )
    named = [(UUID(r.digest), r, state) for r, state in zip(requests, states, strict=True)]
    before = CrawlerRequest.objects.in_workspace(log.workspace_id).filter(
        log=log, digest__in=[digest for digest, _r, _state in named]
    )
    seen = set(before.values_list("digest", flat=True))
    fresh: dict[UUID, tuple[Request, str]] = {}
    late = repeats = 0
    for digest, request, state in named:
        if _day(request) not in days:
            late += 1
        elif digest in seen or digest in fresh:
            repeats += 1
        else:
            fresh[digest] = request, state
    if fresh:
        addresses = _addresses(own, [r for r, _state in fresh.values()])
        made = [
            CrawlerRequest(
                **own,
                crawler=r.crawler,
                check_state=state,
                status=r.status,
                address=addresses[r.host, r.path, r.query],
                at=datetime.fromtimestamp(r.at, UTC),
                size=r.size,
                digest=digest,
            )
            for digest, (r, state) in fresh.items()
        ]
        CrawlerRequest.objects.bulk_create(made, batch_size=BATCH)
        _add_up(own, made)
        added = LogDay.objects.in_workspace(log.workspace_id).filter(
            log=log, day__in={_day(r) for r, _state in fresh.values()}
        )
        added.update(added=received)
        now = timezone.now()
        logs = CrawlerLog.objects.in_workspace(log.workspace_id).filter(id=log.id)
        logs.update(kept_at=now, first_kept_at=log.first_kept_at or now)
    return {"repeats": repeats, "late": late, "new": len(fresh)}


def _day(request: Request) -> date:
    return datetime.fromtimestamp(request.at, UTC).date()


def _open_days(own: dict, days: set[date]) -> set[date]:
    """Of these days, those that can still be added to. A new one is."""
    now = timezone.now()
    LogDay.objects.bulk_create(
        (LogDay(**own, day=day, added=now) for day in sorted(days)), ignore_conflicts=True
    )
    rows = LogDay.objects.in_workspace(own["workspace_id"]).filter(
        log_id=own["log_id"], day__in=days, state=LogDay.State.OPEN
    )
    return set(rows.values_list("day", flat=True))


_ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}")


def spellings(host: str, path: str) -> list[str]:
    """The ways a page's address could be spelled in the site's own list, likeliest first."""
    ways = [
        path,
        _ESCAPE.sub(lambda m: m[0].upper(), path),
        _ESCAPE.sub(lambda m: m[0].lower(), path),
        unquote(path),
    ]
    # `%00` undone is a character Postgres can't be asked about, and no page has it in its address.
    return [f"{host}{way}" for way in dict.fromkeys(ways) if "\0" not in way]


def _addresses(own: dict, requests: list[Request]) -> dict[tuple[str, str, str], CrawledAddress]:
    """The row for each address asked for. A query keeps its values only if the site itself lists
    that very address, so `/?p=12` is a page and what someone searched for is not kept."""
    asked = {(r.host, r.path, r.query) for r in requests}
    spelled: dict[tuple[str, str, str], list[str]] = {
        (h, p, q): spellings(h, f"{p}?{q}" if q else p) for h, p, q in asked if q or "%" in p
    }
    urls = PageUrl.objects.in_workspace(own["workspace_id"]).filter(
        key__in={key for ways in spelled.values() for key in ways}
    )
    listed = {key: path for key, path in urls.values_list("key", "path")} if spelled else {}
    wanted: dict[tuple[str, str, str], tuple[str, str]] = {}
    for h, p, q in asked:
        known = next((listed[key] for key in spelled.get((h, p, q), ()) if key in listed), None)
        wanted[h, p, q] = (h, known or (f"{p}?{bare_query(q)}" if q else p))

    rows = CrawledAddress.objects.in_workspace(own["workspace_id"]).filter(log_id=own["log_id"])
    digests_of = {at: address_digest(*at) for at in set(wanted.values())}
    have = {row.digest: row for row in rows.filter(digest__in=digests_of.values())}
    new = [at for at, digest in digests_of.items() if digest not in have]
    if new and rows.count() + len(new) > ADDRESSES_MAX:
        # Pages apart from files, as either can be asked for alone.
        for page in {is_page(at[1]) for at in new}:
            rest = ("", "" if page else "file")
            digests_of |= {at: address_digest(*rest) for at in new if is_page(at[1]) is page}
            row, _made = rows.get_or_create(
                digest=address_digest(*rest), defaults={**own, "host": "", "path": rest[1], "page": page}
            )
            have[row.digest] = row
        new = []
    made = CrawledAddress.objects.bulk_create(
        (
            CrawledAddress(**own, digest=digests_of[at], host=at[0], path=at[1], page=is_page(at[1]))
            for at in new
        ),
        batch_size=BATCH,
    )
    have.update((row.digest, row) for row in made)
    return {key: have[digests_of[at]] for key, at in wanted.items()}


def _add_up(own: dict, made: list[CrawlerRequest]) -> None:
    """Put these requests in the day's totals, for the site and for each address."""
    for model, extra in ((CrawlerDay, "page"), (CrawlerPageDay, "address_id")):
        sums: dict[tuple, list] = defaultdict(lambda: [0, 0, 0, None])
        for r in made:
            what = r.address.page if extra == "page" else r.address_id
            total = sums[r.at.date(), r.crawler, r.check_state, r.status, what]
            total[0] += 1
            if r.size is not None:
                total[1] += r.size
                total[2] += 1
            total[3] = max(total[3] or r.at, r.at)
        names = ("day", "crawler", "check_state", "status", extra)
        held = model.objects.in_workspace(own["workspace_id"]).filter(
            log_id=own["log_id"], day__in={key[0] for key in sums}
        )
        if extra == "address_id":
            held = held.filter(address_id__in={key[4] for key in sums})
        for row in held:
            if (total := sums.get(tuple(getattr(row, name) for name in names))) is not None:
                total[0] += row.requests
                total[1] += row.size
                total[2] += row.sized
                total[3] = max(total[3], row.last_at)
        # Read and written back rather than added to in place: nobody else writes while it is our turn.
        rows = (
            model(
                **own,
                **dict(zip(names, key, strict=True)),
                requests=requests,
                size=size,
                sized=sized,
                last_at=last_at,
            )
            for key, (requests, size, sized, last_at) in sums.items()
        )
        model.objects.bulk_create(
            rows,
            batch_size=BATCH,
            update_conflicts=True,
            unique_fields=[*(("log_id",) if extra == "page" else ()), *names],
            update_fields=["requests", "size", "sized", "last_at"],
        )


# --- clearing out ----------------------------------------------------------------------------


def _clear_some(model, workspace_id, **which) -> int:
    """Delete some of these rows, and say how many. Fewer than `CLEAR` means there are no more."""
    rows = model.objects.in_workspace(workspace_id).filter(**which)
    ids = list(rows.order_by("id").values_list("id", flat=True)[:CLEAR])
    if ids:
        gone = model._base_manager.filter(workspace_id=workspace_id, id__in=ids)
        gone._raw_delete(gone.db)
    return len(ids)


def forget() -> None:
    """Part of the worker's housekeeping: clear out what was kept long enough, and pick up whatever was
    left half done."""
    _clear_days()
    _settle_cut_off()
    _drop_addresses()
    forget_answers()
    _wake_forgotten()
    old = Job.objects.filter(
        kind=COUNT_JOB,
        status__in=(Job.Status.DONE, Job.Status.FAILED),
        finished__lt=timezone.now() - timedelta(days=1),
    ).order_by("id")
    with transaction.atomic():
        ids = list(old.select_for_update(skip_locked=True).values_list("id", flat=True)[:CLEAR])
        Job.objects.filter(id__in=ids).delete()


def _clear_days() -> None:
    """Clear out single requests kept long enough, for a few seconds each time. Totals stay."""
    since = timezone.now() - timedelta(days=settings.CRAWLER_REQUEST_DAYS)
    # By when they came in as well: a day in an old log added today is kept as long as any other,
    # so the same log added again next week is still seen to be the same.
    over = LogDay.objects.filter(state=LogDay.State.OPEN, day__lt=since.date(), added__lt=since)
    due = over | LogDay.objects.filter(state=LogDay.State.CLOSED)
    until = time.monotonic() + CLEAR_SECONDS
    for day_id, workspace_id, log_id in due.order_by("day").values_list("id", "workspace_id", "log_id")[
        :5_000
    ]:
        more = True
        while more:
            if time.monotonic() > until:
                return
            with transaction.atomic():
                if not hold_workspace(workspace_id, wait=False):
                    break
                turn(log_id)
                mine = LogDay.objects.in_workspace(workspace_id).filter(id=day_id)
                row = mine.filter(added__lt=since).first()
                if row is None:
                    break  # added to since, or its workspace has gone
                start = datetime.combine(row.day, datetime.min.time(), UTC)
                which = {"log_id": log_id, "at__gte": start, "at__lt": start + timedelta(days=1)}
                more = _clear_some(CrawlerRequest, workspace_id, **which) >= CLEAR
                mine.update(state=LogDay.State.CLOSED if more else LogDay.State.CLEARED)


def _drop_addresses() -> None:
    """Keep no IP address longer than it takes to be used, even when the counting is not being done."""
    late = LogBatch.objects.filter(addressed=True, received__lt=timezone.now() - ADDRESSES_KEPT)
    for batch_id, workspace_id in list(late.values_list("id", "workspace_id")):
        with transaction.atomic():
            if not hold_workspace(workspace_id, wait=False):
                continue
            mine = LogBatch.objects.in_workspace(workspace_id).filter(id=batch_id)
            batch = mine.select_for_update(skip_locked=True).first()
            if batch is not None:
                rows = [replace(Request(*row), ip="").row() for row in batch.rows]
                mine.update(rows=rows, addressed=False)


def _settle_cut_off() -> None:
    """Say that a file whose reader died was cut off."""
    cut = LogUpload.objects.filter(status=LogUpload.Status.READING, touched__lt=timezone.now() - CUT_OFF)
    for upload_id, workspace_id in list(cut.values_list("id", "workspace_id")):
        with transaction.atomic():
            if hold_workspace(workspace_id, wait=False):
                cut.filter(workspace_id=workspace_id, id=upload_id).update(
                    status=LogUpload.Status.FAILED, error=STOPPED
                )


def _wake_forgotten() -> None:
    """Have what is waiting counted, should its job have been lost."""
    before = timezone.now() - FORGOTTEN
    going = {
        str(subject)
        for subject in Job.objects.filter(
            kind=COUNT_JOB, status__in=(Job.Status.QUEUED, Job.Status.RUNNING)
        ).values_list("payload__subject", flat=True)
    }
    batches = LogBatch.objects.filter(received__lt=before)
    files = LogUpload.objects.filter(status=LogUpload.Status.COUNTING, touched__lt=before)
    waiting = {
        row for rows in (batches, files) for row in rows.values_list("workspace_id", "log_id").distinct()
    }
    for workspace_id, log_id in waiting:
        if str(log_id) in going:
            continue
        with transaction.atomic():
            if hold_workspace(workspace_id, wait=False):
                wake(Workspace.objects.get(id=workspace_id), log_id, timedelta(0))


def remove(job: Job) -> None:
    """Clear out the log of a site that was deleted, some rows in each transaction. The others have
    their turn in between, as with counting."""
    workspace_id, log_id = job.workspace_id, job.payload.get("subject")
    until = time.monotonic() + TURN_SECONDS
    while True:
        with jobs.leased(job):
            turn(log_id)
            logs = CrawlerLog.objects.in_workspace(workspace_id).filter(id=log_id, site__isnull=True)
            if not logs.exists() or not any(_clear_some(m, workspace_id, log_id=log_id) for m in MANY):
                logs._raw_delete(logs.db)
                jobs.finish(job)
                return
            if time.monotonic() > until:
                jobs.finish(job)
                jobs.enqueue(job.workspace, REMOVE_JOB, job.payload)
                return
        jobs.heartbeat(job)


def remove_failed(job: Job) -> None:
    """Nobody sees this, so it is tried again until nothing is left."""
    following = jobs.enqueue(job.workspace, REMOVE_JOB, job.payload)
    Job.objects.in_workspace(job.workspace_id).filter(id=following.id).update(
        run_after=timezone.now() + AGAIN
    )
