"""Reading a site's pages and profiling them: the `index_site` job (issue #259, decision 0059).

The job reads every page the site lists, one at a time and no faster than the site's rate,
then builds each page's profile. A plain read comes first. It asks only for a page that has
changed since the last read (`ETag`, `Last-Modified`), so an unchanged page costs nothing.
Only a page the plain read could not get is paid for, through the same fallback and payment
record as a brief build. The job runs under the usage recorder, so every charge is a cost
record against the workspace (decision 0050).

Each page is written in its own short transaction, so a job stopped part way keeps what it
read. Run again, it continues: a page this site's run dealt with since it began is not read
again, and a page whose payment was cut off is not paid for twice (the payment record says
so). The run pays for no more than the most it showed when it was started.

Locks, in the order of decision 0038: the workspace (`FOR KEY SHARE`), the job's row, the
site (`FOR NO KEY UPDATE`), the workspace's advisory lock for pages when addresses move, the
pages in id order, then their addresses and their links.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from django.db import DatabaseError, OperationalError, connection, transaction
from django.db.models import F, Q, QuerySet
from django.utils import timezone
from psycopg.errors import LockNotAvailable

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job
from engine import extract, fetch, meter, pagefacts, pagerecord, sitemaps
from engine import profile as profiling
from googledata import joining
from googledata import pages as search_pages
from usage import budget, record

from . import addresses, finding, linkgraph
from .models import LinkCheck, Page, PageLink, PageUrl, Site, SitePage, SiteScope

log = logging.getLogger(__name__)

JOB_KIND = "index_site"
# Queued when a run ends: see `sites.linkchecks`.
LINKS_JOB = "check_links"
FAILED = "Pages could not be read. Try again."
NOT_ALLOWED = "Not done: the person who asked can no longer change this workspace's sites."
NO_MORE_PAYING = "Not paid for: the site has more pages than when reading it was agreed."
NOT_FREE = "The site wouldn't let it be read, and the weekly read never pays for a page."
LEFT_OUT = "Redirects where it may not read"
SUFFIX_MOVED = "The title ending kept changing while pages were profiled. Read the pages again."
MAX_READS = 4  # a page read again: a canonical nobody read, or an address moved meanwhile
BUSY = (Site.FindStatus.QUEUED, Site.FindStatus.FINDING)
# Answers that mean the site turned the read away, rather than that the page is missing.
REFUSALS = (401, 403, 429)
# Pages profiled, or written, in one transaction.
BATCH = 200
Mark = Page.Mark
# Kept here so a test can stand in for the clock and the wait. With no clock, the pace keeps
# to the database's, which every worker shares.
_clock: Callable[[], float] | None = None
_sleep = time.sleep

# What else keeps a record of each page read, in the transaction that writes it, with the page held.
RECORDERS: list[Callable[[Site, Page, Outcome, datetime], None]] = []
# Whether a page has to be read in full, whether or not it changed since the last read.
UNREAD: list[Callable[[Page], bool]] = []
# Told once a run someone started has read the site, in the transaction that ends it.
READ: list[Callable[[Site], None]] = []
# Told that a page redirects, before its addresses change hands: the page, the page that has the new address
# if one does, the new address and its key, and now. Also when the page goes back to an address it had,
# whatever sent it there. In the transaction that writes it, the pages held.
MOVED: list[Callable[[Page, object | None, str, str, datetime], None]] = []
# The page that had an address to itself before it was joined to the page that has it now, for a page that
# goes back to that address: the workspace, the page, the address, its key, and whether to make one that is
# gone.
BACK: list[Callable[[object, object, str, str, bool], object | None]] = []
# Whether someone said the page at one key isn't the one another key, or this other page, is.
APART: list[Callable[[object, str, str, object | None], bool]] = []


class NotAllowed(Exception):
    """The person asking can no longer change the workspace's sites."""


class Busy(Exception):
    """The site's pages are still being found, so how many to read is not known yet."""


class _NoMorePaying(Exception):
    """Paying for this page would take the run past the most it showed when it was started."""


# A page whose content is worth keeping, so a page that can have a profile.
ELIGIBLE = Q(excluded=False, mark="", read_at__isnull=False) & ~Q(text_hash="")


def listed(workspace_id, site_id) -> QuerySet[Page]:
    """The pages a run reads."""
    rows = SitePage.objects.in_workspace(workspace_id).filter(site_id=site_id).values("page_id")
    return Page.objects.in_workspace(workspace_id).filter(id__in=rows, excluded=False)


def to_reread(workspace_id, site_id) -> QuerySet[Page]:
    """The pages a run that pays for nothing reads: not those only a paid read could get, which a
    plain one would only lose."""
    return listed(workspace_id, site_id).exclude(read_via="firecrawl")


def estimate(page_count: int) -> Decimal:
    """The most reading every page can cost: each one paid for, at the most a paid page costs
    (decision 0050). As the site shows it."""
    return budget.PAGE_USD * page_count


def start(
    workspace: Workspace, user: User, site_id, *, go_ahead: bool = False, agreed: Decimal | None = None
) -> bool:
    """Queue a run that reads the site's pages, unless one is queued or running. Raises
    `budget.OverBudget` when it could take the month over budget and no owner or admin said
    to go ahead, or went ahead for less (`agreed`) than it could now cost. False when the
    site or the workspace has gone."""
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            return False
        if not access.allows(access.held_role(user.pk, workspace), Action.MANAGE):
            raise NotAllowed
        site = Site.objects.in_workspace(workspace).select_for_update(no_key=True).filter(id=site_id).first()
        if site is None:
            return False
        if site.index_status in BUSY:
            return True
        if site.find_status in BUSY:
            raise Busy
        most = estimate(finding.page_counts(workspace.id, [site.id]).get(site.id, 0))
        if agreed is None or most > agreed:
            # A go-ahead holds only for the most it was given for.
            go_ahead = False
        budget.guard(workspace, user.pk, most, go_ahead)
        Site.objects.in_workspace(workspace).filter(id=site.id).update(
            index_status=Site.FindStatus.QUEUED, index_error=""
        )
        jobs.enqueue(
            workspace, JOB_KIND, {"site_id": str(site.id), "user_id": str(user.pk), "most": str(most)}
        )
    return True


