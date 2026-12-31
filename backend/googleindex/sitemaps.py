"""The sitemaps Search Console knows of, and which of a site's pages each holds. See
docs/decisions/0198.

Google says how it got on with each sitemap, and how many addresses it found in it. It no longer
says how many of those are indexed, nor which they are. So each file is read here as well, by the
same guarded reader that finds a site's pages, and its pages are matched to what Google says of them.

Checked against Google's reference in December 2026:
https://developers.google.com/webmaster-tools/v1/sitemaps/list and
https://developers.google.com/webmaster-tools/v1/sitemaps

Locks: the workspace and the job (`jobs.leased`), then the site. Nothing is held while Google
or a website is asked.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, urlencode, urlsplit
from uuid import UUID

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job
from engine import fetch
from engine import sitemaps as files
from googledata import console, google, importing, properties
from googledata.models import Property
from googledata.properties import google_today, of_site
from sites import addresses
from sites.models import ADDRESS_MAX, PageUrl, Site

from . import checking, chosen, inspection, listing
from .models import Problem, Sitemap, SitemapCheck, SitemapPage

log = logging.getLogger(__name__)

JOB = "read_google_sitemaps"
ACTIVE = (Job.Status.QUEUED, Job.Status.RUNNING)
BATCH = 1000
# How long one job reads files. A site that is slow with thousands gets through them over days.
READ_SECONDS = 10 * 60
NOT_XML = "Only XML sitemaps are read here."
AN_INDEX = "This lists other sitemaps, and Google was given it as a sitemap."
UNTOLD = "Google didn't say what is in it."
ODD = "Something about the file stopped it."
ROBOTS = "robots.txt asks not to read it."
NOT_PUBLIC = "It isn't at a public address."
TOO_LONG = f"It lists more than {files.MAX_ADDRESSES:,} pages."


class Busy(Exception):
    """They are being read already."""


@dataclass(frozen=True)
class Entry:
    """A sitemap as Google lists it."""

    address: str
    # The key of the index it is in. Empty for one submitted on its own.
    within: str
    kind: str
    index: bool
    pending: bool
    submitted: datetime | None
    downloaded: datetime | None
    warnings: int
    errors: int
    # How many web pages Google found in it.
    pages: int | None

    @property
    def key(self) -> str:
        return key_of(self.address)


def key_of(address: str) -> str:
    return hashlib.sha256(address.encode()).hexdigest()


# --- asking Google ------------------------------------------------------------------------


def listed(
    token: str, site_url: str, index: str = "", alive: Callable[[], None] | None = None
) -> list[Entry]:
    """The sitemaps submitted for a property, or those in one of its indexes."""
    url = f"{console.BASE}/{quote(site_url, safe='')}/sitemaps"
    if index:
        url += "?" + urlencode({"sitemapIndex": index})
    found = console._ask(token, "GET", url, None, alive).get("sitemap") or []
    if not isinstance(found, list):
        raise google.Unreachable
    within = key_of(index) if index else ""
    entries = [entry(row, within) for row in found if isinstance(row, dict)]
    return [e for e in entries if e is not None and e.address != index]


def entry(row: dict, within: str = "") -> Entry | None:
    row = inspection._clean(row)
    address = row.get("path")
    if not isinstance(address, str) or not address.startswith(("http://", "https://")):
        return None
    if len(address) > ADDRESS_MAX:
        return None
    try:
        urlsplit(address)
    except ValueError:
        return None
    web = [c for c in row.get("contents") or [] if isinstance(c, dict) and c.get("type") == "web"]
    return Entry(
        address=address,
        within=within,
        kind=str(row.get("type") or "")[:40],
        index=row.get("isSitemapsIndex") is True,
        pending=row.get("isPending") is True,
        submitted=inspection.when(row.get("lastSubmitted")),
        downloaded=inspection.when(row.get("lastDownloaded")),
        warnings=_number(row.get("warnings")) or 0,
        errors=_number(row.get("errors")) or 0,
        pages=_number(web[0].get("submitted")) if web else None,
    )


def _number(value: object) -> int | None:
    """Google writes its long numbers as text."""
    try:
        return max(0, int(value))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None


# --- the job ------------------------------------------------------------------------------


def start(workspace: Workspace, user_id, site_id: UUID) -> None:
    """Read the site's sitemaps again, as someone asked for."""
    with transaction.atomic():
        properties._begin(workspace, user_id, site_id)
        if not of_site(workspace, site_id):
            raise checking.NoProperty
        if _of_site(workspace, site_id).filter(status__in=ACTIVE).exists():
            raise Busy
        jobs.enqueue(workspace, JOB, {"subject": str(site_id)})


