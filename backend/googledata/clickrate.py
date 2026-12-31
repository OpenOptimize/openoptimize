"""How often people click on a site at each position, from the site's own searches. See
docs/decisions/0114 and 0150.

Opportunities and Reports both estimate clicks with it, so they always say the same."""

from __future__ import annotations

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
