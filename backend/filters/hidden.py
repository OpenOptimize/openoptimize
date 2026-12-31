"""The searches Google counts and won't name, as a share of all of them. See docs/decisions/0163.

It is what is left of a total once the named ones are taken away, so it can only be told on days when
both are held in full. On any other day nobody knows how much was hidden and how much was never
imported, and saying "hidden" for both would blame Google for a gap of ours."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from django.db.models import Sum

from googledata import performance, query, sitepages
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

    def hidden(self, of: str) -> int:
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


def why_not(asked: performance.Asked) -> str:
    """Google leaves hidden searches out as soon as anything but the page is chosen."""
    if asked.country or asked.device or asked.narrow.needs - {"page"}:
        return (
            "Google leaves hidden searches out when you choose a country, a device or a query. "
            "Clear those to see them."
        )
    if asked.source in sitepages.UNNAMED:
        return "Google names no searches for this kind, so there is nothing to compare."
    return ""


def by_day(workspace, site_id: UUID, asked: performance.Asked) -> Measured | None:
    """None when Google gave one of the two in a way that can't be set against the other."""
    pair = _pair(workspace, site_id, asked)
    if pair is None:
        return None
    whole, named, held, missing, cut = pair
    ever = [(date.min, date.max)]
    totals = {row["day"]: row for row in query.summed(whole, ever, "day")}
    names = {row["day"]: row for row in query.summed(named, ever, "day")}
    return Measured({day: _amount(totals.get(day), names.get(day)) for day in held}, missing, cut)


def by_page(workspace, site_id: UUID, asked: performance.Asked, of: Of) -> tuple[list[dict], int, int]:
    """The pages with the most hidden, how many have any, and the days they are measured on."""
    narrow = replace(asked.narrow, needs=asked.narrow.needs | {"page"})
    pair = _pair(workspace, site_id, replace(asked, periods=asked.periods[:1], narrow=narrow))
    if pair is None:
        return [], 0, 0
    whole, named, held, _missing, _cut = pair

    def sums(rows) -> dict[str, dict]:
        rows = rows.filter(day__in=held).order_by().values("address__address")
        found = rows.annotate(clicks_0=Sum("clicks"), impressions_0=Sum("impressions"))
        return {row["address__address"]: row for row in found}

    names = sums(named)
    found = [(address, _amount(row, names.get(address))) for address, row in sums(whole).items()]
    found = [(address, amount) for address, amount in found if amount.hidden(of)]
    found.sort(key=lambda pair: (-pair[1].hidden(of), pair[0]))
    return [{"address": a, "amount": n} for a, n in found[:PAGES_SHOWN]], len(found), len(held)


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
    """The total and the named ones, counted alike: as the site is, or by page where a day held of one
    and not the other has them counted apart."""
    for needs in (asked.narrow.needs, asked.narrow.needs | {"page"}):
        questions = [
            asked.question(narrow=replace(asked.narrow, needs=needs | more)) for more in (set(), {"query"})
        ]
        try:
            said = [query.ask(workspace, site_id, question) for question in questions]
            rows = [query.rows_of(workspace, site_id, question) for question in questions]
        except query.NotGiven:
            continue
        if said[0]["counted"] == said[1]["counted"]:
            return _known(asked, said, rows)
    return None


def _known(asked: performance.Asked, said: list[dict], rows: list):
    missing, cut = set(), set()
    for one in said:
        missing |= {*one["days"]["missing"], *one["days"]["never_imported"]}
        cut |= set(one["days"]["cut_short"])
    every, shown = sitepages.days_in(asked.periods), sitepages.days_in(asked.periods[:1])
    return *rows, every - missing - cut, len(missing & shown), len((cut - missing) & shown)


def _amount(whole: dict | None, named: dict | None) -> Amount:
    return Amount(
        *(((row or {}).get(f"{name}_0") or 0) for row in (whole, named) for name in ("clicks", "impressions"))
    )