def start_if_due(workspace: Workspace, site_id: UUID) -> None:
    """Read them again if that wasn't done yet today, as Google counts days."""
    today = checking.start_of(google_today())
    done = SitemapCheck.objects.in_workspace(workspace).filter(site_id=site_id, tried__gte=today)
    # One that failed before it got that far isn't tried again until tomorrow.
    asked = _of_site(workspace, site_id).filter(Q(status__in=ACTIVE) | Q(created__gte=today))
    if done.exists() or asked.exists():
        return
    jobs.enqueue(workspace, JOB, {"subject": str(site_id)})


def _of_site(workspace, site_id: UUID):
    return Job.objects.in_workspace(workspace).filter(kind=JOB, payload__subject=str(site_id))


def run(job: Job) -> None:
    site_id = UUID(job.payload["subject"])
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)

    def alive() -> None:
        jobs.heartbeat(job)
        if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
            raise jobs.Gone

    alive()
    going = _of_site(workspace, site_id).filter(status=Job.Status.RUNNING, created__lt=job.created)
    if going.exists():
        # With more than one worker thread. That one covers this.
        return
    # One that stood aside has asked Google, and goes on with the files.
    since = job.payload.get("since")
    if since is None:
        found, untold, problem = _ask(workspace, of_site(workspace, site_id), alive)
        _keep_list(job, site_id, found, untold, problem)
    _read_files(job, workspace, site_id, datetime.fromisoformat(since) if since else job.created, alive)


def _ask(
    workspace: Workspace, used: list[Property], alive: Callable[[], None]
) -> tuple[dict[str, list[Entry]], set[str], str]:
    """What Google lists for each property that answered, the keys of the indexes it wouldn't tell
    of, and what is wrong with a property that didn't answer."""
    found: dict[str, list[Entry]] = {}
    untold: set[str] = set()
    problem = ""
    for prop in used:
        alive()
        try:
            source = importing._Google(workspace, prop.id)
            entries = source.ask(lambda token, p=prop: listed(token, p.site_url, alive=alive))
            inside = []
            for one in entries:
                if one.index:
                    alive()
                    try:
                        inside += source.ask(
                            lambda token, p=prop, i=one.address: listed(token, p.site_url, i, alive)
                        )
                    except (console.NoAccess, console.BadRequest):
                        # It answered for the property a moment ago, so this is about the index.
                        untold.add(one.key)
            found[prop.site_url] = entries + inside
        except (importing._Reconnected, importing._Stopped):
            # The next time asks the way things are then.
            problem = problem or Problem.UNREACHABLE
        except jobs.JobFailed:
            problem = Problem.CONNECT
        except google.GoogleError as e:
            problem = checking.problem_of(e)
    return found, untold, problem


def _hold(job: Job, site_id: UUID) -> None:
    """The site, held against being deleted. Inside `jobs.leased`."""
    sites = Site.objects.in_workspace(job.workspace_id).select_for_update(no_key=True)
    if sites.filter(id=site_id).first() is None:
        raise jobs.Gone


