"""Check now: asking Google about the pages someone chose, ahead of those checked by themselves.
See docs/decisions/0196.

It is that person's own request, so it needs their role for as long as it runs, and it may use
all Google allows in a day where the rest leave some. How far it has got is read from when each
page was last asked about, so one that stops part way goes on from there.
"""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timedelta
from typing import NoReturn
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job
from googledata import console, google, importing, properties
from googledata.models import Property, SiteProperty
from googledata.properties import google_today, of_site
from sites.models import Site

from . import allowance, checking, checks, inspection
from .models import PageIndex, SiteShare

JOB = "check_google_index_now"
ACTIVE = (Job.Status.QUEUED, Job.Status.RUNNING)
# How long the screen still says how one ended.
TOLD_FOR = {Job.Status.FAILED: timedelta(days=1), Job.Status.DONE: timedelta(hours=1)}

NO_ACCESS = "The person who started this no longer has access. Start it again."
USED_UP = "Google's checks for today are used up. Choose the rest tomorrow."
CHANGED = "The site's Search Console connection changed. Try again."
# How many pages Google may refuse before it has answered for one, for that to be about the property.
REFUSED_IN_A_ROW = 20
Problem = SiteShare.Problem
WHY = {
    Problem.CONNECT: "Google isn't connected.",
    Problem.RECONNECT: "Google no longer accepts the connection. Reconnect it in Settings.",
    Problem.KEYS: "Google refused this server's keys.",
    Problem.API_OFF: "The Search Console API is off in this server's Google project.",
    Problem.NO_ACCESS: "The connected Google account can't check these pages in Search Console.",
    Problem.QUOTA: "Google says its limit is used up for now. Try again later.",
    Problem.UNREACHABLE: "Google isn't answering. Try again soon.",
}


class Busy(Exception):
    """The pages chosen before are still being checked."""


class Refused(Exception):
    """These can't be checked. The message is for the person who asked."""


def waiting(*also: str) -> bool:
    """Whether someone's own check, or one of the kinds in `also`, is waiting for a worker, in any
    workspace: the queue is shared."""
    return Job.objects.filter(
        kind__in=(JOB, *also), status=Job.Status.QUEUED, run_after__lte=timezone.now()
    ).exists()


def start(workspace: Workspace, user_id, site_id: UUID, page_ids: list[UUID]) -> None:
    with transaction.atomic():
        properties._begin(workspace, user_id, site_id)
        if _of_site(workspace, site_id).filter(status__in=ACTIVE).exists():
            raise Busy
        found = _through(workspace, site_id, set(page_ids))
        pages = [page for some in found.values() for page in some]
        if not pages:
            raise Refused("None of these pages is in the site's Search Console property.")
        inside = {p.id for p in pages}
        outside = checking.listed(workspace, site_id).filter(id__in=set(page_ids) - inside).count()
        if outside:
            few = "1 of these pages is" if outside == 1 else f"{outside:,} of these pages are"
            raise Refused(f"{few} in none of the site's Search Console properties. Choose others.")
        used = allowance.used([p.site_url for p in found])
        promised = _promised()
        through = {}
        for prop, some in found.items():
            key = allowance.key_of(prop.site_url)
            left = max(0, allowance.A_DAY - used[prop.site_url] - promised[key])
            if len(some) > left:
                more = f"only {left:,} more" if left else "no more"
                checks = "check" if left == 1 else "checks"
                when = "Choose fewer pages." if left else "Choose them tomorrow."
                raise Refused(f"Google allows {more} {checks} today for {prop.site_url}. {when}")
            through[key] = len(some)
        jobs.enqueue(
            workspace,
            JOB,
            {
                "subject": str(site_id),
                "requested_by": str(user_id),
                "pages": [str(p.id) for p in pages],
                "through": through,
            },
        )


def _promised() -> dict[str, int]:
    """How many of each property's checks go to what others chose and still wait for. Like the
    allowance it is counted across workspaces, and says only how many."""
    found: dict[str, int] = defaultdict(int)
    waits = Job.objects.filter(kind=JOB, status__in=ACTIVE)
    for through in waits.values_list("payload__through", flat=True):
        for key, pages in (through or {}).items():
            found[key] += pages
    return found