# --- one page ---------------------------------------------------------------------------


@dataclass
class Outcome:
    """What one read found, to be written in one transaction."""

    page_id: object
    address: str
    mark: str = ""
    error: str = ""
    unchanged: bool = False  # 304: everything kept as it was
    status: int | None = None
    via: str = ""
    final: str = ""
    hops: list[str] = field(default_factory=list)
    canonical: str = ""
    noindex: bool = False
    etag: str = ""
    last_modified: str = ""
    title: str = ""
    h1: str = ""
    headings: list[dict] = field(default_factory=list)
    text: str | None = None
    links: list[pagefacts.Link] = field(default_factory=list)
    extra: pagerecord.Extra = field(default_factory=pagerecord.Extra)
    refused: bool = False
    kept: bool = False  # not had this time, by a run that pays for nothing: what is held stands
    unsure: bool = False  # left alone as a robots.txt couldn't be read, which says nothing of the page
    skipped: bool = False  # left out by the site's rules: nothing written to the page
    charge: str = ""  # the paid read's: "paid", "none" or "maybe" (fetch.Fetched.charge)


def _key(address: str) -> tuple[str, str, str] | None:
    try:
        return addresses.page_key(addresses.page_address(address))
    except addresses.Refused:
        return None


# First half of the advisory lock threads queue on for a site's pace (decision 0063). Two-key
# advisory locks never share keys with one-key ones, such as a workspace's lock for pages.
_PACE_LOCK = 7_061_004
# The longest a thread waits in the queue, or sleeps out a gap, before it shows its job is still
# alive: well inside the stale limit, so a long queue or crawl delay never loses the job.
_ALIVE_EVERY = 60.0


class _Pace:
    """Wait between requests so the site gets no more than its rate, or robots.txt's crawl
    delay, however many worker threads read it (issue #303, decision 0063).

    Threads take turns at the site's pace lock, a session-level Postgres advisory lock that
    queues them in the order they asked. The one holding it waits until a full gap has passed
    since the last request any of them sent, notes the time its request goes on the site's
    row, and keeps the lock until its request is answered: one request to the site at a time.
    Times are on the database's clock, so every worker shares one. No transaction stays open
    while it waits, and nothing that holds a row ever waits for the pace lock.
    """

    def __init__(self, workspace_id, site_id, gap: float, alive: Callable[[], None] = lambda: None) -> None:
        self.workspace_id, self.site_id, self.gap = workspace_id, site_id, gap
        # Shows the run's job is still alive while it waits; raises once the job is lost.
        self.alive = alive
        self.sent: float | None = None  # when this run's last request was noted to go

    @contextmanager
    def __call__(self) -> Iterator[None]:
        """A plain request's turn: the request goes inside it. Raises `jobs.Gone` once the site
        has gone, so no request goes."""
        with self._turn():
            self._note()
            yield

    @contextmanager
    def paid(self) -> Iterator[Callable[[], None]]:
        """A paid request's turn. What it yields is called right before the request goes, once
        its cost is set aside; the next request then waits a full gap from the answer."""
        sent = [False]

        def go() -> None:
            self._note()
            sent[0] = True

        with self._turn():
            try:
                yield go
            except BaseException:
                if sent[0]:
                    # Noted if it can be, without hiding why the read failed.
                    with suppress(DatabaseError):
                        self._note(answer=True)
                raise
            if sent[0]:
                self._note(answer=True)

    @contextmanager
    def _turn(self) -> Iterator[None]:
        key = [_PACE_LOCK, str(self.site_id)]
        self._queue(key)
        try:
            self._wait()
            yield
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s, hashtext(%s))", key)

    def _queue(self, key: list) -> None:
        while True:
            try:
                with transaction.atomic(), connection.cursor() as cursor:
                    # Waits in the queue for a while at most, so the job can be shown alive.
                    cursor.execute(
                        "SELECT set_config('lock_timeout', %s, true)", [f"{int(_ALIVE_EVERY * 1000)}ms"]
                    )
                    cursor.execute("SELECT pg_advisory_lock(%s, hashtext(%s))", key)
                return
            except OperationalError as e:
                if not isinstance(e.__cause__, LockNotAvailable):
                    raise
            self.alive()

    def _wait(self) -> None:
        site = Site.objects.in_workspace(self.workspace_id).filter(id=self.site_id)
        until = None
        while True:
            found = list(site.values_list("sent_at", flat=True))
            if not found:
                raise jobs.Gone
            now = _now()
            if until is None:
                # Only the thread holding the pace lock notes times, so the wait is known once.
                # Never more than a gap: a time noted ahead of now (the database's clock
                # stepped back) would otherwise hold the site up for as long as the step.
                until = now if found[0] is None else min(found[0] + self.gap, now + self.gap)
            if now >= until:
                return
            _sleep(min(until - now, _ALIVE_EVERY))
            self.alive()

    def _note(self, answer: bool = False) -> None:
        """Note on the site's row that a request goes now, or that its answer came now."""
        site = Site.objects.in_workspace(self.workspace_id).filter(id=self.site_id)
        with transaction.atomic():
            found = list(site.select_for_update(no_key=True).values_list("sent_at", flat=True))
            if not found:
                if answer:
                    return
                raise jobs.Gone
            # Read once the row is held, so time spent waiting for it never shortens a gap.
            now = _now()
            # The time only moves on: an answer never takes the pace back.
            if found[0] is None or found[0] < now:
                site.update(sent_at=now)
        if not answer:
            self.sent = now


