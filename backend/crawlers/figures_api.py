"""The Crawlers screen. See docs/decisions/0187. For owners and admins, as every other source of
figures is (docs/decisions/0071)."""

from __future__ import annotations

import csv
import io
import time
from collections.abc import Iterable
from dataclasses import asdict
from datetime import date, datetime
from functools import partial
from typing import Annotated, Any, Literal
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from ninja import Field, Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed
from accounts.models import Workspace
from googledata import keywords, query, sitepages, sitepages_api
from googledata.sitepages_api import PAGE_SIZE, Compare, PeriodOut, Range, RowOut, SearchOut
from sharing import tables
from sites import scoring
from sites.models import Site
from usage import budget

from . import aipath, figures, logs, notfound
from .api import GONE
from .known import Kind, everyone
from .models import CrawlerLog, CrawlerRequest

router = Router(auth=django_auth)

NONE_YET = "Nothing from a crawler has come in for this site yet."
# The single requests shown for one address.
REQUESTS = 20

Status = Annotated[str, Field(pattern=r"^([1-5]|[1-9]\d\d|errors)?$")]


class AskedIn(Schema):
    range: Range = "28"
    compare: Compare = "previous"
    # `ai` is both of the AI kinds.
    kind: Literal["", "search", "ai", "ai-answers", "ai-training", "seo", "preview", "other"] = ""
    crawler: str = ""
    # Left out, all but those shown to be someone else.
    check: Literal["", "verified", "failed", "all"] = ""
    # Pictures, scripts and the like too.
    files: bool = False

    def asked(self) -> figures.Asked:
        if self.crawler and self.crawler not in everyone():
            raise HttpError(400, "That crawler isn't one this install knows.")
        return figures.Asked(self.kind, self.crawler, self.check, self.files)


class PagesIn(AskedIn):
    q: str = ""
    # A code, or its first digit for all that start with it.
    status: Status = ""
    sort: Literal["requests", "last", "crawlers", "address"] = "requests"
    direction: Literal["", "asc", "desc"] = ""

    @property
    def down(self) -> bool:
        return (self.direction or ("asc" if self.sort == "address" else "desc")) == "desc"


class DatesOut(Schema):
    """As `sitepages_api.SearchOut` has them, so one date picker serves both."""

    range: str
    compare: str
    spans: dict[str, PeriodOut]
    first: date
    last: date
    # The last day anything came in for, which can be today.
    newest: date
    empty: list[date]
    period: PeriodOut
    before: PeriodOut | None


class PointOut(Schema):
    start: date
    end: date
    # Requests by kind. None when nothing came in on any day of it.
    now: dict[str, int] | None
    part: bool


class ChartOut(Schema):
    # None when nothing came in on any of the days, which isn't the same as no requests.
    now: dict[str, int] | None
    before: dict[str, int] | None
    points: list[PointOut]


class ChecksOut(Schema):
    verified: int
    failed: int
    none: int


class CrawlerOut(Schema):
    id: str
    name: str
    maker: str
    kind: Kind
    # Where its maker describes it.
    about: str
    now: int
    before: int | None
    # Answered with 400 or over.
    errors: int
    pages: int
    last: datetime | None
    # Of every request in its name, whichever are being shown.
    checks: ChecksOut


class StatusOut(Schema):
    status: int
    now: int
    before: int | None
    pages: int


class NamedOut(Schema):
    id: str
    name: str
    kind: Kind


class CrawlersOut(Schema):
    # `none` before anything is set up, `waiting` until something from a crawler comes, or `ready`.
    state: Literal["none", "waiting", "ready"]
    dates: DatesOut | None = None
    chart: ChartOut | None = None
    crawlers: list[CrawlerOut] = []
    statuses: list[StatusOut] = []
    # Every crawler there has ever been, to choose from.
    known: list[NamedOut] = []
    # Nearly every check fails, so the log probably has the address of something in front of the site.
    suspect: bool = False
    # For addresses past the most that are kept apart. In every total, and not in the list of pages.
    elsewhere: int = 0
    # Requests that came in and could never be counted.
    lost: int = 0
    # A log file is being read or counted, so there is more to come.
    counting: bool = False
    # When something from a crawler last came in.
    kept_at: datetime | None = None


