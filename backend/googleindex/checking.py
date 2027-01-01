"""Asking Google about each of a site's pages in turn, and keeping what it says. See
docs/decisions/0195.

A site's turn comes round a few times a day while its switch is on (docs/decisions/0082). Each
turn checks the pages not checked yet today, those that matter most first, until the site's
share of the day's allowance is used. Every answer is kept in a transaction of its own and the
order is worked out from when each page was last asked about, so a turn that stops anywhere is
picked up where it stopped.

Nobody is at the keyboard: like an automatic import, this has the workspace's authority. The
switch is on, the site uses the property, and Google is still connected.

Locks: the workspace and the job (`jobs.leased`), the site, then the page. The count of
Google's allowance is taken before each request, in a transaction of its own that holds nothing else.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import chain, zip_longest
from urllib.parse import urlsplit
from uuid import UUID

from django.db import transaction
from django.db.models import Count, F, Q
from django.utils import timezone

from accounts.models import Workspace
from alerts import runs
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googledata import console, google, importing, properties, sitepages
from googledata import pages as search_pages
from googledata.models import Property, SiteProperty
from googledata.properties import GOOGLE_ZONE, domain_of, google_today, of_site
from sites.models import Page, Site, SitePage

from . import allowance, inspection
from .models import (
    STATE,
    IndexChange,
    IndexDay,
    PageIndex,
    Sitemap,
    SitemapCheck,
    SitemapPage,
    SiteShare,
)

log = logging.getLogger(__name__)

JOB = "check_google_index"
EVERY = timedelta(hours=6)
# How long one job works before other sites get a turn.
SLICE_SECONDS = 5 * 60
# After Google asks for a pause, or doesn't answer. Doubled each time in a row.
PAUSE = timedelta(minutes=2)
PAUSE_MAX = timedelta(hours=4)
# A page this new that Google hasn't indexed goes first.
NEW_FOR = timedelta(days=30)
# How long a page has clicks for it to go first.
CLICK_DAYS = 28
NEVER = datetime(1970, 1, 1, tzinfo=UTC)
Problem = SiteShare.Problem
# These wait for a person. A site with one can't use its part of the allowance.
LASTING = (Problem.CONNECT, Problem.RECONNECT, Problem.KEYS, Problem.API_OFF, Problem.NO_ACCESS)
# One page can fail for itself: Google says the same of a page outside a property as of a property
# it won't let us read, and can fail on one page alone. This many in a row may be more than that.
IN_A_ROW = 3
BAD_ADDRESS = "Google didn't accept this address."
NO_ANSWER = "Google gave no answer for this page. It is asked again later."
# When a page that got no answer has another turn. Just under `EVERY`, so it is the next one.
ASK_AGAIN = timedelta(hours=5)


class NoProperty(Exception):
    """The site uses no Search Console property to ask through."""


class _Over(Exception):
    """The switch is off, or the site has gone."""


class _Share(Exception):
    """This job has had its time."""


# --- which pages, in what order -----------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    id: UUID
    address: str
    clicks: int
    first_seen: datetime
    # When it was last asked about.
    tried: datetime | None = None
    indexed: bool | None = None
    # The last time it was asked about there was no answer, which can be different later.
    failed: bool = False
    # The property it was asked about through then.
    through: str = ""

    def goes_first(self, now: datetime) -> bool:
        """Pages people arrive on, and new ones until Google has them."""
        return self.clicks > 0 or (now - self.first_seen < NEW_FOR and not self.indexed)


def holds(site_url: str, address: str) -> bool:
    """Whether Google takes an address as part of a property."""
    domain = domain_of(site_url)
    if domain is None:
        return address.startswith(site_url)
    host = (urlsplit(address).hostname or "").lower()
    return host == domain or host.endswith("." + domain)


def by_property(used: list[Property], pages: Iterable[Candidate]) -> dict[Property, list[Candidate]]:
    """Each page under the most specific of the site's properties that has it, as each property
    has an allowance of its own. `used` has the most specific first."""
    found: dict[Property, list[Candidate]] = {p: [] for p in used}
    for page in pages:
        own = next((p for p in used if holds(p.site_url, page.address)), None)
        if own is not None:
            found[own].append(page)
    return found


def in_turn(pages: list[Candidate], room: int, now: datetime) -> list[Candidate]:
    """The pages to check next. Those that go first do so when there is room for all of them.
    When there isn't, every other check is for the rest, or those would never have a turn. In
    each group the one asked about longest ago is next."""
    first = [p for p in pages if p.goes_first(now)]
    rest = [p for p in pages if not p.goes_first(now)]
    first.sort(key=lambda p: (p.tried or NEVER, -p.clicks, p.address))
    rest.sort(key=lambda p: (p.tried or NEVER, p.address))
    if len(pages) <= room:
        return first + rest
    pairs = chain.from_iterable(zip_longest(first, rest))
    return [p for p in pairs if p is not None][: max(0, room)]


def clicks_of(workspace: Workspace, site_id: UUID) -> dict[UUID, int]:
    last = search_pages._last_day(workspace, site_id)
    if last is None:
        return {}
    period = (last - timedelta(days=CLICK_DAYS - 1), last)
    found = sitepages.figures_by_page(workspace, site_id, [period])
    return {page: figures["clicks"] or 0 for page, figures in found.items()}


def listed(workspace: Workspace, site_id: UUID):
    """The site's pages, as the Pages screen lists them."""
    own = SitePage.objects.in_workspace(workspace).filter(site_id=site_id).values("page_id")
    return Page.objects.in_workspace(workspace).filter(id__in=own, excluded=False)


