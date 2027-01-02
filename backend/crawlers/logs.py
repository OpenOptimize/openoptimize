"""A site's crawler log: its address and secret, taking in what is sent or added, and letting go
of it when the site is deleted. See docs/decisions/0185.

Locks, in the order of decision 0040: the workspace, the job, the site, then the log. Only the
job that counts a log writes its figures, and it takes turns with clearing them out by an advisory
lock for the log (`turn`).
"""

from __future__ import annotations

import hmac
import logging
import secrets
import time
from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace, hold_workspace
from briefs import jobs, linktokens
from briefs.models import Job
from sites.models import Site

from .models import CrawlerLog, LogBatch, LogUpload
from .reading import Limits, Unreadable, lines, pieces
from .taking import Counts, Request, Sieve

log_error = logging.getLogger(__name__)

COUNT_JOB = "count_crawler_requests"
REMOVE_JOB = "remove_crawler_log"
# The start of every access token's, so an export or a log line takes it out like any other.
SECRET_START = "oo_log_"
# One batch sent to the address.
SENT = Limits(sent=10_000_000, unpacked=40_000_000, lines=100_000)
# How many requests a row of `LogBatch` holds.
ROWS = 5_000
# The most rows that can wait to be counted for one log. Past that the worker isn't running, or
# can't keep up, and taking more would only fill the disk.
WAITING_MAX = 400
# A little while for more to come in, so a busy site is counted a few times a minute and not for
# every batch it sends.
SOON = timedelta(seconds=15)
UPLOADS_SHOWN = 10
# A file is read this far ahead of the worker, and given up on when the worker does nothing for so long.
FILE_WAITING_MAX = 100
STUCK_SECONDS = 180
# How often a file being read says it still is, and how long after the last time it was cut off.
SAID_EVERY = 30
CUT_OFF = timedelta(minutes=15)


class NotAllowed(Exception):
    """The person asking can no longer change the workspace's sites."""


class Gone(Exception):
    """The site or its log has been deleted, or the address was turned off."""


class Behind(Exception):
    """Too much is waiting to be counted already."""


class Busy(Exception):
    """Another file is being read for this site."""


def file_limits() -> Limits:
    sent = settings.CRAWLER_FILE_MAX_BYTES
    # Logs pack to about a tenth of their size.
    return Limits(sent=sent, unpacked=sent * 15, lines=100_000_000)


# What a log has with no Worker of ours in Cloudflare (decision 0240).
NO_CLOUDFLARE = {
    "cloudflare_zone": "",
    "cloudflare_worker": "",
    "cloudflare_routes": [],
    "cloudflare_fail_open": False,
    "cloudflare_connected_at": None,
}


# --- the address and its secret --------------------------------------------------------------


def of_site(workspace, site_id) -> CrawlerLog | None:
    return CrawlerLog.objects.in_workspace(workspace).filter(site_id=site_id).first()


def hold_own(workspace: Workspace, user_id, site_id) -> CrawlerLog:
    """Inside a transaction: the site's log, made if it has none, held to be changed."""
    _permitted(workspace, user_id)
    return _own(workspace, site_id)


def _permitted(workspace: Workspace, user_id) -> None:
    """Hold the workspace, and that this person may change its sites."""
    if not hold_workspace(workspace.id):
        raise Gone
    if not access.allows(access.held_role(user_id, workspace), Action.MANAGE):
        raise NotAllowed


def _own(workspace: Workspace, site_id) -> CrawlerLog:
    # Held for good measure against two people making it at once, and against a delete.
    site = Site.objects.in_workspace(workspace).select_for_update(no_key=True).filter(id=site_id).first()
    if site is None:
        raise Gone
    logs = CrawlerLog.objects.in_workspace(workspace)
    log = logs.select_for_update(no_key=True).filter(site=site).first()
    return log or CrawlerLog.objects.create(workspace_id=workspace.id, site=site)


def _with_secret(workspace: Workspace, user_id, site_id, secret: Callable[[CrawlerLog], str | None]) -> None:
    with transaction.atomic():
        log = hold_own(workspace, user_id, site_id)
        new = secret(log)
        if new is None:
            return
        if new:
            log.give(new)
        else:
            log.token_hash = log.token_sealed = ""
        CrawlerLog.objects.in_workspace(workspace).filter(id=log.id).update(
            token_hash=log.token_hash, token_sealed=log.token_sealed
        )


def _new() -> str:
    return SECRET_START + secrets.token_urlsafe(32)


def turn_on(workspace: Workspace, user_id, site_id) -> None:
    """Give the site an address to send to, unless it has one."""
    _with_secret(workspace, user_id, site_id, lambda log: None if log.token_hash else _new())