def _now() -> float:
    if _clock is not None:
        return _clock()
    with connection.cursor() as cursor:
        cursor.execute("SELECT EXTRACT(EPOCH FROM clock_timestamp())::float8")
        return cursor.fetchone()[0]


def _paced(
    workspace_id, site_id, rate: float, crawl_delay: float, alive: Callable[[], None] = lambda: None
) -> _Pace:
    return _Pace(workspace_id, site_id, max(1 / max(rate, 0.01), crawl_delay), alive)


def read_one(
    page: Page,
    rules: finding.Rules,
    wait: _Pace,
    before_paying: Callable[[], None],
    settle: Callable[[float, str], None] = lambda _usd, _charge: None,
) -> Outcome:
    """Read one page: plainly, asking only for a change, then from the paid fallback if the
    plain read was turned away or failed. Outside any transaction. `wait` runs before every
    request to the site, redirects and the paid read included. `before_paying` runs right
    before a paid request and may stop it; `settle` is then told what the read cost and
    whether it was charged, as soon as that is known, even when the read raised."""
    out = Outcome(page.id, page.address)
    key = _key(page.address)
    if key is None or not _wanted(rules, page.address, key):
        out.skipped = True
        return out
    if not _robots_allow(rules, page.address, key):
        out.mark = Mark.ROBOTS
        return out
    conditional = (
        page.read_at is not None
        and page.read_via == "direct"
        and page.mark in ("", Mark.NOINDEX)
        # "Not modified" would keep links read by older rules.
        and page.links_version == pagefacts.LINKS_VERSION
        and not any(unread(page) for unread in UNREAD)
    )
    with meter.tallied() as spent:
        try:
            return _read(page, out, rules, wait, before_paying, conditional)
        finally:
            settle(spent[0], out.charge)


def _read(
    page: Page,
    out: Outcome,
    rules: finding.Rules,
    wait: _Pace,
    before_paying: Callable[[], None],
    conditional: bool,
) -> Outcome:
    try:
        read = fetch.read_site_page(
            page.address,
            etag=page.etag if conditional else "",
            last_modified=page.last_modified if conditional else "",
            allowed=lambda address: _allowed(rules, address),
            pace=wait,
        )
    except fetch.Blocked as e:
        out.mark, out.error = Mark.FAILED, str(e)
        return out
    out.status, out.final, out.hops = read.status, read.address, read.hops
    if read.stopped:
        # It leads where the site's rules say not to read: never asked for, nor paid for.
        out.mark, out.error = Mark.REDIRECTED, LEFT_OUT
        return out
    out.refused = read.status in REFUSALS
    if read.status == 304:
        out.unchanged = True
        return out
    html, via, final = read.html, "direct", read.address
    got = None
    if (
        html is None
        # Turned away, a server error, no answer, too large, or not decoded: nothing else.
        and (read.status is None or read.status in REFUSALS or read.status >= 500 or read.status == 200)
        and read.error != "Not an HTML page"
        and _key(read.address) is not None
    ):
        out.charge = "maybe"  # until the paid read says otherwise
        try:
            # The paid request takes its turn at the site's pace, sets its cost aside, and
            # notes when it goes, in that order, so a hold-up before it goes never brings it
            # close to another request.
            with wait.paid() as go:

                def ready() -> None:
                    before_paying()
                    go()

                got = fetch.read_paid(read.address, read.error, ready)
        except _NoMorePaying:
            got = fetch.Fetched(read.address, None, "none", NO_MORE_PAYING, charge="none")
        out.charge = got.charge or "none"
        if got.html:
            html, via, final = got.html, "firecrawl", got.final_url or read.address
            out.status = 200
            if not _allowed(rules, final):
                # The service ended up where the site's rules say not to read: not kept.
                out.via, out.final = via, final
                out.mark, out.error = Mark.REDIRECTED, LEFT_OUT
                return out
    if html is None:
        out.error = (got.error if got is not None and got.error == NO_MORE_PAYING else read.error or FAILED)[
            :300
        ]
        # A 200 whose body could not be had (too large, not decoded) failed: it is not an
        # answer that the page is broken, so what was kept from it stays.
        if (
            read.status is not None
            and read.status not in REFUSALS
            # A server error is a failed read: the page may be back unchanged next time.
            and read.status < 500
            and (read.status != 200 or read.error == "Not an HTML page")
        ):
            out.mark = Mark.NOT_OK
        else:
            out.mark = Mark.REFUSED if out.refused else Mark.FAILED
        return out
    out.via, out.final = via, final
    out.etag, out.last_modified = (read.etag, read.last_modified) if via == "direct" else ("", "")
    page_text = extract.extract(html, final)
    out.headings = page_text.outline
    out.text = "\n\n".join(b["text"] for b in page_text.blocks if b["type"] != "image" and b["text"])
    facts = pagefacts.facts(html, final, out.text)
    out.title, out.h1 = facts.title, facts.h1
    out.links = facts.links
    out.extra = pagerecord.take(html, read.robots, facts.links)
    out.canonical = facts.canonical
    out.noindex = facts.noindex or pagefacts.noindex_in(read.robots)
    return out


def _wanted(rules: finding.Rules, address: str, key: tuple[str, str, str]) -> bool:
    """Inside the site, and not in a path its owner said to skip."""
    if not rules.in_scope(key[1], key[2]):
        return False
    bare = key[2].split("?", 1)[0]
    if rules.include and not any(finding.matches(bare, p) for p in rules.include):
        return False
    return not any(finding.matches(bare, p) for p in rules.exclude)