def candidates(workspace: Workspace, site_id: UUID) -> list[Candidate]:
    rows = PageIndex.objects.in_workspace(workspace).filter(page_id__in=listed(workspace, site_id))
    # One at another address since has not been asked about.
    known = {
        (page, address): (tried, indexed, error == NO_ANSWER, through)
        for page, address, tried, indexed, error, through in rows.values_list(
            "page", "address", "tried", "indexed", "error", "through"
        )
    }
    clicks = clicks_of(workspace, site_id)
    return [
        Candidate(id_, address, clicks.get(id_, 0), seen, *known.get((id_, address), ()))
        for id_, address, seen in listed(workspace, site_id).values_list("id", "address", "first_seen")
    ]


def start_of(day: date) -> datetime:
    """The moment Google's day begins, in Pacific time."""
    return datetime.combine(day, datetime.min.time(), GOOGLE_ZONE)


# --- a site's share -----------------------------------------------------------------------


def share_of(key: str, share_id: UUID) -> int:
    """The site's part of a property's checks for the day. The sites can be in different
    workspaces, as Google counts them together: only how many pages each has is read."""
    today = google_today()
    rows = _sharing(key).exclude(~Q(id=share_id) & Q(problem__in=LASTING))
    # One that hasn't had a turn yet today wants each of its pages checked.
    wanted = {
        id_: needs if day == today else pages
        for id_, day, needs, pages in rows.values_list("id", "day", "wanted", "pages")
    }
    return allowance.split(wanted, allowance.BY_ITSELF).get(share_id, 0)


def _sharing(key: str):
    return SiteShare.objects.filter(key=key, day__gte=allowance.since(google_today()))


def due_today(pages: list[Candidate], key: str) -> list[Candidate]:
    """Those not asked about yet on Google's day, or not answered some hours ago, or not answered
    through another property than this one."""
    today, lately = start_of(google_today()), timezone.now() - ASK_AGAIN
    return [
        p
        for p in pages
        if p.tried is None or p.tried < today or (p.failed and (p.tried < lately or p.through != key))
    ]


def _keep_shares(job: Job, site_id: UUID, found: dict[Property, list[Candidate]]) -> dict[str, SiteShare]:
    """Write down what the site has to check through each property, by the property's name."""
    now, today = timezone.now(), google_today()
    with jobs.leased(job):
        _hold(job, site_id)
        own = SiteShare.objects.in_workspace(job.workspace_id).filter(site_id=site_id)
        own.exclude(site_url__in=[p.site_url for p in found]).delete()
        rows = {row.site_url: row for row in own.select_for_update().order_by("id")}
        for prop, pages in found.items():
            row = rows.get(prop.site_url) or SiteShare(
                workspace_id=job.workspace_id,
                site_id=site_id,
                site_url=prop.site_url,
                key=allowance.key_of(prop.site_url),
                day=today,
            )
            if row.day != today:
                row.day, row.used = today, 0
            row.pages, row.first = len(pages), sum(p.goes_first(now) for p in pages)
            row.wanted = row.used + len(due_today(pages, row.key))
            row.save()
            rows[prop.site_url] = row
        return rows


