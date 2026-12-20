"""Reading a site's pages and profiling them: the `index_site` job (issue #259, decision 0058).

The job reads every page the site lists, one at a time and no faster than the site's rate,
then builds each page's profile. A plain read comes first. It asks only for a page that has
changed since the last read (`ETag`, `Last-Modified`), so an unchanged page costs nothing.
Only a page the plain read could not get is paid for, through the same fallback and payment
record as a brief build. The job runs under the usage recorder, so every charge is a cost
record against the workspace (decision 0050).

Each page is written in its own short transaction, so a job stopped part way keeps what it
read. Run again, it carries on: a page this site's run dealt with since it began is not read
again, and a page whose payment was cut off is not paid for twice (the payment record says
so). The run pays for no more than the most it showed when it was started.

Locks, in the order of decision 0038: the workspace (`FOR KEY SHARE`), the job's row, the
site (`FOR NO KEY UPDATE`), the workspace's advisory lock for pages when addresses move, the
pages in id order, then their addresses and their links.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job
from engine import extract, fetch, meter, pagefacts, sitemaps
from engine import profile as profiling
from usage import budget, record

from . import addresses, finding
from .models import Page, PageLink, PageUrl, Site, SitePage, SiteScope

log = logging.getLogger(__name__)

JOB_KIND = "index_site"
FAILED = "Pages could not be read. Try again."
NOT_ALLOWED = "Not done: the person who asked can no longer change this workspace's sites."
NO_MORE_PAYING = "Not paid for: the site has more pages than when reading it was agreed."
LEFT_OUT = "Redirects where it may not read"
BUSY = (Site.FindStatus.QUEUED, Site.FindStatus.FINDING)
# Answers that mean the site turned the read away, rather than that the page is missing.
REFUSALS = (401, 403, 429)
# Answers the paid fallback cannot change: the page is not there, or is not a web page.
GONE = (404, 410)
# Pages profiled, or written, in one transaction.
BATCH = 200
Mark = Page.Mark
# Kept here so a test can stand in for the clock and the wait.
_clock = time.monotonic
_sleep = time.sleep


class NotAllowed(Exception):
    """The person asking can no longer change the workspace's sites."""


class Busy(Exception):
    """The site's pages are still being found, so how many to read is not known yet."""


class _NoMorePaying(Exception):
    """Paying for this page would take the run past the most it showed when it was started."""


# A page whose content is worth keeping, so a page that can have a profile.
ELIGIBLE = Q(excluded=False, mark="", read_at__isnull=False) & ~Q(text_hash="")


def estimate(page_count: int) -> Decimal:
    """The most reading every page can cost: each one paid for, at the most a paid page costs
    (decision 0050). As the site shows it."""
    return budget.PAGE_USD * page_count


def start(workspace: Workspace, user: User, site_id, *, go_ahead: bool = False) -> bool:
    """Queue a run that reads the site's pages, unless one is queued or running. Raises
    `budget.OverBudget` when it could take the month over budget and no owner or admin said
    to go ahead. False when the site or the workspace has gone."""
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            return False
        if not access.allows(access.held_role(user.pk, workspace), Action.MANAGE):
            raise NotAllowed
        site = Site.objects.in_workspace(workspace).select_for_update(no_key=True).filter(id=site_id).first()
        if site is None:
            return False
        if site.index_status in BUSY:
            return True
        if site.find_status in BUSY:
            raise Busy
        most = estimate(finding.page_counts(workspace.id, [site.id]).get(site.id, 0))
        budget.guard(workspace, user.pk, most, go_ahead)
        Site.objects.in_workspace(workspace).filter(id=site.id).update(
            index_status=Site.FindStatus.QUEUED, index_error=""
        )
        jobs.enqueue(
            workspace, JOB_KIND, {"site_id": str(site.id), "user_id": str(user.pk), "most": str(most)}
        )
    return True


# --- one page ---------------------------------------------------------------------------


