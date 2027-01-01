"""Which of a site's pages are most worth working on, and why. See docs/decisions/0114.

Only the days Google has finished with count, and the same figures always give the same answer."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, timedelta

from sites.limits import Limits

from .clickrate import GOAL, clicked_at, more_clicks
from .sitepages import Period, Row, figures_by_page

LOSING, CLOSE = "losing", "close"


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
    least = least_lost(site, limits)
    rate = clicked_at(workspace, site_id, periods[0])
    said = {}
    for row in rows:
        before, now = lost.get(row.id, (0, 0))
        fell = before - now
        why = []
        if has_fallen(before, now, least, limits.losing_percent):
            why.append(LOSING)
        found = row.found or {}
        band = limits.close_from, limits.close_to
        if is_close(found.get("position"), found.get("impressions", 0), *band, limits.close_impressions):
            why.append(CLOSE)
        row.why = tuple(why)
        if why and rate is not None:
            said[row.id] = made = _estimate(row, max(fell, 0), rate)
            row.potential = made.clicks
    return rate, said


def least_lost(site_clicks: int, limits: Limits) -> float:
    """The fewest clicks a page has to have lost, from all the clicks its site had before."""
    return min(max(site_clicks * limits.losing_share / 100, limits.losing_least), limits.losing_most)


def has_fallen(before: int, now: int, least: float, percent: float) -> bool:
    """Whether a page has lost enough clicks to look at. Reports asks this too (docs/decisions/0151)."""
    fell = before - now
    return fell >= least and fell * 100 >= before * percent


def is_close(position: float | None, impressions: int, first: float, last: float, least: int) -> bool:
    """Whether a page or a search is near enough to the top, and shown often enough, to be worth a
    push. Both ends count. Reports asks this too (docs/decisions/0150)."""
    return position is not None and first <= position <= last and impressions >= least


def _lost(workspace, site_id, periods: list[Period], missing: Collection[date]) -> dict:
    """Clicks before and now, by page. A day missing from one side is left out of the other too, or
    it would look like a fall."""
    back = periods[0][0] - periods[1][0]
    without = {d + shift for d in missing for shift in (-back, timedelta(0), back)}
    found = figures_by_page(workspace, site_id, periods, without=without)
    return {id_: (f["previous"]["clicks"], f["clicks"]) for id_, f in found.items()}


def _estimate(row: Row, lost: int, rate: float) -> Estimate:
    """The larger of the two, never both: a page that fell is often shown lower for its keyword."""
    own = row.placed
    if own is None or own.position <= GOAL:
        return Estimate(lost, lost, None, None, None, None)
    then = round(own.impressions * rate)
    more = more_clicks(own.clicks, own.impressions, rate)
    return Estimate(max(lost, more), lost, own.impressions, own.clicks, own.position, then)