def _robots_allow(rules: finding.Rules, address: str, key: tuple[str, str, str]) -> bool:
    parser = rules.robots.get(key[1])
    return parser is None or parser.can_fetch(fetch.USER_AGENT, address)


def _allowed(rules: finding.Rules, address: str) -> bool:
    """Whether a redirect may be followed to `address`: inside the site, not skipped, and
    allowed by robots.txt."""
    key = _key(address)
    return key is not None and rules.keeps(address, key[1], key[2])


def _alias_target(
    out: Outcome, rules: finding.Rules, *, canonical: bool = True
) -> tuple[str, str, str, str] | None:
    """Where the page's content really lives, when that is another address in the site:
    (address, key, host, path). The canonical the page names comes first, as the page's own
    last word on it; then where a redirect led."""
    own = _key(out.address)
    for address in (out.canonical if canonical else "", out.final):
        if not address:
            continue
        key = _key(address)
        if key is None or (own is not None and key[0] == own[0]):
            continue
        if not _allowed(rules, address):
            # Outside the site, or where its owner or robots.txt says not to read: only marked.
            return None
        return addresses.page_address(address), *key
    return None


def write_one(
    job: Job,
    site_id,
    out: Outcome,
    rules: finding.Rules,
    *,
    again: bool = True,
    settled: Collection = (),
) -> list:
    """Keep what one read found, in one transaction, and count it on the site.

    Returns the ids of pages the run should read now: a page the site lists from now on
    because this one turned out to be its alias, or this page again when what was read no
    longer stands for it (its address moved meanwhile, or it took a canonical's address
    without that address having been read). A page to be read again is not counted yet.
    With `again` False the page was read again already: what this read found is kept, or
    with its address moved once more, the page counts as not read.
    `settled` are pages this run has read, which led here: a canonical that names one of them goes
    round in a circle, so the page is taken as itself.

    Locks in the order of decision 0038: the site, the workspace's pages lock when addresses
    move, the pages, their addresses, the site's rows for them, then their links.
    """
    target = None if out.unchanged or out.text is None else _alias_target(out, rules)
    moved = out.final and _key(out.final) != _key(out.address)
    named_other = bool(out.canonical) and _key(out.canonical) not in (None, _key(out.final or out.address))
    with jobs.leased(job):
        workspace_id = job.workspace_id
        site = (
            Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site_id).first()
        )
        if site is None:
            raise jobs.Gone
        other = None
        own = _key(out.address)

        def holder_of_own() -> object | None:
            """Another page that has this page's address now: this one is its alias."""
            if own is None:
                return None
            return (
                PageUrl.objects.in_workspace(workspace_id)
                .filter(key=own[0])
                .exclude(page_id=out.page_id)
                .values_list("page_id", flat=True)
                .first()
            )

        def where(to: tuple | None) -> tuple[object | None, bool]:
            """The page that has that address, and whether this one goes back to an address it has."""
            if to is None:
                return None, False
            urls = PageUrl.objects.in_workspace(workspace_id).filter(key=to[1])
            page_id = urls.values_list("page_id", flat=True).first()
            if page_id != out.page_id or own is None or own[0] == to[1]:
                return page_id, False
            return next((i for of in BACK if (i := of(workspace_id, page_id, *to[:2], False))), page_id), True

        back = False
        replacement = holder_of_own()
        if target is not None or replacement is not None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"pages {workspace_id}"])
            replacement = holder_of_own()
            other, back = where(target)
            if back and other in settled and target != (led := _alias_target(out, rules, canonical=False)):
                target, named_other = led, False
                other, back = where(target)
        # Every page this write may touch or list is locked here, in id order.
        ids = sorted({out.page_id, *(i for i in (other, replacement) if i)})
        pages = {
            p.id: p
            for p in Page.objects.in_workspace(workspace_id)
            .select_for_update()
            .filter(id__in=ids)
            .order_by("id")
        }
        page = pages.get(out.page_id)
        if page is None:
            return []
        if page.address != out.address and again:
            # Another site's run moved the page to another address while this one read it.
            return [page.id]
        now = timezone.now()
        to_read: list = []
        added = 0  # pages the site lists from now on, for its total
        links: list[pagefacts.Link] | None = None  # None: leave the page's links as they are
        on_list = SitePage.objects.in_workspace(workspace_id).filter(site_id=site.id)
        had = False  # whether the site lists the page this one leads to already
        listed_here = True  # whether the site still lists this page afterward
        new_other = None  # the page this one is an alias of, which the site lists instead
        counted = True
        learned = False  # whether this read says anything of this page
        counts = {"index_read": 0, "index_failed": 0, "index_excluded": 0, "index_refused": 0}
        counts["index_refused"] = int(out.refused)
        retired = not PageUrl.objects.in_workspace(workspace_id).filter(page_id=page.id).exists()
        if page.address != out.address and not retired:
            # Moved meanwhile (on its last read: earlier ones read it again). A page that
            # is an alias now is dealt with below, so the page it leads to is listed.
            counts["index_failed"] = 1
        elif out.skipped:
            counts["index_excluded"] = 1
        elif retired and replacement is None and (again or holder_of_own() is not None):
            # Made an alias while this write waited for it: read again, to list the page it
            # leads to in its place. Even on its last read: the next read finds that page
            # first, so it is read only once more.
            return [page.id]
        elif retired:
            # An alias of another page now, made so by another site's run: that page is the
            # one this site lists in its place.
            listed_here = False
            counts["index_excluded"] = 1
            held = pages.get(replacement)
            # Only a page this site may read takes this one's place on its list.
            new_other = replacement if held is not None and _allowed(rules, held.address) else None
            if page.profile_version is not None:
                page.profile, page.profile_version = {}, None
                page.save(update_fields=["profile", "profile_version"])
        elif out.kept:
            counts["index_excluded" if page.mark else "index_read"] = 1
        elif out.unchanged:
            learned = True
            page.read_at = now
            page.save(update_fields=["read_at"])
            # Unchanged: counted as it was the last time it was read.
            counts["index_excluded" if page.mark else "index_read"] = 1
        elif out.text is None:
            learned = True
            page.read_at, page.mark, page.read_error = now, out.mark, out.error
            page.status_code = out.status
            # A marked page has no profile, from the moment it is marked.
            page.profile, page.profile_version = {}, None
            fields = ["read_at", "mark", "read_error", "status_code", "profile", "profile_version"]
            if out.mark in (Mark.NOT_OK, Mark.ROBOTS, Mark.REDIRECTED):
                # Gone, or not to be read: what it said before no longer stands.
                page.etag, page.last_modified = "", ""
                # Where it leads is kept though it is never asked for: a site that moved is matched by it.
                page.final_address = out.final[:2000] if out.mark == Mark.REDIRECTED else ""
                page.links_version = pagefacts.LINKS_VERSION
                fields += ["etag", "last_modified", "final_address", "links_version"]
                links = []
            page.save(update_fields=fields)
            key = "index_excluded" if out.mark in (Mark.ROBOTS, Mark.REDIRECTED) else "index_failed"
            counts[key] = 1
        else:
            mark = ""
            etag, last_modified = out.etag, out.last_modified
            if back and other == page.id:
                other = next((i for of in BACK if (i := of(workspace_id, other, *target[:2], True))), other)
            held = pages.get(other) if target is not None and other is not None else None
            apart = (
                target is not None
                and own is not None
                and other != page.id
                and not back
                and any(said(workspace_id, own[0], target[1], other) for said in APART)
            )
            # One that goes back to an address gets that one, whatever it is at now.
            barred = held is not None and other != page.id and not back and not _allowed(rules, held.address)
            if apart or barred:
                # It leads to a page this site may not read, or to one someone said it isn't: only marked,
                # never replaced by it.
                mark = Mark.REDIRECTED if moved else Mark.CANONICAL
            elif target is not None and other is not None and other != page.id:
                # Another page already has the address this one leads to: this one's addresses
                # become that page's aliases, and this page is kept, marked.
                had = on_list.filter(page_id=other).exists()
                for told in MOVED if back else ():
                    told(page, page.id, target[0], target[1], now)
                for told in MOVED if moved else ():
                    told(page, other, target[0], target[1], now)
                kind = PageUrl.Kind.REDIRECT if moved else PageUrl.Kind.VARIANT
                PageUrl.objects.in_workspace(workspace_id).filter(page_id=page.id).update(
                    page_id=other, kind=kind
                )
                if back:
                    PageUrl.objects.in_workspace(workspace_id).filter(key=target[1]).update(
                        kind=PageUrl.Kind.CURRENT
                    )
                    Page.objects.in_workspace(workspace_id).filter(id=other).exclude(
                        address=target[0]
                    ).update(address=target[0], etag="", last_modified="")
                mark = Mark.REDIRECTED if moved else Mark.CANONICAL
                new_other = other
                listed_here = False
            elif target is not None and not again and target[1] != (_key(out.final) or ("",))[0]:
                # A canonical still unread after every read the page gets: it is not taken on
                # without being read, so the page is only marked.
                mark = Mark.CANONICAL
            elif target is not None:
                # The address it leads to is this page's own from now on, and the old one an alias.
                for told in MOVED if moved or other is not None else ():
                    told(page, other, target[0], target[1], now)
                kind = PageUrl.Kind.REDIRECT if moved else PageUrl.Kind.VARIANT
                PageUrl.objects.in_workspace(workspace_id).filter(page_id=page.id).exclude(
                    key=target[1]
                ).update(kind=kind)
                if other is None:
                    PageUrl.objects.create(
                        workspace_id=workspace_id,
                        page=page,
                        key=target[1],
                        host=target[2],
                        path=target[3],
                        kind=PageUrl.Kind.CURRENT,
                    )
                else:
                    PageUrl.objects.in_workspace(workspace_id).filter(key=target[1]).update(
                        kind=PageUrl.Kind.CURRENT
                    )
                page.address = target[0]
                if again and target[1] != (_key(out.final) or ("",))[0]:
                    # A canonical nobody has read yet: what was read is another address's. The
                    # page is read again at its own address, sending nothing from this read.
                    to_read.append(page.id)
                    counted = False
                if target[1] != (_key(out.final) or ("",))[0]:
                    # Validators from another address must never be sent to this one.
                    etag, last_modified = "", ""
            elif moved or named_other:
                # It leads somewhere outside the site: kept, marked, never profiled.
                mark = Mark.REDIRECTED if moved else Mark.CANONICAL
            elif out.final:
                # The same page at another scheme (http to https): its address is where it is.
                try:
                    final = addresses.page_address(out.final)
                except addresses.Refused:
                    final = page.address
                if final != page.address:
                    page.address = final
            if not mark and out.noindex:
                mark = Mark.NOINDEX
            if mark:
                # A marked page has no profile of its own, whatever it had before.
                page.profile, page.profile_version = {}, None
            text = out.text
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            page.read_at, page.read_via, page.mark, page.read_error = now, out.via, mark, ""
            page.status_code, page.final_address = out.status, out.final[:2000]
            page.canonical, page.noindex = out.canonical[:2000], out.noindex
            page.etag, page.last_modified = etag, last_modified
            page.title, page.h1, page.headings = out.title, out.h1, out.headings
            page.text, page.text_hash = text, digest
            page.links_version = pagefacts.LINKS_VERSION
            page.save()
            links = out.links
            learned = counted
            counts["index_read" if not mark else "index_excluded"] = 1
        if new_other is not None:
            # The site lists the page this one leads to, so the site's run reads it too.
            listed, created = SitePage.objects.in_workspace(workspace_id).get_or_create(
                workspace_id=workspace_id, site_id=site.id, page_id=new_other
            )
            added = int(created or (back and not had))
            if created or listed.read_at is None or listed.read_at < site.index_started:
                to_read.append(new_other)
        rows = SitePage.objects.in_workspace(workspace_id).filter(site_id=site.id, page_id=page.id)
        if not listed_here:
            rows.delete()
        elif counted:
            # The site's own mark that its run dealt with the page, whatever another site's did.
            rows.update(read_at=now)
        if links is not None:
            _links(workspace_id, page, links, rules)
        if learned:
            for keep in RECORDERS:
                keep(site, page, out, now)
        if counted and page.read_at == now and page.mark in linkgraph.ANSWERED:
            # This read replaces whatever a link check said of the address, so it can't come back.
            # Last, as link checks come after pages and links in the lock order (decision 0040).
            LinkCheck.objects.in_workspace(workspace_id).filter(address=page.address).delete()
        if not counted:
            counts = dict.fromkeys(counts, 0)
        Site.objects.in_workspace(workspace_id).filter(id=site.id).update(
            index_total=site.index_total + added,
            index_read=site.index_read + counts["index_read"],
            index_failed=site.index_failed + counts["index_failed"],
            index_excluded=site.index_excluded + counts["index_excluded"],
            index_refused=site.index_refused + counts["index_refused"],
        )
    return to_read