def standing(workspace: Workspace, site_id: UUID) -> dict | None:
    """How the last one is going, or how it ended lately."""
    job = _of_site(workspace, site_id).order_by("-created").first()
    if job is None or (
        job.status not in ACTIVE and (job.finished or job.created) < timezone.now() - TOLD_FOR[job.status]
    ):
        return None
    return {
        "state": job.status,
        "total": len(job.payload["pages"]),
        # Those Google answered for.
        "done": _asked(job).filter(error="").count(),
        # Any other failure's own words are for the log.
        "error": ((job.result or {}).get("error") or "Something went wrong. Try again.")
        if job.status == Job.Status.FAILED
        else "",
    }


def _of_site(workspace, site_id: UUID):
    return Job.objects.in_workspace(workspace).filter(kind=JOB, payload__subject=str(site_id))


def _asked(job: Job):
    return PageIndex.objects.in_workspace(job.workspace_id).filter(
        page_id__in=job.payload["pages"], tried__gte=_since(job)
    )


def _since(job: Job) -> datetime:
    """When it was asked for. One that stood aside is in the queue as if made later."""
    since = job.payload.get("since")
    return datetime.fromisoformat(since) if since else job.created


def _through(workspace, site_id: UUID, wanted: set[UUID]) -> dict[Property, list[checking.Candidate]]:
    """The chosen pages by the property each is asked about through."""
    pages = [
        checking.Candidate(id_, address, 0, seen)
        for id_, address, seen in checking.listed(workspace, site_id)
        .filter(id__in=wanted)
        .order_by("address")
        .values_list("id", "address", "first_seen")
    ]
    return checking.by_property(of_site(workspace, site_id), pages)


class _Trouble(Exception):
    """These pages can't be asked about through their property, for this reason."""


def run(job: Job) -> None:
    site_id = UUID(job.payload["subject"])
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
    started = time.monotonic()

    def alive() -> None:
        jobs.heartbeat(job)
        if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
            raise jobs.Gone
        if not access.can(job.payload["requested_by"], Action.MANAGE, workspace):
            raise jobs.JobFailed(NO_ACCESS)

    alive()
    done = set(_asked(job).values_list("page_id", flat=True))
    left = {UUID(p) for p in job.payload["pages"]} - done
    day, kept, told = google_today(), bool(done), bool(done)
    found = _through(workspace, site_id, left)
    # By property, with those found before it last stood aside.
    trouble: dict[str, str] = dict(job.payload.get("trouble", {}))
    # A page Google answered for through each, before that too.
    heard: dict[str, str] = dict(job.payload.get("heard", {}))
    if (
        sum(len(pages) for pages in found.values())
        < checking.listed(workspace, site_id).filter(id__in=left).count()
    ):
        trouble.setdefault("", CHANGED)
    try:
        for prop, pages in found.items():
            key, silent = allowance.key_of(prop.site_url), 0
            if key in trouble:
                continue
            unasked = {page.id for page in pages}
            before = _through(workspace, site_id, {UUID(heard[key])}).get(prop) if key in heard else None
            try:
                for page, asked, answer in _answers(workspace, site_id, prop, pages, alive, before):
                    if google_today() != day:
                        if kept:
                            checking.keep_day(job, site_id, day)
                        day, kept = google_today(), False
                    _keep(job, site_id, page, asked, answer, key)
                    if isinstance(answer, dict):
                        kept, told, heard[key] = True, True, str(page.id)
                    unasked.discard(page.id)
                    if answer != checking.BAD_ADDRESS:
                        silent = silent + 1 if answer == checking.NO_ANSWER else 0
                    # Not after its last page: what they add up to is yet to be said. Nor while it may
                    # have stopped answering: the count of those in a row would start again.
                    unsure = not unasked or silent
                    if not unsure and time.monotonic() - started > checking.SLICE_SECONDS and waiting():
                        if kept:
                            # Before it is let go of, as the day can end while it waits.
                            checking.keep_day(job, site_id, day)
                            kept = False
                        stand_aside(job, trouble, heard)
            except _Trouble as e:
                # Another property's pages have nothing to do with it.
                trouble[key] = str(e)
    finally:
        if kept:
            checking.keep_day(job, site_id, day)
        if told:
            checks.look_again(job, site_id)
    if trouble:
        raise jobs.JobFailed(next(iter(trouble.values())))