def replace(workspace: Workspace, user_id, site_id) -> None:
    """A new secret. The one before stops working at once."""
    _with_secret(workspace, user_id, site_id, lambda _log: _new())


def turn_off(workspace: Workspace, user_id, site_id) -> None:
    """Take nothing more. What came in stays."""
    _with_secret(workspace, user_id, site_id, lambda _log: "")


def take_back(log: CrawlerLog) -> None:
    """Turn off an address made a moment ago for something that then failed, unless its secret has been
    replaced since. Whoever asked may no longer be allowed to, so nobody is asked about."""
    mine = CrawlerLog.objects.in_workspace(log.workspace_id).filter(id=log.id, token_hash=log.token_hash)
    mine.update(token_hash="", token_sealed="")


def opened_by(log_id: UUID, secret: str) -> CrawlerLog | None:
    """The log this secret opens. Everything about where a request goes comes from the row that
    holds the secret, never from what was sent, so one site's opens no other's."""
    # Rule 2 of decision 0040 has nothing to name here: the secret is what says whose it is.
    log = CrawlerLog.objects.select_related("site").filter(id=log_id, site__isnull=False).first()
    held = log.token_hash if log is not None else ""
    right = hmac.compare_digest(held, linktokens.hash_token(secret))
    return log if log is not None and held and right else None


# --- taking it in ----------------------------------------------------------------------------


def wake(workspace: Workspace, log_id: UUID | str, wait: timedelta) -> None:
    """Have what is waiting counted, in the transaction that adds it. A job that is still to start does
    for this as well, sooner if it has to be. It is held until then, so it can't start, find nothing
    and end just before what it was relied on for is there to be seen."""
    table, at = Job._meta.db_table, timezone.now() + wait
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT id, run_after FROM "{table}" WHERE "{table}"."workspace_id" = %s '
            f'AND "{table}"."kind" = %s AND "{table}"."status" = %s '
            f'AND "{table}"."payload"->>\'subject\' = %s LIMIT 1 FOR KEY SHARE',
            [workspace.id, COUNT_JOB, Job.Status.QUEUED, str(log_id)],
        )
        queued = cursor.fetchone()
    if queued is None:
        queued = jobs.enqueue(workspace, COUNT_JOB, {"subject": str(log_id)}).id, None
    if queued[1] is None or queued[1] > at:
        Job.objects.in_workspace(workspace).filter(id=queued[0]).update(run_after=at)


def _hold_log(log: CrawlerLog) -> None:
    """Hold the log so its site can't be deleted meanwhile, or say it has been."""
    table = CrawlerLog._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT 1 FROM "{table}" WHERE "{table}"."workspace_id" = %s AND "{table}"."id" = %s '
            f'AND "{table}"."site_id" IS NOT NULL FOR KEY SHARE',
            [log.workspace_id, log.id],
        )
        if cursor.fetchone() is None:
            raise Gone


def _waiting(log: CrawlerLog) -> int:
    return LogBatch.objects.in_workspace(log.workspace_id).filter(log_id=log.id).count()


def _store(log: CrawlerLog, found: list[Request], upload: LogUpload | None) -> None:
    now = timezone.now()
    LogBatch.objects.bulk_create(
        LogBatch(
            workspace_id=log.workspace_id,
            log_id=log.id,
            upload=upload,
            rows=[request.row() for request in found[n : n + ROWS]],
            received=now,
            addressed=any(request.ip for request in found[n : n + ROWS]),
            due=now,
        )
        for n in range(0, len(found), ROWS)
    )


def take_batch(log: CrawlerLog, read: Callable[[int], bytes]) -> Counts:
    """Take one batch sent to the log's address: all of it, or none if it can't be read."""
    if _waiting(log) >= WAITING_MAX:
        raise Behind
    sieve = Sieve(log, log.site)
    found = [r for line in lines(pieces(read, SENT), SENT) if (r := sieve.take(line)) is not None]
    with transaction.atomic():
        if not hold_workspace(log.workspace_id):
            raise Gone
        if found:
            wake(log.workspace, log.id, SOON)
        _hold_log(log)
        _store(log, found, None)
        # Turned off, or given a new secret, since this began: that one no longer opens it.
        mine = CrawlerLog.objects.in_workspace(log.workspace_id).filter(id=log.id, token_hash=log.token_hash)
        if not mine.update(received_at=timezone.now(), received=sieve.counts.out()):
            raise Gone
    return sieve.counts


def _counting_goes_on() -> bool:
    """Whether the worker is at it for any site, in any workspace: this one's turn is then to come."""
    since = timezone.now() - timedelta(seconds=STUCK_SECONDS)
    busy = Job.objects.filter(kind__in=(COUNT_JOB, REMOVE_JOB), status=Job.Status.RUNNING)
    return busy.filter(locked__gte=since).exists()


