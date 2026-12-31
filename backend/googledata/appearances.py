"""Which searches a site appears for in one period and not in another, and when it last did. See
docs/decisions/0153."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

from django.contrib.postgres.aggregates import ArrayAgg
from django.core.exceptions import EmptyResultSet
from django.db import connection
from django.db.models import Max, Q, QuerySet

from sites.models import PageUrl, SiteScope

from . import history, keywords, query
from .figures import Counted
from .models import SearchDay, SearchPart, SearchQuery, Source
from .properties import of_site
from .sitepages import Period, _of_pages

Said = dict[str, dict]


def changed(workspace, site_id, now: Period, before: Period, least: int) -> tuple[Said, Said]:
    """The figures of each search shown at least `least` times in one of the periods and never in the
    other: those that are new, then those that are lost."""
    new, lost = {}, {}
    for text, said in searches(workspace, site_id, now, before, changed=least).items():
        was = said["previous"]
        shown, shown_before = said["impressions"], was["impressions"]
        if (shown and shown_before) or max(shown, shown_before) < least:
            continue
        if shown:
            new[text] = said
        else:
            lost[text] = was
    return new, lost


def searches(
    workspace, site_id, now: Period, before: Period, changed: int = 0, over: Period | None = None
) -> Said:
    """The figures of every search in either period, but for those with an operator: they are people
    looking for the site itself. With `changed`, others than those shown that many times in only one of the
    periods can be left out, which is quicker.

    How they are counted depends on what is held for the dates asked about. With `over`, it is decided for
    all of those, so that it comes to the same as anything else counted over them."""
    if over:
        asked = query.Question(source=Source.WEB, start=over[0], end=over[1], by=["query"])
        either = Q(day__gte=now[0], day__lte=now[1]) | Q(day__gte=before[0], day__lte=before[1])
        rows = query.rows_of(workspace, site_id, asked).filter(either)
    else:
        asked = query.Question(source=Source.WEB, start=now[0], end=now[1], compare=before, by=["query"])
        rows = query.rows_of(workspace, site_id, asked)
    # A search is stored once for each property, so it is only told which it is once they are added up.
    sums_of = query.summed(rows, [now, before], "query_id")
    if changed:
        properties = of_site(workspace, site_id)
        # Of what several properties have of one, one of them has at least its share.
        enough = max(1, math.ceil(changed / len(properties)))
        only_one = Q(impressions_0=0) | Q(impressions_1=0)
        often = Q(impressions_0__gte=enough) | Q(impressions_1__gte=enough)
        sums_of = sums_of.filter(only_one).filter(often)
        if len(properties) > 1:
            likely = sums_of.values_list("query_id", flat=True)
            texts = SearchQuery.objects.in_workspace(workspace).filter(id__in=list(likely))
            same = SearchQuery.objects.in_workspace(workspace).filter(
                property__in=properties, query__in=list(texts.values_list("query", flat=True))
            )
            # All that any of them has of those, as another can have shown it in both.
            rows = rows.filter(query_id__in=list(same.values_list("id", flat=True)))
            sums_of = query.summed(rows, [now, before], "query_id")
    grouped = {row.pop("query_id"): row for row in sums_of}
    texts = SearchQuery.objects.in_workspace(workspace).filter(id__in=list(grouped))
    sums: dict[str, dict] = defaultdict(dict)
    for query_id, text in texts.values_list("id", "query"):
        history.add(sums[text], grouped[query_id])
    found = {}
    for text, row in sums.items():
        if keywords.has_operators(text):
            continue
        said = found[text] = query.answers(defaultdict(lambda: None, row), [now, before])
        for n, figures in enumerate((said, said["previous"])):
            placed = row.get(f"placed_{n}")
            # Before it is rounded, for telling which group it is in.
            figures["average"] = row[f"weighted_{n}"] / placed if placed else None
    return found


@dataclass(frozen=True)
class Shown:
    """The days something was shown on in one period."""

    days: frozenset[date]

    @property
    def first(self) -> date:
        return min(self.days)

    @property
    def last(self) -> date:
        return max(self.days)

    def wait(self, gone: Collection[date]) -> int:
        """The most days from one to the next, without those that haven't come in, as it may have been shown
        on them. Something shown on workdays waits over every weekend, so the average would be too few."""
        return max(
            ((b - a).days - sum(a < day < b for day in gone) for a, b in pairwise(sorted(self.days))),
            default=1,
        )


def shown_in(workspace, site_id, period: Period, searches: Collection[str]) -> dict[str, Shown]:
    """When each search was shown in a period."""
    asked = query.Question(source=Source.WEB, start=period[0], end=period[1], by=["query"])
    ids = SearchQuery.objects.in_workspace(workspace).filter(
        property__in=of_site(workspace, site_id), query__in=list(searches)
    )
    texts = dict(ids.values_list("id", "query"))
    rows = query.rows_of(workspace, site_id, asked).filter(query_id__in=list(texts))
    return _shown(rows, "query_id", lambda query_id: texts[query_id])


def pages_shown_in(workspace, site_id, period: Period, addresses: Collection[str]) -> dict[str, Shown]:
    """The same for each address."""
    rows = _of_pages(workspace, site_id, [period]).filter(address__address__in=list(addresses))
    return _shown(rows, "address__address", lambda address: address)


def _shown(rows: QuerySet, by: str, name: Callable[[Any], str]) -> dict[str, Shown]:
    found: dict[str, set[date]] = defaultdict(set)
    days = rows.filter(impressions__gt=0).order_by().values_list(by)
    for own, on in days.annotate(on=ArrayAgg("day", distinct=True)):
        found[name(own)].update(on)
    return {named: Shown(frozenset(on)) for named, on in found.items()}


# Searches are numbered, as adding up by their text takes several times as long.
_IN_BANDS = """
SELECT step, {counts} FROM (
  SELECT width_bucket(r.day, %s::date[]) AS step, {search} AS search, SUM(r.impressions) AS shown,
         SUM(r.position * r.impressions) FILTER (WHERE r.position IS NOT NULL)
           / NULLIF(SUM(r.impressions) FILTER (WHERE r.position IS NOT NULL), 0) AS position
  FROM ({rows}) AS r(query_id, day, impressions, position) {join}
  WHERE r.query_id <> ALL(%s::bigint[])
  GROUP BY 1, 2
) AS each_search WHERE shown >= %s AND shown > 0 GROUP BY step
"""
# One number for a search that several properties have.
_ONE = """
JOIN (SELECT id, MIN(id) OVER (PARTITION BY query) AS one FROM googledata_searchquery
      WHERE workspace_id = %s AND property_id = ANY(%s::uuid[])) AS q ON q.id = r.query_id
