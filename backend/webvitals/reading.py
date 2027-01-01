"""Asking Google how a site and each of its pages felt to real people, once a week. See
docs/decisions/0199.

Google gives a new week every Monday. A site's turn comes round each day, so new pages and what a
turn before didn't get to aren't left for a week, and asks only about what has no answer from
since the last one was due. The whole site goes first, then the pages with the most clicks.

Locks: the workspace and the job (`jobs.leased`), then the site, then the page. Nothing is held
while Google is asked.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from accounts.models import Workspace
from alerts import runs
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googledata import properties
from googleindex import checking as google_index
from googleindex.chosen import stand_aside
from sites.models import Page, Site

from . import crux
from .models import Form, Measured, Pace, PageVitals, Problem, SiteVitals, VitalsCheck

JOB = "read_web_vitals"
EVERY = timedelta(days=1)
ACTIVE = (Job.Status.QUEUED, Job.Status.RUNNING)
# Half of the 150 Google allows a project: a minute of ours starts at any moment, so two can fall
# in one of Google's.
A_MINUTE = 75
MINUTE = timedelta(minutes=1)
# How long before another site waiting gets its turn.
SLICE_SECONDS = 5 * 60
PAUSE = timedelta(minutes=15)
# This many addresses in a row without an answer is Google not answering.
IN_A_ROW = 5
ALERTS = "web-vitals"
NO_ANSWER, BAD_ADDRESS = "no-answer", "bad-address"


class NoKey(Exception):
    """The install has no key to ask with."""


class _Over(Exception):
    """It was turned off, or the site has gone."""


@dataclass(frozen=True)
class Target:
    """One thing to ask about. The whole host when it has no page."""

    page: UUID | None
    address: str
    form: str

    def asks(self) -> dict[str, str]:
        return {"origin" if self.page is None else "url": self.address}


def origin_of(site: Site) -> str:
    parts = urlsplit(site.home)
    return f"{parts.scheme}://{parts.netloc}"


def released(now: datetime) -> datetime:
    """When the last week was out for certain: Google aims for Monday at about 04:00 UTC and
    promises no time, so a day later."""
    start = now.astimezone(UTC).replace(hour=4, minute=0, second=0, microsecond=0)
    out = start - timedelta(days=(start.weekday() - 1) % 7)
    return out if out <= now else out - timedelta(days=7)


def targets(workspace: Workspace, site: Site, now: datetime) -> list[Target]:
    """What to ask about now, in turn."""
    clicks = google_index.clicks_of(workspace, site.id)
    pages = list(google_index.listed(workspace, site.id).values_list("id", "address"))
    pages.sort(key=lambda p: (-clicks.get(p[0], 0), p[1]))
    listed = google_index.listed(workspace, site.id).values("id")
    known = _known(SiteVitals.objects.in_workspace(workspace).filter(site_id=site.id), "site_id")
    known |= _known(PageVitals.objects.in_workspace(workspace).filter(page_id__in=listed), "page_id")
    last = released(now)
    return [
        Target(page, address, form)
        for page, address in [(None, origin_of(site)), *pages]
        for form in Form.values
        if _due(known.get((page or site.id, form)), address, last, now)
    ]


def _known(rows, of: str) -> dict[tuple[UUID, str], tuple[str, datetime, str]]:
    found = rows.values_list(of, "form", "address", "tried", "error")
    return {(id_, form): (address, tried, error) for id_, form, address, tried, error in found}


def _due(known: tuple[str, datetime, str] | None, address: str, last: datetime, now: datetime) -> bool:
    if known is None or known[0] != address or known[1] < last:
        return True
    return known[2] == NO_ANSWER and now - known[1] > EVERY / 2


# --- the job ------------------------------------------------------------------------------


def run(job: Job) -> None:
    site_id = UUID(job.payload["subject"])
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    going = _of_site(workspace, site_id).filter(status=Job.Status.RUNNING, created__lt=job.created)
    if site is None or not crux.ready() or going.exists():
        return
    try:
        _read(job, workspace, site)
    except _Over:
        return


def _read(job: Job, workspace: Workspace, site: Site) -> None:
    started = time.monotonic()

    def before() -> None:
        jobs.heartbeat(job)
        if not is_on(workspace, site.id):
            raise _Over
        while wait := _take():
            time.sleep(min(wait, 10))
            jobs.heartbeat(job)

    failed, answered = 0, False
    # Google often has no answer for one odd page, which says nothing of the rest.
    unheard: set[str] = set()
    # Google has answered for this week, perhaps before this made way for another site.
    heard = _heard(workspace, site.id, released(timezone.now()))

    def silent() -> bool:
        return not answered and not heard and (origin_of(site) in unheard or len(unheard) > 1)

    def answer() -> None:
        """Google answers again, so what was in the way isn't said for the rest of the round."""
        nonlocal failed, answered
        failed = 0
        if not answered and _problem(job.workspace_id, site.id):
            _note(job, site.id, Problem.NONE)
        answered = True

    problem, later = Problem.NONE, None
    for n, target in enumerate(targets(workspace, site, timezone.now())):
        # Never before the first, or two waiting sites would only make way for each other. Nor while
        # Google may have stopped answering: the count of those in a row would start again.
        unsure = failed and (heard or answered)
        if n and not unsure and time.monotonic() - started > SLICE_SECONDS and _another_waits():
            if silent():
                # Its turn would only be spent on asking in vain.
                problem = Problem.UNREACHABLE
                break
            if answered:
                _note(job, site.id, Problem.NONE)
            stand_aside(job)
        asked = timezone.now()
        try:
            found = crux.ask(target.asks(), target.form, before)
        except crux.KeyRefused:
            problem = Problem.KEY
            break
        except crux.ApiOff:
            problem = Problem.API_OFF
            break
        except crux.QuotaUsed:
            problem, later = Problem.QUOTA, timezone.now() + PAUSE
            break
        except crux.BadAddress:
            _keep(job, site.id, target, asked, None, BAD_ADDRESS)
            answer()
            continue
        except crux.Unreachable:
            _keep(job, site.id, target, asked, None, NO_ANSWER)
            unheard.add(target.address)
            failed += 1
            if failed >= IN_A_ROW:
                problem = Problem.UNREACHABLE
                break
            continue
        _keep(job, site.id, target, asked, found)
        answer()
    if silent() and not problem:
        # Fewer were due than it takes to stop, but nothing came back at all.
        problem = Problem.UNREACHABLE
    _note(job, site.id, problem)
    if not problem:
        # Only a whole round: one cut short would leave pages out.
        with jobs.leased(job):
            runs.queue(workspace, [site.id], ALERTS, anew=True)
    if later is not None:
        with jobs.leased(job):
            waiting = _of_site(workspace, site.id).filter(status=Job.Status.QUEUED)
            if not waiting.exists():
                jobs.enqueue(workspace, JOB, {"subject": str(site.id)})
            # Set apart: the field fills itself in when a row is made.
            waiting.update(run_after=later)
            jobs.finish(job)


