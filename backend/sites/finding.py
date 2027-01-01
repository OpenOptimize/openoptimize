"""Finding a site's pages: the `discover_site_pages` job. See docs/decisions/0053.

The job reads the site's sitemaps and `robots.txt` with plain requests only, so it never
spends money, then writes what it found as pages in one transaction. Which pages a site
lists is the site's own rows of `SitePage`: a run adds and removes only those, so sites
that overlap never unlist each other's pages.

Locks, in the order of decision 0038: the workspace (`FOR KEY SHARE`), the job's row, the
site (`FOR UPDATE`), then the workspace's advisory lock for pages, then pages and their
addresses in id order, then the site's own `SitePage` rows. The advisory lock means two
runs in one workspace, for two sites that overlap, never race to make the same page twice.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime
from urllib.parse import urlsplit

from django.db import connection, transaction
from django.db.models import Count
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job
from engine import fetch, sitemaps
from googledata import pages as search_pages
from googledata import properties as search_properties

from . import addresses
from .models import Page, PageUrl, Site, SitePage, SiteScope, SiteSource

log = logging.getLogger(__name__)

JOB_KIND = "discover_site_pages"
FAILED = "Pages could not be found. Try again."
NOT_ALLOWED = "Not done: the person who asked can no longer change this workspace's sites."
BUSY = (Site.FindStatus.QUEUED, Site.FindStatus.FINDING)
# How many rows one statement writes or reads, so a large site never builds one huge query.
BATCH = 1_000
PARTIAL = "Not everything was read this time, so pages missing from this run were kept."


class Busy(Exception):
    """The site's pages are being read: its list of pages stays as it is until that is done."""


class NotAllowed(Exception):
    """The person asking can no longer change the workspace's sites."""


def _page_key(address: str) -> str | None:
    try:
        return addresses.page_key(addresses.page_address(address))[0]
    except addresses.Refused:
        return None


def start(workspace: Workspace, user: User, site_id) -> bool:
    """Queue a run for the site, unless one is already queued or running. False when the
    site or the workspace has gone."""
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            return False
        if not access.allows(access.held_role(user.pk, workspace), Action.MANAGE):
            raise NotAllowed
        site = Site.objects.in_workspace(workspace).select_for_update(no_key=True).filter(id=site_id).first()
        if site is None:
            return False
        if site.find_status in BUSY:
            return True
        if site.index_status in BUSY:
            raise Busy
        Site.objects.in_workspace(workspace).filter(id=site.id).update(
            find_status=Site.FindStatus.QUEUED, find_error=""
        )
        jobs.enqueue(workspace, JOB_KIND, {"site_id": str(site.id), "requested_by": str(user.pk)})
    return True


# --- which addresses belong to the site -------------------------------------------------


def _under(path: str, prefix: str) -> bool:
    return (
        path == prefix
        # A path is kept with its query.
        or path.startswith(prefix + "?")
        or path.startswith(prefix if prefix.endswith("/") else prefix + "/")
        or (prefix.endswith("/") and path.startswith(prefix))
    )


def matches(path: str, pattern: str) -> bool:
    """A read-only or skip pattern matches wherever it appears in the path, so `/tag/` skips
    `/au/tag/x` as well as `/tag/x`. It matches whole segments only: `/tag` skips `/tag` and
    `/tag/x`, never `/tagline` or `/tags/`."""
    pattern = pattern if pattern.startswith("/") else "/" + pattern
    if pattern.endswith("/"):
        return pattern in path
    at = path.find(pattern)
    while at != -1:
        end = at + len(pattern)
        if end == len(path) or path[end] == "/":
            return True
        at = path.find(pattern, at + 1)
    return False


