"""Finding a site's pages: the `discover_site_pages` job. See docs/decisions/0053.

The job reads the site's sitemaps and `robots.txt` with plain requests only, so it never
spends money, then writes what it found as pages in one transaction.

Locks, in the order of decision 0038: the workspace (`FOR KEY SHARE`), the job's row, the
site (`FOR UPDATE`), then the workspace's advisory lock for pages, then pages and their
addresses in id order. The advisory lock means two runs in one workspace, for two sites
that overlap, never race to make the same page twice.
"""

from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import urlsplit

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job
from engine import fetch, sitemaps

from . import addresses
from .models import Page, PageUrl, Site, SiteScope, SiteSource

log = logging.getLogger(__name__)

JOB_KIND = "discover_site_pages"
FAILED = "Pages could not be found. Try again."
NOT_ALLOWED = "Not done: the person who asked can no longer change this workspace's sites."
BUSY = (Site.FindStatus.QUEUED, Site.FindStatus.FINDING)
# How many rows one statement writes or reads, so a large site never builds one huge query.
BATCH = 1_000


class NotAllowed(Exception):
    """The person asking can no longer change the workspace's sites."""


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
        Site.objects.in_workspace(workspace).filter(id=site.id).update(
            find_status=Site.FindStatus.QUEUED, find_error=""
        )
        jobs.enqueue(workspace, JOB_KIND, {"site_id": str(site.id), "requested_by": str(user.pk)})
    return True


# --- which addresses belong to the site -------------------------------------------------


def _under(path: str, prefix: str) -> bool:
    return (
        path == prefix
        or path.startswith(prefix if prefix.endswith("/") else prefix + "/")
        or (prefix.endswith("/") and path.startswith(prefix))
    )


def _matches(path: str, pattern: str) -> bool:
    """A read-only or skip pattern matches wherever it appears in the path, so `/tag/` skips
    `/au/tag/x` as well as `/tag/x`. A pattern starts at a `/`, so it never matches part of
    a segment."""
    pattern = pattern if pattern.startswith("/") else "/" + pattern
    return pattern in path or (not pattern.endswith("/") and path.endswith(pattern))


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
        if self.include and not any(_matches(bare, p) for p in self.include):
            return False
        if any(_matches(bare, p) for p in self.exclude):
            return False
        parser = self.robots.get(host)
        return parser is None or parser.can_fetch(fetch.USER_AGENT, url)


def scope_filter(scopes) -> Q | None:
    """Rows of `PageUrl` whose address lies inside the scopes: a prefix query on host and path."""
    covers = Q()
    leaves = Q()
    any_cover = False
    for scope in scopes:
        here = Q(host=scope.host) & (Q(path=scope.path) | Q(path__startswith=scope.path.rstrip("/") + "/"))
        if scope.kind == SiteScope.Kind.INCLUDE:
            covers |= here
            any_cover = True
        else:
            leaves |= here
    if not any_cover:
        return None
    return covers & ~leaves if leaves else covers


def page_count(workspace_id, scopes) -> int:
    """Pages found inside these scopes, still listed and not left out by the owner."""
    within = scope_filter(scopes)
    if within is None:
        return 0
    pages = PageUrl.objects.in_workspace(workspace_id).filter(within).values("page_id")
    return Page.objects.in_workspace(workspace_id).filter(id__in=pages, listed=True, excluded=False).count()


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
    began = timezone.now()

    # Reading, outside any transaction: it can take minutes.
    given = [s.value for s in sources if s.kind == SiteSource.Kind.SITEMAP]
    pasted = [s.value for s in sources if s.kind == SiteSource.Kind.LIST]
    problems: list[str] = []
    robots: dict = {}
    found = sitemaps.Found()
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
        wanted = given or named
        if not wanted:
            home = urlsplit(site.home)
            wanted = [f"{home.scheme}://{home.netloc}/sitemap.xml"]

        def may_read(url: str) -> bool:
            parser = robots.get(urlsplit(url).hostname or "")
            return parser is None or parser.can_fetch(fetch.USER_AGENT, url)

        found = sitemaps.discover(wanted, may_read)
        problems.extend(found.problems)

    from_sitemaps = Rules(scopes, site.include, site.exclude, robots)
    by_hand = Rules(scopes, site.include, site.exclude, {})
    kept: dict[str, tuple[str, str, str, str]] = {}  # key -> (address, host, path, kind)
    for raw, rules in [*((a, from_sitemaps) for a in found.addresses), *((a, by_hand) for a in pasted)]:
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

    if not pasted and found.sitemaps_read == 0:
        # Not one sitemap could be read: say why, rather than report a site with no pages.
        raise jobs.JobFailed(_first(problems) or FAILED)
    _write(job, site.id, scopes, kept, problems, began)


def _first(problems: list[str]) -> str | None:
    return problems[0][:480] if problems else None


def _write(job: Job, site_id, scopes, kept: dict, problems: list[str], began: datetime) -> None:
    with jobs.leased(job):
        workspace_id = job.workspace_id
        site = (
            Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site_id).first()
        )
        if site is None:
            jobs.finish(job)
            return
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
            list(
                Page.objects.in_workspace(workspace_id)
                .select_for_update()
                .filter(id__in=chunk)
                .order_by("id")
            )
            Page.objects.in_workspace(workspace_id).filter(id__in=chunk).update(last_seen=now, listed=True)
        fresh = [key for key in keys if key not in known]
        for n in range(0, len(fresh), BATCH):
            chunk = fresh[n : n + BATCH]
            pages = Page.objects.bulk_create(
                [
                    Page(workspace_id=workspace_id, address=kept[key][0], first_seen=now, last_seen=now)
                    for key in chunk
                ]
            )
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
        # Pages inside this site that this run did not find are kept, marked no longer listed.
        within = scope_filter(scopes)
        if within is not None:
            inside = PageUrl.objects.in_workspace(workspace_id).filter(within).values("page_id")
            gone = Page.objects.in_workspace(workspace_id).filter(
                id__in=inside, listed=True, last_seen__lt=began
            )
            gone_ids = list(gone.order_by("id").values_list("id", flat=True))
            for n in range(0, len(gone_ids), BATCH):
                chunk = gone_ids[n : n + BATCH]
                list(
                    Page.objects.in_workspace(workspace_id)
                    .select_for_update()
                    .filter(id__in=chunk)
                    .order_by("id")
                )
                Page.objects.in_workspace(workspace_id).filter(id__in=chunk).update(listed=False)
        Site.objects.in_workspace(workspace_id).filter(id=site.id).update(
            find_status=Site.FindStatus.DONE,
            find_error="",
            find_problems=problems[:20],
            found_at=now,
        )
        jobs.finish(job)


def failed(job: Job) -> None:
    error = (job.result or {}).get("error") or FAILED
    Site.objects.in_workspace(job.workspace).filter(
        id=job.payload.get("site_id"), find_status__in=BUSY
    ).update(find_status=Site.FindStatus.FAILED, find_error=error[:500])
