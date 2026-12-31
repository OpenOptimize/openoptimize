"""A site's pages over a run of months, for what a single comparison can't tell. See
docs/decisions/0151.

A month here is 28 days, back from the newest day, so that each has as many of every weekday."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.db.models import DateField, F, Func, IntegerField, Value

from sites.models import Page, PageUrl

from . import figures, query
from .models import Kind, Source
from .properties import of_site
from .sitepages import Period, _of_pages

DAYS = 28
# As many of them make a year of 364 days, which is how far back `last_year` goes.
YEAR = 13


def months(first: date, last: date) -> list[Period]:
    """Every whole 28 days held, newest first."""
    count = ((last - first).days + 1) // DAYS
    ends = [last - timedelta(days=DAYS * n) for n in range(count)]
    return [(end - timedelta(days=DAYS - 1), end) for end in ends]


@dataclass(frozen=True)
class Gaps:
    """The days whose figures by page never came in. Any other day with nothing was a quiet one."""

    # Of the whole site.
    everywhere: frozenset[date]
    # Of the addresses in each property that has less than the others.
    within: dict[str, frozenset[date]]

    def of(self, address: str) -> frozenset[date]:
        own = [days for site_url, days in self.within.items() if figures.holds(site_url, address)]
        return self.everywhere.union(*own)

    def __bool__(self) -> bool:
        return bool(self.everywhere or self.within)


def gaps(workspace, site_id, periods: list[Period]) -> Gaps:
    properties = of_site(workspace, site_id)
    days = figures.days_of(workspace, properties, Source.WEB)
    within: dict[str, set[date]] = defaultdict(set)
    for prop in properties:
        within[prop.site_url] |= figures.coverage(
            workspace, [prop], Source.WEB, Kind.PAGE_TOTAL, periods
        ).missing
    for lack in figures.absent(workspace, site_id, properties, Source.WEB, days, periods):
        within[lack.property.site_url] |= set(lack.gone)
    never = figures.never_asked(workspace, site_id, properties, Source.WEB, days, periods)
    return Gaps(frozenset(never), {url: frozenset(gone) for url, gone in within.items() if gone})


@dataclass
class History:
    """One page's figures in each period, in the order they were asked for."""

    address: str
    # None when no page is known at that address.
    page: UUID | None
    # As `query` gives them. A period it wasn't shown in has 0 of both, and no position.
    figures: list[dict[str, Any]] = field(default_factory=list)

    def clicks(self, n: int) -> int:
        return self.figures[n]["clicks"]


def by_page(workspace, site_id, periods: list[Period], without: Gaps | None = None) -> list[History]:
    """Every page Google showed, in periods that follow on from each other. One known by several
    addresses has the figures of them all, under the address with the most clicks. `without` leaves
    days out, some of them for one property's addresses alone."""
    if not periods:
        return []
    ordered = sorted(periods)
    span = (ordered[0][0], ordered[-1][1])
    starts = Value([start for start, _end in ordered], output_field=ArrayField(DateField()))
    found = _of_pages(workspace, site_id, [span]).annotate(
        step=Func(F("day"), starts, function="width_bucket", output_field=IntegerField())
    )
    if without:
        found = found.exclude(day__in=without.everywhere)
        for site_url, days in without.within.items():
            found = found.exclude(figures.held_by(site_url), day__in=days)
    page_of = dict(PageUrl.objects.in_workspace(workspace).values_list("key", "page_id"))
    sums: dict[UUID | str, dict[int, dict]] = defaultdict(lambda: defaultdict(dict))
    spelled: dict[UUID | str, dict[str, tuple[int, int]]] = defaultdict(dict)
    for row in query.summed(found, [span], "address__key", "address__address", "step").iterator():
        key, address, step = row.pop("address__key"), row.pop("address__address"), row.pop("step")
        own = page_of.get(key) or key or address
        have = sums[own][step - 1]
        for name, value in row.items():
            if value is not None:
                have[name] = have.get(name, 0) + value
        clicks, shown = spelled[own].get(address, (0, 0))
        spelled[own][address] = clicks + row["clicks_0"], shown + row["impressions_0"]
    at = [ordered.index(period) for period in periods]
    off = set(Page.objects.in_workspace(workspace).filter(excluded=True).values_list("id", flat=True))
    return [
        History(
            max(spelled[own], key=lambda a: (*spelled[own][a], a)),
            own if isinstance(own, UUID) else None,
            [query.answers(defaultdict(lambda: None, steps.get(n, {})), [span]) for n in at],
        )
        for own, steps in sums.items()
        if own not in off
    ]