"""


# Changes with how they are counted, so that what was kept before is counted again.
COUNTING = 2


@dataclass(frozen=True)
class Bands:
    """How many searches had an average position in each band, in one period."""

    period: Period
    counts: list[int]
    # What they were counted from. The same counts come of the same mark.
    mark: str
    # Whether they were counted now, and weren't among those kept.
    fresh: bool = False


def in_bands(
    workspace,
    site_id,
    periods: list[Period],
    bands: list[tuple[float, float]],
    least: int,
    over: Period,
    kept: Mapping[str, list[int]],
) -> list[Bands]:
    """For some periods that follow on from each other. Each search was shown at least `least` times in
    that period. How they are counted is decided `over` more dates, as in `searches`. Counting takes
    seconds on a large site, so `kept` has earlier counts by their mark."""
    ordered = sorted(periods)
    asked = query.Question(source=Source.WEB, start=over[0], end=over[1], by=["query"])
    found = query.figures_of(workspace, site_id, asked)
    marks = _marks(workspace, site_id, ordered, [COUNTING, found.counted, found.property_id, bands, least])
    new = [period for period in ordered if marks[period] not in kept]
    counts = _count(workspace, site_id, found.rows, new, bands, least) if new else {}
    return [
        Bands(p, counts[p], marks[p], True) if p in counts else Bands(p, kept[marks[p]], marks[p])
        for p in periods
    ]


def only_by_page(workspace, site_id, over: Period) -> bool:
    """Whether `searches` over these dates counts a search once for each of the pages shown for it."""
    asked = query.Question(source=Source.WEB, start=over[0], end=over[1], by=["query"])
    return query.figures_of(workspace, site_id, asked).counted != Counted.PROPERTY


def _edge(edge: float) -> float:
    # A position is given to two places, so one just under an edge is rounded up to it.
    return edge - 0.005


def band_of(average: float, bands: Mapping[str, tuple[float, float]]) -> str:
    """The band an average that isn't rounded is in, as `in_bands` counts it."""
    return next(name for name, (low, high) in bands.items() if _edge(low) <= average < _edge(high))


def _marks(workspace, site_id, periods: list[Period], how: list) -> dict[Period, str]:
    """One for each period, that changes whenever an import changes any of its days, and with what is part
    of the site."""
    properties = of_site(workspace, site_id)
    scopes = SiteScope.objects.in_workspace(workspace).filter(site_id=site_id)
    of = [how, sorted(scopes.values_list("host", "path", "kind")), [(p.id, p.site_url) for p in properties]]
    held = Q(property__in=properties, day__gte=periods[0][0], day__lte=periods[-1][1])
    days: dict[date, list] = defaultdict(list)
    parts = SearchPart.objects.in_workspace(workspace).filter(held, source=Source.WEB)
    for day, *said in parts.values_list("day", "property_id", "kind", "imported", "capped", "short"):
        days[day].append(said)
    older = SearchDay.objects.in_workspace(workspace).filter(held)
    for day, *said in older.values_list("day", "property_id", "by_page", "imported", "capped", "short"):
        days[day].append(said)
    marks = {}
    for start, end in periods:
        own = [(day, sorted(map(str, days[day]))) for day in sorted(days) if start <= day <= end]
        marks[start, end] = hashlib.sha256(
            json.dumps([start, end, of, own], default=str).encode()
        ).hexdigest()
    return marks