def stand_aside(
    job: Job, trouble: dict[str, str] | None = None, heard: dict[str, str] | None = None
) -> NoReturn:
    """Let every check that waits go first. This one then goes on from where it is, and knows of the
    `trouble` it had and the pages it `heard` about. It ends this attempt: another worker may have the
    job already."""
    with jobs.leased(job):
        now = timezone.now()
        rows = Job.objects.in_workspace(job.workspace_id).filter(id=job.id)
        payload = rows.values_list("payload", flat=True).get()
        payload["since"] = _since(job).isoformat()
        if trouble:
            payload["trouble"] = trouble
        if heard:
            payload["heard"] = heard
        # The queue goes by when each was made.
        rows.update(
            status=Job.Status.QUEUED, payload=payload, created=now, run_after=now, locked=None, attempts=0
        )
    raise jobs.LeaseLost


def _answers(
    workspace: Workspace,
    site_id: UUID,
    prop: Property,
    pages: list[checking.Candidate],
    alive,
    before: list[checking.Candidate] | None = None,
):
    """Google's answer for each page, and when it was asked. For one it won't answer about, why. It
    may have answered for the page in `before` already."""
    # The last page Google answered for, and those in a row it didn't, for the same reason.
    answered: checking.Candidate | None = before[0] if before else None
    failed, last = 0, None

    links = SiteProperty.objects.in_workspace(workspace)

    def ready() -> None:
        alive()
        if not links.filter(site_id=site_id, property_id=prop.id).exists():
            raise importing._Stopped
        checking.wait_for(prop.site_url, allowance.A_DAY, alive)

    try:
        source = importing._Google(workspace, prop.id)
        source.check()

        def ask_of(page: checking.Candidate) -> dict:
            def ask(token: str) -> dict:
                ready()
                return inspection.inspect(token, prop.site_url, page.address, ready)

            return source.ask(ask)

        for page in pages:
            asked = timezone.now()
            try:
                answer = ask_of(page)
            except console.BadRequest:
                yield page, asked, checking.BAD_ADDRESS
                continue
            except (console.NoAccess, google.Unreachable) as e:
                yield page, asked, checking.NO_ANSWER
                failed, last = failed + 1 if type(e) is type(last) else 1, e
                # Google refuses a page outside the property as it does a property that can't be
                # read. Until it has answered for one, the next page may be the one that tells.
                # After that, one it answered for before does.
                refused = isinstance(e, console.NoAccess)
                if failed >= (REFUSED_IN_A_ROW if refused else checking.IN_A_ROW):
                    if not (refused and answered):
                        raise
                    asked = timezone.now()
                    yield answered, asked, ask_of(answered)
                    failed = 0
                continue
            answered, failed = page, 0
            yield page, asked, answer
        if last is not None and not answered:
            raise last
    except allowance.Paused:
        raise _Trouble(WHY[Problem.QUOTA]) from None
    except allowance.UsedUp:
        raise _Trouble(USED_UP) from None
    except (importing._Reconnected, importing._Stopped):
        raise _Trouble(CHANGED) from None
    except google.GoogleError as e:
        if isinstance(e, console.QuotaUsed):
            allowance.pause(prop.site_url, timezone.now() + checking.PAUSE)
        raise _Trouble(WHY[checking.problem_of(e)]) from None


def _keep(
    job: Job, site_id: UUID, page: checking.Candidate, asked: datetime, answer: dict | str, through: str
) -> None:
    with jobs.leased(job):
        sites = Site.objects.in_workspace(job.workspace_id).select_for_update(no_key=True)
        if sites.filter(id=site_id).first() is None:
            raise jobs.Gone
        _count(job, through)
        if isinstance(answer, str):
            checking.refused(job.workspace_id, page.id, page.address, asked, answer, through)
        else:
            checking.keep_answer(job.workspace_id, page.id, page.address, asked, answer)
            # Google answers, so what was wrong for the checks by themselves no longer is.
            shares = SiteShare.objects.in_workspace(job.workspace_id).filter(site_id=site_id, key=through)
            shares.exclude(problem=Problem.NONE).update(problem=Problem.NONE, pauses=0, paused_until=None)


def _count(job: Job, through: str) -> None:
    """One fewer of the property's checks is still to come."""
    rows = Job.objects.in_workspace(job.workspace_id).filter(id=job.id)
    payload = rows.values_list("payload", flat=True).get()
    left = payload.get("through", {})
    if left.get(through, 0) > 0:
        left[through] -= 1
        rows.update(payload=payload)