class AddressOut(Schema):
    # Host and path, as it is asked for.
    at: str
    address: str
    page: UUID | None
    title: str
    now: int
    before: int | None
    crawlers: list[NamedOut]
    # How many there were, of which the first few are named.
    of: int
    last: datetime
    status: int


class AddressesOut(Schema):
    rows: list[AddressOut]
    total: int
    page: int
    page_size: int


class MissedOut(Schema):
    page: UUID
    at: str
    address: str
    title: str
    # When one last asked for it, outside these dates.
    last: date | None


class MissedPagesOut(Schema):
    rows: list[MissedOut]
    total: int
    # How many pages the site has.
    all: int
    page: int
    page_size: int


class VisitorOut(NamedOut):
    requests: int
    last: datetime
    status: int


class RequestOut(Schema):
    at: datetime
    crawler: str
    check: Literal["verified", "failed", "none"]
    status: int


class HistoryOut(Schema):
    dates: DatesOut
    points: list[PointOut]
    crawlers: list[VisitorOut]
    requests: int
    # The last of all, in these dates or not.
    last: datetime | None
    failed: int
    # The newest single requests, while they are kept.
    latest: list[RequestOut]


class OneOut(Schema):
    address: str
    # The site's own page, as every other list of pages gives it, with its Search Console figures.
    row: RowOut | None
    search: SearchOut | None
    # What optimizing it could cost at most, for the same.
    cost: float
    cost_paid: float
    history: HistoryOut | None


def _place(request: HttpRequest, site_id: UUID) -> tuple[Workspace, CrawlerLog | None]:
    workspace = allowed(request, Action.MANAGE).workspace
    if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
        raise HttpError(404, GONE)
    return workspace, logs.of_site(workspace, site_id)


def _dates(held: list[date], given: AskedIn) -> tuple[sitepages.Dates, dict[str, Any]]:
    chosen = figures.dates(held, given.range, given.compare)
    spans = [{"start": start, "end": end} for start, end in chosen.periods]
    some = set(held)
    inside = sitepages.days_in([(chosen.first, chosen.last)])
    return chosen, {
        "range": chosen.range,
        "compare": chosen.compare,
        "spans": {name: {"start": s, "end": e} for name, (s, e) in chosen.spans.items()},
        "first": chosen.first,
        "last": chosen.last,
        "newest": held[-1],
        "empty": sorted(inside - some),
        "period": spans[0],
        "before": spans[1] if len(spans) > 1 else None,
    }


def _named(crawler: str) -> dict[str, str]:
    known = everyone().get(crawler)
    return {"id": crawler, "name": known.name if known else crawler, "kind": figures.kind_of(crawler)}


def _needed(request: HttpRequest, site_id: UUID, given: AskedIn) -> tuple[CrawlerLog, sitepages.Dates, bool]:
    """The log, the dates, and whether anything came in on them."""
    _workspace, log = _place(request, site_id)
    held = figures.days_held(log) if log is not None else []
    if log is None or not held:
        raise HttpError(400, NONE_YET)
    chosen = figures.dates(held, given.range, given.compare)
    return log, chosen, figures.any_held(held, chosen.periods[0])


@router.get("/sites/{site_id}/crawlers", response=CrawlersOut)
def get_crawlers(request: HttpRequest, site_id: UUID, given: Query[AskedIn]):
    """Who came, how often, and what they were given."""
    asked = given.asked()
    try:
        with query.answering():
            _workspace, log = _place(request, site_id)
            held = figures.days_held(log) if log is not None else []
            busy = log is not None and logs.is_reading(log)
            if log is None or not held:
                going = log is not None and (log.token_hash or logs.uploads(log))
                return {
                    "state": "waiting" if going else "none",
                    "lost": log.lost if log else 0,
                    "counting": busy,
                }
            chosen, dates = _dates(held, given)
            found = figures.crawlers(log, asked, chosen.periods)
            return {
                "state": "ready",
                "dates": dates,
                "chart": figures.chart(log, asked, chosen.periods, set(held)),
                "crawlers": found,
                "statuses": figures.statuses(log, asked, chosen.periods),
                "known": sorted(
                    (_named(c) for c in figures.ever(log)), key=lambda one: one["name"].casefold()
                ),
                "suspect": figures.suspect(log, chosen.periods[0]),
                "elsewhere": figures.elsewhere(log, asked, chosen.periods[0]),
                "lost": log.lost,
                "counting": busy,
                "kept_at": log.kept_at,
            }
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