@dataclass
class Outcome:
    """What one read found, to be written in one transaction."""

    page_id: object
    address: str
    mark: str = ""
    error: str = ""
    unchanged: bool = False  # 304: everything kept as it was
    status: int | None = None
    via: str = ""
    final: str = ""
    hops: list[str] = field(default_factory=list)
    canonical: str = ""
    noindex: bool = False
    etag: str = ""
    last_modified: str = ""
    title: str = ""
    h1: str = ""
    headings: list[dict] = field(default_factory=list)
    text: str | None = None
    links: list[pagefacts.Link] = field(default_factory=list)
    refused: bool = False
    skipped: bool = False  # left out by the site's rules: nothing written to the page
    cost: float = 0.0


def _key(address: str) -> tuple[str, str, str] | None:
    try:
        return addresses.page_key(addresses.page_address(address))
    except addresses.Refused:
        return None


def _paced(rate: float, crawl_delay: float) -> Callable[[], None]:
    """Wait between reads so the site gets no more than its rate, or robots.txt's crawl delay."""
    gap = max(1 / max(rate, 0.01), crawl_delay)
    last = [None]

    def wait() -> None:
        if last[0] is not None:
            left = gap - (_clock() - last[0])
            if left > 0:
                _sleep(left)
        last[0] = _clock()

    return wait


def read_one(
    page: Page, rules: finding.Rules, wait: Callable[[], None], before_paying: Callable[[], None]
) -> Outcome:
    """Read one page: plainly, asking only for a change, then from the paid fallback if the
    plain read was turned away or failed. Outside any transaction."""
    out = Outcome(page.id, page.address)
    key = _key(page.address)
    if key is None or not _wanted(rules, page.address, key):
        out.skipped = True
        return out
    if not _robots_allow(rules, page.address, key):
        out.mark = Mark.ROBOTS
        return out
    conditional = page.read_at is not None and page.read_via == "direct" and page.mark in ("", Mark.NOINDEX)
    with meter.tallied() as spent:
        wait()
        try:
            read = fetch.read_site_page(
                page.address,
                etag=page.etag if conditional else "",
                last_modified=page.last_modified if conditional else "",
                allowed=lambda address: _allowed(rules, address),
            )
        except fetch.Blocked as e:
            out.mark, out.error = Mark.FAILED, str(e)
            return out
        out.status, out.final, out.hops = read.status, read.address, read.hops
        if read.stopped:
            # It leads where the site's rules say not to read: never asked for, nor paid for.
            out.mark, out.error = Mark.REDIRECTED, LEFT_OUT
            return out
        out.refused = read.status in REFUSALS
        if read.status == 304:
            out.unchanged = True
            return out
        html, via, final = read.html, "direct", read.address
        got = None
        if (
            html is None
            and read.status not in GONE
            and read.error != "Not an HTML page"
            and _key(read.address) is not None
        ):
            try:
                got = fetch.read_paid(read.address, read.error, before_paying)
            except _NoMorePaying:
                got = fetch.Fetched(read.address, None, "none", NO_MORE_PAYING)
            if got.html:
                html, via, final = got.html, "firecrawl", got.final_url or read.address
                out.status = 200
        out.cost = spent[0]
    if html is None:
        out.error = (got.error if got is not None and got.error == NO_MORE_PAYING else read.error or FAILED)[
            :300
        ]
        if read.status is not None and read.status not in REFUSALS:
            out.mark = Mark.NOT_OK
        else:
            out.mark = Mark.REFUSED if out.refused else Mark.FAILED
        return out
    out.via, out.final = via, final
    out.etag, out.last_modified = (read.etag, read.last_modified) if via == "direct" else ("", "")
    facts = pagefacts.facts(html, final)
    page_text = extract.extract(html, final)
    out.title, out.h1 = facts.title, facts.h1
    out.headings = page_text.outline
    out.text = "\n\n".join(b["text"] for b in page_text.blocks if b["type"] != "image" and b["text"])
    out.links = facts.links
    out.canonical = facts.canonical
    out.noindex = facts.noindex or pagefacts.noindex_in(read.robots)
    return out