def _heard(workspace: Workspace, site_id: UUID, since: datetime) -> bool:
    listed = google_index.listed(workspace, site_id).values("id")
    return (
        SiteVitals.objects.in_workspace(workspace).filter(site_id=site_id, checked__gte=since).exists()
        or PageVitals.objects.in_workspace(workspace).filter(page_id__in=listed, checked__gte=since).exists()
    )


def _another_waits() -> bool:
    """Whatever its workspace: the queue is shared."""
    now = timezone.now()
    return Job.objects.filter(kind=JOB, status=Job.Status.QUEUED, run_after__lte=now).exists()


def _take() -> float:
    """Count a request before it is made. 0 when it may go now, or how many seconds to wait."""
    with transaction.atomic():
        Pace.objects.get_or_create(id=1, defaults={"minute": timezone.now()})
        row = Pace.objects.select_for_update().get(id=1)
        # After any wait for the row, and another server's clock can be a little ahead.
        now = timezone.now()
        if not -MINUTE < now - row.minute < MINUTE:
            row.minute, row.in_minute = now, 0
        if row.in_minute >= A_MINUTE:
            return (row.minute + MINUTE - now).total_seconds()
        row.in_minute += 1
        row.save()
    return 0.0


def _hold(job: Job, site_id: UUID) -> None:
    """The site, held against being deleted, while its switch is on. Inside `jobs.leased`."""
    sites = Site.objects.in_workspace(job.workspace_id).select_for_update(no_key=True)
    if sites.filter(id=site_id).first() is None or not is_on(job.workspace_id, site_id):
        raise _Over


def _note(job: Job, site_id: UUID, problem: str) -> None:
    fields = {"tried": timezone.now(), "problem": problem}
    with jobs.leased(job):
        _hold(job, site_id)
        VitalsCheck.objects.in_workspace(job.workspace_id).update_or_create(
            site_id=site_id,
            defaults=fields,
            create_defaults={"workspace_id": job.workspace_id, **fields},
        )