@router.get("/sites/{site_id}/crawlers/pages", response=AddressesOut)
def list_addresses(request: HttpRequest, site_id: UUID, given: Query[PagesIn], page: int = 1):
    """The addresses crawlers asked for."""
    asked = given.asked()
    try:
        with query.answering():
            log, chosen, _any = _needed(request, site_id, given)
            rows, total, page = figures.pages(
                log, asked, chosen.periods, **_ordered(given), size=PAGE_SIZE, page=page
            )
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "rows": [
            {
                "at": f"{row.address.host}{row.address.path}",
                "address": row.url,
                "page": row.page,
                "title": row.title,
                "now": row.now,
                "before": row.before,
                "crawlers": [_named(c) for c in row.crawlers],
                "of": row.of,
                "last": row.last,
                "status": row.status,
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "page_size": PAGE_SIZE,
    }


def _ordered(given: PagesIn) -> dict[str, Any]:
    return {"search": given.q, "status": given.status, "sort": given.sort, "down": given.down}


@router.get("/sites/{site_id}/crawlers/missed", response=MissedPagesOut)
def list_missed(request: HttpRequest, site_id: UUID, given: Query[AskedIn], q: str = "", page: int = 1):
    """The pages in the site's sitemaps no crawler asked for."""
    asked = given.asked()
    try:
        with query.answering():
            log, chosen, anything = _needed(request, site_id, given)
            rows, total, page, everything = figures.missed(
                log, asked, chosen.periods[0], search=q, size=PAGE_SIZE, page=page
            )
            if not anything:
                # Every page would be here, for want of a log and not of crawlers.
                rows, total, page = [], 0, 1
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "rows": [
            {
                "page": row.id,
                "at": figures.bare(row.address),
                "address": row.address,
                "title": row.title,
                "last": row.last,
            }
            for row in rows
        ],
        "total": total,
        "all": everything,
        "page": page,
        "page_size": PAGE_SIZE,
    }


@router.get("/sites/{site_id}/crawlers/address", response=OneOut)
def get_address(
    request: HttpRequest,
    site_id: UUID,
    given: Query[AskedIn],
    at: str = "",
    page: UUID | None = None,
    only_history: bool = False,
):
    """One address, or one of the site's pages by every address it has: who asked for it and when.
    A panel that has the page's own row already asks for only the history."""
    try:
        with query.answering():
            workspace, log = _place(request, site_id)
            if page is None and not figures.bare(at):
                raise HttpError(400, "Give an address or a page.")
            address = figures.address_at(log, figures.bare(at)) if log is not None and page is None else None
            if page is None and log is not None:
                page = figures.page_at(log, figures.bare(at))
            row = search = None
            if page is not None and not only_history:
                row, search = _page_row(request, workspace, site_id, page, given)
            if row is None and address is None and not only_history:
                raise HttpError(404, "No crawler has asked for that address.")
            history = None
            if log is not None and (held := figures.days_held(log)):
                chosen, dates = _dates(held, given)
                ids = figures.of_page(log, page) if page is not None else []
                if address is not None and address.id not in ids:
                    ids.append(address.id)
                history = {
                    "dates": dates,
                    **figures.history(log, ids, chosen.periods, held),
                    "latest": _latest(log, ids),
                }
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    said = row["address"] if row else f"https://{address.host}{address.path}" if address else ""
    return {"address": said, "row": row, "search": search, "history": history, **_costs()}