def _links(workspace_id, page: Page, links: list[pagefacts.Link], rules: finding.Rules) -> None:
    """Replace the page's links with the ones just read."""
    PageLink.objects.in_workspace(workspace_id).filter(page_id=page.id).delete()
    rows = []
    for n, link in enumerate(links):
        key = _key(link.address)
        rows.append(
            PageLink(
                workspace_id=workspace_id,
                page=page,
                position=n,
                address=link.address[:2000],
                key=(key[0] if key else link.address)[:2000],
                anchor=link.anchor,
                internal=bool(key) and rules.in_scope(key[1], key[2]),
                nofollow=link.nofollow,
                place=link.place,
            )
        )
    PageLink.objects.bulk_create(rows, batch_size=BATCH)


# --- profiles ---------------------------------------------------------------------------


def _inputs(row: dict) -> str:
    """A digest of everything a page's profile is built from, besides the site's title ending."""
    parts = [row["address"], row["title"], row["h1"], row["headings"], row["text_hash"]]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()


def _blocks(text: str) -> list[dict]:
    return [{"type": "p", "text": part} for part in text.split("\n\n") if part]


def build_profiles(job: Job | None, site: Site, rules: finding.Rules | None = None) -> str:
    """Profile every page of the site that can have one, against the site's other pages.

    A page keeps what was picked and counted from it until anything it was built from (its
    address, title, headings or text), the title ending or the profile rules change, so a run
    over an unchanged site only weighs the terms again. Each write checks the page still
    holds what was profiled: a page another run has read since keeps that run's profile. A
    title ending an owner sets meanwhile has the profiles built again with it. With `rules`,
    pages the site's owner now skips are left out, and lose their profile unless another
    site lists them. Returns the title ending the profiles were built with.
    """
    for _attempt in range(3):
        built = _build_profiles(job, site, rules)
        if built is not None:
            joining.refresh(site.workspace_id, search_pages.listed(site.workspace_id, site.id), job)
            return built
    raise jobs.JobFailed(SUFFIX_MOVED)