class Rules:
    """The site's scopes and path patterns, and robots.txt when the site follows it."""

    def __init__(self, scopes: list[SiteScope], include: list[str], exclude: list[str], robots) -> None:
        self.covers = [(s.host, s.path) for s in scopes if s.kind == SiteScope.Kind.INCLUDE]
        self.leaves = [(s.host, s.path) for s in scopes if s.kind == SiteScope.Kind.EXCLUDE]
        self.include = include
        self.exclude = exclude
        self.robots = robots  # host -> RobotFileParser | None

    def in_scope(self, host: str, path: str) -> bool:
        if not any(host == h and _under(path, p) for h, p in self.covers):
            return False
        return not any(host == h and _under(path, p) for h, p in self.leaves)

    def keeps(self, url: str, host: str, path: str) -> bool:
        if not self.in_scope(host, path):
            return False
        bare = path.split("?", 1)[0]
        if self.include and not any(matches(bare, p) for p in self.include):
            return False
        if any(matches(bare, p) for p in self.exclude):
            return False
        parser = self.robots.get(host)
        return parser is None or parser.can_fetch(fetch.USER_AGENT, url)


def page_counts(workspace_id, site_ids) -> dict:
    """How many pages each site lists that the owner has not left out: one query for all."""
    rows = (
        SitePage.objects.in_workspace(workspace_id)
        .filter(site_id__in=site_ids, page__workspace_id=workspace_id, page__excluded=False)
        .values("site_id")
        .annotate(n=Count("id"))
        .order_by()
    )
    return {row["site_id"]: row["n"] for row in rows}


# --- the job ---------------------------------------------------------------------------


def run(job: Job) -> None:
    workspace_id = job.workspace_id
    site_id = job.payload.get("site_id")
    with transaction.atomic():
        if not hold_workspace(workspace_id):
            return
        site = Site.objects.in_workspace(workspace_id).filter(id=site_id).first()
        if site is None:
            return
        user_id = job.payload.get("requested_by")
        workspace = Workspace.objects.select_related("organisation").get(id=workspace_id)
        if not user_id or not access.can(user_id, Action.MANAGE, workspace):
            raise jobs.JobFailed(NOT_ALLOWED)
        scopes = list(
            SiteScope.objects.in_workspace(workspace_id).filter(site=site).order_by("position", "id")
        )
        sources = list(
            SiteSource.objects.in_workspace(workspace_id).filter(site=site).order_by("position", "id")
        )
        Site.objects.in_workspace(workspace_id).filter(id=site.id, find_status__in=BUSY).update(
            find_status=Site.FindStatus.FINDING
        )

    # Reading, outside any transaction: it can take minutes.
    given = [s.value for s in sources if s.kind == SiteSource.Kind.SITEMAP]
    pasted = [s.value for s in sources if s.kind == SiteSource.Kind.LIST]
    problems: list[str] = []
    robots: dict = {}
    found = sitemaps.Found()
    robots_missed = False
    # Addresses pasted in by hand are taken as they are: nothing is read for them. Sitemaps
    # are read when the site names some, or when it has nothing pasted either: then those
    # robots.txt names, failing that the usual place on the home page's host.
    if given or not pasted:
        named: list[str] = []
        for host in dict.fromkeys(s.host for s in scopes if s.kind == SiteScope.Kind.INCLUDE):
            parser, listed, problem = sitemaps.robots(f"https://{host}/")
            if site.respect_robots:
                robots[host] = parser
            named.extend(listed)
            if problem:
                problems.append(problem)
                # Without the rules it follows, or the sitemaps it would have read, this run
                # may miss pages. A site that does neither loses nothing.
                robots_missed = robots_missed or site.respect_robots or not given
        wanted = given or named
        if not wanted:
            home = urlsplit(site.home)
            wanted = [f"{home.scheme}://{home.netloc}/sitemap.xml"]

        def may_read(url: str) -> bool:
            parser = robots.get(urlsplit(url).hostname or "")
            return parser is None or parser.can_fetch(fetch.USER_AGENT, url)

        found = sitemaps.discover(wanted, may_read, lambda: jobs.heartbeat(job))
        problems.extend(found.problems)

    from_sitemaps = Rules(scopes, site.include, site.exclude, robots)
    by_hand = Rules(scopes, site.include, site.exclude, {})
    if not pasted and found.sitemaps_read == 0:
        # Not one sitemap could be read: say why, rather than report a site with no pages.
        raise jobs.JobFailed(_first(problems) or FAILED)
    complete = found.complete and not robots_missed
    if not complete:
        problems.insert(0, PARTIAL)
    # Pasted pages alone have no sitemap to be in. One that can't be read just now is another matter.
    mapped = sitemap_keys(found) if given or not pasted else None
    while True:
        # Pages with clicks in Search Console belong on the list too, in a sitemap or not.
        using = search_properties.using(search_properties.of_site(workspace_id, site.id))
        clicked = search_pages.allowed(workspace_id, search_pages.clicked(workspace_id, site.id), by_hand)
        kept = gather(
            [
                *((a, from_sitemaps) for a in found.addresses),
                *((a, by_hand) for a in pasted),
                *((a, by_hand) for a in clicked),
            ]
        )
        # Not written when the site's properties changed meanwhile: those clicks may be from one it dropped.
        if _write(job, site.id, kept, problems, complete=complete, using=using, mapped=mapped):
            return