def _costs() -> dict[str, float]:
    paid = budget.estimate_import()
    return {"cost": budget.estimate_build("build_brief", None) + paid, "cost_paid": paid}


class AiIn(AskedIn):
    q: str = ""
    step: Literal["", "read", "asked", "never"] = ""
    # Whether anyone came to it from an AI tool. `unsure` when none were found in figures that aren't whole.
    visited: Literal["", "yes", "no", "unsure"] = ""
    sort: Literal["reads", "visits", "last", "address"] = "reads"
    direction: Literal["", "asc", "desc"] = ""

    @property
    def down(self) -> bool:
        return (self.direction or ("asc" if self.sort == "address" else "desc")) == "desc"


class AiPageOut(Schema):
    page: UUID
    address: str
    title: str
    # `read` once an AI crawler was given it, `asked` when none that asked was, or `never`. `unknown`, and
    # None for the two after it, when no log came in on the dates.
    step: Literal["read", "asked", "never", "unknown"]
    reads: int | None
    asks: int | None
    crawlers: list[NamedOut]
    of: int
    # When it was last asked for, and the answer.
    last: datetime | None
    status: int | None
    # From AI tools, as Google Analytics has them. None when they aren't known, or when none were found in
    # figures that aren't whole.
    visits: int | None


class AiVisitsOut(Schema):
    # `none` without a Google Analytics property, or `absent` when it has nothing for the dates.
    state: Literal["none", "absent", "held"]
    # Whether a page none were found for had none. The days after it are why not.
    complete: bool
    missing: int
    unfinished: int
    sampled: int
    held_back: int
    rolled_up: int
    # To every page of the site, whatever is searched for, and how many of them had any.
    sessions: int
    pages: int


class StepsOut(Schema):
    read: int
    asked: int
    never: int


class AiPagesOut(Schema):
    rows: list[AiPageOut]
    total: int
    # Every page of the site, whatever is searched for. None when nothing came in on the dates.
    steps: StepsOut | None
    visits: AiVisitsOut
    page: int
    page_size: int


