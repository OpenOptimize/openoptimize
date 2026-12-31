"""Which of a site's pages are most worth working on, and why. See docs/decisions/0114.

Only the days Google has finished with count, and the same figures always give the same answer."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, timedelta

from django.db.models import Sum

from sites.limits import Limits

from .sitepages import Period, Row, figures_by_page, of_queries

LOSING, CLOSE = "losing", "close"
# Where a page is taken to be able to come, for the clicks that could bring.
GOAL = 3
# Fewer than this and the share of people who click there is chance.
SHOWN_LEAST, CLICKED_LEAST = 1000, 20


@dataclass(frozen=True)
class Estimate:
    """How a page's potential clicks were worked out."""

    clicks: int
    # What it lost against the 28 days before.
    lost: int
    # Its target keyword: shown this often, clicked this often, and at this position now.
    impressions: int | None
    now: int | None
    position: float | None
    # What the keyword would bring at the goal, by the site's own share of clicks there.
    then: int | None


def judge(
    workspace,
    site_id,
    rows: list[Row],
    periods: list[Period] | None,
    limits: Limits,
    missing: Collection[date] = (),
) -> tuple[float | None, dict]:
    """Say on each row why it is worth working on. Gives the site's share of clicks at the goal,
    None with too little to say, and how each page's estimate was worked out."""
    if not periods:
        return None, {}
    lost = _lost(workspace, site_id, periods, missing) if len(periods) > 1 else {}
    # Nothing fell to or from what isn't known.
    for row in rows:
        if not (row.found and row.before):
            lost.pop(row.id, None)
    site = sum(before for before, _now in lost.values())
    least = min(max(site * limits.losing_share / 100, limits.losing_least), limits.losing_most)
    rate = clicked_at_goal(workspace, site_id, periods[0])
    said = {}
    for row in rows:
        before, now = lost.get(row.id, (0, 0))
        fell = before - now
        why = []
        if fell >= least and fell * 100 >= before * limits.losing_percent:
            why.append(LOSING)
        found = row.found or {}
        place = found.get("position")
        if (
            place is not None
            and limits.close_from <= place <= limits.close_to
            and found["impressions"] >= limits.close_impressions
        ):
            why.append(CLOSE)
        row.why = tuple(why)
        if why and rate is not None:
            said[row.id] = made = _estimate(row, max(fell, 0), rate)
            row.potential = made.clicks
    return rate, said


def _lost(workspace, site_id, periods: list[Period], missing: Collection[date]) -> dict:
    """Clicks before and now, by page. A day missing from one side is left out of the other too, or
    it would look like a fall."""
    back = periods[0][0] - periods[1][0]
    without = {d + shift for d in missing for shift in (-back, timedelta(0), back)}
    found = figures_by_page(workspace, site_id, periods, without=without)
    return {id_: (f["previous"]["clicks"], f["clicks"]) for id_, f in found.items()}


def clicked_at_goal(workspace, site_id, period: Period) -> float | None:
    rows = of_queries(workspace, site_id, period).order_by()
    near = rows.filter(position__gte=GOAL - 0.5, position__lt=GOAL + 0.5)
    sums = near.aggregate(clicks=Sum("clicks"), impressions=Sum("impressions"))
    clicks, shown = sums["clicks"] or 0, sums["impressions"] or 0
    return clicks / shown if shown >= SHOWN_LEAST and clicks >= CLICKED_LEAST else None


def _estimate(row: Row, lost: int, rate: float) -> Estimate:
    """The larger of the two, never both: a page that fell is often shown lower for its keyword."""
    own = row.placed
    if own is None or own.position <= GOAL:
        return Estimate(lost, lost, None, None, None, None)
    then = round(own.impressions * rate)
    return Estimate(max(lost, then - own.clicks), lost, own.impressions, own.clicks, own.position, then)