def _count(
    workspace, site_id, rows: QuerySet, periods: list[Period], bands: list[tuple[float, float]], least: int
) -> dict[Period, list[int]]:
    none = {period: [0] * len(bands) for period in periods}
    within = Q(pk__in=[])
    for start, end in periods:
        within |= Q(day__gte=start, day__lte=end)
    # One run of days is the usual case, and is much quicker to read than many.
    if all(b[0] - a[1] == timedelta(days=1) for a, b in pairwise(periods)):
        within = Q(day__gte=periods[0][0], day__lte=periods[-1][1])
    rows = rows.filter(within).order_by()
    try:
        sql, params = rows.values_list("query_id", "day", "impressions", "position").query.sql_with_params()
    except EmptyResultSet:
        # Nothing is part of the site, so there is nothing to ask for.
        return none
    properties = [p.id for p in of_site(workspace, site_id)]
    several = len(properties) > 1
    stored = SearchQuery.objects.in_workspace(workspace).filter(property__in=properties)
    marked = Q()
    for mark in (":", '"', "{", "}"):
        marked |= Q(query__contains=mark)
    named = stored.filter(marked).values_list("id", "query")
    operators = [query_id for query_id, text in named if keywords.has_operators(text)]
    counts = ", ".join("COUNT(*) FILTER (WHERE position >= %s AND position < %s)" for _ in bands)
    text = _IN_BANDS.format(
        counts=counts, rows=sql, search="q.one" if several else "r.query_id", join=_ONE if several else ""
    )
    given: list[Any] = [_edge(edge) for band in bands for edge in band]
    given += [[start for start, _end in periods], *params]
    given += [workspace.id, properties] if several else []
    with connection.cursor() as cursor:
        cursor.execute(text, [*given, operators, max(least, 1)])
        return none | {periods[step - 1]: list(counted) for step, *counted in cursor.fetchall()}


def seen(workspace, site_id, held: Period, before: date, searches: Collection[str]) -> dict[str, tuple]:
    """The last day each search was shown before a day, and the last of all."""
    asked = query.Question(source=Source.WEB, start=held[0], end=held[1], by=["query"])
    ids = SearchQuery.objects.in_workspace(workspace).filter(
        property__in=of_site(workspace, site_id), query__in=list(searches)
    )
    texts = dict(ids.values_list("id", "query"))
    rows = query.rows_of(workspace, site_id, asked).filter(query_id__in=list(texts))
    return _latest(rows, "query_id", before, lambda query_id: texts[query_id])


def pages_seen(
    workspace, site_id, held: Period, before: date, pages: Collection[history.History]
) -> dict[str, tuple]:
    """The same for pages, by their address. Each goes by every address it was ever shown under."""
    shown = {address: page for page in pages for address in page.addresses}
    known = {page.page: page for page in pages if page.page}
    rows = _of_pages(workspace, site_id, [held])
    keys = dict(
        rows.filter(address__address__in=list(shown))
        .order_by()
        .values_list("address__address", "address__key")
        .distinct()
    )
    of = {key: shown[address].address for address, key in keys.items() if key}
    urls = PageUrl.objects.in_workspace(workspace).filter(page__in=list(known))
    of |= {key: known[page_id].address for key, page_id in urls.values_list("key", "page_id")}
    found = _latest(rows.filter(address__key__in=list(of)), "address__key", before, lambda key: of[key])
    # One that couldn't be read as an address of the site has no key.
    odd = [address for address in shown if not keys.get(address)]
    if odd:
        found |= _latest(
            rows.filter(address__address__in=odd),
            "address__address",
            before,
            lambda address: shown[address].address,
        )
    return found


def _latest(rows, by: str, before: date, name) -> dict[str, tuple[date | None, date | None]]:
    found: dict[str, tuple[date | None, date | None]] = {}
    days = (
        rows.filter(impressions__gt=0)
        .order_by()
        .values(by)
        .annotate(was=Max("day", filter=Q(day__lt=before)), last=Max("day"))
    )
    for row in days:
        was, last = found.get(name(row[by]), (None, None))
        found[name(row[by])] = _later(was, row["was"]), _later(last, row["last"])
    return found


def _later(one: date | None, other: date | None) -> date | None:
    return max((day for day in (one, other) if day), default=None)
