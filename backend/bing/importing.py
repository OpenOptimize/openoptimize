"""Importing what Bing holds for a site, as one job on the thread for long ones. See
docs/decisions/0180.

First the lists for the whole site. Then what can only be asked for one at a time: each page's
searches, each search's days, each linked page's links and each sitemap that lists others. A
request made is noted on its row, so a job that hands over, pauses or dies carries on where it
was. Each answer is written in a transaction of its own, and no request is made inside one.

Locks: the workspace and the job (`jobs.leased`). Only the job of the current run writes.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from alerts import runs as alerts
from briefs import jobs, schedules
from briefs.models import Job
from sites import addresses

from . import checks, client, keys
from .models import (
    Address,
    Answer,
    BingKey,
    BingLink,
    BingPage,
    BingQuery,
    BingSite,
    CrawlDay,
    CrawlIssue,
    InboundLink,
    LinkedPage,
    PageQueryStat,
    PageStat,
    QueryStat,
    QueryTrafficDay,
    Sitemap,
    Skipped,
    TotalDay,
)

log = logging.getLogger(__name__)

IMPORT_JOB = "import_bing"
# Bing's figures change daily at most.
EVERY = timedelta(days=1)
Status = BingSite.Status
BUSY = (Status.QUEUED, Status.IMPORTING, Status.WAITING)

# How long one job works before it goes to the back of the queue.
SLICE_SECONDS = 10 * 60
# Microsoft gives no limits, only "throttled". So the pause doubles up to a few hours.
PAUSE = timedelta(minutes=15)
PAUSE_MAX = timedelta(hours=4)
UNREACHABLE_MAX = 5
# And how many before one request is left out.
ONE_MISSES_MAX = 3
# A list of pages of links longer than this is Bing repeating itself.
LINK_PAGES_MAX = 2000
BATCH = 2000
# What is asked once for the whole site, in this order.
LISTS = (
    "GetRankAndTrafficStats",
    "GetQueryStats",
    "GetPageStats",
    "GetCrawlStats",
    "GetCrawlIssues",
    "GetFeeds",
    "GetLinkCounts",
)
# Figures older than this are no longer expected to change. A smaller one then means Bing is
# letting go of part of it, and what was held stays.
SETTLED = timedelta(days=28)

NOT_ALLOWED = "Not done: the person who asked can no longer change this workspace's sites."
NO_KEY = "No Bing API key works for this any more. Add one in Settings → Integrations, then import."
NO_ACCESS = (
    "No key here can read this site at Bing. Check it is still verified in Bing Webmaster Tools "
    "for the account the key belongs to."
)
UNREACHABLE = "Bing didn't answer. Import again later: it continues from where it stopped."
FAILED = "The import stopped before it finished. Import again: it continues from where it stopped."
REFUSED = "Bing wouldn't give this list."
NO_ANSWER = "Bing gave no usable answer for this list. A later import tries again."


# What is asked for one row at a time, and the field that notes when.
ONE_AT_A_TIME: tuple[tuple[str, type[models.Model], str], ...] = (
    ("GetPageQueryStats", BingPage, "queries_asked"),
    ("GetQueryTrafficStats", BingQuery, "daily_asked"),
    ("GetUrlLinks", LinkedPage, "links_asked"),
    ("GetFeedDetails", Sitemap, "details_asked"),
)


class _Stopped(Exception):
    """Someone stopped this import, or the site is gone."""


class _HandedOver(Exception):
    """This job has done its share, and queued another for the rest."""


def digest_of(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8", "surrogatepass")).hexdigest()


def _address(text: str) -> dict:
    try:
        key, host, path = addresses.page_key(addresses.page_address(text))
    except addresses.Refused:
        key = host = path = ""
    return {"address": text, "key": key, "host": host, "path": path}


# --- starting -----------------------------------------------------------------------------


def queue(workspace: Workspace, site_id: uuid.UUID, user_id) -> None:
    """Queue an import of a site the caller holds, for the person who asked or, for nobody, as
    the automatic one."""
    run_id = uuid.uuid4()
    rows = BingSite.objects.in_workspace(workspace).filter(id=site_id)
    fields: dict[str, Any] = {"status": Status.QUEUED, "run": run_id, "total": 0, "done": 0}
    fields |= {"pauses": 0, "misses": 0, "waiting_until": None}
    if user_id is not None:
        fields["error"] = ""
    now = timezone.now()
    held = rows.values_list("status", "began").first()
    # One stopped part way, within the last day, carries on where it was for a person. The daily
    # turn always starts afresh.
    unfinished = held is not None and held[0] in (Status.STOPPED, Status.FAILED, Status.WAITING)
    recent = held is not None and held[1] is not None and now - held[1] < EVERY
    began = held[1] if unfinished and recent and user_id is not None else None
    if began is None:
        began = now
        fields |= {"began": now, "links_listed": 0}
        LinkedPage.objects.in_workspace(workspace).filter(bing_site_id=site_id).update(links_page=0)
    rows.update(**fields)
    if began != now:
        _ask_again(workspace, site_id)
    rows.filter(first_asked_at=None).update(first_asked_at=timezone.now())
    payload = {"subject": str(site_id), "run": str(run_id), "began": began.isoformat()}
    if user_id is not None:
        payload["requested_by"] = str(user_id)
    jobs.enqueue(workspace, IMPORT_JOB, payload)


def _ask_again(workspace: Workspace, site_id: uuid.UUID) -> None:
    """In an import carried on, lists given up on and single requests skipped are asked again."""
    held = {"bing_site_id": site_id}
    gone = Answer.objects.in_workspace(workspace).filter(**held, error=NO_ANSWER)
    gone._raw_delete(gone.db)
    for method, model, field in ONE_AT_A_TIME:
        skipped = Skipped.objects.in_workspace(workspace).filter(**held, method=method)
        rows = model.objects.in_workspace(workspace).filter(**held, digest__in=skipped.values("digest"))
        rows.update(**{field: None})


def _wanted(workspace_id, site_id) -> bool:
    """Whether an automatic import still has a reason to run."""
    used = BingLink.objects.in_workspace(workspace_id).filter(bing_site_id=site_id)
    return used.exists() and schedules.is_on(workspace_id, IMPORT_JOB, site_id)


# --- the job ------------------------------------------------------------------------------


def _mine(job: Job):
    return BingSite.objects.in_workspace(job.workspace_id).filter(
        id=job.payload.get("subject"), run=job.payload.get("run"), status__in=BUSY
    )


def run(job: Job) -> None:
    if "run" not in job.payload:
        # The daily turn. It carries on as an import of its own, so that one under way is
        # never joined by a second.
        with jobs.leased(job):
            subject = job.payload.get("subject")
            row = (
                BingSite.objects.in_workspace(job.workspace_id)
                .select_for_update(no_key=True)
                .filter(id=subject)
                .first()
            )
            if row is not None and row.status not in BUSY:
                if _wanted(job.workspace_id, row.id):
                    queue(job.workspace, row.id, None)
                else:
                    # Switched off or no key left: nothing comes, which a check can say.
                    _look(job.workspace, row.id, brought=False)
            jobs.finish(job)
        return
    try:
        _Run(job).all()
    except (_Stopped, _HandedOver):
        return
    except client.Throttled:
        _pause(job)
    except client.Unreachable:
        _pause(job, missed=True)


def _look(workspace, bing_site_id, **how: bool) -> None:
    """Have the alert checks look at every site that uses this Bing site. The caller holds the
    workspace."""
    sites = BingLink.objects.in_workspace(workspace).filter(bing_site_id=bing_site_id)
    alerts.queue(workspace, sites.values_list("site_id", flat=True), checks.SOURCE, **how)


def _again(job: Job, when: datetime, **fields: Any) -> None:
    """Carry the run on in a new job, not before `when`."""
    with jobs.leased(job):
        if not _mine(job).update(**fields):
            raise _Stopped
        later = jobs.enqueue(job.workspace, IMPORT_JOB, job.payload)
        Job.objects.in_workspace(job.workspace).filter(id=later.id).update(run_after=when)
        jobs.finish(job)


def _pause(job: Job, *, missed: bool = False) -> None:
    row = _mine(job).first()
    if row is None:
        return
    misses = row.misses + 1 if missed else 0
    if misses >= UNREACHABLE_MAX:
        raise jobs.JobFailed(UNREACHABLE)
    pauses = row.pauses + 1
    until = timezone.now() + min(PAUSE * 2 ** min(pauses - 1, 10), PAUSE_MAX)
    try:
        _again(job, until, status=Status.WAITING, waiting_until=until, pauses=pauses, misses=misses)
    except _Stopped:
        return


def failed(job: Job) -> None:
    """Run inside the transaction that fails the job."""
    if "run" in job.payload and _mine(job).update(
        status=Status.FAILED, run=None, waiting_until=None, error=job.error or FAILED
    ):
        _look(job.workspace, job.payload.get("subject"), brought=False)


class _Run:
    """One job's share of an import."""

    def __init__(self, job: Job) -> None:
        self.job = job
        self.began = datetime.fromisoformat(job.payload["began"])
        self.started = time.monotonic()
        found = _mine(job).first()
        if found is None:
            raise _Stopped
        self.site = found
        self.workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
        self.key_id: uuid.UUID | None = None
        self.key = ""
        # Keys that were tried and can't read this site.
        self.cannot: set[uuid.UUID] = set()

    # --- the key -------------------------------------------------------------------------

    def _pick(self) -> None:
        """The site's own key if it works, or another of the workspace's that may read it."""
        own = _mine(self.job).values_list("key_id", flat=True).first()
        working = [k for k in keys.working(self.workspace) if k.id not in self.cannot]
        working.sort(key=lambda k: k.id != own)
        for row in working:
            value = keys.value(row)
            if value is None:
                log.warning("This server's encryption key may have changed. Add the Bing API key again.")
                self._refused(row)
                continue
            self.key_id, self.key = row.id, value
            return
        raise jobs.JobFailed(NO_ACCESS if self.cannot else NO_KEY)

    def _refused(self, row: BingKey) -> None:
        with jobs.leased(self.job):
            keys.mark_refused(self.job.workspace_id, row.id)

    def check(self) -> None:
        jobs.heartbeat(self.job)
        if not _mine(self.job).exists():
            raise _Stopped
        user_id = self.job.payload.get("requested_by")
        if user_id is None:
            if not _wanted(self.job.workspace_id, self.site.id):
                with jobs.leased(self.job):
                    _mine(self.job).update(status=Status.STOPPED, run=None, waiting_until=None)
                raise _Stopped
        elif not access.can(user_id, Action.MANAGE, self.workspace):
            raise jobs.JobFailed(NOT_ALLOWED)
        # A key taken away stops being used at once.
        if (
            self.key_id
            and not BingKey.objects.in_workspace(self.workspace).filter(id=self.key_id, problem="").exists()
        ):
            self.key_id = None

    def ask(self, method: str, **params: str | int) -> Any:
        while True:
            self.check()
            if self.key_id is None:
                self._pick()
            assert self.key_id is not None
            try:
                found = client.call(self.key, method, siteUrl=self.site.url, **params)
            except client.KeyRefused:
                with jobs.leased(self.job):
                    keys.mark_refused(self.job.workspace_id, self.key_id)
                self.key_id = None
            except client.NoAccess:
                self.cannot.add(self.key_id)
                self.key_id = None
            else:
                with jobs.leased(self.job):
                    mine = _mine(self.job)
                    mine.update(status=Status.IMPORTING, waiting_until=None, pauses=0, misses=0)
                    # Locked, so it can't be removed before it is written here.
                    held = BingKey.objects.in_workspace(self.workspace).filter(id=self.key_id)
                    if held.select_for_update(no_key=True).first() is not None:
                        mine.update(key_id=self.key_id)
                return found

    def share(self) -> None:
        if time.monotonic() - self.started > SLICE_SECONDS:
            _again(self.job, timezone.now(), status=Status.QUEUED)
            raise _HandedOver

    # --- the order of things --------------------------------------------------------------

    def all(self) -> None:
        with jobs.leased(self.job):
            if not _mine(self.job).update(status=Status.IMPORTING, waiting_until=None):
                raise _Stopped
        writers = (
            self.totals,
            self.queries,
            self.pages,
            self.crawl,
            self.issues,
            self.feeds,
            self.links,
        )
        for method, write in zip(LISTS, writers, strict=True):
            answered = Answer.objects.in_workspace(self.workspace).filter(
                bing_site=self.site, method=method, asked__gte=self.began
            )
            if not answered.exists():
                self.read_list(method, write)
        self.count()
        for method, pending, field, one in self.each():
            for row in pending.order_by("id").iterator():
                self.share()
                self.one(method, row, field, one)
                with jobs.leased(self.job):
                    _mine(self.job).update(done=F("done") + 1)
        with jobs.leased(self.job):
            if not _mine(self.job).update(
                status=Status.DONE, run=None, error="", imported_at=timezone.now(), pauses=0, misses=0
            ):
                raise _Stopped
            # What was refused or given up on before this run and is no longer listed.
            refused = Skipped.objects.in_workspace(self.workspace).filter(bing_site=self.site)
            refused.filter(asked__lt=self.began).delete()
            # A first import answers for days the checks have had no figures of.
            _look(self.workspace, self.site.id, anew=self.site.imported_at is None)
            jobs.finish(self.job)

    def give_up(self) -> bool:
        """Whether to go on without what was just asked for. After a few tries in a row the fault
        may be in that one request. The count carries on until something is answered, so when
        nothing is, the run still ends as unreachable."""
        misses = _mine(self.job).values_list("misses", flat=True).first()
        if misses is None or misses + 1 < ONE_MISSES_MAX:
            return False
        if misses + 1 >= UNREACHABLE_MAX:
            raise jobs.JobFailed(UNREACHABLE)
        with jobs.leased(self.job):
            _mine(self.job).update(misses=F("misses") + 1)
        return True

    def read_list(self, method: str, write: Callable[[Any], int]) -> None:
        self.share()
        # Before asking, so a day that ends while Bing answers isn't taken as over.
        asked = timezone.now()
        error, count = "", 0
        try:
            if method == "GetLinkCounts":
                count = write(None)
            else:
                found = self.ask(method)
                with jobs.leased(self.job):
                    if not _mine(self.job).exists():
                        raise _Stopped
                    count = write(found)
        except client.Refused:
            error = REFUSED
        except client.Unreachable:
            if not self.give_up():
                raise
            error = NO_ANSWER
        with jobs.leased(self.job):
            Answer.objects.in_workspace(self.workspace).update_or_create(
                bing_site=self.site,
                method=method,
                defaults={
                    "workspace": self.workspace,
                    "asked": asked,
                    "rows": count,
                    "error": error,
                },
            )

    def each(self) -> list[tuple[str, Any, str, Callable[[Any], None]]]:
        """What is asked for one at a time: the method, the rows it is asked about, the field
        that notes when, and how."""
        listed = {"bing_site": self.site, "listed__gte": self.began}

        def pending(model: type[models.Model], field: str, **more: Any):
            rows = model.objects.in_workspace(self.workspace).filter(**listed, **more)
            return rows.filter(Q(**{field: None}) | Q(**{f"{field}__lt": self.began}))

        return [
            (method, pending(model, field, **more), field, one)
            for method, model, field, more, one in self.plan()
        ]

    def plan(self) -> list[tuple[str, type[models.Model], str, dict, Callable[[Any], None]]]:
        indexes = {"parent": "", "type__icontains": "index"}
        return [
            (method, model, field, indexes if model is Sitemap else {}, ask)
            for (method, model, field), ask in zip(
                ONE_AT_A_TIME,
                (self.page_queries, self.query_days, self.page_links, self.feed_details),
                strict=True,
            )
        ]

    def count(self) -> None:
        """How many requests this run makes, and how many are made. Known once the lists are in."""
        total = done = len(LISTS)
        for _method, model, field, more, _one in self.plan():
            rows = model.objects.in_workspace(self.workspace).filter(
                bing_site=self.site, listed__gte=self.began, **more
            )
            total += rows.count()
            done += rows.filter(**{f"{field}__gte": self.began}).count()
        with jobs.leased(self.job):
            _mine(self.job).update(total=total, done=done)

    def one(self, method: str, row: Any, field: str, write: Callable[[Any], None]) -> None:
        name = (
            row.address if isinstance(row, Address) else row.query if isinstance(row, BingQuery) else row.url
        )
        skipped = Skipped.objects.in_workspace(self.workspace).filter(
            bing_site=self.site, method=method, digest=row.digest
        )
        try:
            try:
                write(row)
            except client.Unreachable:
                if not self.give_up():
                    raise
                raise client.Refused from None
        except client.Refused:
            with jobs.leased(self.job):
                Skipped.objects.in_workspace(self.workspace).update_or_create(
                    bing_site=self.site,
                    method=method,
                    digest=row.digest,
                    defaults={"workspace": self.workspace, "what": name, "asked": timezone.now()},
                )
                self._noted(row, field)
            return
        with jobs.leased(self.job):
            skipped._raw_delete(skipped.db)
            self._noted(row, field)

    def _noted(self, row: Any, field: str) -> None:
        type(row).objects.in_workspace(self.workspace).filter(id=row.id).update(**{field: timezone.now()})

    # --- writing each answer ---------------------------------------------------------------

    def totals(self, found: Any) -> int:
        rows = self.days(found)
        objs = {
            d: TotalDay(workspace=self.workspace, bing_site=self.site, day=d, clicks=c, impressions=i)
            for d, c, i, _ in rows
        }
        self.upsert(TotalDay, list(objs.values()), ["bing_site", "day"], ["clicks", "impressions"])
        return len(objs)

    @staticmethod
    def days(found: Any) -> list[tuple[date, int, int, dict]]:
        """The rows that have a date and both counts."""
        out = []
        for row in client.rows(found):
            d = client.day(row.get("Date"))
            clicks, impressions = client.number(row.get("Clicks")), client.number(row.get("Impressions"))
            if d is not None and clicks is not None and impressions is not None:
                out.append((d, clicks, impressions, row))
        return out

    def intern(
        self, model: type[models.Model], texts: set[str], make: Callable[[str], dict]
    ) -> dict[str, int]:
        """The id of each text, adding those not held."""
        by_digest = {digest_of(t): t for t in texts}
        rows = [
            model(workspace=self.workspace, bing_site=self.site, digest=d, **make(t))
            for d, t in sorted(by_digest.items())
        ]
        model.objects.bulk_create(rows, ignore_conflicts=True, batch_size=BATCH)
        held = model.objects.in_workspace(self.workspace).filter(
            bing_site=self.site, digest__in=list(by_digest)
        )
        return {by_digest[d]: i for d, i in held.values_list("digest", "id")}

    def query_ids(self, texts: set[str]) -> dict[str, int]:
        return self.intern(BingQuery, texts, lambda t: {"query": t})

    def page_ids(self, texts: set[str]) -> dict[str, int]:
        return self.intern(BingPage, texts, _address)

    def stats(
        self, model: type[models.Model], found: list, ties: Callable[[str], dict], unique: list[str]
    ) -> int:
        """`found` are the rows of a `QueryStats` list, whose `Query` names a search or a page."""
        objs: dict[tuple, Any] = {}
        for d, clicks, impressions, row in found:
            tied = ties(client.text(row.get("Query")))
            raw = row.get("AvgImpressionPosition")
            clicked = row.get("AvgClickPosition")
            obj = model(
                workspace=self.workspace,
                bing_site=self.site,
                day=d,
                clicks=clicks,
                impressions=impressions,
                position_raw=raw if isinstance(raw, int) and abs(raw) < 2**31 else None,
                click_position_raw=clicked if isinstance(clicked, int) and abs(clicked) < 2**31 else None,
                **tied,
            )
            # A list that names one twice for a date keeps the one shown most.
            at = (*tied.values(), d)
            if at not in objs or objs[at].impressions < impressions:
                objs[at] = obj
        update = ["clicks", "impressions", "position_raw", "click_position_raw"]
        self.upsert(model, list(objs.values()), unique, update)
        return len(objs)

    def upsert(self, model: type[models.Model], objs: list, unique: list[str], update: list[str]) -> None:
        """Write over what is held for the same things and date. What Bing no longer lists stays,
        and so does a settled figure it now gives less of."""
        if not objs:
            return
        columns = [model._meta.get_field(name).attname for name in unique]
        old = [o for o in objs if o.day < timezone.localdate() - SETTLED]
        if old:
            held = model.objects.in_workspace(self.workspace).filter(
                bing_site=self.site, day__in=sorted({o.day for o in old})
            )
            for name in columns:
                if name not in ("day", "bing_site_id"):
                    held = held.filter(**{f"{name}__in": sorted({getattr(o, name) for o in old})})
            had = {row[:-1]: row[-1] for row in held.values_list(*columns, "impressions")}
            objs = [o for o in objs if o.impressions >= had.get(tuple(getattr(o, n) for n in columns), 0)]
        model.objects.bulk_create(
            objs, update_conflicts=True, unique_fields=unique, update_fields=update, batch_size=BATCH
        )

    def queries(self, found: Any) -> int:
        rows = [r for r in self.days(found) if client.text(r[3].get("Query"))]
        ids = self.query_ids({client.text(r[3].get("Query")) for r in rows})
        listed = BingQuery.objects.in_workspace(self.workspace).filter(id__in=list(ids.values()))
        listed.update(listed=timezone.now())
        return self.stats(QueryStat, rows, lambda t: {"query_id": ids[t]}, ["query", "day"])

    def pages(self, found: Any) -> int:
        rows = [r for r in self.days(found) if client.text(r[3].get("Query"))]
        ids = self.page_ids({client.text(r[3].get("Query")) for r in rows})
        BingPage.objects.in_workspace(self.workspace).filter(id__in=list(ids.values())).update(
            listed=timezone.now()
        )
        return self.stats(PageStat, rows, lambda t: {"page_id": ids[t]}, ["page", "day"])

    def page_queries(self, page: BingPage) -> None:
        found = self.ask("GetPageQueryStats", page=page.address)
        with jobs.leased(self.job):
            if not _mine(self.job).exists():
                raise _Stopped
            rows = [r for r in self.days(found) if client.text(r[3].get("Query"))]
            ids = self.query_ids({client.text(r[3].get("Query")) for r in rows})
            self.stats(
                PageQueryStat,
                rows,
                lambda t: {"page_id": page.id, "query_id": ids[t]},
                ["page", "query", "day"],
            )

    def query_days(self, query: BingQuery) -> None:
        found = self.ask("GetQueryTrafficStats", query=query.query)
        with jobs.leased(self.job):
            if not _mine(self.job).exists():
                raise _Stopped
            objs = {
                d: QueryTrafficDay(
                    workspace=self.workspace,
                    bing_site=self.site,
                    query_id=query.id,
                    day=d,
                    clicks=c,
                    impressions=i,
                )
                for d, c, i, _ in self.days(found)
            }
            self.upsert(QueryTrafficDay, list(objs.values()), ["query", "day"], ["clicks", "impressions"])

    def crawl(self, found: Any) -> int:
        fields = {
            "in_index": "InIndex",
            "in_links": "InLinks",
            "crawled": "CrawledPages",
            "errors": "CrawlErrors",
            "code_2xx": "Code2xx",
            "code_301": "Code301",
            "code_302": "Code302",
            "code_4xx": "Code4xx",
            "code_5xx": "Code5xx",
            "other_codes": "AllOtherCodes",
            "blocked_by_robots": "BlockedByRobotsTxt",
            "dns_failures": "DnsFailures",
            "timeouts": "ConnectionTimeout",
        }
        objs = {}
        for row in client.rows(found):
            d = client.day(row.get("Date"))
            if d is not None:
                figures = {ours: client.number(row.get(theirs)) for ours, theirs in fields.items()}
                objs[d] = CrawlDay(workspace=self.workspace, bing_site=self.site, day=d, **figures)
        held = CrawlDay.objects.in_workspace(self.workspace).filter(bing_site=self.site, day__in=list(objs))
        settled = timezone.localdate() - SETTLED
        for had in held:
            new = objs[had.day]
            for name in fields:
                old, now = getattr(had, name), getattr(new, name)
                # A figure left out, or smaller for a settled day, doesn't replace the one held.
                if old is not None and (now is None or had.day < settled and now < old):
                    setattr(new, name, old)
        CrawlDay.objects.bulk_create(
            list(objs.values()),
            update_conflicts=True,
            unique_fields=["bing_site", "day"],
            update_fields=list(fields),
            batch_size=BATCH,
        )
        return len(objs)

    def issues(self, found: Any) -> int:
        now = timezone.now()
        objs = {}
        for row in client.rows(found):
            address = client.text(row.get("Url"))
            if not address:
                continue
            d = digest_of(address)
            code = client.number(row.get("HttpCode"))
            objs[d] = CrawlIssue(
                workspace=self.workspace,
                bing_site=self.site,
                digest=d,
                http_code=code if code is None or code < 100_000 else None,
                issues=(client.number(row.get("Issues")) or 0) & 0x7FFFFFFF,
                in_links=client.number(row.get("InLinks")),
                first_seen=now,
                last_seen=now,
                open=True,
                **_address(address),
            )
        held = CrawlIssue.objects.in_workspace(self.workspace).filter(bing_site=self.site)
        held.filter(open=True).exclude(digest__in=list(objs)).update(open=False)
        CrawlIssue.objects.bulk_create(
            list(objs.values()),
            update_conflicts=True,
            unique_fields=["bing_site", "digest"],
            update_fields=["http_code", "issues", "in_links", "last_seen", "open"],
            batch_size=BATCH,
        )
        return len(objs)

    def sitemaps(self, found: Any, parent: str) -> int:
        now = timezone.now()
        objs = {}
        for row in client.rows(found):
            url = client.text(row.get("Url"))
            if not url or url == parent:
                continue
            d = digest_of(parent, url)
            objs[d] = Sitemap(
                workspace=self.workspace,
                bing_site=self.site,
                digest=d,
                url=url,
                parent=parent,
                type=client.text(row.get("Type"))[:50],
                status=client.text(row.get("Status"))[:50],
                url_count=client.number(row.get("UrlCount")),
                file_size=client.number(row.get("FileSize")),
                submitted=client.day(row.get("Submitted")),
                last_crawled=client.day(row.get("LastCrawled")),
                listed=now,
            )
        Sitemap.objects.bulk_create(
            list(objs.values()),
            update_conflicts=True,
            unique_fields=["bing_site", "digest"],
            update_fields=[
                "type",
                "status",
                "url_count",
                "file_size",
                "submitted",
                "last_crawled",
                "listed",
            ],
            batch_size=BATCH,
        )
        return len(objs)

    def feeds(self, found: Any) -> int:
        return self.sitemaps(found, "")

    def feed_details(self, sitemap: Sitemap) -> None:
        found = self.ask("GetFeedDetails", feedUrl=sitemap.url)
        with jobs.leased(self.job):
            if not _mine(self.job).exists():
                raise _Stopped
            self.sitemaps(found, sitemap.url)

    def links(self, _unused: Any) -> int:
        """Every page of the list of linked pages, from where this import had got to."""
        page = _mine(self.job).values_list("links_listed", flat=True).first() or 0
        total = page + 1
        while page < total:
            found = self.ask("GetLinkCounts", page=page)
            if not isinstance(found, dict):
                raise client.Refused
            total = min(client.number(found.get("TotalPages")) or 0, LINK_PAGES_MAX)
            now = timezone.now()
            objs = {}
            for row in client.rows(found.get("Links")):
                address, count = client.text(row.get("Url")), client.number(row.get("Count"))
                if address and count is not None:
                    d = digest_of(address)
                    objs[d] = LinkedPage(
                        workspace=self.workspace,
                        bing_site=self.site,
                        digest=d,
                        count=count,
                        listed=now,
                        **_address(address),
                    )
            with jobs.leased(self.job):
                if not _mine(self.job).exists():
                    raise _Stopped
                LinkedPage.objects.bulk_create(
                    list(objs.values()),
                    update_conflicts=True,
                    unique_fields=["bing_site", "digest"],
                    update_fields=["count", "listed"],
                    batch_size=BATCH,
                )
                _mine(self.job).update(links_listed=page + 1)
            page += 1
        found_now = LinkedPage.objects.in_workspace(self.workspace).filter(
            bing_site=self.site, listed__gte=self.began
        )
        return found_now.count()

    def page_links(self, linked: LinkedPage) -> None:
        page = linked.links_page
        total = page + 1
        while page < total:
            found = self.ask("GetUrlLinks", link=linked.address, page=page)
            if not isinstance(found, dict):
                raise client.Refused
            total = min(client.number(found.get("TotalPages")) or 0, LINK_PAGES_MAX)
            now = timezone.now()
            objs = {}
            for row in client.rows(found.get("Details")):
                source, anchor = client.text(row.get("Url")), client.text(row.get("AnchorText"))
                if source:
                    d = digest_of(source, anchor)
                    objs[d] = InboundLink(
                        workspace=self.workspace,
                        bing_site=self.site,
                        page_id=linked.id,
                        digest=d,
                        source=source,
                        anchor=anchor,
                        first_seen=now,
                        last_seen=now,
                    )
            with jobs.leased(self.job):
                if not _mine(self.job).exists():
                    raise _Stopped
                InboundLink.objects.bulk_create(
                    list(objs.values()),
                    update_conflicts=True,
                    unique_fields=["page", "digest"],
                    update_fields=["last_seen"],
                    batch_size=BATCH,
                )
                held = LinkedPage.objects.in_workspace(self.workspace).filter(id=linked.id)
                held.update(links_page=page + 1)
            page += 1
