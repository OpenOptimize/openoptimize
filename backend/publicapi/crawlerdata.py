"""The public API's figures on the crawlers that read a site (docs/decisions/0191). Read only, and for
the same tokens as its Search Console figures.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any, Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from crawlers import aipath, figures, logs, notfound
from crawlers.figures_api import NONE_YET, Status, _latest, _named
from crawlers.known import Kind, everyone
from crawlers.models import CrawlerLog
from googledata import query, sitepages
from googledata.sitepages_api import DAYS

from .searchdata import Day, PeriodOut, _site

router = Router()

TOO_LONG = "That took too long. Ask about fewer days or one crawler."
MONTH = 28


class DatesIn(Schema):
    start: Day | None = Field(default=None, description="28 days up to `end` when left out.")
    end: Day | None = Field(
        default=None, description="Yesterday when left out: today isn't over, so it is never included."
    )


class CheckedIn(DatesIn):
    crawler: str | None = Field(default=None, description="One crawler, by the id `known` gives it.")
    check: Literal["not_failed", "verified", "failed", "all"] = Field(
        default="not_failed",
        description="Anyone can use a crawler's name. `not_failed` leaves out those shown to be someone "
        "else, `verified` is only those shown to be real, `failed` only those that aren't.",
    )


class KindIn(CheckedIn):
    kind: Literal["search", "ai", "ai-answers", "ai-training", "seo", "preview", "other"] | None = Field(
        default=None, description="One kind of crawler. `ai` is both AI kinds."
    )


class AskedIn(KindIn):
    compare: str | None = Field(
        default=None,
        pattern=rf"^(previous|last_year|{DAYS})$",
        description="`previous` is the same number of days just before, `last_year` 364 days earlier, or two "
        "days of your own as `2026-11-01_2026-11-28`.",
    )
    files: bool = Field(default=False, description="Pictures, scripts and the like too, and not only pages.")


class PartIn(Schema):
    q: str = Field(default="", description="Words the URL has to have, each of them. For `ai`, or the title.")
    limit: int = Field(default=100, ge=1, le=1000)
    offset: int = Field(default=0, ge=0, le=1_000_000_000)
    descending: bool | None = Field(default=None, description="True when left out, but for `address`.")

    @property
    def down(self) -> bool:
        return self.sort != "address" if self.descending is None else self.descending


class SortedIn(PartIn, AskedIn):
    sort: Literal["requests", "last", "crawlers", "address"] = "requests"


class CrawledPagesIn(SortedIn):
    status: Status = Field(
        default="",
        description="A status code, its first digit for all that start with it, or `errors` for 400 and up.",
    )


class MissedIn(KindIn):
    q: str = Field(default="", description="Words the URL or title has to have, each of them.")
    limit: int = Field(default=100, ge=1, le=1000)
    offset: int = Field(default=0, ge=0, le=1_000_000_000)


class AiIn(PartIn, CheckedIn):
    kind: Literal["ai", "ai-answers", "ai-training"] | None = Field(
        default=None, description="One kind of AI crawler. Both when left out."
    )
    step: Literal["read", "asked", "never"] | None = Field(
        default=None,
        description="`read` is a page an AI crawler was given, `asked` one that was asked for and never "
        "given, `never` one none asked for.",
    )
    visited: Literal["yes", "no", "unsure"] | None = Field(
        default=None,
        description="`yes` for pages with visits from AI tools, `no` for those known to have had none, "
        "`unsure` for those none were found for while Google Analytics' data isn't whole.",
    )
    sort: Literal["reads", "visits", "last", "address"] = "reads"


class CrawledPageIn(DatesIn):
    address: str = Field(
        default="", max_length=4000, description="The page's URL, with or without https://. Needed."
    )


def _narrowed(given: DatesIn) -> figures.Asked:
    crawler = getattr(given, "crawler", None) or ""
    if crawler and crawler not in everyone():
        raise HttpError(400, "That crawler isn't in our list. `known` lists those that came.")
    kind = getattr(given, "kind", None) or ""
    if crawler and kind and crawler not in (figures.Asked(kind).crawlers or []):
        raise HttpError(
            400, f"`{crawler}` isn't a crawler of the kind `{kind}`, but `{figures.kind_of(crawler)}`."
        )
    check = getattr(given, "check", "not_failed")
    return figures.Asked(
        kind,
        crawler,
        "" if check == "not_failed" else check,
        getattr(given, "files", False),
    )


class CrawlerName(Schema):
    id: str
    name: str
    kind: Kind


class CrawlerDatesOut(Schema):
    start: date
    end: date
    compared_with: PeriodOut | None = Field(description="Null when nothing is compared. `notes` says why.")
    missing: list[date] = Field(
        description="Days of these with no log data at all. What crawlers did then isn't known, "
        "which is not the same as none coming."
    )
    notes: list[str] = Field(description="What to know before using this data, in words.")


class CrawlerPointOut(Schema):
    start: date
    end: date
    requests: dict[str, int] | None = Field(description="By kind. Null when there is no log data.")
    part: bool = Field(description="Whether some of its days have nothing.")


class CrawlerChecksOut(Schema):
    verified: int = Field(description="Shown to be the crawler, by its maker's own way of checking.")
    failed: int = Field(description="Shown to be someone else using its name.")
    unknown: int = Field(description="Its maker gives no way to check, or none that worked.")


class CrawlerRow(CrawlerName):
    maker: str
    about: str = Field(description="Where its maker describes it.")
    requests: int
    previous: int | None
    errors: int = Field(description="Those answered with 400 or over.")
    pages: int
    last: datetime | None
    checks: CrawlerChecksOut = Field(
        description="Of the requests in its name, whatever `check` is. Files count only with `files`."
    )


class CrawlerStatusRow(Schema):
    status: int
    requests: int
    previous: int | None
    pages: int


class CrawlersOut(Schema):
    state: Literal["none", "waiting", "ready"] = Field(
        description="`none` when the site's requests aren't sent here, `waiting` until one from a crawler "
        "comes, or `ready`. The rest is empty until then."
    )
    first: date | None = Field(default=None, description="The first day there is anything for.")
    newest: date | None = Field(default=None, description="The last, which can be today.")
    figures: CrawlerSummaryOut | None = None


class CrawlerSummaryOut(CrawlerDatesOut):
    requests: dict[str, int] | None = Field(
        description="By kind. Null when there is no log data for these dates."
    )
    previous: dict[str, int] | None
    over_time: list[CrawlerPointOut] = Field(
        description="Each day, or each week when there are over 92 days."
    )
    crawlers: list[CrawlerRow]
    statuses: list[CrawlerStatusRow]
    known: list[CrawlerName] = Field(description="Every crawler that ever came, to choose from.")


class CrawledAddressRow(Schema):
    address: str
    title: str = Field(description="Empty when it isn't a page in the site's sitemaps.")
    in_sitemap: bool
    requests: int
    previous: int | None
    crawlers: list[CrawlerName] = Field(description="Those that asked most.")
    crawler_count: int
    last: datetime = Field(description="The last request, or with `status`, the last one answered so.")
    status: int = Field(description="The answer to that request.")


class CrawledPagesOut(CrawlerDatesOut):
    total_rows: int
    rows: list[CrawledAddressRow]


class ClosestPageOut(Schema):
    address: str
    title: str


class NotFoundAddressRow(Schema):
    address: str
    requests: int
    previous: int | None
    crawlers: list[CrawlerName] = Field(description="Those that asked most.")
    crawler_count: int
    last: datetime = Field(description="The last one answered with 404 or 410.")
    status: int
    closest: ClosestPageOut | None = Field(
        description="The site's page whose URL shares the most words. Null when none is close."
    )


class NotFoundAddressesOut(CrawlerDatesOut):
    total_rows: int
    rows: list[NotFoundAddressRow]


class PageNotVisitedRow(Schema):
    address: str
    title: str
    last: date | None = Field(description="When one last asked for it, outside these dates.")


class PagesNotVisitedOut(CrawlerDatesOut):
    total_rows: int
    all_pages: int = Field(description="How many pages the site's sitemaps have.")
    rows: list[PageNotVisitedRow]


class PageReadByAiRow(Schema):
    address: str
    title: str
    step: Literal["read", "asked", "never", "unknown"] = Field(
        description="`unknown` when there is no log data for these dates."
    )
    reads: int | None = Field(description="Times an AI crawler was given it. Null without a log.")
    asks: int | None = Field(description="Times one asked. Null without a log.")
    crawlers: list[CrawlerName] = Field(description="Those that asked most.")
    crawler_count: int
    last: datetime | None
    status: int | None
    visits: int | None = Field(
        description="Visits from AI tools, as Google Analytics has them. Null when they aren't known, or "
        "when none were found and `visits_state` is `partial`."
    )


class PagesReadByAiSteps(Schema):
    read: int
    asked: int
    never: int


class PagesReadByAiOut(CrawlerDatesOut):
    steps: PagesReadByAiSteps | None = Field(
        description=(
            "Every page of the site by step, whatever is searched for. Null when there is no log data."
        )
    )
    visits_state: Literal["none", "absent", "partial", "whole"] = Field(
        description="`none` without Google Analytics, `absent` when it has nothing for these dates, "
        "`partial` when some of its data is missing, not fully counted yet or "
        "left out by Google, or `whole`."
    )
    total_rows: int
    rows: list[PageReadByAiRow]


class PageCrawlerRow(CrawlerName):
    requests: int
    last: datetime
    status: int = Field(description="The answer to its last request.")


class CrawlerRequestRow(Schema):
    at: datetime
    crawler: str
    check: Literal["verified", "failed", "unknown"]
    status: int


class CrawledPageOut(CrawlerDatesOut):
    address: str
    requests: int | None = Field(description="Null when there is no log data for these dates.")
    failed: int | None = Field(description="Requests by someone else using a crawler's name, counted apart.")
    last_ever: datetime | None = Field(
        description="The last request, in these dates or not. Null when this log has none, or only by "
        "someone else using a crawler's name."
    )
    over_time: list[CrawlerPointOut]
    crawlers: list[PageCrawlerRow]
    latest: list[CrawlerRequestRow] = Field(description="The newest single requests, while they are kept.")


CrawlersOut.model_rebuild()


@dataclass
class Standing:
    """What is asked about, and what has to be said with the answer."""

    log: CrawlerLog
    asked: figures.Asked
    held: list[date]
    chosen: sitepages.Dates
    notes: list[str] = field(default_factory=list)

    @property
    def periods(self) -> list[figures.Period]:
        return self.chosen.periods

    @property
    def anything(self) -> bool:
        return figures.any_held(self.held, self.periods[0])

    def dated(self, *more: str) -> dict[str, Any]:
        start, end = self.periods[0]
        beside = self.periods[1] if len(self.periods) > 1 else None
        return {
            "start": start,
            "end": end,
            "compared_with": {"start": beside[0], "end": beside[1]} if beside else None,
            "missing": sorted(sitepages.days_in(self.periods[:1]) - set(self.held)),
            "notes": [*self.notes, *more],
        }


def _only_known(request: HttpRequest, given: DatesIn) -> None:
    """One that was only misspelled would otherwise be left out without a word, and the answer would be
    to another question (docs/decisions/0117). So would one given twice."""
    if strange := sorted(set(request.GET) - set(type(given).model_fields)):
        raise HttpError(400, f"There is no `{strange[0][:50]}` to ask with here.")
    if twice := sorted(name for name, given in request.GET.lists() if len(given) > 1):
        raise HttpError(400, f"Give `{twice[0]}` once.")


@contextmanager
def _answering() -> Iterator[None]:
    try:
        with query.answering(TOO_LONG):
            yield
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


def _stand(log: CrawlerLog | None, held: list[date], given: DatesIn) -> Standing:
    asked = _narrowed(given)
    if log is None or not held:
        raise HttpError(400, NONE_YET)
    whole = figures.dates(held, "all", "none")
    end = given.end or whole.last
    start = given.start or max(end - timedelta(days=MONTH - 1), min(end, whole.first))
    if start > end:
        raise HttpError(400, "`start` is after `end`.")
    if end < whole.first or start > whole.last:
        raise HttpError(400, f"There is only something to say of {whole.first} to {whole.last}.")
    wanted = getattr(given, "compare", None) or "none"
    own = "_" in wanted and wanted != "last_year"
    if own and not _in_order(wanted):
        raise HttpError(400, "`compare` needs two days, the first before the last.")
    chosen = figures.dates(held, f"{start}_{end}", wanted)
    stand = Standing(log, asked, held, chosen)
    # The screen offers another comparison when it can't make the one chosen. Here that would be an
    # answer to another question.
    swapped = "_" not in chosen.compare or chosen.compare == "last_year" if own else chosen.compare != wanted
    if swapped:
        stand.chosen = replace(chosen, periods=chosen.periods[:1])
    stand.notes = _notes(stand, start, end, wanted if own else "", wanted != "none", swapped)
    if given.start is None and end - start < timedelta(days=MONTH - 1):
        stand.notes.insert(0, f"The log starts on {start}, so these are fewer than {MONTH} days.")
    return stand


def _in_order(days: str) -> bool:
    try:
        start, end = map(date.fromisoformat, days.split("_"))
    except ValueError:
        return False
    return start <= end


def _notes(stand: Standing, start: date, end: date, own: str, compared: bool, swapped: bool) -> list[str]:
    said = []
    first, last = stand.periods[0]
    if (first, last) != (start, end):
        said.append(
            f"The dates are cut to {first} to {last}. The log starts on {stand.chosen.first}, and today "
            "isn't over."
        )
    missing = len(sitepages.days_in(stand.periods[:1]) - set(stand.held))
    if not stand.anything:
        said.append("There is no log data for any of these days, so what crawlers did then isn't known.")
    elif missing:
        said.append(f"There is no log data for {missing} of these days. What crawlers did then isn't known.")
    if len(stand.periods) > 1:
        if own and own != "_".join(day.isoformat() for day in stand.periods[1]):
            said.append("The days compared with are cut to those the log has.")
        gone = len(sitepages.days_in(stand.periods[1:]) - set(stand.held))
        if gone:
            said.append(
                f"There is no log data for {gone} of the days compared with, so a rise can be only that."
            )
    elif swapped:
        said.append(
            "The log has none of the days to compare with, so nothing is compared."
            if own
            else "The log doesn't go back far enough to compare."
        )
    elif compared and stand.anything:
        said.append("There is no log data for the days to compare with, so nothing is compared.")
    if not stand.asked.check:
        said.append("Requests shown to be from someone else using a crawler's name are left out.")
    if figures.suspect(stand.log, stand.periods[0]):
        said.append(
            "Nearly every check failed. The log probably has the IP address of something in front of the "
            "site and not the crawler's own, so these can't be told apart from fakes."
        )
    if stand.log.lost:
        said.append(f"{stand.log.lost} requests arrived and could never be counted.")
    if logs.is_reading(stand.log):
        said.append("A log file is still being counted, so these can go up.")
    return said


def _held(request: HttpRequest, site_id: UUID) -> tuple[CrawlerLog | None, list[date]]:
    workspace, site = _site(request, site_id)
    log = logs.of_site(workspace, site.id)
    return log, figures.days_held(log) if log is not None else []


def _points(points: list[figures.Point]) -> list[dict[str, Any]]:
    return [{"start": p.start, "end": p.end, "requests": p.now, "part": p.part} for p in points]


def _elsewhere(stand: Standing, so: str = "so they aren't in the rows", **asked) -> list[str]:
    n = figures.elsewhere(stand.log, replace(stand.asked, **asked), stand.periods[0])
    return [f"{n} requests were for more URLs than are kept apart, {so}."] if n else []


MAYBE = "so a page here may have been asked for"


@router.get("/sites/{site_id}/crawlers", response=CrawlersOut, summary="See which crawlers read a site")
def get_crawlers(request: HttpRequest, site_id: UUID, given: Query[AskedIn]):
    """Search engines, AI tools and others: how often each asked for something, whether it was really
    them, and the answers they were given. It comes from the site's own server log."""
    _only_known(request, given)
    with _answering():
        log, held = _held(request, site_id)
        _narrowed(given)
        if log is None or not held:
            going = log is not None and (log.token_hash or logs.uploads(log))
            return {"state": "waiting" if going else "none"}
        stand = _stand(log, held, given)
        chart = figures.chart(log, stand.asked, stand.periods, set(held))
        return {
            "state": "ready",
            "first": held[0],
            "newest": held[-1],
            "figures": {
                **stand.dated(*_elsewhere(stand, "so they aren't in the numbers of pages")),
                "requests": chart["now"],
                "previous": chart["before"],
                "over_time": _points(chart["points"]),
                "crawlers": [
                    {
                        **one,
                        "requests": one["now"],
                        "previous": one["before"],
                        "checks": {
                            "verified": one["checks"]["verified"],
                            "failed": one["checks"]["failed"],
                            "unknown": one["checks"]["none"],
                        },
                    }
                    for one in figures.crawlers(log, stand.asked, stand.periods)
                ],
                "statuses": [
                    {**one, "requests": one["now"], "previous": one["before"]}
                    for one in figures.statuses(log, stand.asked, stand.periods)
                ],
                "known": sorted(
                    (_named(c) for c in figures.ever(log)), key=lambda one: one["name"].casefold()
                ),
            },
        }


