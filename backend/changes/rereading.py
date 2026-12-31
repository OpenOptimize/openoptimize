"""Reading a site's pages again every week, to see what changed. See docs/decisions/0172.

A round of `briefs.schedules` queues the same `index_site` run a person starts, except that it pays
for nothing. Pages only a paid read could get are left out, as a plain one would be turned away."""

from __future__ import annotations

from datetime import timedelta

from django.db.models import QuerySet
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from sites import indexing
from sites.models import Page, Site

from .pagelog import REREAD

JOB_KIND = REREAD
EVERY = timedelta(days=7)
SOON = timedelta(hours=1)


def pages(site: Site) -> QuerySet[Page]:
    return indexing.to_reread(site.workspace_id, site.id)


def turn(workspace: Workspace, site: Site) -> Schedule | None:
    return Schedule.objects.in_workspace(workspace).filter(kind=JOB_KIND, subject=site.id).first()


def begin(site: Site) -> None:
    """After a person had the site's pages read. One turned off stays off."""
    schedules.add(site.workspace, JOB_KIND, site.id)


def run(job: Job) -> None:
    with jobs.leased(job):
        own = Site.objects.in_workspace(job.workspace_id)
        site = own.select_for_update(no_key=True).filter(id=job.payload["subject"]).first()
        busy = site is not None and {site.index_status, site.find_status} & set(indexing.BUSY)
        if site is not None and site.find_status in indexing.BUSY:
            # Its pages are being looked for, which reads none of them.
            soon = timezone.now() + SOON
            Schedule.objects.in_workspace(job.workspace_id).filter(kind=JOB_KIND, subject=site.id).update(
                due=soon
            )
        # One being read now is as good. Nobody has had this one's pages read before without `indexed_at`.
        if site is not None and not busy and site.indexed_at and pages(site).exists():
            own.filter(id=site.id).update(index_status=Site.FindStatus.QUEUED, index_error="")
            jobs.enqueue(job.workspace, indexing.JOB_KIND, {"site_id": str(site.id), "free": True})
        jobs.finish(job)