def _wanted(rules: finding.Rules, address: str, key: tuple[str, str, str]) -> bool:
    """Inside the site, and not in a path its owner said to skip."""
    if not rules.in_scope(key[1], key[2]):
        return False
    bare = key[2].split("?", 1)[0]
    if rules.include and not any(finding.matches(bare, p) for p in rules.include):
        return False
    return not any(finding.matches(bare, p) for p in rules.exclude)


def _robots_allow(rules: finding.Rules, address: str, key: tuple[str, str, str]) -> bool:
    parser = rules.robots.get(key[1])
    return parser is None or parser.can_fetch(fetch.USER_AGENT, address)


def _allowed(rules: finding.Rules, address: str) -> bool:
    """Whether a redirect may be followed to `address`: inside the site, not skipped, and
    allowed by robots.txt."""
    key = _key(address)
    return key is not None and rules.keeps(address, key[1], key[2])


def _alias_target(out: Outcome, rules: finding.Rules) -> tuple[str, str, str, str] | None:
    """Where the page's content really lives, when that is another address in the site:
    (address, key, host, path). The canonical the page names comes first, as the page's own
    last word on it; then where a redirect led."""
    own = _key(out.address)
    for address in (out.canonical, out.final):
        if not address:
            continue
        key = _key(address)
        if key is None or (own is not None and key[0] == own[0]):
            continue
        if not rules.in_scope(key[1], key[2]):
            return None
        return addresses.page_address(address), *key
    return None