@router.get(
    "/sites/{site_id}/crawlers/pages",
    response=CrawledPagesOut,
    summary="List the pages crawlers asked a site for",
)
def list_pages(request: HttpRequest, site_id: UUID, given: Query[CrawledPagesIn]):
    """With who asked, when one last did and the answer it was given."""
    _only_known(request, given)
    with _answering():
        stand = _stand(*_held(request, site_id), given)
        rows, total, _page = figures.pages(
            stand.log,
            stand.asked,
            stand.periods,
            search=given.q,
            status=given.status,
            sort=given.sort,
            down=given.down,
            size=given.limit,
            offset=given.offset,
        )
        notes = _elsewhere(stand)
        if given.status:
            notes.append(
                "`last` and `status` are of the last request answered so. The URL may have been answered "
                "otherwise since."
            )
        return {
            **stand.dated(*notes),
            "total_rows": total,
            "rows": [{**_row(row), "title": row.title, "in_sitemap": row.page is not None} for row in rows],
        }


def _row(row: figures.Row) -> dict[str, Any]:
    return {
        "address": row.url,
        "requests": row.now,
        "previous": row.before,
        "crawlers": [_named(c) for c in row.crawlers],
        "crawler_count": row.of,
        "last": row.last,
        "status": row.status,
    }


