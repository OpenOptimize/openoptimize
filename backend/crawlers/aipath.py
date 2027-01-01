"""How far each of a site's pages got with AI tools. See docs/decisions/0189 and 0193.

A log shows whether an AI crawler was given a page, and Google Analytics whether someone came to it from an
AI tool. Nothing shows whether the page was used in an answer.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime
from uuid import UUID

from django.db.models import F, Max, QuerySet, Sum
from django.db.models.functions import Concat

from analytics import visits
from analytics.models import Kind as Split
from analytics.properties import of_site
from googledata import query
from sites.models import PageUrl

from .figures import NAMED, Asked, Period, _own_pages, _page_rows, _within, _words, kind_of
from .models import CrawlerLog

AI = ("ai", "ai-answers", "ai-training")
READ, ASKED, NEVER, UNKNOWN = "read", "asked", "never", "unknown"


@dataclass
class Row:
    """A page of the site, and what came of AI crawlers asking for it."""

    id: UUID
    address: str
    title: str
    # Times it was given, and times it was asked for.
    reads: int = 0
    asks: int = 0
    # When it was last asked for, and the answer.
    last: datetime | None = None
    status: int | None = None
    by: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    # Visits that came from an AI tool. None when they aren't known, which is not the same as none.
    visits: int | None = None
    # Whether a log came in on the dates at all. Without one, nobody knows who asked.
    logged: bool = True

    @property
    def step(self) -> str:
        if not self.logged:
            return UNKNOWN
        return READ if self.reads else ASKED if self.asks else NEVER

    @property
    def crawlers(self) -> list[str]:
        """The ones that asked most."""
        return sorted(self.by, key=lambda c: (-self.by[c], c))[:NAMED]


SORTS = {
    "reads": lambda row: (row.reads, row.asks),
    "visits": lambda row: (row.visits or 0, row.reads, row.asks),
    "last": lambda row: row.last.timestamp() if row.last else 0,
    "address": lambda row: row.address,
}


def given(status: int) -> bool:
    """Whether the crawler got the page: whole, or told it has what it had before."""
    return 200 <= status < 300 or status == 304


def rows(log: CrawlerLog, asked: Asked, period: Period, *, logged: bool = True) -> list[Row]:
    """Every page of the site. `logged` is whether anything came in on the dates."""
    if asked.crawler and kind_of(asked.crawler) not in AI:
        raise query.Refused("That isn't an AI crawler.")
    asked = replace(asked, kind=asked.kind if asked.kind in AI else "ai", files=True)
    own = _own_pages(log)
    found = {
        id_: Row(id_, address, " ".join((title or h1).split()), logged=logged)
        for id_, address, title, h1 in own.values_list("id", "address", "title", "h1")
    }
    if not logged:
        return list(found.values())
    # By every address the page is known by. One that only sends crawlers on to it doesn't give it.
    urls = PageUrl.objects.in_workspace(log.workspace_id).filter(page__in=own.values("id"))
    page_at = dict(urls.values_list("key", "page_id"))
    for key, crawler, status, n, at in _asks(log, asked, period, urls):
        row = found.get(page_at[key]) if key in page_at else None
        if row is None:
            continue
        row.asks += n
        row.reads += n if given(status) else 0
        row.by[crawler] += n
        if row.last is None or (at, status) > (row.last, row.status):
            row.last, row.status = at, status
    return list(found.values())


def _asks(log: CrawlerLog, asked: Asked, period: Period, urls: QuerySet[PageUrl]) -> QuerySet:
    key = Concat(F("address__host"), F("address__path"))
    of_pages = _page_rows(log, asked).filter(_within(period)).annotate(key=key)
    summed = of_pages.filter(key__in=urls.values("key")).values_list("key", "crawler", "status")
    return summed.annotate(n=Sum("requests"), at=Max("last_at")).order_by()


@dataclass(frozen=True)
class Visits:
    """What Google Analytics says of visits from AI tools on the dates."""

    # `none` without a property, `absent` when no day of these has them, or `held`.
    state: str
    # Days with no figures, or without those of one of the site's properties.
    missing: int = 0
    # Days held as they were before Google had finished counting them: the newest two or three.
    unfinished: int = 0
    # Days Google worked out from a sample, held small figures back on, or put its smallest rows together on.
    sampled: int = 0
    held_back: int = 0
    rolled_up: int = 0
    # To the site's pages, and how many of those had any.
    sessions: int = 0
    pages: int = 0

    @property
    def complete(self) -> bool:
        """Whether a page none were found for had none."""
        lacks = self.missing or self.unfinished or self.sampled or self.held_back or self.rolled_up
        return self.state == "held" and not lacks


def add_visits(log: CrawlerLog, period: Period, found: list[Row]) -> Visits:
    """Put each page's visits from AI tools in its row. Where the figures aren't whole, a page none were
    found for isn't known to have had none. The days are the property's own, and the log's are in UTC."""
    workspace, site_id = log.workspace, log.site_id
    if not of_site(workspace, site_id):
        return Visits("none")
    cover = visits.coverage(workspace, site_id, Split.SOURCE, [period])
    if not cover["held"]:
        return Visits("absent")
    at = visits.from_ai(workspace, site_id, period)
    came: dict[UUID, int] = defaultdict(int)
    urls = PageUrl.objects.in_workspace(workspace).filter(
        key__in=list(at), page__in=_own_pages(log).values("id")
    )
    for key, page_id in urls.values_list("key", "page_id"):
        came[page_id] += at[key]
    said = Visits(
        "held",
        missing=len(cover["gaps"]) + cover["short"],
        unfinished=visits.unfinished(workspace, site_id, Split.SOURCE, period),
        sampled=cover["sampled"],
        held_back=cover["held_back"],
        rolled_up=cover["rolled_up"],
        sessions=sum(came.values()),
        pages=sum(1 for n in came.values() if n),
    )
    for row in found:
        row.visits = came.get(row.id) or (0 if said.complete else None)
    return said


def listed(
    log: CrawlerLog, asked: Asked, period: Period, *, logged: bool
) -> tuple[list[Row], Visits, dict[str, int] | None]:
    """Every page with what either the log or Google Analytics has of it, and how many are at each step.
    Each can have days the other lacks, and with neither there is nothing to list."""
    found = rows(log, asked, period, logged=logged)
    came = add_visits(log, period, found)
    if not logged and came.state != "held":
        return [], came, None
    return found, came, steps(found) if logged else None


def steps(found: list[Row]) -> dict[str, int]:
    counts = {READ: 0, ASKED: 0, NEVER: 0}
    for row in found:
        counts[row.step] += 1
    return counts


def had(row: Row, came: Visits) -> str:
    """`yes`, `no`, `unsure`, or empty when nothing is known."""
    if row.visits is None:
        return "unsure" if came.state == "held" else ""
    return "yes" if row.visits else "no"


def chosen(
    found: list[Row], *, step: str, search: str, sort: str, down: bool, visited: str = "", came: Visits
) -> list[Row]:
    """`visited` is `yes`, `no`, or `unsure` for those none were found for in figures that aren't whole."""
    words = [word.casefold() for word in _words(search)]
    kept = [
        row
        for row in found
        if (not step or row.step == step)
        and (not visited or visited == had(row, came))
        and all(word in row.address.casefold() or word in row.title.casefold() for word in words)
    ]
    # Twice, as those alike go by address whichever way the rest does.
    kept.sort(key=lambda row: row.address)
    kept.sort(key=SORTS[sort], reverse=down)
    return kept
