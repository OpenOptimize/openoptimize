"""Putting Search Console figures to work: pages that get clicks join their site's list, and
page profiles gain their searches. See docs/decisions/0072.

The job runs whenever the figures change. Reading a site's pages ends with `refresh` too, as
it builds profiles anew. Both read the figures, then write a profile only if nobody else has
since they read it, so whichever comes last has seen everything.

Locks, in the order of decision 0038: the workspace, the job, the site, then its pages in id
order. A brief and its score are never touched.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from briefs import jobs
from briefs.models import Job
from engine import profile as profiling
from sites import finding
from sites.models import Page, Site, SiteScope

from . import pages, properties
from .properties import JOIN_JOB

# Pages profiled in one go: their searches are held in memory together.
BATCH = 200
# How long before a site busy finding or reading its pages is looked at again.
LATER = timedelta(minutes=5)
# How long before one that failed is tried again.
AGAIN = timedelta(hours=1)


def run(job: Job) -> None:
    waiting = [s for s in job.payload.get("site_ids", []) if not _add_pages(job, s)]
    refresh(job.workspace_id, pages.profiled(job.workspace_id), job)
    with jobs.leased(job):
        if waiting:
            following = jobs.enqueue(job.workspace, JOIN_JOB, {"site_ids": waiting})
            Job.objects.in_workspace(job.workspace_id).filter(id=following.id).update(
                run_after=timezone.now() + LATER
            )
        jobs.finish(job)


def failed(job: Job) -> None:
    """An import that finds nothing new asks for no join, so one that failed is tried again."""
    others = Job.objects.in_workspace(job.workspace_id)
    if others.filter(kind=JOIN_JOB, status=Job.Status.QUEUED, payload=job.payload).exists():
        return
    following = jobs.enqueue(job.workspace, JOIN_JOB, job.payload)
    others.filter(id=following.id).update(run_after=timezone.now() + AGAIN)


def rules_of(workspace_id, site: Site) -> finding.Rules:
    """The site's own rules. Whether robots.txt allows a page is settled when it is read."""
    scopes = SiteScope.objects.in_workspace(workspace_id).filter(site=site).order_by("position", "id")
    return finding.Rules(list(scopes), site.include, site.exclude, {})


def _add_pages(job: Job, site_id) -> bool:
    """List the pages that get clicks. False while the site's list is in use."""
    workspace_id = job.workspace_id
    using = properties.using(properties.of_site(workspace_id, site_id))
    clicked = pages.clicked(workspace_id, site_id)
    with jobs.leased(job):
        properties.take_turns(workspace_id)
        if properties.using(properties.of_site(workspace_id, site_id)) != using:
            # Another join was queued with that change, but this site is still to do.
            return False
        site = (
            Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site_id).first()
        )
        if site is None:
            return True
        if site.find_status in finding.BUSY or site.index_status in finding.BUSY:
            return False
        rules = rules_of(workspace_id, site)
        found = finding.gather((raw, rules) for raw in pages.allowed(workspace_id, clicked, rules))
        if found:
            finding.list_pages(workspace_id, site.id, found, complete=False)
    return True


def refresh(workspace_id, page_ids: list, job: Job | None = None) -> None:
    """Bring what these pages' profiles say of their searches up to date."""
    for n in range(0, len(page_ids), BATCH):
        left = page_ids[n : n + BATCH]
        while left:
            if job is not None:
                jobs.heartbeat(job)
            left = _refresh(workspace_id, left, job)


def _refresh(workspace_id, page_ids: list, job: Job | None) -> list:
    """The pages to be done again: their profile, or the properties, changed meanwhile."""
    rows = Page.objects.in_workspace(workspace_id).filter(
        id__in=page_ids, profile_version__in=profiling.SAME_TEXT_RULES
    )
    using = properties.using(properties.in_use(workspace_id))
    before = dict(rows.order_by("id").values_list("id", "profile"))
    found = pages.of_pages(workspace_id, list(before))
    anchors = profiling.with_searches(
        [(p["anchors"], found[i].searches if i in found else []) for i, p in before.items()]
    )
    changed = {}
    for (page_id, profile), phrases in zip(before.items(), anchors, strict=True):
        new = {
            **profile,
            "version": profiling.PROFILE_VERSION,
            "anchors": phrases,
            "search": found[page_id].shown() if page_id in found else None,
        }
        if new != profile:
            changed[page_id] = new
    if not changed:
        return []
    with jobs.leased(job) if job is not None else transaction.atomic():
        properties.take_turns(workspace_id)
        if properties.using(properties.in_use(workspace_id)) != using:
            # These figures may be from a property nobody uses now.
            return page_ids
        held = dict(
            Page.objects.in_workspace(workspace_id)
            .select_for_update()
            .filter(id__in=list(changed), profile_version__isnull=False)
            .order_by("id")
            .values_list("id", "profile")
        )
        for page_id, profile in held.items():
            if profile == before[page_id]:
                Page.objects.in_workspace(workspace_id).filter(id=page_id).update(
                    profile=changed[page_id], profile_version=profiling.PROFILE_VERSION
                )
    return [page_id for page_id, profile in held.items() if profile != before[page_id]]