def _build_profiles(job: Job | None, site: Site, rules: finding.Rules | None) -> str | None:
    """One go at `build_profiles`: the title ending used, or None when it changed while
    profiles were being written, so the profiles must be built again."""
    workspace_id = site.workspace_id
    listed = SitePage.objects.in_workspace(workspace_id).filter(site_id=site.id).values("page_id")
    rows = list(
        Page.objects.in_workspace(workspace_id)
        .filter(ELIGIBLE, id__in=listed)
        .order_by("id")
        .values("id", "address", "title", "h1", "headings", "text", "text_hash", "profile")
    )
    skipped: list = []
    if rules is not None:
        wanted = []
        for r in rows:
            key = _key(r["address"])
            (wanted if key is not None and _wanted(rules, r["address"], key) else skipped).append(r)
        rows = wanted
    suffix = profiling.title_suffix([r["title"] for r in rows])
    with jobs.leased(job) if job is not None else transaction.atomic():
        # Only while this run still holds the job: a run that lost it never overwrites the
        # ending of the run that took over.
        detected = (
            Site.objects.in_workspace(workspace_id)
            .filter(id=site.id, title_suffix_set=False)
            .update(title_suffix=suffix)
        )
    if not detected:
        # Set by an owner, perhaps since the run began: theirs stands.
        suffix = (
            Site.objects.in_workspace(workspace_id)
            .filter(id=site.id)
            .values_list("title_suffix", flat=True)
            .first()
            or ""
        )
    for r in rows:
        r["inputs"] = _inputs(r)
    stale = [
        r
        for r in rows
        if (r["profile"] or {}).get("version") not in profiling.SAME_TEXT_RULES
        or r["profile"].get("inputs") != r["inputs"]
        or r["profile"].get("suffix") != suffix
    ]
    reads = [
        profiling.Read(r["address"], r["title"], r["h1"], r["headings"], _blocks(r["text"])) for r in stale
    ]
    picked = []
    for read in reads:
        if job is not None:
            jobs.heartbeat(job)
        picked.append(profiling.candidates(extract.Page(read.h1 or read.title, read.blocks)))
    measured = profiling.measure(reads, picked, suffix)
    for r, m in zip(stale, measured, strict=True):
        r["profile"] = {
            "version": profiling.PROFILE_VERSION,
            "inputs": r["inputs"],
            "suffix": suffix,
            "words": m["words"],
            "anchors": m["anchors"],
            "candidates": m["candidates"],
            # Joined once every profile is written (`googledata/joining.py`).
            "search": None,
        }
    weighed = profiling.distinctive([r["profile"]["candidates"] for r in rows])
    for r, chosen in zip(rows, weighed, strict=True):
        r["profile"]["terms"] = chosen
        r["profile"]["version"] = profiling.PROFILE_VERSION
        r["profile"].setdefault("search", None)
    # A page that can no longer have a profile, such as one now marked noindex, loses it, and
    # so does one the owner now skips, unless another site lists it.
    left = list(
        Page.objects.in_workspace(workspace_id)
        .filter(id__in=listed, profile_version__isnull=False)
        .exclude(id__in=[r["id"] for r in rows])
        .order_by("id")
        .values_list("id", flat=True)
    )
    skipped_ids = [r["id"] for r in skipped]
    elsewhere = SitePage.objects.in_workspace(workspace_id).exclude(site_id=site.id).values("page_id")
    for n in range(0, len(left), BATCH):
        with jobs.leased(job) if job is not None else transaction.atomic():
            chunk_ids = left[n : n + BATCH]
            list(
                Page.objects.in_workspace(workspace_id)
                .select_for_update()
                .filter(id__in=chunk_ids)
                .order_by("id")
            )
            # Only a page that still can't have one: another run may have read it since.
            Page.objects.in_workspace(workspace_id).filter(id__in=chunk_ids).filter(
                ~ELIGIBLE | (Q(id__in=skipped_ids) & ~Q(id__in=elsewhere))
            ).update(profile={}, profile_version=None)
    for n in range(0, len(rows), BATCH):
        chunk = rows[n : n + BATCH]
        with jobs.leased(job) if job is not None else transaction.atomic():
            now_suffix = (
                Site.objects.in_workspace(workspace_id)
                .select_for_update(no_key=True)
                .filter(id=site.id)
                .values_list("title_suffix", flat=True)
                .first()
            )
            if now_suffix is None:
                raise jobs.Gone
            if now_suffix != suffix:
                return None
            ids = [r["id"] for r in chunk]
            held = {
                p["id"]: p
                for p in Page.objects.in_workspace(workspace_id)
                .select_for_update()
                .filter(ELIGIBLE, id__in=ids)
                .order_by("id")
                .values("id", "address", "title", "h1", "headings", "text_hash")
            }
            for r in chunk:
                now = held.get(r["id"])
                if now is None or _inputs(now) != r["inputs"]:
                    # Read again since it was profiled: that run builds its profile.
                    continue
                Page.objects.in_workspace(workspace_id).filter(id=r["id"]).update(
                    profile=r["profile"],
                    profile_version=profiling.PROFILE_VERSION,
                    words=r["profile"]["words"],
                )
    return suffix