def _hold(job: Job, site_id: UUID) -> None:
    """The site, held against being deleted, while its switch is on. Inside `jobs.leased`."""
    sites = Site.objects.in_workspace(job.workspace_id).select_for_update(no_key=True)
    if sites.filter(id=site_id).first() is None or not is_on(job.workspace_id, site_id):
        raise _Over


def is_on(workspace, site_id: UUID) -> bool:
    return Schedule.objects.in_workspace(workspace).filter(kind=JOB, subject=site_id, on=True).exists()


# --- the job ------------------------------------------------------------------------------


def run(job: Job) -> None:
    from . import checks, sitemaps

    site_id = UUID(job.payload["subject"])
    going = Job.objects.in_workspace(job.workspace_id).filter(
        kind=JOB, status=Job.Status.RUNNING, payload__subject=str(site_id), created__lt=job.created
    )
    if going.exists():
        # With more than one worker thread. That one covers this turn.
        return
    # Read before anything is asked: a turn that comes while this one works starts afresh.
    due = _due(job)
    if is_on(job.workspace_id, site_id):
        # First, as this makes way for it: a turn cut short after a page would lose count of those
        # Google refuses in a row.
        sitemaps.start_if_due(job.workspace, site_id)
    if _someone_waits():
        # Goes to the back of the queue, so theirs is next.
        _again(job, timezone.now(), _still_over(job), due, bool(job.payload.get("told")))
        return
    try:
        turn = _Turn(job, site_id)
        again = turn.take()
    except _Over:
        return
    # What a job before this one was told in the same turn, and the alerts weren't.
    told = turn.told or bool(job.payload.get("told"))
    if again is None or (told and again > timezone.now()):
        # Not between two parts of one turn, nor after each pause that brought nothing.
        checks.look_again(job, site_id)
        told = False
    if again is not None:
        _again(job, again, turn.over, due, told)


def _someone_waits() -> bool:
    from . import chosen, sitemaps

    # A site's sitemaps are read once a day, or because someone asked.
    return chosen.waiting(sitemaps.JOB)


def _promised(key: str) -> int:
    from . import chosen

    return chosen._promised()[key]


def _still_over(job: Job) -> set[str]:
    """What the job before left for the next turn, unless that turn has come."""
    until = job.payload.get("over_until")
    if not until or timezone.now() >= datetime.fromisoformat(until):
        return set()
    return set(job.payload.get("over", []))


def _due(job: Job) -> datetime | None:
    """When the site's next turn is."""
    turns = Schedule.objects.in_workspace(job.workspace_id).filter(kind=JOB, subject=job.payload["subject"])
    return turns.values_list("due", flat=True).first()


def _again(job: Job, when: datetime, over: Iterable[str], due: datetime | None, told: bool = False) -> None:
    """End this job and queue one that goes on, behind those of other sites. It leaves the
    properties that are `over` alone until the next turn is `due`, though this job may still be
    waiting then and stand for it."""
    with jobs.leased(job):
        _queue(job.workspace, job.payload["subject"], when, over, due, told)
        jobs.finish(job)


def _queue(
    workspace: Workspace,
    subject: str,
    when: datetime,
    over: Iterable[str] = (),
    until: datetime | None = None,
    told: bool = False,
) -> None:
    """Have the site's turn go on at `when`, by the job already waiting to if there is one."""
    waiting = Job.objects.in_workspace(workspace).filter(
        kind=JOB, status=Job.Status.QUEUED, payload__subject=subject
    )
    if not waiting.exists():
        left = {"over": sorted(over), "over_until": until.isoformat()} if over and until else {}
        if told:
            left["told"] = True
        made = jobs.enqueue(workspace, JOB, {"subject": subject, **left})
        waiting = waiting.filter(id=made.id)
    elif told:
        # The schedule can have queued one meanwhile, which knows nothing of this one's answers.
        for row in list(waiting):
            waiting.filter(id=row.id).update(payload=row.payload | {"told": True})
    # Set apart: the field fills itself in when a row is made.
    waiting.update(run_after=when)