def gather(found: Iterable[tuple[str, Rules]]) -> dict[str, tuple[str, str, str, str]]:
    """The addresses their rules let in, by key: (address, host, path, kind)."""
    kept: dict[str, tuple[str, str, str, str]] = {}
    for raw, rules in found:
        try:
            address = addresses.page_address(raw)
        except addresses.Refused:
            continue
        key, host, path = addresses.page_key(address)
        if not rules.keeps(address, host, path):
            continue
        kind = PageUrl.Kind.CURRENT if address.startswith("https://") else PageUrl.Kind.VARIANT
        # The https address wins when both are listed.
        if key not in kept or kind == PageUrl.Kind.CURRENT:
            kept[key] = (address, host, path, kind)
    return kept


def sitemap_keys(found: sitemaps.Found) -> set[str]:
    """The keys of every page the sitemaps name, those the site leaves out too."""
    keys = set()
    for raw in found.addresses:
        try:
            keys.add(addresses.page_key(addresses.page_address(raw))[0])
        except addresses.Refused:
            continue
    return keys


def _first(problems: list[str]) -> str | None:
    return problems[0][:480] if problems else None


def list_pages(workspace_id, site_id, kept: dict, *, complete: bool) -> datetime:
    """Make these pages and put them on the site's list, and say when. A page the site listed
    before and that is not among them leaves the list only when they are `complete`: one
    sitemap that failed to load must not unlist the pages it holds. The caller's transaction
    holds the site."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"pages {workspace_id}"])
    now = timezone.now()
    keys = sorted(kept)
    known: dict[str, PageUrl] = {}
    for n in range(0, len(keys), BATCH):
        chunk = keys[n : n + BATCH]
        for row in PageUrl.objects.in_workspace(workspace_id).filter(key__in=chunk):
            known[row.key] = row
    seen_ids = sorted({row.page_id for row in known.values()})
    for n in range(0, len(seen_ids), BATCH):
        chunk = seen_ids[n : n + BATCH]
        list(Page.objects.in_workspace(workspace_id).select_for_update().filter(id__in=chunk).order_by("id"))
        Page.objects.in_workspace(workspace_id).filter(id__in=chunk).update(last_seen=now)
    # The https address wins when both are listed, even if the http one was seen first.
    # Only the page's own http address: a variant that is another address's alias (a
    # canonical) stays one.
    for key in sorted(k for k, row in known.items() if kept[k][3] == PageUrl.Kind.CURRENT):
        row = known[key]
        if row.kind != PageUrl.Kind.VARIANT:
            continue
        address = (
            Page.objects.in_workspace(workspace_id)
            .filter(id=row.page_id)
            .values_list("address", flat=True)
            .first()
        )
        if address is None or not address.startswith("http://") or _page_key(address) != key:
            continue
        PageUrl.objects.in_workspace(workspace_id).filter(id=row.id).update(kind=PageUrl.Kind.CURRENT)
        # Validators from the http address must never be sent to the https one.
        Page.objects.in_workspace(workspace_id).filter(id=row.page_id).update(
            address=kept[key][0], etag="", last_modified=""
        )
    listed = set(seen_ids)
    fresh = [key for key in keys if key not in known]
    for n in range(0, len(fresh), BATCH):
        chunk = fresh[n : n + BATCH]
        pages = Page.objects.bulk_create(
            [
                Page(workspace_id=workspace_id, address=kept[key][0], first_seen=now, last_seen=now)
                for key in chunk
            ]
        )
        listed.update(page.id for page in pages)
        PageUrl.objects.bulk_create(
            [
                PageUrl(
                    workspace_id=workspace_id,
                    page=page,
                    key=key,
                    host=kept[key][1],
                    path=kept[key][2],
                    kind=kept[key][3],
                )
                for page, key in zip(pages, chunk, strict=True)
            ]
        )
    own = SitePage.objects.in_workspace(workspace_id).filter(site_id=site_id)
    before = dict(own.select_for_update().order_by("id").values_list("page_id", "id"))
    add = sorted(listed - before.keys())
    for n in range(0, len(add), BATCH):
        SitePage.objects.bulk_create(
            [SitePage(workspace_id=workspace_id, site_id=site_id, page_id=p) for p in add[n : n + BATCH]]
        )
    if complete:
        gone = sorted(row for page, row in before.items() if page not in listed)
        for n in range(0, len(gone), BATCH):
            own.filter(id__in=gone[n : n + BATCH]).delete()
    return now


def _mark_mapped(workspace_id, site_id, mapped: set[str] | None, *, complete: bool) -> None:
    """Note which of the site's pages its sitemaps have. When some could not be read, a page that
    is in none of the others keeps what was known of it."""
    own = SitePage.objects.in_workspace(workspace_id).filter(site_id=site_id)
    if mapped is None:
        own.exclude(in_sitemap=None).update(in_sitemap=None)
        return
    listed: set = set()
    keys = sorted(mapped)
    for n in range(0, len(keys), BATCH):
        rows = PageUrl.objects.in_workspace(workspace_id).filter(key__in=keys[n : n + BATCH])
        listed.update(rows.values_list("page_id", flat=True))
    rows = list(own.order_by("id").values_list("id", "page_id", "in_sitemap"))
    for value in (True, False) if complete else (True,):
        ids = [id_ for id_, page, was in rows if (page in listed) == value and was != value]
        for n in range(0, len(ids), BATCH):
            own.filter(id__in=ids[n : n + BATCH]).update(in_sitemap=value)


def _write(
    job: Job,
    site_id,
    kept: dict,
    problems: list[str],
    *,
    complete: bool,
    using: set,
    mapped: set[str] | None,
) -> bool:
    """Make the pages this run found the site's list, and say how it went. False, with nothing
    written, when the site's Search Console properties are no longer these."""
    with jobs.leased(job):
        workspace_id = job.workspace_id
        search_properties.take_turns(workspace_id)
        if search_properties.using(search_properties.of_site(workspace_id, site_id)) != using:
            return False
        site = (
            Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site_id).first()
        )
        if site is None:
            jobs.finish(job)
            return True
        now = list_pages(workspace_id, site.id, kept, complete=complete)
        _mark_mapped(workspace_id, site.id, mapped, complete=complete)
        Site.objects.in_workspace(workspace_id).filter(id=site.id).update(
            find_status=Site.FindStatus.DONE,
            find_error="",
            find_problems=problems[:20],
            found_at=now,
        )
        jobs.finish(job)
        return True


def failed(job: Job) -> None:
    error = (job.result or {}).get("error") or FAILED
    Site.objects.in_workspace(job.workspace).filter(
        id=job.payload.get("site_id"), find_status__in=BUSY
    ).update(find_status=Site.FindStatus.FAILED, find_error=error[:500])