@router.get(
    "/sites/{site_id}/crawlers/not-found",
    response=NotFoundAddressesOut,
    summary="List the URLs crawlers asked for that were never there",
)
def list_not_found(request: HttpRequest, site_id: UUID, given: Query[SortedIn]):
    """Only ever answered with 404 or 410, and not pages in the site's sitemaps. Each has the closest page
    the site has, by the words of the two addresses."""
    _only_known(request, given)
    with _answering():
        stand = _stand(*_held(request, site_id), given)
        rows, total, _page = figures.pages(
            stand.log,
            stand.asked,
            stand.periods,
            search=given.q,
            sort=given.sort,
            down=given.down,
            only=partial(notfound.never_there, stand.log),
            size=given.limit,
            offset=given.offset,
        )
        closest = notfound.Closest(stand.log) if rows else None
        out = []
        for row in rows:
            near = closest.to(f"{row.address.host}{row.address.path}") if closest else None
            out.append(
                {**_row(row), "closest": {"address": near.address, "title": near.title} if near else None}
            )
        said = "`last` and `status` are of the last request answered with 404 or 410, not of any since."
        return {**stand.dated(said, *_elsewhere(stand)), "total_rows": total, "rows": out}


@router.get(
    "/sites/{site_id}/crawlers/not-visited",
    response=PagesNotVisitedOut,
    summary="List the pages of a site no crawler asked for",
)
def list_missed(request: HttpRequest, site_id: UUID, given: Query[MissedIn]):
    """Of those in its sitemaps, in these dates."""
    _only_known(request, given)
    with _answering():
        stand = _stand(*_held(request, site_id), given)
        rows, total, _page, everything = figures.missed(
            stand.log, stand.asked, stand.periods[0], search=given.q, size=given.limit, offset=given.offset
        )
        if not stand.anything:
            # Every page would be here, for want of a log and not of crawlers.
            rows, total = [], 0
        return {
            **stand.dated(*_elsewhere(stand, MAYBE, files=True)),
            "total_rows": total,
            "all_pages": everything,
            "rows": [{"address": r.address, "title": r.title, "last": r.last} for r in rows],
        }