class _Turn:
    """One job's share of a site's checks."""

    def __init__(self, job: Job, site_id: UUID) -> None:
        self.job, self.site_id = job, site_id
        self.workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
        self.started = time.monotonic()
        # Pages asked about, and whether Google answered for any.
        self.kept, self.told = 0, False
        self.day = google_today()
        # The last page Google answered for, and those in a row it didn't.
        self.answered: Candidate | None = None
        self.failed: list[UUID] = []
        self.last: google.GoogleError | None = None
        # Properties that can't be asked through until the next turn.
        self.over: set[str] = _still_over(job)

    def alive(self) -> None:
        jobs.heartbeat(self.job)
        if not is_on(self.workspace, self.site_id):
            raise _Over

    def uses(self, prop: Property) -> None:
        """Asking through a property ends when it is taken off the site."""
        links = SiteProperty.objects.in_workspace(self.workspace)
        if not links.filter(site_id=self.site_id, property_id=prop.id).exists():
            raise importing._Stopped

    def take(self) -> datetime | None:
        """Check what there is to check, and say when to go on, if not at the next turn."""
        self.alive()
        found = by_property(of_site(self.workspace, self.site_id), candidates(self.workspace, self.site_id))
        shares = _keep_shares(self.job, self.site_id, found)
        waits: list[datetime] = []
        try:
            for prop, pages in found.items():
                share = shares[prop.site_url]
                if share.key in self.over:
                    continue
                if share.paused_until and share.paused_until > timezone.now():
                    waits.append(share.paused_until)
                elif pages:
                    wait = self.through(prop, share, pages)
                    waits += [wait] if wait else []
        except _Share:
            return timezone.now()
        finally:
            if self.told or self.others_told():
                keep_day(self.job, self.site_id, self.day)
        return min(waits, default=None)

    def others_told(self) -> bool:
        """Whether another site that has some of these pages, or a person, got the day's answers."""
        pages = listed(self.workspace, self.site_id)
        rows = PageIndex.objects.in_workspace(self.workspace).filter(page_id__in=pages)
        return rows.filter(checked__gte=start_of(self.day)).exists()

    def through(self, prop: Property, share: SiteShare, pages: list[Candidate]) -> datetime | None:
        """Check pages through one property. A time to go on at when Google wants a pause."""
        room = share_of(share.key, share.id) - share.used
        due = due_today(pages, share.key)
        try:
            source = importing._Google(self.workspace, prop.id)
            self.answered, self.failed, self.last = None, [], None
            if due or share.problem:
                # Before any page: not being let in says nothing of the page.
                source.check()
            let_in = share.problem in (Problem.CONNECT, Problem.RECONNECT, Problem.KEYS)
            asking = share.problem in (Problem.NO_ACCESS, Problem.API_OFF)
            if let_in or (share.problem and not due and not asking):
                # At once, as a site with a lasting problem has no part of the day's checks, and
                # with none it might never have the answer that shows the problem is over.
                self.clear(share)
            for page in in_turn(due, room, timezone.now()):
                # Not while Google may have stopped answering: the count of those in a row would
                # start again with the next job.
                may_end = self.kept and not self.failed
                if google_today() != self.day or (
                    may_end and (time.monotonic() - self.started > SLICE_SECONDS or _someone_waits())
                ):
                    raise _Share
                if not self.asked_since(share, page):
                    self.attempt(prop, share, source, page, pages)
            refused_all = self.last is not None and self.answered is None
            if refused_all and not isinstance(self.last, console.BadRequest):
                self.blame(prop, share, source, pages)
        except allowance.Paused as e:
            return self.stopped(share, Problem.QUOTA, e.until)
        except allowance.UsedUp:
            # Another workspace's sites, or someone's own checks, had the rest.
            return None
        except importing._Reconnected:
            raise _Share from None
        except importing._Stopped:
            # The property has gone since.
            return None
        except jobs.JobFailed:
            return self.stopped(share, Problem.CONNECT)
        except google.GoogleError as e:
            return self.stopped(share, problem_of(e))
        return None

    def asked_since(self, share: SiteShare, page: Candidate) -> bool:
        """Whether a job of another site that has this page got to it first."""
        rows = PageIndex.objects.in_workspace(self.workspace).filter(page_id=page.id, address=page.address)
        row = rows.first()
        if row is None or (row.error == NO_ANSWER and row.through != share.key):
            return False
        return page.tried is None or row.tried > page.tried

    def attempt(
        self,
        prop: Property,
        share: SiteShare,
        source: importing._Google,
        page: Candidate,
        pages: list[Candidate],
    ) -> None:
        """Check a page. One with no answer goes behind the others, or it would always be next."""
        asked = timezone.now()
        try:
            self.one(prop, share, source, page)
        except (console.BadRequest, console.NoAccess, google.Unreachable) as e:
            bad = isinstance(e, console.BadRequest)
            self.keep(prop, share, page, asked, None, BAD_ADDRESS if bad else NO_ANSWER)
            self.last = e
            self.failed.append(page.id)
            if len(self.failed) >= IN_A_ROW:
                self.blame(prop, share, source, pages)

    def blame(
        self, prop: Property, share: SiteShare, source: importing._Google, pages: list[Candidate]
    ) -> None:
        """Raise what the last pages failed with, unless it was for themselves: then a page the
        property is known to have still gets an answer."""
        if isinstance(self.last, console.NoAccess | console.BadRequest):
            known = [p for p in pages if p.indexed is not None and p.id not in self.failed]
            sure = self.answered or max(known, key=lambda p: p.tried or NEVER, default=None)
            if sure is not None:
                self.one(prop, share, source, sure)
                return
        raise self.last

    def one(self, prop: Property, share: SiteShare, source: importing._Google, page: Candidate) -> None:
        def ready() -> None:
            """Before each request, retries too: the allowance is counted, and this still wanted."""
            self.alive()
            self.uses(prop)
            # Whether a lasting problem is over is asked from what is kept back, as the other
            # sites may use the rest.
            most = allowance.A_DAY if share.problem in LASTING else allowance.BY_ITSELF
            # What people chose and still wait for is theirs, with another thread on it.
            wait_for(prop.site_url, min(most, allowance.A_DAY - _promised(share.key)), self.alive)

        def ask(token: str) -> dict:
            ready()
            return inspection.inspect(token, prop.site_url, page.address, ready)

        asked = timezone.now()
        answer = source.ask(ask)
        self.answered, self.failed, self.last, self.told = page, [], None, True
        self.keep(prop, share, page, asked, answer)
        self.clear(share)

    def keep(
        self,
        prop: Property,
        share: SiteShare,
        page: Candidate,
        asked: datetime,
        answer: dict | None,
        error: str = "",
    ) -> None:
        with jobs.leased(self.job):
            _hold(self.job, self.site_id)
            self.uses(prop)
            if answer is None:
                refused(self.workspace.id, page.id, page.address, asked, error, share.key)
            else:
                keep_answer(self.workspace.id, page.id, page.address, asked, answer)
            share.used += 1
            own = SiteShare.objects.in_workspace(self.workspace).filter(id=share.id)
            own.update(used=share.used)
        self.kept += 1

    def clear(self, share: SiteShare) -> None:
        """Google answers, so whatever was wrong no longer is."""
        if share.problem or share.pauses:
            share.problem, share.pauses, share.paused_until = Problem.NONE, 0, None
            with jobs.leased(self.job):
                _hold(self.job, self.site_id)
                own = SiteShare.objects.in_workspace(self.workspace).filter(id=share.id)
                own.update(problem=share.problem, pauses=0, paused_until=None)

    def stopped(self, share: SiteShare, problem: str, until: datetime | None = None) -> datetime | None:
        """Say what is wrong, on the site's own row. Only a pause ends by itself: `until` when
        another site was told to wait, or longer each time in a row."""
        if until is None and problem in (Problem.QUOTA, Problem.UNREACHABLE):
            until = timezone.now() + min(PAUSE * 2 ** min(share.pauses, 10), PAUSE_MAX)
            if problem == Problem.QUOTA:
                allowance.pause(share.site_url, until)
        if until is None:
            self.over.add(share.key)
        with jobs.leased(self.job):
            _hold(self.job, self.site_id)
            own = SiteShare.objects.in_workspace(self.workspace).filter(id=share.id)
            own.update(problem=problem, pauses=share.pauses + 1 if until else 0, paused_until=until)
        return until


