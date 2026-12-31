"""What a change to some pages did to their clicks: the statistics of SEO tests, all of them. See
docs/decisions/0173, which explains the method in plain words and how it did on made-up sites.

The pages' clicks after the change are set against the same number of weeks before, and that against how
similar pages that didn't change moved over the same weeks. How far the two ordinarily drift apart is
read from the weeks before, when nothing had been done. Sums, medians and one small table: nothing
here is random, so the same figures give the same answer.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from math import exp, log, sqrt
from statistics import median

DAY = timedelta(days=1)
WEEK = timedelta(days=7)
# How long a test can wait, in weeks. Chosen when it starts and never moved: looking each week and
# stopping when it looks good finds effects that aren't there.
LENGTHS = (2, 4, 6, 8)
# As far back as the ordinary drift is read from: what Google gives of the past.
HISTORY_WEEKS = 69
# For each week of the test, this many before it, or the drift can't be told.
HISTORY_LEAST = 3
# With fewer to go by, one page having its own good month decides the answer.
SIMILAR_LEAST = 5
SIMILAR_MOST = 20
# A page with four times the clicks, or a quarter, isn't like it.
SIMILAR_WITHIN = 4
# On both sides together. Under it a few people decide the percentage.
CLICKS_LEAST = 100
# Student's t, two-sided, 95%: how much wider than the drift seen the range has to be, by how many
# separate stretches of it there were. With few, more could lie outside than was seen.
_T95 = {2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31, 9: 2.26, 10: 2.23, 12: 2.18}
_T95 |= {15: 2.13, 20: 2.09, 30: 2.04}

Period = tuple[date, date]


@dataclass(frozen=True)
class Plan:
    """The weeks a test compares. The day of the change is in neither, as it was part of each."""

    before: Period
    after: Period
    # Whole weeks, the oldest first, the last of them ending the day before the change.
    history: list[Period]


@dataclass(frozen=True)
class Effect:
    # `early`, `missing` (days with no figures), `few` (clicks), `short` (too little before it), `alone`
    # (too few similar pages), or the answer: `up`, `down`, or `none` when the range has nought in it.
    state: str
    before: int | None = None
    after: int | None = None
    # How similar pages moved over the same weeks: 0.1 is a tenth more clicks.
    similar: float | None = None
    # The likely effect is somewhere from `low` to `high`, as a part of what clicks would have been.
    low: float | None = None
    high: float | None = None
    # Weeks before the change that the drift was read from.
    weeks: int = 0


def plan(changed: date, weeks: int, first: date) -> Plan:
    """`first` is the first day there are figures for."""
    history = []
    end = changed - DAY
    while end - WEEK + DAY >= first and len(history) < HISTORY_WEEKS:
        history.append((end - WEEK + DAY, end))
        end -= WEEK
    return Plan(
        (changed - WEEK * weeks, changed - DAY), (changed + DAY, changed + WEEK * weeks), history[::-1]
    )


def near_in_size(clicks: float, other: float) -> bool:
    clicks = max(clicks, 1)
    return other > 0 and clicks / SIMILAR_WITHIN <= other <= clicks * SIMILAR_WITHIN


def similar(
    tested: Mapping[Hashable, float],
    others: Mapping[Hashable, float],
    known: frozenset | set = frozenset(),
    lately: Mapping[Hashable, float] | None = None,
) -> list:
    """Which of the other pages to compare with, by clicks before the change and never after it. Each
    tested page in turn takes the one nearest its own, those in `known` first, until there are enough.
    `lately` has the part of those clicks from the weeks compared, for all of them. A page that stopped
    getting clicks before then, or began in them, says nothing of how a page like these moved."""

    def alike(page: Hashable, other: Hashable) -> bool:
        if lately is None:
            return True
        now = lately.get(other, 0)
        return now < others[other] and near_in_size(lately.get(page, 0), now)

    queues = []
    for page in sorted(tested, key=str):
        size = max(tested[page], 1)
        near = [
            (other not in known, abs(log(clicks / size)), str(other), other)
            for other, clicks in others.items()
            if near_in_size(size, clicks) and alike(page, other)
        ]
        queues.append([other for *_, other in sorted(near, key=lambda n: n[:3])])
    chosen: dict = {}
    for n in range(max(map(len, queues), default=0)):
        for queue in queues:
            if n < len(queue) and len(chosen) < SIMILAR_MOST:
                chosen[queue[n]] = None
    return list(chosen)


def judge(
    tested: Sequence[Mapping[date, int]],
    others: Sequence[Mapping[date, int]],
    known: set[date],
    changed: date,
    weeks: int,
    last: date,
) -> Effect:
    """What the change did. `tested` and `others` have each page's clicks by day. A page wasn't there, or
    was in no result, before its first day, and a later one left out had no clicks. `known` is the days
    there are figures for, and `last` the last one Google has finished with."""
    if not known:
        return Effect("missing")
    when = plan(changed, weeks, min(known))
    if last < when.after[1]:
        return Effect("early")
    after = [(when.after[0] + WEEK * n, when.after[0] + WEEK * n + DAY * 6) for n in range(weeks)]
    spans = [*when.history, *after]
    whole = [all(first + DAY * n in known for n in range(7)) for first, _ in spans]
    past = len(when.history)
    if past < weeks or not all(whole[past - weeks :]):
        return Effect("missing")
    # From the first whole week the page was in results, as the weeks before it aren't weeks of no clicks.
    begin = [_begins(page, spans, past) for page in tested]
    start = max(begin, default=past)
    own = [sum(week) for week in zip(*(_by_week(page, spans) for page in tested), strict=True)]
    pages = [(_begins(page, spans, past), _by_week(page, spans)) for page in others]

    def beside(at: int) -> float | None:
        """How the middle one of the similar pages there were then moved."""
        found = [_change(page, at, weeks) for began, page in pages if began <= at - weeks]
        return median(found) if len(found) >= SIMILAR_LEAST else None

    before_clicks, after_clicks = sum(own[past - weeks : past]), sum(own[past:])
    found = {"before": before_clicks, "after": after_clicks, "weeks": sum(whole[start:past])}
    if before_clicks + after_clicks < CLICKS_LEAST:
        return Effect("few", **found)
    moved = beside(past)
    if moved is not None:
        found["similar"] = exp(moved) - 1
    if found["weeks"] < weeks * HISTORY_LEAST:
        return Effect("short", **found)
    if moved is None:
        return Effect("alone", **found)
    # The same comparison at each week before, none of it touching the change.
    drift = {
        at: _change(own, at, weeks) - usual
        for at in range(start + weeks, past - weeks + 1)
        if all(whole[at - weeks : at + weeks]) and (usual := beside(at)) is not None
    }
    # How many of those are a whole test apart. Ones closer together share weeks, so say the same twice.
    stretches, after_last = 0, 0
    for at in drift:
        if at >= after_last:
            stretches, after_last = stretches + 1, at + weeks
    if stretches < min(_T95):
        return Effect("short", **found)
    effect = _change(own, past, weeks) - moved
    wide = _t95(stretches) * sqrt(sum(d * d for d in drift.values()) / len(drift))
    low, high = exp(effect - wide) - 1, exp(effect + wide) - 1
    return Effect("up" if low > 0 else "down" if high < 0 else "none", low=low, high=high, **found)


def _begins(page: Mapping[date, int], spans: list[Period], past: int) -> int:
    """Which of the weeks before the change is the first the page was there for all of."""
    first = min(page, default=None)
    return next((n for n in range(past) if first is not None and spans[n][0] >= first), past)


def _by_week(clicks: Mapping[date, int], spans: list[Period]) -> list[int]:
    return [sum(clicks.get(first + DAY * n, 0) for n in range(7)) for first, _ in spans]


def _change(by_week: list[int], at: int, weeks: int) -> float:
    """The clicks of the weeks from `at` set against as many before, as a logarithm, so that twice and half
    are as far from no change. The halves keep a page with none on one side from being endless."""
    return log((sum(by_week[at : at + weeks]) + 0.5) / (sum(by_week[at - weeks : at]) + 0.5))


def _t95(stretches: int) -> float:
    return _T95[max(n for n in _T95 if n <= stretches)]