def write_one(job: Job, site_id, out: Outcome, rules: finding.Rules) -> object | None:
    """Keep what one read found, in one transaction, and count it on the site. Returns the id
    of a page this site now lists because this one turned out to be its alias, for the run
    to read too; otherwise None."""
    target = None if out.unchanged or out.text is None else _alias_target(out, rules)
    moved = out.final and _key(out.final) != _key(out.address)
    named_other = bool(out.canonical) and _key(out.canonical) not in (None, _key(out.final or out.address))
    with jobs.leased(job):
        workspace_id = job.workspace_id
        site = (
            Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site_id).first()
        )
        if site is None:
            raise jobs.Gone
        other = None
        if target is not None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"pages {workspace_id}"])
            other = (
                PageUrl.objects.in_workspace(workspace_id)
                .filter(key=target[1])
                .values_list("page_id", flat=True)
                .first()
            )
        ids = sorted({out.page_id, *([other] if other else [])})
        pages = {
            p.id: p
            for p in Page.objects.in_workspace(workspace_id)
            .select_for_update()
            .filter(id__in=ids)
            .order_by("id")
        }
        page = pages.get(out.page_id)
        if page is None:
            return None
        now = timezone.now()
        newly_listed = None
        counts = {"index_read": 0, "index_failed": 0, "index_excluded": 0, "index_refused": 0}
        counts["index_refused"] = int(out.refused)
        if out.skipped:
            counts["index_excluded"] = 1
        elif out.unchanged:
            page.read_at = now
            page.save(update_fields=["read_at"])
            counts["index_read"] = 1
        elif out.text is None:
            page.read_at, page.mark, page.read_error = now, out.mark, out.error
            page.status_code = out.status
            fields = ["read_at", "mark", "read_error", "status_code"]
            if out.mark in (Mark.NOT_OK, Mark.ROBOTS, Mark.REDIRECTED):
                # Gone, or not to be read: what it said before no longer stands.
                page.profile, page.profile_version, page.etag, page.last_modified = {}, None, "", ""
                fields += ["profile", "profile_version", "etag", "last_modified"]
                PageLink.objects.in_workspace(workspace_id).filter(page_id=page.id).delete()
            page.save(update_fields=fields)
            key = "index_excluded" if out.mark in (Mark.ROBOTS, Mark.REDIRECTED) else "index_failed"
            counts[key] = 1
        else:
            mark = ""
            if target is not None and other is not None and other != page.id:
                # Another page already has the address this one leads to: this one's addresses
                # become that page's aliases, and this page is kept, marked.
                kind = PageUrl.Kind.REDIRECT if moved else PageUrl.Kind.VARIANT
                PageUrl.objects.in_workspace(workspace_id).filter(page_id=page.id).update(
                    page_id=other, kind=kind
                )
                mark = Mark.REDIRECTED if moved else Mark.CANONICAL
                # The site lists the page this one leads to, so the site's run reads it too.
                listed, created = SitePage.objects.in_workspace(workspace_id).get_or_create(
                    workspace_id=workspace_id, site_id=site.id, page_id=other
                )
                if created or listed.read_at is None or listed.read_at < site.index_started:
                    newly_listed = other
            elif target is not None:
                # The address it leads to is this page's own from now on, and the old one an alias.
                kind = PageUrl.Kind.REDIRECT if moved else PageUrl.Kind.VARIANT
                PageUrl.objects.in_workspace(workspace_id).filter(page_id=page.id).exclude(
                    key=target[1]
                ).update(kind=kind)
                if other is None:
                    PageUrl.objects.create(
                        workspace_id=workspace_id,
                        page=page,
                        key=target[1],
                        host=target[2],
                        path=target[3],
                        kind=PageUrl.Kind.CURRENT,
                    )
                else:
                    PageUrl.objects.in_workspace(workspace_id).filter(key=target[1]).update(
                        kind=PageUrl.Kind.CURRENT
                    )
                page.address = target[0]
            elif moved or named_other:
                # It leads somewhere outside the site: kept, marked, never profiled.
                mark = Mark.REDIRECTED if moved else Mark.CANONICAL
            if not mark and out.noindex:
                mark = Mark.NOINDEX
            text = out.text
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            page.read_at, page.read_via, page.mark, page.read_error = now, out.via, mark, ""
            page.status_code, page.final_address = out.status, out.final[:2000]
            page.canonical, page.noindex = out.canonical[:2000], out.noindex
            page.etag, page.last_modified = out.etag, out.last_modified
            page.title, page.h1, page.headings = out.title, out.h1, out.headings
            page.text, page.text_hash = text, digest
            page.save()
            _links(workspace_id, page, out.links, rules)
            counts["index_read" if not mark else "index_excluded"] = 1
        # The site's own mark that its run dealt with the page, whatever another site's run did.
        SitePage.objects.in_workspace(workspace_id).filter(site_id=site.id, page_id=page.id).update(
            read_at=now
        )
        Site.objects.in_workspace(workspace_id).filter(id=site.id).update(
            index_read=site.index_read + counts["index_read"],
            index_failed=site.index_failed + counts["index_failed"],
            index_excluded=site.index_excluded + counts["index_excluded"],
            index_refused=site.index_refused + counts["index_refused"],
            index_cost=site.index_cost + Decimal(str(round(out.cost, 6))),
        )
    return newly_listed


def _links(workspace_id, page: Page, links: list[pagefacts.Link], rules: finding.Rules) -> None:
    """Replace the page's links with the ones just read."""
    PageLink.objects.in_workspace(workspace_id).filter(page_id=page.id).delete()
    rows = []
    for n, link in enumerate(links):
        key = _key(link.address)
        rows.append(
            PageLink(
                workspace_id=workspace_id,
                page=page,
                position=n,
                address=link.address[:2000],
                key=(key[0] if key else link.address)[:2000],
                anchor=link.anchor,
                internal=bool(key) and rules.in_scope(key[1], key[2]),
                nofollow=link.nofollow,
            )
        )
    PageLink.objects.bulk_create(rows, batch_size=BATCH)


# --- profiles ---------------------------------------------------------------------------


def _inputs(row: dict) -> str:
    """A digest of everything a page's profile is built from, besides the site's title ending."""
    parts = [row["address"], row["title"], row["h1"], row["headings"], row["text_hash"]]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()


def _blocks(text: str) -> list[dict]:
    return [{"type": "p", "text": part} for part in text.split("\n\n") if part]