def wait_for(site_url: str, most: int, alive) -> None:
    """Count one inspection of the property, once the minute has room for it."""
    while wait := allowance.take(site_url, most):
        time.sleep(min(wait, 10))
        alive()


def problem_of(e: google.GoogleError) -> str:
    if isinstance(e, console.QuotaUsed):
        return Problem.QUOTA
    if isinstance(e, console.NoAccess):
        return Problem.NO_ACCESS
    if isinstance(e, console.ApiOff):
        return Problem.API_OFF
    if isinstance(e, google.KeysRefused):
        return Problem.KEYS
    if isinstance(e, google.Withdrawn):
        return Problem.RECONNECT
    return Problem.UNREACHABLE


# --- writing ------------------------------------------------------------------------------


def _page(workspace_id, page_id: UUID) -> bool:
    """Hold the page. The caller holds the workspace."""
    rows = Page.objects.in_workspace(workspace_id).select_for_update(no_key=True)
    return rows.filter(id=page_id).first() is not None


def refused(workspace_id, page_id: UUID, address: str, asked: datetime, error: str, through: str) -> None:
    """Google gave no answer for this address. What it said of it before stays, and the next has
    its turn. The page's last address is another matter: nothing is known of this one."""
    if not _page(workspace_id, page_id):
        return
    rows = PageIndex.objects.in_workspace(workspace_id).filter(page_id=page_id)
    if rows.filter(tried__gt=asked).exists():
        # Asked about again since, at this address or its new one.
        return
    if not rows.filter(address=address).update(tried=asked, error=error, through=through):
        rows.delete()
        PageIndex.objects.create(
            workspace_id=workspace_id,
            page_id=page_id,
            address=address,
            tried=asked,
            error=error,
            through=through,
        )


