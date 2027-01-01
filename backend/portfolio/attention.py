"""Which sites need someone to look at them, and why. See docs/decisions/0222.

Fixed rules on each site's own last 28 days, whatever dates the screen shows: figures that stopped
coming in, then the sites that lost most clicks beyond what they lost at the same time last year.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from googledata import figures, query, upkeep
from googledata.models import Kind, Source
from googledata.properties import google_today
from googledata.sitepages import Period

from . import reading
from .models import CountedDay

DAYS = 28
# A fall is said from this many clicks and this share of what was expected.
CLICKS = 30
PERCENT = 20
# Fewer clicks than this last year say nothing about the season.
SEASON_CLICKS = 100
# The cause is one thing when it explains at least this much of the loss.
MOSTLY = 2 / 3
# How many get the page that lost most, as each takes a look through all of the site's pages.
PAGES = 5

Cause = Literal["shown", "clicked", "both"]


@dataclass
class Problem:
    """What keeps figures from coming in, and the sites it holds up."""

    said: str
    sites: list[UUID]


@dataclass
class Lost:
    """The page that lost most clicks."""

    address: str
    clicks: int


@dataclass
class Fall:
    site_id: UUID
    period: Period
    against: Period
    now: dict
    before: dict
    # Clicks lost in all, and those beyond the season.
    lost: int
    beyond: int
    # The share of its clicks it lost at this time last year. None without enough of last year.
    last_year: int | None
    cause: Cause
    # Its last day with figures. After it, it wasn't shown at all.
    last: date
    page: Lost | None = None


@dataclass
class Attention:
    problems: list[Problem]
    falls: list[Fall]
    # Those that fell, and lost too little beyond what they lost last year.
    seasonal: list[UUID]


def season(before: int | None, now: int | None) -> float | None:
    """What was left of its clicks at the same time last year, at most all of them: a site that grew
    then isn't expected to grow again. None when last year can't say."""
    if before is None or now is None or before < SEASON_CLICKS:
        return None
    return min(1.0, now / before)


def fell(expected: float, now: int) -> bool:
    lost = expected - now
    return lost >= CLICKS and lost * 100 >= expected * PERCENT


def cause(before: dict, now: dict) -> Cause:
    """Whether it was shown less, or clicked less when shown: the clicks that the impressions lost would
    have brought at the CTR it had, as a share of all that were lost."""
    by_shown = (before["impressions"] - now["impressions"]) * before["clicks"] / max(before["impressions"], 1)
    share = by_shown / (before["clicks"] - now["clicks"])
    return "shown" if share >= MOSTLY else "clicked" if share <= 1 - MOSTLY else "both"


def _periods(end: date) -> list[Period]:
    start = end - timedelta(days=DAYS - 1)
    return [(start, end), (start - timedelta(days=DAYS), end - timedelta(days=DAYS))]


def look(workspace, only: set[UUID] | None = None, without: set[UUID] = frozenset()) -> Attention:
    rows = [row for row in reading.standing(workspace, only) if row.id not in without]
    stopped: dict[str, list[UUID]] = defaultdict(list)
    for row in rows:
        if row.problem:
            stopped[row.problem].append(row.id)
    problems = [Problem(said, sites) for said, sites in stopped.items()]
    problems.sort(key=lambda p: (-len(p.sites), p.said))

    falls, seasonal = _falls(workspace, rows)
    for fall in falls[:PAGES]:
        fall.page = _page(workspace, fall)
    return Attention(problems, falls, seasonal)


def _falls(workspace, rows: list[reading.Row]) -> tuple[list[Fall], list[UUID]]:
    known = [row for row in rows if row.state == "ready" and row.reach]
    today = google_today()
    # Google is a day or two later with some than with others, so each is judged up to its own last
    # day. One long behind has no recent days to judge, whether or not the others have.
    by_end: dict[date, list[reading.Row]] = defaultdict(list)
    for row in known:
        if row.reach and today - row.reach <= upkeep.LATE:
            by_end[row.reach].append(row)
    falls, seasonal = [], []
    for end, own in by_end.items():
        periods = _periods(end)
        found = reading.over(workspace, own, periods)
        down = [row for row in own if _down(found[row.id])]
        if not down:
            continue
        year = reading.over(workspace, down, [(a - query.YEAR, b - query.YEAR) for a, b in periods])
        for row in down:
            now, before = found[row.id].now, found[row.id].before
            assert now and before and row.last
            then = year[row.id]
            # A fall made of days Google cut short says nothing of the season either.
            told = then.now and then.before and then.sums and then.sums["cut_0"] <= then.sums["cut_1"]
            kept = season(then.before["clicks"], then.now["clicks"]) if told else None
            expected = before["clicks"] * (1.0 if kept is None else kept)
            if not fell(expected, now["clicks"]):
                seasonal.append(row.id)
                continue
            falls.append(
                Fall(
                    row.id,
                    *periods,
                    now,
                    before,
                    before["clicks"] - now["clicks"],
                    round(expected - now["clicks"]),
                    None if kept is None else round((1 - kept) * 100),
                    cause(before, now),
                    row.last,
                )
            )
    falls.sort(key=lambda f: (-f.beyond, str(f.site_id)))
    return falls, seasonal


def _down(row: reading.Row) -> bool:
    if not (row.now and row.before and row.sums):
        return False
    # Google cut more of these days short than of those before, which alone looks like a fall.
    if row.sums["cut_0"] > row.sums["cut_1"]:
        return False
    return fell(row.before["clicks"], row.now["clicks"])


def _page(workspace, fall: Fall) -> Lost | None:
    """By address, as Search Console lists them: one can lose clicks before its page is found here."""
    periods = [fall.period, fall.against]
    # A day's totals can come in hours before its pages, and every page would seem to lose clicks. So
    # would a page Google left out, when it cut more of these days short than of those before.
    days = CountedDay.objects.in_workspace(workspace).filter(site_id=fall.site_id, property=None)
    if days.filter(day__gte=fall.against[0], day__lte=fall.period[1], known=False).exists():
        return None
    now, before = (days.filter(day__range=period, whole=False).count() for period in periods)
    if now > before:
        return None
    pages = figures.kind_figures(workspace, fall.site_id, Source.WEB, None, Kind.PAGE_TOTAL, periods)
    if pages is None:
        return None
    lost = {
        row["address__address"]: (row["clicks_1"] or 0) - (row["clicks_0"] or 0)
        for row in query.summed(pages.rows, periods, "address__address")
    }
    most = max(lost, key=lambda address: (lost[address], address), default=None)
    return Lost(most, lost[most]) if most is not None and lost[most] > 0 else None