def _unsure(out: Outcome, hosts: set[str]) -> bool:
    """Whether the page was left alone only because a robots.txt couldn't be read."""
    if not hosts:
        return False
    if out.mark == Mark.REDIRECTED and out.error == LEFT_OUT:
        key = _key(out.final)
    else:
        key = _key(out.address) if out.mark == Mark.ROBOTS else None
    return key is not None and key[1] in hosts


def _for_nothing(page: Page, out: Outcome) -> None:
    """In a run that pays for nothing, a page it couldn't get stays as it was. So does one it has only
    from what someone paid for lately: kept as read that way, it would be left out from then on."""
    if out.error == NO_MORE_PAYING:
        out.error = NOT_FREE
    if page.read_at is None:
        return
    if out.unsure or out.via == "firecrawl" or out.mark in (Mark.REFUSED, Mark.FAILED):
        out.kept, out.text = True, None


# --- the job ---------------------------------------------------------------------------


def _rules(job: Job, site: Site, scopes: list[SiteScope]) -> tuple[finding.Rules, float, set[str]]:
    """The site's rules as they are now, its robots.txt files read, the longest gap those ask for, and the
    hosts whose file couldn't be read. Nothing on those is asked for, and it says nothing of a page."""
    robots: dict = {}
    unsure: set[str] = set()
    delay = 0.0
    if site.respect_robots:
        for host in dict.fromkeys(s.host for s in scopes if s.kind == SiteScope.Kind.INCLUDE):
            jobs.heartbeat(job)
            parser, _, problem = sitemaps.robots(f"https://{host}/")
            if problem is not None:
                # A host that serves only plain HTTP keeps its robots.txt there. Only a file it
                # serves stands in for the one https could not: no file there allows nothing more.
                plain, _, plain_problem = sitemaps.robots(f"http://{host}/")
                if plain is not None and plain_problem is None:
                    parser = plain
                elif parser is not None:
                    unsure.add(host)
            robots[host] = parser
            if parser is not None:
                delay = max(delay, float(parser.crawl_delay(fetch.USER_AGENT) or 0))
    return finding.Rules(scopes, site.include, site.exclude, robots), delay, unsure