def build_profiles(job: Job | None, site: Site) -> None:
    """Profile every page of the site that can have one, against the site's other pages.

    A page keeps what was picked and counted from it until anything it was built from (its
    address, title, headings or text), the title ending or the profile rules change, so a run
    over an unchanged site only weighs the terms again. Each write checks the page still
    holds what was profiled: a page another run has read since keeps that run's profile.
    """
    workspace_id = site.workspace_id
    listed = SitePage.objects.in_workspace(workspace_id).filter(site_id=site.id).values("page_id")
    rows = list(
        Page.objects.in_workspace(workspace_id)
        .filter(ELIGIBLE, id__in=listed)
        .order_by("id")
        .values("id", "address", "title", "h1", "headings", "text", "text_hash", "profile")
    )
    suffix = profiling.title_suffix([r["title"] for r in rows])
    detected = (
        Site.objects.in_workspace(workspace_id)
        .filter(id=site.id, title_suffix_set=False)
        .update(title_suffix=suffix)
    )
    if not detected:
        # Set by an owner, perhaps since the run began: theirs stands.
        suffix = (
            Site.objects.in_workspace(workspace_id)
            .filter(id=site.id)
            .values_list("title_suffix", flat=True)
            .first()
            or ""
        )
    for r in rows:
        r["inputs"] = _inputs(r)
    stale = [
        r
        for r in rows
        if (r["profile"] or {}).get("version") != profiling.PROFILE_VERSION
        or r["profile"].get("inputs") != r["inputs"]
        or r["profile"].get("suffix") != suffix
    ]
    reads = [
        profiling.Read(r["address"], r["title"], r["h1"], r["headings"], _blocks(r["text"])) for r in stale
    ]
    picked = []
    for read in reads:
        if job is not None:
            jobs.heartbeat(job)
        picked.append(profiling.candidates(extract.Page(read.h1 or read.title, read.blocks)))
    measured = profiling.measure(reads, picked, suffix)
    for r, m in zip(stale, measured, strict=True):
        r["profile"] = {
            "version": profiling.PROFILE_VERSION,
            "inputs": r["inputs"],
            "suffix": suffix,
            "words": m["words"],
            "anchors": m["anchors"],
            "candidates": m["candidates"],
        }
    weighed = profiling.distinctive([r["profile"]["candidates"] for r in rows])
    for r, chosen in zip(rows, weighed, strict=True):
        r["profile"]["terms"] = chosen
    # A page that can no longer have a profile, such as one now marked noindex, loses it.
    left = list(
        Page.objects.in_workspace(workspace_id)
        .filter(id__in=listed, profile_version__isnull=False)
        .exclude(id__in=[r["id"] for r in rows])
        .order_by("id")
        .values_list("id", flat=True)
    )
    for n in range(0, len(left), BATCH):
        with jobs.leased(job) if job is not None else transaction.atomic():
            chunk_ids = left[n : n + BATCH]
            list(
                Page.objects.in_workspace(workspace_id)
                .select_for_update()
                .filter(id__in=chunk_ids)
                .order_by("id")
            )
            # Only a page that still can't have one: another run may have read it since.
            Page.objects.in_workspace(workspace_id).filter(id__in=chunk_ids).exclude(ELIGIBLE).update(
                profile={}, profile_version=None
            )
    for n in range(0, len(rows), BATCH):
        chunk = rows[n : n + BATCH]
        with jobs.leased(job) if job is not None else transaction.atomic():
            ids = [r["id"] for r in chunk]
            list(
                Page.objects.in_workspace(workspace_id).select_for_update().filter(id__in=ids).order_by("id")
            )
            for r in chunk:
                Page.objects.in_workspace(workspace_id).filter(
                    ELIGIBLE, id=r["id"], address=r["address"], text_hash=r["text_hash"]
                ).update(
                    profile=r["profile"],
                    profile_version=profiling.PROFILE_VERSION,
                    words=r["profile"]["words"],
                )


# --- the job ---------------------------------------------------------------------------


