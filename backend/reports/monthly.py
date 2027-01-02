"""Pages over a run of months, with those that can't be judged set apart. See docs/decisions/0151."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from googledata import history, opportunities
from googledata.history import DAYS, History
from googledata.sitepages import Period
from sites import limits

from .registry import Ask
from .words import counted

# A change within three times this is the ups and downs any count of clicks has.
CHANCE = 3
# With fewer of the last 28 days than this in, there is too little to judge by.
DAYS_LEAST = 21


@dataclass(frozen=True)
class Read:
    """How much of a page's figures have come in."""

    # Of the last month.
    days: int
    # From every month, so that they compare.
    left_out: frozenset[date]
    # Whether each month has all its other days.
    whole: list[bool]


@dataclass
class Pages:
    # Newest first.
    months: list[Period]
    judged: list[tuple[History, Read]] = field(default_factory=list)
    # How many have too little to judge.
    unknown: int = 0
    # The fewest days of the last month any page judged has.
    days: int = DAYS
    # The clicks a page has to change by, for a site of this size.
    least: float = 0

    @property
    def nothing(self) -> bool:
        """Whether none could be judged, which isn't the same as finding none."""
        return bool(self.unknown and not self.judged)


def read(ask: Ask, needs: Callable[[list[bool]], bool], most: int | None = None) -> Pages:
    """Every page in each of the last `most` months held. `needs` says whether the months that are whole
    are enough to judge a page by. The last one always has enough days."""
    months = history.months(ask.first, ask.last)[:most] if ask.first and ask.last else []
    if len(months) < 2:
        return Pages(months)
    gaps = history.gaps(ask.workspace, ask.site.id, months)
    known: dict[frozenset[date], Read] = {}

    def of(addresses: frozenset[str]) -> Read:
        gone = gaps.of(addresses)
        if gone not in known:
            known[gone] = in_(gone, months)
        return known[gone]

    pages = history.by_page(ask.workspace, ask.site.id, months, lambda addresses: of(addresses).left_out)
    found = Pages(months)
    found.least = opportunities.least_lost(sum(p.clicks(1) for p in pages), limits.of(ask.site))
    for page in pages:
        has = of(page.addresses)
        if has.days < DAYS_LEAST or not needs(has.whole):
            found.unknown += 1
            continue
        found.days = min(found.days, has.days)
        found.judged.append((page, has))
    return found


def in_(gone: frozenset[date], months: list[Period]) -> Read:
    """A day missing now would look like a fall, so the same day is left out of every month. One missing
    from an earlier month isn't: that month is passed over instead."""
    start, last = months[0]
    back = [last - day for day in gone if start <= day <= last]
    # One that isn't judged is only counted.
    enough = DAYS - len(back) >= DAYS_LEAST
    left_out = frozenset(end - ago for _start, end in months for ago in back) if enough else frozenset()
    lacking = gone - left_out
    whole = [not any(start <= day <= end for day in lacking) for start, end in months]
    return Read(DAYS - len(back), left_out, whole)


def lately(days: int) -> str:
    held = "" if days == DAYS else f"the {days} days that are in of "
    return f"{held}the last {DAYS} days"


def more_unknown(found: Pages) -> str:
    """For the end of a card's sentence."""
    return f" {counted(found.unknown, 'page', 'pages')} can't be judged yet." if found.unknown else ""


def gaps_said(found: Pages) -> list[str]:
    """For what a report leaves out."""
    out = []
    if found.days < DAYS:
        lacking = DAYS - found.days
        days = f"Up to {lacking} of the last {DAYS} days haven't"
        if lacking == 1:
            days = f"1 of the last {DAYS} days hasn't"
        out.append(
            f"{days} been imported for some pages. The same days are left out "
            f"of their earlier months, so that "
            "they compare."
        )
    if found.unknown:
        pages = counted(found.unknown, "page isn't", "pages aren't")
        them = "it" if found.unknown == 1 else "them"
        out.append(
            f"{pages} judged, as too many days haven't been imported for "
            f"{them}: of the last {DAYS}, or of the "
            "months before."
        )
    return out