def run(job: Job) -> None:
    workspace_id = job.workspace_id
    site_id = job.payload.get("site_id")
    with jobs.leased(job):
        site = (
            Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site_id).first()
        )
        if site is None:
            jobs.finish(job)
            return
        user_id = job.payload.get("user_id")
        workspace = Workspace.objects.select_related("organisation").get(id=workspace_id)
        # A weekly one is for nobody, so it needs nobody's say: it can't spend (decision 0172).
        free = job.payload.get("free") is True
        if not free and (not user_id or not access.can(user_id, Action.MANAGE, workspace)):
            raise jobs.JobFailed(NOT_ALLOWED)
        scopes = list(
            SiteScope.objects.in_workspace(workspace_id).filter(site=site).order_by("position", "id")
        )
        own = (to_reread if free else listed)(workspace_id, site.id)
        total = own.count()
        changes: dict = {"index_status": Site.FindStatus.FINDING}
        if not (site.index_status == Site.FindStatus.FINDING and site.index_started):
            # A new run. One that was stopped part way continues from where it got to, with
            # the total and counts it had: pages it dealt with may have left the list since.
            left = listed(workspace_id, site.id).count() - total
            changes.update(
                index_total=total,
                index_started=timezone.now(),
                index_read=0,
                index_failed=0,
                index_excluded=0,
                # Those a free run leaves out were turned away before, and nothing says they aren't now.
                index_refused=min(site.index_refused, left),
                index_cost=0,
            )
        Site.objects.in_workspace(workspace_id).filter(id=site.id).update(**changes)
        site = Site.objects.in_workspace(workspace_id).get(id=site.id)

    rules, delay, unsure = _rules(job, site, scopes)
    wait = _paced(workspace_id, site.id, site.rate, delay, lambda: jobs.heartbeat(job))
    # The most it showed when it was started, which the run never pays past.
    most = Decimal(job.payload.get("most") or estimate(total))

    reserved = [False]

    def before_paying() -> None:
        """Count the most a paid read costs against the run before the request goes, so the
        run never pays past its most, whatever happens to the request or the worker. The paid
        request keeps to the site's pace: it runs in the request's turn, so a worker stopped
        while waiting has set nothing aside, and the run must still hold its job."""
        if free:
            raise _NoMorePaying
        with jobs.leased(job):
            found = (
                Site.objects.in_workspace(workspace_id)
                .select_for_update(no_key=True)
                .filter(id=site.id)
                .values_list("index_cost", flat=True)
                .first()
            )
            if found is None:
                raise jobs.Gone
            if found + budget.PAGE_USD > most:
                raise _NoMorePaying
            Site.objects.in_workspace(workspace_id).filter(id=site.id).update(
                index_cost=F("index_cost") + budget.PAGE_USD
            )
        reserved[0] = True

    def settle(usd: float, charge: str) -> None:
        """Count what a read cost in place of what was set aside for it. A paid request that
        may have been charged keeps at least what was set aside."""
        cost = Decimal(str(round(usd, 6)))
        if reserved[0]:
            cost -= budget.PAGE_USD
            if charge not in ("paid", "none"):
                cost = max(cost, Decimal(0))
            reserved[0] = False
        # Spending is written as it happens, the run's total and the workspace's record in one
        # transaction, so the budget sees it and a stop never loses either.
        with jobs.leased(job):
            if cost:
                Site.objects.in_workspace(workspace_id).filter(id=site.id).update(
                    index_cost=F("index_cost") + cost
                )
            record.flush(strict=True)

    def to_read() -> list[Page]:
        """This site's pages its run has not dealt with yet, in a fixed order."""
        done = SitePage.objects.in_workspace(workspace_id).filter(
            site_id=site.id, read_at__gte=site.index_started
        )
        return list(own.exclude(id__in=done.values("page_id")).order_by("id"))

    pending = to_read()
    first = {p.id for p in pending}
    reads: dict = {}
    while pending:
        page = pending.pop(0)
        jobs.heartbeat(job)
        out = read_one(page, rules, wait, before_paying, settle)
        out.unsure = _unsure(out, unsure)
        if free:
            _for_nothing(page, out)
        reads[page.id] = reads.get(page.id, 0) + 1
        again = reads[page.id] < MAX_READS
        # Pages that lead to each other end as the one the site had, the same on every run, and well
        # before any of them is out of reads. Once round and back shows that an address leads in a circle.
        enough = 1 if page.id in first or not again else 2
        settled = {id_ for id_, n in reads.items() if n >= (3 if id_ == page.id else enough)}
        waiting = {p.id for p in pending}
        for also in write_one(job, site.id, out, rules, again=again, settled=settled):
            # One read already is read again when an address went back to it.
            if also in waiting or (also != page.id and reads.get(also, 0) >= MAX_READS):
                continue
            more = Page.objects.in_workspace(workspace_id).filter(id=also, excluded=False).first()
            if more is not None:
                pending.append(more)

    for _attempt in range(3):
        jobs.heartbeat(job)
        suffix = build_profiles(job, site, rules)
        with jobs.leased(job):
            found = (
                Site.objects.in_workspace(workspace_id)
                .select_for_update(no_key=True)
                .filter(id=site.id)
                .first()
            )
            if found is None:
                jobs.finish(job)
                return
            if found.title_suffix != suffix:
                # An owner set the ending after the last profile was written: built again.
                continue
            Site.objects.in_workspace(workspace_id).filter(id=site.id).update(
                index_status=Site.FindStatus.DONE, index_error="", indexed_at=timezone.now()
            )
            if not free:
                for told in READ:
                    told(found)
            _queue_link_check(found, free)
            jobs.finish(job)
            return
    raise jobs.JobFailed(SUFFIX_MOVED)


def _queue_link_check(site: Site, free: bool) -> None:
    """Have the addresses the site's pages link to checked (decision 0205), once at a time. After a weekly
    read nobody waits for it, and its job says so as that read's does."""
    waiting = Job.objects.in_workspace(site.workspace_id).filter(
        kind=LINKS_JOB, status=Job.Status.QUEUED, payload__site_id=str(site.id)
    )
    about = {"site_id": str(site.id)}
    if not waiting.exists():
        jobs.enqueue(site.workspace, LINKS_JOB, about | ({"free": True} if free else {}))
    elif not free:
        waiting.update(payload=about)


def failed(job: Job) -> None:
    error = (job.result or {}).get("error") or FAILED
    Site.objects.in_workspace(job.workspace).filter(
        id=job.payload.get("site_id"), index_status__in=BUSY
    ).update(index_status=Site.FindStatus.FAILED, index_error=error[:500])
