"""A site's pages over a run of months, for what a single comparison can't tell. See
docs/decisions/0151.

A month here is 28 days, back from the newest day, so that each has as many of every weekday."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.db.models import DateField, F, Func, IntegerField, QuerySet, Value
from django.db.models.functions import ExtractIsoWeekDay

from sites.models import Page, PageUrl, SiteScope

from . import figures, query
from .models import Kind, Property, SearchAddress, Source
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

    # Of each property, by its address.
    within: dict[str, frozenset[date]]
    _known: dict[tuple[str, ...], frozenset[date]] = field(default_factory=dict)

    def of(self, addresses: Iterable[str]) -> frozenset[date]:
        """The days that at least one of a page's addresses has no figures for."""
        found = [self._of(address) for address in addresses]
        return found[0].union(*found[1:]) if len(found) > 1 else found[0]

    def covers(self, addresses: Iterable[str]) -> bool:
        """Whether any property holds one of them. With none, nothing can be known of the page."""
        return any(figures.holds(site_url, address) for address in addresses for site_url in self.within)

    def _of(self, address: str) -> frozenset[date]:
        # Any property that holds the address can have the day.
        own = tuple(site_url for site_url in self.within if figures.holds(site_url, address))
        if own not in self._known:
            days = [self.within[site_url] for site_url in own]
            self._known[own] = frozenset.intersection(*days) if days else frozenset()
        return self._known[own]


def gaps(workspace, site_id, periods: list[Period]) -> Gaps:
    """Each property is asked about by itself. What another has makes up for it, but only for the
    addresses that one holds and on the days it does have."""
    properties = of_site(workspace, site_id)
    days = figures.days_of(workspace, properties, Source.WEB)
    held = set().union(*days.values())
    asked = {day for day in held if any(first <= day <= last for first, last in periods)}
    within = {}
    for prop in properties:
        gone = figures.coverage(workspace, [prop], Source.WEB, Kind.PAGE_TOTAL, periods).missing
        own = {prop.id: days[prop.id]}
        never = figures.never_asked(workspace, site_id, [prop], Source.WEB, own, periods)
        within[prop.site_url] = frozenset(gone | never | figures.behind(prop, days[prop.id], asked))
    return Gaps(within)


def lacking(workspace, site_id, periods: list[Period]) -> list[frozenset[date]]:
    """The days that are missing for each part of the site."""
    held = gaps(workspace, site_id, periods)
    scopes = SiteScope.objects.in_workspace(workspace).filter(site_id=site_id, kind=SiteScope.Kind.INCLUDE)
    properties = of_site(workspace, site_id)
    # What no property has says nothing, such as the half of these that the site isn't on.
    places = [
        place for scope in scopes for place in _halves(workspace, properties, f"{scope.host}{scope.path}")
    ]
    # A property for a part of one of them can have less than the rest.
    parts = [url for url in held.within if any(url.startswith(place) for place in places)]
    return [held.of([place]) for place in (*places, *parts)]


def _halves(workspace, properties: list[Property], place: str) -> list[str]:
    """Its https address and its http one, but for one that the site isn't on. A property for a whole domain
    has both, so it says nothing about that. A property for either's addresses does, and so do figures."""
    place = place if place.endswith("/") else f"{place}/"
    halves = [f"https://{place}", f"http://{place}"]
    exact = [prop.site_url for prop in properties if not prop.site_url.startswith("sc-domain:")]
    own = [half for half in halves if any(half.startswith(url) or url.startswith(half) for url in exact)]
    if len(own) != 1:
        return halves
    addresses = SearchAddress.objects.in_workspace(workspace).filter(property__in=properties)
    return [half for half in halves if half in own or addresses.filter(address__startswith=half).exists()]


def most_of(parts: Iterable[frozenset[date]], periods: list[Period]) -> list[int]:
    """How many of each period's days are missing, for the part of the site that lacks the most."""
    return [max((sum(a <= day <= b for day in days) for days in parts), default=0) for a, b in periods]


def missing(workspace, site_id, periods: list[Period]) -> list[int]:
    return most_of(lacking(workspace, site_id, periods), periods)