def _keep(
    job: Job, site_id: UUID, target: Target, asked: datetime, found: crux.Figures | None, error: str = ""
) -> None:
    with jobs.leased(job):
        _hold(job, site_id)
        rows: type[Measured] = SiteVitals
        own = {"site_id": site_id}
        if target.page is not None:
            pages = Page.objects.in_workspace(job.workspace_id).select_for_update(no_key=True)
            if pages.filter(id=target.page, address=target.address).first() is None:
                # Gone, or at another address since.
                return
            rows, own = PageVitals, {"page_id": target.page}
        row = rows.objects.in_workspace(job.workspace_id).filter(**own, form=target.form).first()
        if row is None:
            row = rows(workspace_id=job.workspace_id, form=target.form, address=target.address, **own)
        if row.address != target.address:
            # Its past was another address's.
            row.address, row.history, row.checked = target.address, [], None
            fill(row, None)
        row.tried, row.error = asked, error
        if not error:
            fill(row, found)
            row.checked = asked
        row.save()


def fill(row: Measured, found: crux.Figures | None) -> None:
    """Make these the row's figures. With none, only its past stays."""
    latest = found.latest if found else {}
    lcp, inp = latest.get("lcp"), latest.get("inp")
    row.lcp = None if lcp is None else round(lcp)
    row.inp = None if inp is None else round(inp)
    row.cls = latest.get("cls")
    row.spread = found.spread if found else {}
    row.first_day, row.last_day = (found.first_day, found.last_day) if found else (None, None)
    row.measured = found.measured if found and found.measured != row.address else ""
    if found:
        weeks = {w["day"]: w for w in [*row.history, *found.history]}
        row.history = [weeks[day] for day in sorted(weeks)]


# --- the switch ---------------------------------------------------------------------------


def _of_site(workspace, site_id: UUID):
    return Job.objects.in_workspace(workspace).filter(kind=JOB, payload__subject=str(site_id))


def is_on(workspace, site_id: UUID) -> bool:
    return Schedule.objects.in_workspace(workspace).filter(kind=JOB, subject=site_id, on=True).exists()


def is_reading(workspace, site_id: UUID) -> bool:
    waiting = _of_site(workspace, site_id).filter(status=Job.Status.QUEUED, run_after__lte=timezone.now())
    return waiting.exists() or _of_site(workspace, site_id).filter(status=Job.Status.RUNNING).exists()


def switch(workspace: Workspace, user_id, site_id: UUID, on: bool) -> None:
    """Have the site read by itself from now on, or no more. What is known stays."""
    with transaction.atomic():
        properties._begin(workspace, user_id, site_id)
        if on and not crux.ready():
            raise NoKey
        schedules.switch(workspace, JOB, site_id, on)
        if on:
            _afresh(workspace, site_id)
            _start(workspace, site_id)
        else:
            # Nothing would say any more that its alerts are over.
            runs.again(workspace, site_id, [ALERTS])


def again(workspace: Workspace, user_id, site_id: UUID) -> None:
    """Go on now, as after putting right what was in the way."""
    with transaction.atomic():
        properties._begin(workspace, user_id, site_id)
        if not crux.ready():
            raise NoKey
        if is_on(workspace, site_id):
            _afresh(workspace, site_id)
            _start(workspace, site_id)


def _afresh(workspace: Workspace, site_id: UUID) -> None:
    """Someone says it should work now: ask again about what got no answer, without the usual wait."""
    VitalsCheck.objects.in_workspace(workspace).filter(site_id=site_id).update(problem=Problem.NONE)
    listed = google_index.listed(workspace, site_id).values("id")
    long_ago = timezone.now() - EVERY
    own = {"error": NO_ANSWER, "tried__gt": long_ago}
    SiteVitals.objects.in_workspace(workspace).filter(site_id=site_id, **own).update(tried=long_ago)
    PageVitals.objects.in_workspace(workspace).filter(page_id__in=listed, **own).update(tried=long_ago)


def _problem(workspace_id: UUID, site_id: UUID) -> str:
    row = VitalsCheck.objects.in_workspace(workspace_id).filter(site_id=site_id).first()
    return row.problem if row else ""


def _start(workspace: Workspace, site_id: UUID) -> None:
    active = _of_site(workspace, site_id).filter(status__in=ACTIVE)
    if not active.exists():
        jobs.enqueue(workspace, JOB, {"subject": str(site_id)})
    active.filter(status=Job.Status.QUEUED).update(run_after=timezone.now())


def leave(workspace: Workspace, site_id: UUID) -> None:
    """Take out what is kept for a site that is being deleted, in the caller's transaction."""
    schedules.drop(workspace.id, JOB, site_id)
    for model in (SiteVitals, VitalsCheck):
        model._base_manager.filter(workspace_id=workspace.id, site_id=site_id).delete()
