"""Searches that Google shows several of a site's pages for, and which of them it puts first. See
docs/decisions/0152."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from django.db import connection
from django.db.models import QuerySet

from sites.models import PageUrl

from . import keywords, query
from .models import SearchAddress, SearchQuery, Source
from .properties import of_site
from .sitepages import Period

# The page shown most that day is first, then the one placed higher. Searches and pages are numbered before,
# as adding up by their text takes several times as long.
_LEADERS = """
WITH pages AS (
  SELECT q.n AS query, r.day, a.n AS page, SUM(r.impressions) AS shown, SUM(r.clicks) AS clicks,
         SUM(r.position * r.impressions) / NULLIF(SUM(r.impressions), 0) AS position
  FROM ({rows}) AS r(query_id, address_id, day, impressions, clicks, position)
  JOIN unnest(%s::bigint[], %s::int[]) AS q(id, n) ON q.id = r.query_id
  JOIN unnest(%s::bigint[], %s::int[]) AS a(id, n) ON a.id = r.address_id
  GROUP BY 1, 2, 3
), first AS (
  SELECT DISTINCT ON (query, day) query, day, page, shown FROM pages
  ORDER BY query, day, shown DESC, position, clicks DESC, page
)
"""


@dataclass
class Shown:
    """One of the pages shown for a search."""

    page: str
    address: str
    # As `query` gives them.
    figures: dict[str, Any]
    # The days it was first on.
    led: int = 0


@dataclass
class Shared:
    query: str
    # Most days first of all, then most impressions.
    pages: list[Shown]
    # What each country saw: page to impressions.
    countries: dict[str, dict[str, int]]
    # Days one of them was first of all the site's pages.
    days: int = 0
    # Impressions of every page shown for it, and those of the pages that weren't first that day.
    all_shown: int = 0
    behind: int = 0
    # The figures of the search itself, counting the site once however many pages were shown. None when the
    # site only has them by page.
    own: dict[str, Any] | None = None

    @property
    def shown(self) -> int:
        """Impressions, counted once for each page."""
        return sum(p.figures["impressions"] for p in self.pages)


@dataclass
class Turns:
    """Which page was first on each day. None on a day without any."""

    start: date
    pages: list[str]
    led: list[int | None] = field(default_factory=list)


@dataclass
class _Numbered:
    """What the row numbers in the figures stand for."""

    # A search is stored once for each property.
    queries: dict[int, str]
    # One of the site's own pages, or the address of what isn't one.
    pages: dict[int, str]


def find(workspace, site_id, period: Period, least: int, share: float) -> list[Shared]:
    """Searches shown at least `least` times, where two or more pages each have `share` % of the
    impressions."""
    rows = _rows(workspace, site_id, period)
    # Only what could qualify is read. A page with several addresses can have them split, so each
    # is let in with less and the sum decides.
    enough = max(1, least * share / 100 / 2)
    named = query.summed(rows, [period], "query_id", "address_id").filter(impressions_0__gte=enough)
    pairs = list(named.values_list("query_id", "address_id"))
    texts = _texts(workspace, {query_id for query_id, _address in pairs})
    shown_by: dict[str, set[int]] = defaultdict(set)
    for query_id, address_id in pairs:
        shown_by[texts[query_id]].add(address_id)
    several = {text for text, by in shown_by.items() if len(by) > 1 and not keywords.has_operators(text)}
    ids = {query_id: text for query_id, text in texts.items() if text in several}
    if not ids:
        return []
    # A property that has too little of a search to be let in above still adds to it.
    ids |= _others(workspace, site_id, several)
    rows = rows.filter(query_id__in=list(ids))
    found, pages = _by_page(workspace, rows, period, ids)
    shared = []
    for one in found.values():
        total = one.shown
        real = [p for p in one.pages if p.figures["impressions"] * 100 >= total * share]
        if total >= least and len(real) > 1:
            one.pages, one.all_shown = real, total
            shared.append(one)
    listed = {one.query for one in shared}
    ids = {query_id: text for query_id, text in ids.items() if text in listed}
    _add_led(rows, shared, _Numbered(ids, pages))
    _add_own(workspace, site_id, period, ids, shared)
    return shared


def turns(workspace, site_id, period: Period, shared: Collection[Shared]) -> dict[str, Turns]:
    """Day by day, for a few of them: a long time of many is too much to read."""
    ids = _others(workspace, site_id, {one.query for one in shared})
    if not ids:
        return {}
    rows = _rows(workspace, site_id, period).filter(query_id__in=list(ids))
    known = _Numbered(
        ids, _pages_of(workspace, rows.order_by().values_list("address_id", flat=True).distinct())
    )
    count = (period[1] - period[0]).days + 1
    said = {s.query: Turns(period[0], [p.page for p in s.pages], [None] * count) for s in shared}
    for text, day, page in _leaders(rows, known, "query, day, page"):
        one = said[text]
        # One with too little to be listed can still be first on a day.
        if page in one.pages:
            one.led[(day - period[0]).days] = one.pages.index(page)
    return said


def _rows(workspace, site_id, period: Period) -> QuerySet:
    return query.rows_of(workspace, site_id, _question(period, "query", "page"))


def _question(period: Period, *by: str) -> query.Question:
    return query.Question(source=Source.WEB, start=period[0], end=period[1], by=list(by))


def _texts(workspace, ids: Collection[int]) -> dict[int, str]:
    return dict(
        SearchQuery.objects.in_workspace(workspace).filter(id__in=list(ids)).values_list("id", "query")
    )


def _others(workspace, site_id, texts: Collection[str]) -> dict[int, str]:
    """Every number each of these searches has."""
    stored = SearchQuery.objects.in_workspace(workspace).filter(property__in=of_site(workspace, site_id))
    return dict(stored.filter(query__in=list(texts)).values_list("id", "query"))


def _pages_of(workspace, ids) -> dict[int, str]:
    """An address that can't be a page's has no key."""
    known = SearchAddress.objects.in_workspace(workspace).filter(id__in=list(ids))
    keys = {i: (key, address) for i, key, address in known.values_list("id", "key", "address")}
    urls = PageUrl.objects.in_workspace(workspace).filter(
        key__in={key for key, _address in keys.values() if key}
    )
    page_of = {key: str(page) for key, page in urls.values_list("key", "page_id")}
    return {i: page_of.get(key) or key or address for i, (key, address) in keys.items()}


def _by_page(
    workspace, rows: QuerySet, period: Period, ids: dict[int, str]
) -> tuple[dict[str, Shared], dict[int, str]]:
    grouped = list(query.summed(rows, [period], "query_id", "address_id", "country"))
    addresses = {row["address_id"] for row in grouped}
    pages = _pages_of(workspace, addresses)
    written = SearchAddress.objects.in_workspace(workspace).in_bulk(list(addresses))
    sums: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(dict))
    spelled: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    countries: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(dict))
    for row in grouped:
        text, address_id, country = ids[row.pop("query_id")], row.pop("address_id"), row.pop("country")
        page = pages[address_id]
        have = sums[text][page]
        for name, value in row.items():
            if value is not None:
                have[name] = have.get(name, 0) + value
        spelled[page][written[address_id].address] += row["impressions_0"]
        there = countries[text][country]
        there[page] = there.get(page, 0) + row["impressions_0"]
    address = {page: max(of, key=lambda a: (of[a], a)) for page, of in spelled.items()}
    nothing = defaultdict(lambda: None)
    found = {
        text: Shared(
            text,
            [Shown(p, address[p], query.answers(nothing | have, [period])) for p, have in by.items()],
            countries[text],
        )
        for text, by in sums.items()
    }
    return found, pages


def _leaders(rows: QuerySet, known: _Numbered, wanted: str, then: str = "") -> Iterator[tuple]:
    """`wanted` of each search and day, with the search and page as they are named in `known`."""
    texts, pages = list(dict.fromkeys(known.queries.values())), sorted(set(known.pages.values()))
    text_at = {text: n for n, text in enumerate(texts)}
    page_at = {page: n for n, page in enumerate(pages)}
    fields = ("query_id", "address_id", "day", "impressions", "clicks", "position")
    sql, params = rows.order_by().values_list(*fields).query.sql_with_params()
    numbers = [
        list(known.queries),
        [text_at[text] for text in known.queries.values()],
        list(known.pages),
        [page_at[page] for page in known.pages.values()],
    ]
    with connection.cursor() as cursor:
        cursor.execute(f"{_LEADERS.format(rows=sql)} SELECT {wanted} FROM first {then}", [*params, *numbers])
        for text, *middle, page in cursor.fetchall():
            yield texts[text], *middle, pages[page]


def _add_led(rows: QuerySet, shared: list[Shared], known: _Numbered) -> None:
    led: dict[str, dict[str, int]] = defaultdict(dict)
    first: dict[str, int] = defaultdict(int)
    wanted = "query, COUNT(*), SUM(shown), page"
    for text, days, shown, page in _leaders(rows, known, wanted, "GROUP BY query, page"):
        led[text][page] = days
        first[text] += shown
    for one in shared:
        for page in one.pages:
            page.led = led[one.query].get(page.page, 0)
        one.days = sum(page.led for page in one.pages)
        one.behind = one.all_shown - first[one.query]
        one.pages.sort(key=lambda p: (-p.led, -p.figures["impressions"], p.address))


def _add_own(workspace, site_id, period: Period, ids: dict[int, str], shared: list[Shared]) -> None:
    rows = query.rows_of(workspace, site_id, _question(period, "query"))
    if any(f.name == "address" for f in rows.model._meta.get_fields()):
        return
    # Counted by one property, which has a single number for each search.
    summed = query.summed(rows.filter(query_id__in=list(ids)), [period], "query_id")
    found = {ids[row.pop("query_id")]: query.answers(row, [period]) for row in summed}
    for one in shared:
        one.own = found.get(one.query)