def run(job: Job) -> None:
    workspace_id = job.workspace_id
    site_id = job.payload.get("site_id")
    with jobs.leased(job):
        site = (
            Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site_id).first()
        )
        if site is None:
            jobs.finish(job)
            return
        user_id = job.payload.get("user_id")
        workspace = Workspace.objects.select_related("organisation").get(id=workspace_id)
        if not user_id or not access.can(user_id, Action.MANAGE, workspace):
            raise jobs.JobFailed(NOT_ALLOWED)
        scopes = list(
            SiteScope.objects.in_workspace(workspace_id).filter(site=site).order_by("position", "id")
        )
        listed = SitePage.objects.in_workspace(workspace_id).filter(site_id=site.id).values("page_id")
        total = Page.objects.in_workspace(workspace_id).filter(id__in=listed, excluded=False).count()
        changes: dict = {"index_status": Site.FindStatus.FINDING, "index_total": total}
        if not (site.index_status == Site.FindStatus.FINDING and site.index_started):
            # A new run. One that was stopped part way carries on from where it got to.
            changes.update(
                index_started=timezone.now(),
                index_read=0,
                index_failed=0,
                index_excluded=0,
                index_refused=0,
                index_cost=0,
            )
        Site.objects.in_workspace(workspace_id).filter(id=site.id).update(**changes)
        site = Site.objects.in_workspace(workspace_id).get(id=site.id)

    robots: dict = {}
    delay = 0.0
    if site.respect_robots:
        for host in dict.fromkeys(s.host for s in scopes if s.kind == SiteScope.Kind.INCLUDE):
            jobs.heartbeat(job)
            parser, _, _problem = sitemaps.robots(f"https://{host}/")
            robots[host] = parser
            if parser is not None:
                delay = max(delay, float(parser.crawl_delay(fetch.USER_AGENT) or 0))
    rules = finding.Rules(scopes, site.include, site.exclude, robots)
    wait = _paced(site.rate, delay)
    # The most it showed when it was started, which the run never pays past.
    most = Decimal(job.payload.get("most") or estimate(total))

    def before_paying() -> None:
        jobs.heartbeat(job)
        spent = (
            Site.objects.in_workspace(workspace_id)
            .filter(id=site.id)
            .values_list("index_cost", flat=True)
            .first()
        )
        if spent is None:
            raise jobs.Gone
        if spent + budget.PAGE_USD > most:
            raise _NoMorePaying

    def to_read() -> list[Page]:
        """This site's pages its run has not dealt with yet, in a fixed order."""
        done = SitePage.objects.in_workspace(workspace_id).filter(
            site_id=site.id, read_at__gte=site.index_started
        )
        return list(
            Page.objects.in_workspace(workspace_id)
            .filter(id__in=listed, excluded=False)
            .exclude(id__in=done.values("page_id"))
            .order_by("id")
        )

    pending = to_read()
    seen = {p.id for p in pending}
    while pending:
        page = pending.pop(0)
        jobs.heartbeat(job)
        out = read_one(page, rules, wait, before_paying)
        also = write_one(job, site.id, out, rules)
        # Spending is written as it happens, so the budget sees it, and a stop never loses it.
        record.flush()
        if also is not None and also not in seen:
            seen.add(also)
            more = Page.objects.in_workspace(workspace_id).filter(id=also, excluded=False).first()
            if more is not None:
                pending.append(more)

    jobs.heartbeat(job)
    build_profiles(job, site)
    with jobs.leased(job):
        found = (
            Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site.id).first()
        )
        if found is None:
            jobs.finish(job)
            return
        Site.objects.in_workspace(workspace_id).filter(id=site.id).update(
            index_status=Site.FindStatus.DONE, index_error="", indexed_at=timezone.now()
        )
        jobs.finish(job)


def failed(job: Job) -> None:
    error = (job.result or {}).get("error") or FAILED
    Site.objects.in_workspace(job.workspace).filter(
        id=job.payload.get("site_id"), index_status__in=BUSY
    ).update(index_status=Site.FindStatus.FAILED, index_error=error[:500])