def _let_it_catch_up(log: CrawlerLog, upload: LogUpload) -> None:
    """Read no faster than the worker counts: what waits is the only copy of it on the disk."""
    # Those that failed wait for their next try, however well the worker is doing.
    fresh = LogBatch.objects.in_workspace(log.workspace_id).filter(log_id=log.id, tries=0)
    left, since = None, time.monotonic()
    while True:
        now = _waiting(log), fresh.count()
        if now[0] < WAITING_MAX and now[1] < FILE_WAITING_MAX:
            return
        if left is None or now[0] < left[0] or now[1] < left[1] or _counting_goes_on():
            since = time.monotonic()
        elif time.monotonic() - since > STUCK_SECONDS:
            raise Unreadable(
                "The background worker has stopped, so only part of the file "
                "was imported. Check it is running, "
                "then add the file again: nothing is counted twice."
            )
        left = now
        # Still being read, and so not to be taken for one whose reader died.
        LogUpload.objects.in_workspace(log.workspace_id).filter(id=upload.id).update(touched=timezone.now())
        time.sleep(1)


def take_file(workspace: Workspace, user_id, site_id, name: str, read: Callable[[int], bytes]) -> LogUpload:
    """Read a log file someone is adding as it comes in, keeping only what crawlers asked for.
    What was read before anything went wrong is kept: adding the file again counts it once."""
    with transaction.atomic():
        log = hold_own(workspace, user_id, site_id)
    with transaction.atomic():
        _permitted(workspace, user_id)
        # The worker counts what is there each time, and one more turn at the end settles it. Before
        # the site and its log are held, as the worker takes them in that order.
        wake(workspace, log.id, SOON)
        log = _own(workspace, site_id)
        if _waiting(log) >= WAITING_MAX:
            raise Behind
        # Each holds one of the web server's threads for as long as it takes.
        reading = LogUpload.objects.in_workspace(workspace).filter(log=log, status=LogUpload.Status.READING)
        if reading.filter(touched__gt=timezone.now() - CUT_OFF).exists():
            raise Busy
        upload = LogUpload.objects.create(
            workspace_id=workspace.id, log=log, name=name, touched=timezone.now()
        )
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise Gone
    sieve = Sieve(log, site)
    limits = file_limits()
    error = ""
    mine = LogUpload.objects.in_workspace(workspace).filter(id=upload.id)

    def keep(found: list[Request], **more: object) -> None:
        with transaction.atomic():
            if not hold_workspace(workspace.id):
                raise Gone
            wake(workspace, log.id, timedelta(0))
            _hold_log(log)
            _store(log, found, upload)
            mine.update(touched=timezone.now(), counts=sieve.counts.out(), **more)

    held: list[Request] = []
    said = time.monotonic()
    try:
        for n, line in enumerate(lines(pieces(read, limits), limits), 1):
            request = sieve.take(line)
            if request is not None:
                held.append(request)
            # Now and then with nothing to show for it too, so a long file is seen to be moving.
            if len(held) >= ROWS or (n % 500 == 0 and time.monotonic() - said > SAID_EVERY):
                now, held, said = held, [], time.monotonic()
                keep(now)
                _let_it_catch_up(log, upload)
    except Unreadable as e:
        error = str(e)
    except OSError:
        # The browser went away. Nobody is there to tell, but the list of files still says it.
        error = "The file stopped arriving part way. Add it again: nothing is counted twice."
    except Gone:
        raise
    except Exception:
        # Ours to fix. The list of files says so, and what was read is kept.
        log_error.exception("Could not read a log file")
        error = "Something went wrong reading this file, so the rest was left."
    keep(held, status=LogUpload.Status.COUNTING, error=error)
    upload.refresh_from_db()
    return upload


def is_reading(log: CrawlerLog) -> bool:
    """Whether a file is still being read, or counted."""
    going = (LogUpload.Status.READING, LogUpload.Status.COUNTING)
    return LogUpload.objects.in_workspace(log.workspace_id).filter(log=log, status__in=going).exists()


def uploads(log: CrawlerLog) -> list[LogUpload]:
    rows = LogUpload.objects.in_workspace(log.workspace_id).filter(log=log)
    return list(rows.order_by("-started")[:UPLOADS_SHOWN])


# --- letting go ------------------------------------------------------------------------------


def leave(workspace: Workspace, site: Site) -> None:
    """Let go of the log of a site that is being deleted, and have it cleared out. The caller
    holds the site."""
    logs = CrawlerLog.objects.in_workspace(workspace).filter(site=site)
    log = logs.select_for_update().first()
    if log is None:
        return
    logs.filter(id=log.id).update(site=None, token_hash="", token_sealed="", **NO_CLOUDFLARE)
    jobs.enqueue(workspace, REMOVE_JOB, {"subject": str(log.id)})