def _keep_list(
    job: Job, site_id: UUID, found: dict[str, list[Entry]], untold: Collection[str], problem: str
) -> None:
    """Make these the site's sitemaps. One Google no longer lists goes, unless its property or its
    index didn't answer. What was read of a file stays with it."""
    now = timezone.now()
    with jobs.leased(job):
        _hold(job, site_id)
        # As they are now: a property can have been taken off the site while Google was asked.
        used = [p.site_url for p in of_site(job.workspace_id, site_id)]
        own = Sitemap.objects.in_workspace(job.workspace_id).filter(site_id=site_id)
        known = {(s.key, s.within): s for s in own.select_for_update().order_by("id")}
        kept = set()
        for site_url in used:
            for e in found.get(site_url, []):
                if (e.key, e.within) in kept:
                    # Submitted to more than one of the site's properties. The most specific has it.
                    continue
                kept.add((e.key, e.within))
                row = known.get((e.key, e.within)) or Sitemap(
                    workspace_id=job.workspace_id, site_id=site_id, key=e.key, within=e.within
                )
                row.site_url = site_url
                for name in ("address", "kind", "index", "pending", "submitted", "downloaded"):
                    setattr(row, name, getattr(e, name))
                row.warnings, row.errors, row.pages = e.warnings, e.errors, e.pages
                if e.index:
                    # It can have been listed as an ordinary one at first, and read as that.
                    row.tried = row.read = row.holds = row.away = None
                    row.error = UNTOLD if e.key in untold else ""
                    SitemapPage.objects.in_workspace(job.workspace_id).filter(sitemap_id=row.id).delete()
                row.save()
        silent = [s for s in used if s not in found]
        gone = [
            s.id
            for at, s in known.items()
            if at not in kept
            and s.site_url not in silent
            and not (s.within in untold and (s.within, "") in kept)
        ]
        own.filter(id__in=gone).delete()
        fields = {"tried": now, "problem": problem, **({"checked": now} if not silent and used else {})}
        SitemapCheck.objects.in_workspace(job.workspace_id).update_or_create(
            site_id=site_id,
            defaults=fields,
            create_defaults={"workspace_id": job.workspace_id, **fields},
        )


def _read_files(
    job: Job, workspace: Workspace, site_id: UUID, since: datetime, alive: Callable[[], None]
) -> None:
    """Read each sitemap's own file not tried `since`, those read longest ago first."""
    started = time.monotonic()
    own = Sitemap.objects.in_workspace(workspace).filter(site_id=site_id, index=False)
    respect = Site.objects.in_workspace(workspace).filter(id=site_id).values_list("respect_robots", flat=True)
    rules: dict[str, tuple] = {}

    def barred(url: str) -> str:
        """Why robots.txt keeps the file from being read. Empty when it doesn't."""
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}/"
        if host not in rules:
            parser, _, problem = files.robots(host) if respect.first() else (None, [], None)
            rules[host] = (parser, problem)
        parser, problem = rules[host]
        if parser is None or parser.can_fetch(fetch.USER_AGENT, url):
            return ""
        return problem or ROBOTS

    left = own.filter(Q(tried=None) | Q(tried__lt=since))
    for row in list(left.order_by(F("tried").asc(nulls_first=True), "address")):
        if time.monotonic() - started > READ_SECONDS:
            return
        if chosen.waiting():
            chosen.stand_aside(job)
            return
        alive()
        try:
            keys, error, cached = _read(row, barred)
        except Exception:
            # Or it would be the first again each time, and no other would be read.
            log.exception("Sitemap %s could not be read", row.id)
            keys, error, cached = None, ODD, False
        with jobs.leased(job):
            _hold(job, site_id)
            now = timezone.now()
            if keys is None:
                # What it held before stays, with the day that was.
                own.filter(id=row.id).update(tried=now, error=error[:300])
            elif own.filter(id=row.id).exists():
                away = _keep_pages(job.workspace_id, row.id, keys)
                # The day's copy says nothing of how the file is now.
                read = row.read if cached and row.read else now
                own.filter(id=row.id).update(tried=now, read=read, error="", holds=len(keys), away=away)


def _read(row: Sitemap, barred: Callable[[str], str]) -> tuple[set[str] | None, str, bool]:
    """The keys of the pages a file lists, or why it couldn't be read, and whether this is the copy
    kept for the day."""
    try:
        if why := barred(row.address):
            return None, why, False
        kind, found, cached, cut = files.read_sitemap(row.address, files.MAX_ADDRESSES)
    except fetch.Blocked:
        return None, NOT_PUBLIC, False
    except files.Unreadable as e:
        if row.kind and row.kind != "sitemap" and e.status is None:
            return None, NOT_XML, False
        said = str(e)
        return None, f"{said[:1].upper()}{said[1:280]}.", False
    if kind == "sitemapindex":
        return None, AN_INDEX, False
    if cut:
        return None, TOO_LONG, False
    keys = set()
    for raw in found:
        try:
            keys.add(addresses.page_key(addresses.page_address(raw))[0])
        except addresses.Refused:
            continue
    return keys, "", cached