@router.get("/sites/{site_id}/crawlers/ai", response=AiPagesOut)
def list_ai(request: HttpRequest, site_id: UUID, given: Query[AiIn], page: int = 1):
    """Each page of the site, and whether an AI crawler was given it."""
    try:
        with query.answering():
            steps, visits, rows = _ai(request, site_id, given)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    page = min(max(page, 1), max(1, -(-len(rows) // PAGE_SIZE)))
    return {
        "rows": [
            {
                "page": row.id,
                "address": row.address,
                "title": row.title,
                "step": row.step,
                "reads": row.reads if row.logged else None,
                "asks": row.asks if row.logged else None,
                "crawlers": [_named(c) for c in row.crawlers],
                "of": len(row.by),
                "last": row.last,
                "status": row.status,
                "visits": row.visits,
            }
            for row in rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        ],
        "total": len(rows),
        "visits": {**asdict(visits), "complete": visits.complete},
        "steps": steps,
        "page": page,
        "page_size": PAGE_SIZE,
    }


def _ai(
    request: HttpRequest, site_id: UUID, given: AiIn
) -> tuple[dict[str, int] | None, aipath.Visits, list[aipath.Row]]:
    """How many pages are at each step, the visits they had, and those asked for in their order."""
    asked = given.asked()
    log, chosen, anything = _needed(request, site_id, given)
    found, visits, steps = aipath.listed(log, asked, chosen.periods[0], logged=anything)
    order = {"sort": given.sort, "down": given.down}
    which = {"step": given.step, "search": given.q, "visited": given.visited, "came": visits}
    return steps, visits, aipath.chosen(found, **which, **order)


@router.get("/sites/{site_id}/crawlers/ai.csv", response={200: None})
def export_ai(request: HttpRequest, site_id: UUID, given: Query[AiIn]):
    """The same list, whole. Times are in UTC."""
    try:
        with query.answering():
            _steps, visits, rows = _ai(request, site_id, given)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    head = ["Title", "Address", "Step", "Times read", "Times asked for", "Crawlers"]
    # Without Google Analytics there is nothing to say of visits, so no column of blanks.
    more = visits.state != "none"
    whole = "Whole" if visits.complete else "Incomplete" if visits.state == "held" else "Not known"
    return _csv(
        "pages-read-by-ai",
        [
            *head,
            "Last request",
            "Last status code",
            *(["Visits from AI tools", "Google Analytics figures"] if more else []),
        ],
        (
            [r.title, r.address, r.step]
            + ([r.reads, r.asks, len(r.by)] if r.logged else [None, None, None])
            + [_time(r.last), r.status]
            + ([r.visits, whole] if more else [])
            for r in rows
        ),
    )


class UnknownIn(AskedIn):
    q: str = ""
    sort: Literal["requests", "last", "crawlers", "address"] = "requests"
    direction: Literal["", "asc", "desc"] = ""

    @property
    def down(self) -> bool:
        return (self.direction or ("asc" if self.sort == "address" else "desc")) == "desc"

    def ordered(self) -> dict[str, Any]:
        return {"search": self.q, "sort": self.sort, "down": self.down}


class ClosestOut(Schema):
    page: UUID
    address: str
    title: str


class UnknownOut(Schema):
    # Host and path, as it is asked for.
    at: str
    address: str
    now: int
    before: int | None
    crawlers: list[NamedOut]
    of: int
    last: datetime
    status: int
    # The site's page whose address is nearest, or None when none is near.
    closest: ClosestOut | None


class UnknownAddressesOut(Schema):
    rows: list[UnknownOut]
    total: int
    page: int
    page_size: int


@router.get("/sites/{site_id}/crawlers/unknown", response=UnknownAddressesOut)
def list_unknown(request: HttpRequest, site_id: UUID, given: Query[UnknownIn], page: int = 1):
    """The addresses crawlers asked for that the site never had, with the closest page it has."""
    asked = given.asked()
    try:
        with query.answering():
            log, chosen, _any = _needed(request, site_id, given)
            only = partial(notfound.never_there, log)
            rows, total, page = figures.pages(
                log, asked, chosen.periods, **given.ordered(), only=only, size=PAGE_SIZE, page=page
            )
            closest = notfound.Closest(log) if rows else None
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    out = []
    for row in rows:
        at = f"{row.address.host}{row.address.path}"
        out.append(
            {
                "at": at,
                "address": row.url,
                "now": row.now,
                "before": row.before,
                "crawlers": [_named(c) for c in row.crawlers],
                "of": row.of,
                "last": row.last,
                "status": row.status,
                "closest": _closest(closest.to(at)) if closest else None,
            }
        )
    return {"rows": out, "total": total, "page": page, "page_size": PAGE_SIZE}


def _closest(page: notfound.Page | None) -> dict[str, Any] | None:
    return {"page": page.id, "address": page.address, "title": page.title} if page else None


TOO_MANY = "There are too many to export at once. Choose fewer dates, or search for part of an address."


@router.get("/sites/{site_id}/crawlers/unknown.csv", response={200: None})
def export_unknown(request: HttpRequest, site_id: UUID, given: Query[UnknownIn]):
    """The same list, whole. Times are in UTC."""
    asked = given.asked()
    try:
        with query.answering():
            log, chosen, _any = _needed(request, site_id, given)
            only = partial(notfound.never_there, log)
            rows = figures.every_page(log, asked, chosen.periods, **given.ordered(), only=only)
            closest = notfound.Closest(log)
            until = time.monotonic() + query.SECONDS

            def beside(row: figures.Line) -> notfound.Page | None:
                # The database's own limit doesn't count the time spent here.
                if time.monotonic() > until:
                    raise query.Refused(TOO_MANY)
                return closest.to(row.address.removeprefix("https://"))

            return _csv(
                "addresses-not-found",
                ["Address", "Requests", "Crawlers", "Last request", "Status code", "Closest page"],
                (
                    [r.address, r.now, r.of, _time(r.last), r.status, page.address if page else ""]
                    for r, page in ((row, beside(row)) for row in rows)
                ),
            )
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


def _latest(log: CrawlerLog, ids: list[int]) -> list[dict[str, Any]]:
    rows = CrawlerRequest.objects.in_workspace(log.workspace_id).filter(log=log, address_id__in=ids)
    newest = rows.order_by("-at", "-id").values_list("at", "crawler", "check_state", "status")[:REQUESTS]
    return [
        {"at": at, "crawler": _named(crawler)["name"], "check": check, "status": status}
        for at, crawler, check, status in newest
    ]


def _page_row(
    request: HttpRequest, workspace: Workspace, site_id: UUID, page: UUID, given: AskedIn
) -> tuple[dict | None, dict | None]:
    """The page as the Pages screen has it, with its Search Console figures for the same dates."""
    stand = sitepages_api._asked(request, site_id, given.range, given.compare)
    last = stand.stand.last if stand.stand else None
    rows = sitepages.everything(workspace, site_id, stand.periods, last)
    row = next((row for row in rows if row.id == page), None)
    if row is None:
        return None, None
    wanted = {keywords.spelled(row.target.keyword)}
    paid = scoring.paid_for(workspace, wanted, *sitepages_api.market(workspace, site_id))
    return sitepages_api._row(row, paid), sitepages_api._search(stand, site_id)


# --- exports --------------------------------------------------------------------------------------


def _csv(name: str, head: list[str], rows: Iterable[list[Any]]) -> HttpResponse:
    out = io.StringIO()
    table = csv.writer(out)
    table.writerow(head)
    table.writerows([tables.safe(c) if isinstance(c, str) else c for c in row] for row in rows)
    # The mark tells a spreadsheet it is UTF-8.
    response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    return response


@router.get("/sites/{site_id}/crawlers.csv", response={200: None})
def export_crawlers(
    request: HttpRequest,
    site_id: UUID,
    given: Query[PagesIn],
    by: Literal["crawlers", "pages", "statuses", "missed"] = "crawlers",
):
    """The whole of one list, with its filters and in its order. Times are in UTC."""
    asked = given.asked()
    try:
        with query.answering():
            log, chosen, anything = _needed(request, site_id, given)
            compared = len(chosen.periods) > 1
            before = ["Requests before"] if compared else []

            def was(n: int | None) -> list[int | None]:
                return [n] if compared else []

            if by == "crawlers":
                found = figures.crawlers(log, asked, chosen.periods)
                head = ["Crawler", "Maker", "Kind", "Requests", *before, "Pages", "Errors"]
                head += ["Verified", "Failed the check", "Can't be checked", "Last request"]
                return _csv(
                    "crawlers",
                    head,
                    (
                        [
                            c["name"],
                            c["maker"],
                            c["kind"],
                            c["now"],
                            *was(c["before"]),
                            c["pages"],
                            c["errors"],
                        ]
                        + [c["checks"][k] for k in ("verified", "failed", "none")]
                        + [_time(c["last"])]
                        for c in found
                    ),
                )
            if by == "statuses":
                codes = figures.statuses(log, asked, chosen.periods)
                return _csv(
                    "crawler-status-codes",
                    ["Status code", "Requests", *before, "Pages"],
                    ([s["status"], s["now"], *was(s["before"]), s["pages"]] for s in codes),
                )
            if by == "missed":
                pages, *_rest = figures.missed(log, asked, chosen.periods[0], search=given.q)
                return _csv(
                    "pages-not-crawled",
                    ["Title", "Address", "Last asked for"],
                    ([p.title, p.address, p.last] for p in pages if anything),
                )
            rows = figures.every_page(log, asked, chosen.periods, **_ordered(given))
            return _csv(
                "crawled-pages",
                ["Title", "Address", "Requests", *before, "Crawlers", "Last request", "Last status code"],
                ([r.title, r.address, r.now, *was(r.before), r.of, _time(r.last), r.status] for r in rows),
            )
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


def _time(at: datetime | None) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S") if at else ""
