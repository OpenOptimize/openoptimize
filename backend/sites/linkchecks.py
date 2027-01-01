"""Asking for the addresses a site's pages link to: the `check_links` job (docs/decisions/0205).

Run after a site's pages are read. A page that run read at the address linked already says what
it answers. Every other linked address inside the site is asked for, plainly and never paid for,
at the site's pace and by its rules, to learn where it redirects and whether it is gone.

Each answer is written as it comes, so a job stopped part way carries on where it got to.
"""

from __future__ import annotations

from django.utils import timezone

from alerts import runs
from briefs import jobs
from briefs.models import Job
from engine import fetch

from . import addresses, indexing, link_alerts, linkgraph, linkreport
from .models import LinkCheck, Page, Site, SiteScope


def wanted(workspace_id, site: Site, rules) -> list[str]:
    """The addresses to ask for, in a fixed order."""
    linked = set()
    for raw in linkgraph.linked(workspace_id, site):
        try:
            address = addresses.page_address(raw)
        except addresses.Refused:
            continue
        key = addresses.page_key(address)
        if rules.keeps(address, key[1], key[2]):
            linked.add(address)
    return sorted(linked - set(_answered(workspace_id, site)))


def _answered(workspace_id, site: Site) -> list[str]:
    """The addresses the site's last run read pages at, so their answers are already known."""
    pages = Page.objects.in_workspace(workspace_id).filter(
        id__in=linkgraph.listed(workspace_id, site),
        mark__in=linkgraph.ANSWERED,
        read_at__gte=site.index_started or timezone.now(),
    )
    return list(pages.values_list("address", flat=True))


def ask(address: str, rules, pace) -> dict:
    """What the address answers, in the fields a `LinkCheck` keeps."""
    try:
        read = fetch.read_site_page(address, allowed=lambda to: indexing._allowed(rules, to), pace=pace)
    except fetch.Blocked:
        return {"status": None, "final_address": "", "redirected": False}
    return {
        # A redirect to somewhere not to be read: the code is the redirect's, not an answer.
        "status": None if read.stopped else read.status,
        "final_address": read.address[: LinkCheck._meta.get_field("final_address").max_length]
        if read.hops
        else "",
        "redirected": bool(read.hops),
    }


# Answers that say more about this request than about the address.
REFUSALS = (401, 403, 429)


def _passing(status: int | None) -> bool:
    """Whether a status says more about this one request than about what is at the address."""
    return status is None or status in REFUSALS or status >= 500


def keeps_the_last(had: tuple[int | None, str, bool], found: dict) -> bool:
    """A refusal or a passing fault doesn't undo what was learned before. A redirect to somewhere
    new is news, even when that place can't be asked."""
    status, final, redirected = had
    if not _passing(found["status"]) or not (redirected or not _passing(status)):
        return False
    return not found["redirected"] or found["final_address"] == final


def run(job: Job) -> None:
    workspace_id = job.workspace_id
    site = Site.objects.in_workspace(workspace_id).filter(id=job.payload.get("site_id")).first()
    if site is None:
        return
    scopes = list(SiteScope.objects.in_workspace(workspace_id).filter(site=site).order_by("position", "id"))
    rules, delay, _ = indexing._rules(job, site, scopes)
    pace = indexing._paced(workspace_id, site.id, site.rate, delay, lambda: jobs.heartbeat(job))
    pending = wanted(workspace_id, site, rules)
    # An older answer for an address a page was just read at is out of date, and must not come back.
    with jobs.leased(job):
        LinkCheck.objects.in_workspace(workspace_id).filter(
            address__in=_answered(workspace_id, site)
        ).delete()
    done = set(
        LinkCheck.objects.in_workspace(workspace_id)
        .filter(checked_at__gte=job.created)
        .values_list("address", flat=True)
    )
    for address in pending:
        if address in done:
            continue
        jobs.heartbeat(job)
        found = ask(address, rules, pace)
        with jobs.leased(job):
            checks = LinkCheck.objects.in_workspace(workspace_id)
            had = checks.filter(address=address).values_list("status", "final_address", "redirected").first()
            if had and keeps_the_last(had, found):
                continue
            LinkCheck.objects.in_workspace(workspace_id).update_or_create(
                workspace_id=workspace_id, address=address, defaults={**found, "checked_at": timezone.now()}
            )
    built = linkreport.build(workspace_id, site)
    with jobs.leased(job):
        # Held as finding pages holds it: both write many of the site's listings, and without it each
        # could wait for a row the other has.
        sites = Site.objects.in_workspace(workspace_id).select_for_update(no_key=True)
        if sites.filter(id=site.id).first() is None:
            return
        link_alerts.remember(workspace_id, site.id, built, timezone.localdate())
        runs.queue(job.workspace, [site.id], link_alerts.SOURCE, anew=True)
