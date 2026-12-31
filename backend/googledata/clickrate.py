"""How often people click on a site at each position, from the site's own searches. See
docs/decisions/0114 and 0150.

Opportunities and Reports both estimate clicks with it, so they always say the same."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable

from django.db.models import Sum

from .sitepages import Period, _of_queries

# Where a page is taken to be able to come, for the clicks that could bring.
GOAL = 3
# Fewer than this and the share of people who click there is chance.
SHOWN_LEAST, CLICKED_LEAST = 1000, 20


def clicked_at(workspace, site_id, period: Period, position: int = GOAL) -> float | None:
    """The share of people who click on the site at a position, taken as half a place either side.
    None with too little to say, and never a figure from other sites."""
    rows = _of_queries(workspace, site_id, period).order_by()
    near = rows.filter(position__gte=position - 0.5, position__lt=position + 0.5)
    sums = near.aggregate(clicks=Sum("clicks"), impressions=Sum("impressions"))
    clicks, shown = sums["clicks"] or 0, sums["impressions"] or 0
    return clicks / shown if shown >= SHOWN_LEAST and clicks >= CLICKED_LEAST else None


def more_clicks(clicks: int, impressions: int, rate: float) -> int:
    """How many more clicks as many impressions would bring at that rate. None fewer than now."""
    return max(round(impressions * rate) - clicks, 0)


# Fewer searches than this at a position and what is usual is chance.
SEARCHES_LEAST = 10


def near(position: float) -> int:
    """The position a search is about at, taken as half a place either side."""
    return math.floor(position + 0.5)


def usual(searches: Iterable[tuple[float, int, int]]) -> dict[int, float]:
    """The site's usual CTR at each position, from each search's position, clicks and impressions: the
    middle half of its searches there, added up. A few for the site's own name are clicked far more
    than any other, and would put an average of them all out of reach of the rest."""
    there: dict[int, list[tuple[float, int, int]]] = defaultdict(list)
    for position, clicks, impressions in searches:
        if impressions:
            there[near(position)].append((clicks / impressions, impressions, clicks))
    found = {}
    for at, rates in there.items():
        if len(rates) >= SEARCHES_LEAST:
            aside = len(rates) // 4
            middle = sorted(rates)[aside : len(rates) - aside]
            found[at] = sum(clicks for *_, clicks in middle) / sum(shown for _, shown, _ in middle)
    return found


def usual_at(curve: dict[int, float], position: float) -> float | None:
    """The usual CTR there, between that of the position on either side when both are known."""
    own = curve.get(near(position))
    below = math.floor(position)
    share = position - below
    if own is None or not share or below not in curve or below + 1 not in curve:
        return own
    return curve[below] * (1 - share) + curve[below + 1] * share
