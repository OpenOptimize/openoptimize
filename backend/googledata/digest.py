"""A site's last week in Search Console beside the one before, for the weekly summary (docs/decisions/0215).

The checks' own rules decide what is missing and what could be chance (docs/decisions/0211)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from ninja import Schema

from accounts.models import Workspace
from alerts.registry import Look
from sites.models import Site

from . import checks, query, sitepages, upkeep
from .query import Question
from .sitepages import Period, days_in


@dataclass(frozen=True)
class Moved:
    """A page or a search, and its clicks in each week."""

    name: str
    now: int
    before: int
    page: UUID | None = None


@dataclass(frozen=True)
class Movers:
    rose: list[Moved]
    fell: list[Moved]


@dataclass(frozen=True)
class Week:
    now: Period
    before: Period
    # This week's and the one before's. None for a week with days missing.
    clicks: tuple[int | None, int | None]
    impressions: tuple[int | None, int | None]
    # How many days of each never came in.
    missing: tuple[int, int]
    # None when days are missing, as nothing can be told from that.
    pages: Movers | None
    searches: Movers | None


def last_day(workspace: Workspace, site: Site) -> date | None:
    return upkeep.newest_day(workspace, site.id)


def week(workspace: Workspace, site: Site, day: date) -> Week:
    """The seven days up to this one. Raises `query.Refused`."""
    now, before = checks._span(day, checks.WEEK), checks._span(day, checks.WEEK, checks.WEEK)
    both = before[0], now[1]
    look = Look(workspace, site, day, Schema())
    with query.answering(checks.TOO_MUCH, checks.SECONDS):
        rows = query.rows_of(workspace, site.id, Question(start=both[0], end=both[1], by=["day"]))
        by_day = {
            row["day"]: query.answers(row, [both])
            for row in query.summed(rows, [both], "day", positions=False)
        }
        unknown = checks._unknown(look, both, ["day"])
        missing = tuple(len(unknown & days_in([period])) for period in (now, before))

        def total(metric: str) -> tuple[int | None, int | None]:
            return tuple(
                None if gone else sum(by_day[d][metric] for d in days_in([period]) if d in by_day)
                for period, gone in zip((now, before), missing, strict=True)
            )

        pages = searches = None
        if not checks._unknown(look, both, ["page"]):
            names = checks._pages(look)
            found = sitepages.figures_by_page(workspace, site.id, [now, before])
            pages = _movers(
                Moved(names[id_], f["clicks"], f["previous"]["clicks"], id_)
                for id_, f in found.items()
                if id_ in names
            )
        if not checks._unknown(look, both, ["query"]):
            asked = query.rows_of(workspace, site.id, Question(start=both[0], end=both[1], by=["query"]))
            summed = query.summed(asked, [now, before], "query__query", positions=False)
            searches = _movers(
                Moved(row["query__query"], row["clicks_0"], row["clicks_1"]) for row in summed.iterator()
            )
        return Week(now, before, total("clicks"), total("impressions"), missing, pages, searches)


def _movers(rows: Iterable[Moved]) -> Movers:
    """Those that moved by more than chance, the most first."""
    moved = [r for r in rows if checks._beyond_chance(abs(r.now - r.before), max(r.now, r.before))]
    moved.sort(key=lambda r: (-abs(r.now - r.before), r.name))
    return Movers([r for r in moved if r.now > r.before], [r for r in moved if r.now < r.before])
