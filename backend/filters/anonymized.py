"""The searches Google counts and won't name, as a share of all of them. See docs/decisions/0163.

It is what is left of a total once the named ones are taken away, so it can only be told on days when
both are held in full. On any other day nobody knows how much was anonymized and how much was never
imported, and saying "anonymized" for both would blame Google for a gap of ours."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from django.db.models import Sum

from googledata import figures, performance, query, sitepages
from googledata.kinds import Kind
from googledata.sitepages import Period

Of = Literal["clicks", "impressions"]
PAGES_SHOWN = 200


@dataclass(frozen=True)
class Amount:
    """All of them, and those with a name."""

    clicks: int = 0
    impressions: int = 0
    named_clicks: int = 0
    named_impressions: int = 0

    def anonymized(self, of: str) -> int:
        # Google rounds the two apart, so the named ones can come to a few more.
        return max(getattr(self, of) - getattr(self, f"named_{of}"), 0)

    def __add__(self, other: Amount) -> Amount:
        return Amount(*(getattr(self, name) + getattr(other, name) for name in _NAMES))


_NAMES = ("clicks", "impressions", "named_clicks", "named_impressions")


@dataclass(frozen=True)
class Measured:
    # Only the days both are held in full.
    days: dict[date, Amount]
    # Days of the first period with a part missing, and those of which Google gave only the top rows.
    missing: int
    cut: int
    # Or by page, where a search that showed two pages counts for each.
    by_page: bool


def why_not(asked: performance.Asked) -> str:
    if "query" in asked.narrow.needs:
        return (
            "A filter on queries only finds the ones Google names. Clear it to see how many are anonymized."
        )
    if asked.source in sitepages.UNNAMED:
        return "Google names no searches for this kind, so there is nothing to compare."
    return ""


def why_none(asked: performance.Asked, missing: int | None = None, cut: int = 0) -> str:
    """Why no day of these could be measured."""
    if missing is None and _split(asked):
        return (
            "For pages, Google leaves anonymized queries out when a country or a device is chosen. "
            "Clear those to see them."
        )
    if cut and not missing:
        return (
            "Google gave only its top rows for these days. "
            "How many of the others are anonymized can't be told."
        )
    return "No day of these has both the total and the named searches yet."


def _split(asked: performance.Asked) -> bool:
    return bool(asked.country or asked.device or asked.narrow.needs - {"page"})


def by_day(workspace, site_id: UUID, asked: performance.Asked) -> Measured | None:
    """None when Google gave one of the two in a way that can't be set against the other."""
    pair = _pair(workspace, site_id, asked)
    if pair is None:
        return None
    whole, named, held, missing, cut, paged = pair
    ever = [(date.min, date.max)]
    totals = {row["day"]: row for row in query.summed(whole, ever, "day")}
    names = {row["day"]: row for row in query.summed(named, ever, "day")}
    return Measured({day: _amount(totals.get(day), names.get(day)) for day in held}, missing, cut, paged)


def by_page(workspace, site_id: UUID, asked: performance.Asked, of: Of) -> tuple[list[dict], int, int, str]:
    """The pages with the most anonymized, how many have any, the days measured, and why there are none."""
    narrow = replace(asked.narrow, needs=asked.narrow.needs | {"page"})
    pair = _pair(workspace, site_id, replace(asked, periods=asked.periods[:1], narrow=narrow))
    if pair is None:
        return [], 0, 0, why_none(asked)
    whole, named, held, missing, cut, _ = pair
    if not held:
        return [], 0, 0, why_none(asked, missing, cut)

    def sums(rows) -> dict[str, dict]:
        rows = rows.filter(day__in=held).order_by().values("address__address")
        found = rows.annotate(clicks_0=Sum("clicks"), impressions_0=Sum("impressions"))
        return {row["address__address"]: row for row in found}

    names = sums(named)
    found = [(address, _amount(row, names.get(address))) for address, row in sums(whole).items()]
    found = [(address, amount) for address, amount in found if amount.anonymized(of)]
    found.sort(key=lambda pair: (-pair[1].anonymized(of), pair[0]))
    return [{"address": a, "amount": n} for a, n in found[:PAGES_SHOWN]], len(found), len(held), ""


def points(days: dict[date, Amount], period: Period) -> list[tuple[date, date, Amount | None]]:
    """By day, or by week counted from the newest day when there are too many to draw."""
    first, last = period
    step = 1 if (last - first).days < sitepages.POINTS_MAX else 7
    found = []
    end = last
    while end >= first:
        start = max(first, end - timedelta(days=step - 1))
        have = [amount for day, amount in days.items() if start <= day <= end]
        found.append((start, end, sum(have, Amount()) if have else None))
        end = start - timedelta(days=1)
    return found[::-1]


def total(days: dict[date, Amount], period: Period) -> Amount | None:
    have = [amount for day, amount in days.items() if period[0] <= day <= period[1]]
    return sum(have, Amount()) if have else None


def _pair(workspace, site_id: UUID, asked: performance.Asked):
    """The total and the named ones, counted alike: as a property of just the site has them, or by page
    when that leaves no day of those shown. A day it lacks is left out, and doesn't change how the rest
    are counted. Nor can the days compared with take the answer away."""
    alone = replace(asked, periods=asked.periods[:1])
    shown = sitepages.days_in(alone.periods)
    first = None
    for by_page in (False, True):
        if ("page" in asked.narrow.needs and not by_page) or (_split(asked) and by_page):
            continue
        for given in (asked, alone) if len(asked.periods) > 1 else (asked,):
            # Chosen anew for each: one that is whole for the days shown can lack one of those before,
            # which would then look like a day without a search.
            way = None if by_page else _whole_property(workspace, site_id, given)
            if way is None and not by_page:
                continue
            pair = _counted(workspace, site_id, given, way)
            if pair and pair[2] & shown:
                return pair
            first = first or pair
    return first


def _whole_property(workspace, site_id: UUID, asked: performance.Asked) -> UUID | None:
    """The property that covers exactly what the site does, if one does."""
    found = figures.kind_figures(workspace, site_id, asked.source, Kind.TOTAL, None, asked.periods)
    return found.property_id if found else None


def _counted(workspace, site_id: UUID, asked: performance.Asked, property_id: UUID | None):
    """By that property, or by page without one."""
    needs = asked.narrow.needs | (set() if property_id else {"page"})
    questions = [
        replace(asked.question(narrow=replace(asked.narrow, needs=needs | more)), property_id=property_id)
        for more in (set(), {"query"})
    ]
    try:
        said = [query.ask(workspace, site_id, question) for question in questions]
        rows = [query.rows_of(workspace, site_id, question) for question in questions]
    except query.NotGiven:
        return None
    missing, cut = set(), set()
    for one in said:
        missing |= {*one["days"]["missing"], *one["days"]["never_imported"]}
        cut |= set(one["days"]["cut_short"])
    every, shown = sitepages.days_in(asked.periods), sitepages.days_in(asked.periods[:1])
    held = every - missing - cut
    return *rows, held, len(missing & shown), len((cut - missing) & shown), property_id is None


def _amount(whole: dict | None, named: dict | None) -> Amount:
    return Amount(
        *(((row or {}).get(f"{name}_0") or 0) for row in (whole, named) for name in ("clicks", "impressions"))
    )
