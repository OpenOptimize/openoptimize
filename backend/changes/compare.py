"""Whether clicks changed by more than they ordinarily do. See docs/decisions/0171.

The weeks after something are compared with the same number of weeks before it. The change is then set
beside every ordinary one: the same comparison made at other times, when that thing wasn't
happening. Only sums and sorting, so anyone can work it out again from the days themselves.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

DAY = timedelta(days=1)
WEEK = timedelta(days=7)
# Long enough to be steady, short enough that the season hasn't turned.
# Fewer until they are all in would give an answer that changes from week to week.
WEEKS = 4
# With fewer ordinary changes to go by, too many things that did nothing would look like they did.
ORDINARY_LEAST = 30
# Each side of the range is made this much wider than the ordinary changes seen, as a few dozen of them
# won't include the oddest there could be. Checked on made-up sites where nothing happened.
WIDER = 1.5
# On both sides together. Under it a few people decide the percentage.
CLICKS_LEAST = 100


@dataclass(frozen=True)
class Windows:
    """Whole weeks, so each side has the same weekdays."""

    before: tuple[date, date]
    after: tuple[date, date]


@dataclass(frozen=True)
class Ordinary:
    low: float
    high: float
    count: int


@dataclass(frozen=True)
class Effect:
    # `early`, `missing` (days with no figures), `few` (clicks), `short` (too few ordinary changes to go
    # by), or what happened: `none`, or `up` or `down` for above or below what is ordinary here. On a site
    # that is growing fast, `down` can still be more clicks than before.
    state: str
    windows: Windows | None = None
    before: int | None = None
    after: int | None = None
    change: float | None = None
    ordinary: Ordinary | None = None


def windows(start: date, end: date, last: date) -> Windows | None:
    """The weeks either side of `start` to `end`. None until those after it are over."""
    if last < end + WEEK * WEEKS:
        return None
    return Windows((start - WEEK * WEEKS, start - DAY), (end + DAY, end + WEEK * WEEKS))


def total(clicks: dict[date, int], first: date, last: date) -> int | None:
    """None when any day of it is unknown: a sum without one would read as a fall."""
    found = 0
    for n in range((last - first).days + 1):
        day = clicks.get(first + DAY * n)
        if day is None:
            return None
        found += day
    return found


def ordinary(clicks: dict[date, int], around: Windows) -> list[float]:
    """The same comparison at other times, a week apart. Not with one side before what is being asked
    about and the other after it, or touching it, as that would hold the very change being judged."""
    if not clicks:
        return []
    first, last = min(clicks), max(clicks)
    (b1, b2), (a1, a2) = around.before, around.after
    start, end = b2 + DAY, a1 - DAY
    found = []
    earliest = -((b1 - first).days // 7)
    for n in range(earliest, (last - a2).days // 7 + 1):
        by = WEEK * n
        if a2 + by >= start and b1 + by <= end:
            continue
        before, after = total(clicks, b1 + by, b2 + by), total(clicks, a1 + by, a2 + by)
        if before and after is not None:
            found.append((after - before) / before)
    return found


def spread(changes: list[float]) -> Ordinary:
    """All of them, the odd weeks too: leaving any out called too many things a change that weren't. Each
    side by itself, from the middle one, so a big rise once doesn't make a big fall ordinary."""
    middle = median(changes)
    low = middle - (middle - min(changes)) * WIDER
    return Ordinary(max(-1.0, low), middle + (max(changes) - middle) * WIDER, len(changes))


def judge(clicks: dict[date, int], start: date, end: date, last: date) -> Effect:
    """What happened to clicks around `start` to `end`. `clicks` has each day that is known, noughts included,
    and `last` is the last day Google has finished with."""
    around = windows(start, end, last)
    if around is None:
        return Effect("early")
    before, after = total(clicks, *around.before), total(clicks, *around.after)
    if before is None or after is None:
        return Effect("missing", around, before, after)
    change = (after - before) / before if before else None
    if change is None or before + after < CLICKS_LEAST:
        return Effect("few", around, before, after, change)
    others = ordinary(clicks, around)
    if len(others) < ORDINARY_LEAST:
        return Effect("short", around, before, after, change)
    usual = spread(others)
    state = "up" if change > usual.high else "down" if change < usual.low else "none"
    return Effect(state, around, before, after, change, usual)