def keep_answer(workspace_id, page_id: UUID, address: str, asked: datetime, answer: dict) -> None:
    """Keep Google's answer for a page, and a row for the change if its state is another. The
    caller's transaction holds the workspace."""
    if not _page(workspace_id, page_id):
        return
    row = PageIndex.objects.in_workspace(workspace_id).filter(page_id=page_id).first()
    if row is None:
        row = PageIndex(workspace_id=workspace_id, page_id=page_id)
    elif row.checked is not None and row.checked > asked:
        # Someone's own check overtook this one.
        return
    now = inspection.state(answer)
    # An address new to the page has a story of its own.
    first = row.checked is None or row.address != address
    if first or any(getattr(row, name) != now[name] for name in STATE):
        IndexChange.objects.create(
            workspace_id=workspace_id,
            page_id=page_id,
            seen=asked,
            address=address,
            was_indexed=None if first else row.indexed,
            **now,
        )
        row.changed = asked
    for name in STATE:
        setattr(row, name, now[name])
    row.crawled, row.crawled_as = inspection.crawl(answer)
    row.address, row.answer, row.error, row.through = address, answer, "", ""
    row.checked = row.tried = asked
    row.first_checked = asked if first else row.first_checked
    row.save()


def counts(workspace: Workspace, site_id: UUID) -> dict:
    """How the site's pages stand by Google's last answers. An answer that doesn't say, or for an
    address the page no longer has, leaves it unknown."""
    pages = listed(workspace, site_id)
    known = PageIndex.objects.in_workspace(workspace).filter(
        page_id__in=pages, address=F("page__address"), indexed__isnull=False
    )
    totals = known.aggregate(checked=Count("id"), indexed=Count("id", filter=Q(indexed=True)))
    reasons: dict[str, int] = defaultdict(int)
    for coverage, n in known.values_list("coverage").annotate(n=Count("id")).order_by():
        reasons[coverage] += n
    return {"pages": pages.count(), **totals, "reasons": dict(sorted(reasons.items()))}


def keep_day(job: Job, site_id: UUID, day: date) -> None:
    """Write how the site stands on `day`, in place of what was written earlier in it."""
    with jobs.leased(job):
        rows = Site.objects.in_workspace(job.workspace_id).select_for_update(no_key=True)
        if rows.filter(id=site_id).first() is None:
            return
        found = counts(job.workspace, site_id)
        IndexDay.objects.in_workspace(job.workspace_id).update_or_create(
            site_id=site_id,
            day=day,
            defaults=found,
            create_defaults={"workspace_id": job.workspace_id, **found},
        )


# --- the switch, and how it stands --------------------------------------------------------


