"""Check now: asking Google about the pages someone chose, ahead of those checked by themselves.
See docs/decisions/0196.

It is that person's own request, so it needs their role for as long as it runs, and it may use
all Google allows in a day where the rest leave some. How far it has got is read from when each
page was last asked about, so one that stops part way goes on from there.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job
from googledata import console, google, importing, properties
from googledata.models import Property
from googledata.properties import google_today, of_site
from sites.models import Site

from . import allowance, checking, inspection
from .models import PageIndex, SiteShare

JOB = "check_google_index_now"
ACTIVE = (Job.Status.QUEUED, Job.Status.RUNNING)
# How long the screen still says how one ended.
TOLD_FOR = {Job.Status.FAILED: timedelta(days=1), Job.Status.DONE: timedelta(hours=1)}

NO_ACCESS = "The person who asked for this no longer has access."
USED_UP = "Google's checks for today are used up. Choose the rest tomorrow."
Problem = SiteShare.Problem
WHY = {
    Problem.CONNECT: "Google isn't connected.",
    Problem.RECONNECT: "Google no longer accepts the connection. Reconnect it in Settings.",
    Problem.KEYS: "Google refused this install's keys.",
    Problem.API_OFF: "The Search Console API is off in this install's Google project.",
    Problem.NO_ACCESS: "The connected Google account can't check these pages in Search Console.",
    Problem.QUOTA: "Google says its limit is used up for now. Try again later.",
    Problem.UNREACHABLE: "Google isn't answering. Try again soon.",
}


class Busy(Exception):
    """The pages chosen before are still being checked."""


class Refused(Exception):
    """These can't be checked. The message is for the person who asked."""


def waiting() -> bool:
    """Whether what someone may be watching for is waiting for a worker, in any workspace: the queue
    is shared. That is their own check, and a site's sitemaps, which are read once a day."""
    from .sitemaps import JOB as SITEMAPS

    return Job.objects.filter(
        kind__in=(JOB, SITEMAPS), status=Job.Status.QUEUED, run_after__lte=timezone.now()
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
        used = allowance.used([p.site_url for p in found])
        for prop, some in found.items():
            left = max(0, allowance.A_DAY - used[prop.site_url])
            if len(some) > left:
                raise Refused(f"Google allows {left:,} more checks today. Choose fewer pages.")
        jobs.enqueue(
            workspace,
            JOB,
            {"subject": str(site_id), "requested_by": str(user_id), "pages": [str(p.id) for p in pages]},
        )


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
        page_id__in=job.payload["pages"], tried__gte=job.created
    )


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


def run(job: Job) -> None:
    site_id = UUID(job.payload["subject"])
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)

    def alive() -> None:
        jobs.heartbeat(job)
        if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
            raise jobs.Gone
        if not access.can(job.payload["requested_by"], Action.MANAGE, workspace):
            raise jobs.JobFailed(NO_ACCESS)

    alive()
    done = set(_asked(job).values_list("page_id", flat=True))
    day = google_today()
    kept = False
    found = _through(workspace, site_id, {UUID(p) for p in job.payload["pages"]} - done)
    try:
        for prop, pages in found.items():
            for page, asked, answer in _answers(workspace, prop, pages, alive):
                _keep(job, site_id, page, asked, answer)
                kept = kept or isinstance(answer, dict)
    finally:
        if kept or done:
            checking.keep_day(job, site_id, day)


def _answers(workspace: Workspace, prop: Property, pages: list[checking.Candidate], alive):
    """Google's answer for each page, and when it was asked. For one it won't answer about, why."""
    answered, failed, last = False, 0, None
    try:
        source = importing._Google(workspace, prop.id)
        for page in pages:

            def ready() -> None:
                alive()
                checking.wait_for(prop.site_url, allowance.A_DAY, alive)

            def ask(token: str, page=page, ready=ready) -> dict:
                ready()
                return inspection.inspect(token, prop.site_url, page.address, ready)

            asked = timezone.now()
            try:
                answer = source.ask(ask)
            except console.BadRequest:
                yield page, asked, checking.BAD_ADDRESS
                continue
            except (console.NoAccess, google.Unreachable) as e:
                yield page, asked, checking.NO_ANSWER
                failed, last = failed + 1, e
                # Google refuses a page outside the property as it does a property that can't be
                # read, so once it has answered for one, the others were refused for themselves.
                own = answered and isinstance(e, console.NoAccess)
                if failed >= checking.IN_A_ROW and not own:
                    raise
                continue
            answered, failed = True, 0
            yield page, asked, answer
        if last is not None and not answered:
            raise last
    except allowance.Paused:
        raise jobs.JobFailed(WHY[Problem.QUOTA]) from None
    except allowance.UsedUp:
        raise jobs.JobFailed(USED_UP) from None
    except (importing._Reconnected, importing._Stopped):
        raise jobs.JobFailed("The site's Search Console connection changed. Try again.") from None
    except google.GoogleError as e:
        if isinstance(e, console.QuotaUsed):
            allowance.pause(prop.site_url, timezone.now() + checking.PAUSE)
        raise jobs.JobFailed(WHY[checking.problem_of(e)]) from None


def _keep(job: Job, site_id: UUID, page: checking.Candidate, asked: datetime, answer: dict | str) -> None:
    with jobs.leased(job):
        sites = Site.objects.in_workspace(job.workspace_id).select_for_update(no_key=True)
        if sites.filter(id=site_id).first() is None:
            raise jobs.Gone
        if isinstance(answer, str):
            checking.refused(job.workspace_id, page.id, page.address, asked, answer)
        else:
            checking.keep_answer(job.workspace_id, page.id, page.address, asked, answer)