@dataclass
class History:
    """One page's figures in each period, in the order they were asked for."""

    # The one with the most clicks.
    address: str
    # None when no page is known at that address.
    page: UUID | None
    # As `query` gives them. A period it wasn't shown in has 0 of both, and no position.
    figures: list[dict[str, Any]] = field(default_factory=list)
    # All it was shown under.
    addresses: frozenset[str] = frozenset()

    def clicks(self, n: int) -> int:
        return self.figures[n]["clicks"]


def by_page(
    workspace,
    site_id,
    periods: list[Period],
    without: Callable[[frozenset[str]], frozenset[date]] | None = None,
) -> list[History]:
    """Every page Google showed, in periods that follow on from each other. One known by several
    addresses has the figures of them all, under the address with the most clicks. `without` says
    which days to leave out of a page, by its addresses."""
    if not periods:
        return []
    ordered = sorted(periods)
    starts = Value([start for start, _end in ordered], output_field=ArrayField(DateField()))
    step = Func(F("day"), starts, function="width_bucket", output_field=IntegerField())
    at = [ordered.index(period) for period in periods]
    return _by_page(workspace, site_id, (ordered[0][0], ordered[-1][1]), step, at, without)


def by_weekday(
    workspace, site_id, span: Period, without: Callable[[frozenset[str]], frozenset[date]] | None = None
) -> list[History]:
    """The same for each day of the week, from Monday."""
    return _by_page(workspace, site_id, span, ExtractIsoWeekDay("day"), list(range(7)), without)


def _by_page(
    workspace,
    site_id,
    span: Period,
    step: Any,
    at: list[int],
    without: Callable[[frozenset[str]], frozenset[date]] | None,
) -> list[History]:
    """`step` numbers the group each day is in, from 1. `at` has the groups to give, counted from 0."""
    found = _of_pages(workspace, site_id, [span]).annotate(step=step)
    page_of = dict(PageUrl.objects.in_workspace(workspace).values_list("key", "page_id"))
    sums: dict[UUID | str, dict[int, dict]] = defaultdict(lambda: defaultdict(dict))
    spelled: dict[UUID | str, dict[str, tuple[int, int]]] = defaultdict(dict)

    named: dict[int, tuple[str, str]] = {}

    def read(rows: QuerySet) -> Iterator[tuple[UUID | str, str, int, dict]]:
        # Not with `iterator`: Postgres plans a cursor to start soon, and to read it all then takes minutes.
        # Added up by the address's id and named afterwards, as its text is slow to sort a million rows by.
        by_id = list(query.summed(rows, [span], "address_id", "step"))
        new = {row["address_id"] for row in by_id} - named.keys()
        known = SearchAddress.objects.in_workspace(workspace).filter(id__in=new)
        named.update({id_: (key, address) for id_, key, address in known.values_list("id", "key", "address")})
        for row in by_id:
            (key, address), step = named[row.pop("address_id")], row.pop("step")
            yield page_of.get(key) or key or address, address, step - 1, row

    for own, address, step, row in read(found):
        add(sums[own][step], row)
        clicks, shown = spelled[own].get(address, (0, 0))
        spelled[own][address] = clicks + row["clicks_0"], shown + row["impressions_0"]
    if without:
        # Only those days are read again, and most pages have none or the same ones.
        gone: dict[frozenset[date], set[UUID | str]] = defaultdict(set)
        for own, by in spelled.items():
            if days := without(frozenset(by)):
                gone[days].add(own)
        for days, those in gone.items():
            for own, _address, step, row in read(found.filter(day__in=days)):
                if own in those:
                    add(sums[own][step], row, -1)
    off = set(Page.objects.in_workspace(workspace).filter(excluded=True).values_list("id", flat=True))
    return [
        History(
            max(spelled[own], key=lambda a: (*spelled[own][a], a)),
            own if isinstance(own, UUID) else None,
            [query.answers(defaultdict(lambda: None, steps.get(n, {})), [span]) for n in at],
            frozenset(spelled[own]),
        )
        for own, steps in sums.items()
        if own not in off
    ]


def add(have: dict, row: dict, by: int = 1) -> None:
    for name, value in row.items():
        if value is not None:
            have[name] = have.get(name, 0) + by * value