@router.get(
    "/sites/{site_id}/crawlers/ai",
    response=PagesReadByAiOut,
    summary="See how far each page of a site gets with AI tools",
)
def list_ai(request: HttpRequest, site_id: UUID, given: Query[AiIn]):
    """Whether an AI crawler was given each page in the site's sitemaps, was turned away, or never asked."""
    _only_known(request, given)
    with _answering():
        stand = _stand(*_held(request, site_id), given)
        found, came, steps = aipath.listed(stand.log, stand.asked, stand.periods[0], logged=stand.anything)
        notes = ["Being given a page doesn't show that it was used in an answer.", *_of_visits(came)]
        order = {"sort": given.sort, "down": given.down}
        which = {"step": given.step or "", "search": given.q, "visited": given.visited or "", "came": came}
        rows = aipath.chosen(found, **which, **order)
        return {
            **stand.dated(*notes, *_elsewhere(stand, MAYBE, files=True, kind=stand.asked.kind or "ai")),
            "steps": steps,
            "visits_state": ("whole" if came.complete else "partial") if came.state == "held" else came.state,
            "total_rows": len(rows),
            "rows": [
                {
                    "address": row.address,
                    "title": row.title,
                    "step": row.step,
                    "reads": row.reads if row.logged else None,
                    "asks": row.asks if row.logged else None,
                    "crawlers": [_named(c) for c in row.crawlers],
                    "crawler_count": len(row.by),
                    "last": row.last,
                    "status": row.status,
                    "visits": row.visits,
                }
                for row in rows[given.offset : given.offset + given.limit]
            ],
        }