def _keep_pages(workspace_id, sitemap_id: UUID, keys: set[str]) -> int:
    """Those of the workspace's pages the sitemap has. The rest aren't kept, and how many there are
    is returned."""
    pages: set[UUID] = set()
    away = len(keys)
    ordered = sorted(keys)
    for n in range(0, len(ordered), BATCH):
        rows = PageUrl.objects.in_workspace(workspace_id).filter(key__in=ordered[n : n + BATCH])
        # A page can be in it at more than one of its addresses.
        for page_id in rows.values_list("page_id", flat=True):
            pages.add(page_id)
            away -= 1
    own = SitemapPage.objects.in_workspace(workspace_id).filter(sitemap_id=sitemap_id)
    before = dict(own.values_list("page_id", "id"))
    gone = [id_ for page, id_ in before.items() if page not in pages]
    for n in range(0, len(gone), BATCH):
        own.filter(id__in=gone[n : n + BATCH]).delete()
    fresh = sorted(pages - before.keys())
    SitemapPage.objects.bulk_create(
        [SitemapPage(workspace_id=workspace_id, sitemap_id=sitemap_id, page_id=p) for p in fresh],
        batch_size=BATCH,
    )
    return away


# --- how they stand -----------------------------------------------------------------------


def members(workspace: Workspace, site_id: UUID) -> dict[UUID, set[UUID]]:
    """The pages in each of the site's sitemaps. An index has those of every sitemap in it."""
    rows = list(Sitemap.objects.in_workspace(workspace).filter(site_id=site_id))
    found: dict[UUID, set[UUID]] = {row.id: set() for row in rows}
    pairs = SitemapPage.objects.in_workspace(workspace).filter(sitemap_id__in=found)
    for sitemap, page in pairs.values_list("sitemap_id", "page_id"):
        found[sitemap].add(page)
    for row in rows:
        if row.index:
            for inside in rows:
                if inside.within == row.key:
                    found[row.id] |= found[inside.id]
    return found


def address_of(workspace: Workspace, site_id: UUID, sitemap_id: UUID) -> str:
    rows = Sitemap.objects.in_workspace(workspace).filter(site_id=site_id, id=sitemap_id)
    return rows.values_list("address", flat=True).first() or ""


def standing(workspace: Workspace, site_id: UUID) -> dict:
    """Each sitemap with how Google got on with it, and how the site's pages in it stand."""
    rows = list(Sitemap.objects.in_workspace(workspace).filter(site_id=site_id).order_by("address", "id"))
    status = {row.id: row.status for row in listing.everything(workspace, site_id)} if rows else {}
    held = members(workspace, site_id)
    check = SitemapCheck.objects.in_workspace(workspace).filter(site_id=site_id).first()
    ids = {row.key: str(row.id) for row in rows if row.index and not row.within}
    shown = []
    for row in rows:
        inside = [r for r in rows if row.index and r.within == row.key]
        # An index is as well read as what is in it.
        read = bool(inside) and all(r.read for r in inside) if row.index else row.read is not None
        pages = [status[p] for p in held[row.id] if p in status]
        shown.append(
            {
                "id": row.id,
                "address": row.address,
                "within": ids.get(row.within),
                "index": row.index,
                "kind": row.kind,
                "pending": row.pending,
                "submitted": row.submitted,
                "downloaded": row.downloaded,
                "warnings": row.warnings,
                "errors": row.errors,
                "google_pages": row.pages,
                "read": min((r.read for r in inside if r.read), default=None) if row.index else row.read,
                "error": row.error,
                "holds": (sum(r.holds or 0 for r in inside) if row.index else row.holds) if read else None,
                # Those not in the site's list. An index's files can share some, so its can't be told.
                "away": None if row.index or not read else (row.away or 0) + len(held[row.id]) - len(pages),
                "indexed": pages.count("indexed") if read else None,
                "not_indexed": pages.count("not-indexed") if read else None,
                "unknown": pages.count("unknown") if read else None,
                "link": report(row.site_url),
            }
        )
    active = _of_site(workspace, site_id).filter(status__in=ACTIVE).exists()
    return {
        "connected": bool(of_site(workspace, site_id)),
        "reading": active,
        "checked": check.checked if check else None,
        "problem": check.problem if check else "",
        "sitemaps": shown,
    }


def report(site_url: str) -> str:
    """The property's Sitemaps report in Search Console, which says what each error is."""
    return "https://search.google.com/search-console/sitemaps?" + urlencode({"resource_id": site_url})