def switch(workspace: Workspace, user_id, site_id: UUID, on: bool) -> None:
    """Have the site's pages checked by themselves from now on, or no more. What is known stays."""
    with transaction.atomic():
        properties._begin(workspace, user_id, site_id)
        if on and not of_site(workspace, site_id):
            raise NoProperty
        if on and not is_on(workspace, site_id):
            waiting = Job.objects.in_workspace(workspace).filter(
                kind=JOB, status=Job.Status.QUEUED, payload__subject=str(site_id)
            )
            # One that was going on with the turn before would leave out what was refused then.
            waiting.update(payload={"subject": str(site_id)})
            _queue(workspace, str(site_id), timezone.now())
        schedules.switch(workspace, JOB, site_id, on)
        if not on:
            # What it hasn't used goes to the other sites at once. What it has still counts, or
            # starting again would give it a second share of the day.
            SiteShare.objects.in_workspace(workspace).filter(site_id=site_id).update(
                pages=0, first=0, wanted=F("used"), problem=Problem.NONE, pauses=0, paused_until=None
            )
            # Nothing would say any more that its alerts are over.
            runs.again(workspace, site_id, ["indexing"])


def leave(workspace: Workspace, site_id: UUID) -> None:
    """Take out what is kept for a site that is being deleted, in the caller's transaction."""
    schedules.drop(workspace.id, JOB, site_id)
    lists = Sitemap._base_manager.filter(workspace_id=workspace.id, site_id=site_id)
    held = SitemapPage._base_manager.filter(workspace_id=workspace.id, sitemap_id__in=lists.values("id"))
    held._raw_delete(held.db)
    for model in (SiteShare, IndexDay, Sitemap, SitemapCheck):
        rows = model._base_manager.filter(workspace_id=workspace.id, site_id=site_id)
        rows._raw_delete(rows.db)


def standing(workspace: Workspace, site_id: UUID) -> dict:
    """What the site has checked, what is in the way, and how long a round takes."""
    asked_through = of_site(workspace, site_id)
    row = Schedule.objects.in_workspace(workspace).filter(kind=JOB, subject=site_id).first()
    on = row is not None and row.on
    now = timezone.now()
    found = by_property(asked_through, candidates(workspace, site_id))
    shares = {s.site_url: s for s in SiteShare.objects.in_workspace(workspace).filter(site_id=site_id)}
    used = allowance.used([p.site_url for p in asked_through])
    today = google_today()
    through, days = [], []
    for prop, pages in found.items():
        share = shares.get(prop.site_url)
        first = sum(p.goes_first(now) for p in pages)
        part = _part(allowance.key_of(prop.site_url), site_id, len(pages))
        days.append(allowance.round_days(first, len(pages) - first, part))
        through.append(
            {
                "site_url": prop.site_url,
                "pages": len(pages),
                "share": part,
                "checked_today": share.used if share and share.day == today else 0,
                "limit": allowance.A_DAY,
                "used": used[prop.site_url],
                "problem": share.problem if share and on else "",
                "paused_until": share.paused_until if share and on else None,
            }
        )
    totals = counts(workspace, site_id)
    inside = sum(len(pages) for pages in found.values())
    active = Job.objects.in_workspace(workspace).filter(kind=JOB, payload__subject=str(site_id))
    return {
        "state": "connect" if not asked_through else "on" if on else "off",
        # Waiting for a worker counts, or it would seem to have stopped between two jobs.
        "checking": active.filter(
            Q(status=Job.Status.RUNNING) | Q(status=Job.Status.QUEUED, run_after__lte=now)
        ).exists(),
        "next_due": row.due if on else None,
        "pages": totals["pages"],
        "checked": totals["checked"],
        "indexed": totals["indexed"],
        "outside": totals["pages"] - inside,
        "waiting": sum(p.indexed is None for pages in found.values() for p in pages),
        # The slowest property's: only then has every page had its turn.
        "round_days": None if None in days or (totals["pages"] and not inside) else max(days, default=0),
        "properties": through,
        # Without these nobody can say which pages have clicks, so only new ones go first.
        "has_figures": search_pages._last_day(workspace, site_id) is not None,
    }


def _part(key: str, site_id: UUID, pages: int) -> int:
    """The site's share if it were checked now, whether or not it is yet."""
    recent = _sharing(key).exclude(problem__in=LASTING)
    wanted = {**dict(recent.values_list("site_id", "pages")), site_id: pages}
    return allowance.split(wanted, allowance.BY_ITSELF)[site_id]