def _of_visits(visits: aipath.Visits) -> list[str]:
    """What has to be known before the visits are used."""
    if visits.state == "none":
        return ["Visits from AI tools aren't known, as this site has no Google Analytics property."]
    if visits.state == "absent":
        return ["Visits from AI tools aren't known, as Google Analytics has no data for them on these dates."]
    lacks = [
        f"{'1 day' if n == 1 else f'{n} days'} {why}"
        for n, why in (
            (visits.missing, "missing, in whole or in part"),
            (visits.unfinished, "not fully counted by Google when last asked for"),
            (visits.sampled, "estimated by Google from a sample"),
            (visits.held_back, "with small data held back by Google"),
            (visits.rolled_up, "with the smallest rows put together by Google"),
        )
        if n
    ]
    return [
        "Visits from AI tools are at least this many: those with no source aren't included. They "
        "are from any AI tool, whichever crawlers are asked for.",
        *(
            [
                f"The visits aren't whole: {'; '.join(lacks)}. A page none were found for has null, as "
                "it may have had some."
            ]
            if lacks
            else []
        ),
    ]


@router.get(
    "/sites/{site_id}/crawlers/page", response=CrawledPageOut, summary="See which crawlers asked for one page"
)
def get_page(request: HttpRequest, site_id: UUID, given: Query[CrawledPageIn]):
    """By every address the page is known by."""
    _only_known(request, given)
    with _answering():
        held = _held(request, site_id)
        if not figures.bare(given.address):
            raise HttpError(400, "Give the page's `address`.")
        stand = _stand(*held, given)
        log = stand.log
        place = figures.place_at(log, given.address)
        if place is None:
            raise HttpError(
                404, "This log has no request for that URL, and the site's sitemaps don't either."
            )
        ids = figures.of_page(log, place.page) if place.page is not None else []
        if place.address is not None and place.address.id not in ids:
            ids.append(place.address.id)
        notes = _elsewhere(stand, "so this one may have been asked for more", files=True)
        if place.cut:
            notes.append(
                "Values after the `?` aren't kept, so this is every request with the same names there."
            )
        elif place.maybe:
            notes.append(
                "Requests from before this page was found are kept without the values after the `?`, so some "
                "of them may have been for it and aren't here."
            )
        found = figures.history(log, ids, stand.periods, stand.held)
        return {
            **stand.dated(*notes),
            "address": f"https://{place.key}",
            "requests": found["requests"] if stand.anything else None,
            "failed": found["failed"] if stand.anything else None,
            "last_ever": found["last"],
            "over_time": _points(found["points"]),
            "crawlers": found["crawlers"],
            "latest": [
                {**one, "check": "unknown" if one["check"] == "none" else one["check"]}
                for one in _latest(log, ids)
            ],
        }
