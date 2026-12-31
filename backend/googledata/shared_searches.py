"""Searches that Google shows several of a site's pages for, and which of them it puts first. See
docs/decisions/0152."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from django.core.exceptions import EmptyResultSet
from django.db import connection
from django.db.models import QuerySet

from sites.models import PageUrl

from . import history, keywords, query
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
  SELECT DISTINCT ON (query, day) query, day, page FROM pages
  ORDER BY query, day, shown DESC, position, clicks DESC, page
)
"""

_LIKELY = """
SELECT query_id FROM (
  SELECT query_id, address_id, SUM(impressions) AS shown FROM ({rows}) AS r(query_id, address_id, impressions)
  GROUP BY 1, 2
) AS each_address
GROUP BY query_id HAVING SUM(shown) >= %s AND MAX(shown) * 100 <= SUM(shown) * %s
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
    # Those with a real share. Most days first of all, then most impressions.
    pages: list[Shown]
    # What each country saw: page to impressions, of every page.
    countries: dict[str, dict[str, int]]
    # The figures of every page shown for it added up, so an impression counts once for each page.
    by_page: dict[str, Any]
    # Days it was shown, without those missing for one of its pages.
    days: int = 0
    # The most of them that any page was first on, with a real share or not.
    most: int = 0
    # Those missing. The other pages would only have led by default.
    gone: frozenset[date] = frozenset()
    # The figures of the search itself, counting the site once however many pages were shown. None when the
    # site only has them by page.
    own: dict[str, Any] | None = None


@dataclass
class Found:
    shared: list[Shared]
    # Whether the site only has figures by page.
    only_by_page: bool


@dataclass
class Turns:
    """Which page was first on each day: a number into `pages`, or one past the last for a page that isn't
    among them. None on a day without any, or that is missing for one of them."""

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


def find(workspace, site_id, period: Period, least: int, share: float) -> Found:
    """Searches shown at least `least` times, where two or more pages each have `share` % of the
    impressions."""
    rows = _rows(workspace, site_id, period)
    ids = _likely(workspace, site_id, rows, least, share)
    if not ids:
        return Found([], False)
    rows = rows.filter(query_id__in=list(ids))
    found, pages, addresses = _by_page(workspace, rows, period, ids)
    gaps = history.gaps(workspace, site_id, [period])
    shared = []
    for one in found.values():
        total = one.by_page["impressions"]
        real = [p for p in one.pages if p.figures["impressions"] * 100 >= total * share]
        if total >= least and len(real) > 1:
            one.pages = real
            one.gone = gaps.of(address for page in real for address in addresses[page.page])
            shared.append(one)
    listed = {one.query for one in shared}
    ids = {query_id: text for query_id, text in ids.items() if text in listed}
    _add_led(rows, shared, _Numbered(ids, pages))
    only_by_page = not _add_own(workspace, site_id, period, ids, shared)
    # The site's own count is lower, and is the one shown.
    return Found([s for s in shared if s.own is None or s.own["impressions"] >= least], only_by_page)


def _likely(workspace, site_id, rows: QuerySet, least: int, share: float) -> dict[int, str]:
    """Those shown often enough, without what a quick look rules out. What each page had can't be told
    yet, as it can have any number of addresses."""
    properties = len(of_site(workspace, site_id))
    # A search is stored once for each property, so the one with the most of it has at least this. And with
    # only one, an address with nearly all of it leaves too little for a second page.
    most = 100 - share if properties == 1 else 100
    try:
        sql, params = (
            rows.order_by().values_list("query_id", "address_id", "impressions").query.sql_with_params()
        )
    except EmptyResultSet:
        # Nothing is part of the site, so there is nothing to ask for.
        return {}
    with connection.cursor() as cursor:
        cursor.execute(_LIKELY.format(rows=sql), [*params, max(1, least / properties), most])
        texts = _texts(workspace, [query_id for (query_id,) in cursor.fetchall()])
    wanted = {text for text in texts.values() if not keywords.has_operators(text)}
    if properties == 1:
        return {query_id: text for query_id, text in texts.items() if text in wanted}
    return _others(workspace, site_id, wanted)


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
    gone = {one.query: one.gone for one in shared}
    for text, day, page in _leaders(rows, known, "query, day, page"):
        one = said[text]
        if day not in gone[text]:
            place = one.pages.index(page) if page in one.pages else len(one.pages)
            one.led[(day - period[0]).days] = place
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
) -> tuple[dict[str, Shared], dict[int, str], dict[str, set[str]]]:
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

    def answered(have: dict) -> dict[str, Any]:
        return query.answers(defaultdict(lambda: None, have), [period])

    found = {}
    for text, by in sums.items():
        whole: dict[str, float] = {}
        for have in by.values():
            for name, value in have.items():
                whole[name] = whole.get(name, 0) + value
        shown = [Shown(p, address[p], answered(have)) for p, have in by.items()]
        found[text] = Shared(text, shown, countries[text], answered(whole))
    return found, pages, {page: set(of) for page, of in spelled.items()}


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
    led: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    def count(rows: QuerySet, by: int, texts: Collection[str] | None = None) -> None:
        for text, days, page in _leaders(rows, known, "query, COUNT(*), page", "GROUP BY query, page"):
            if texts is None or text in texts:
                led[text][page] += by * days

    count(rows, 1)
    # Only the missing days are read again, and most searches have none or the same ones.
    missing: dict[frozenset[date], set[str]] = defaultdict(set)
    for one in shared:
        if one.gone:
            missing[one.gone].add(one.query)
    for days, texts in missing.items():
        count(rows.filter(day__in=days), -1, texts)
    for one in shared:
        for page in one.pages:
            page.led = led[one.query][page.page]
        one.days = sum(led[one.query].values())
        one.most = max(led[one.query].values(), default=0)
        one.pages.sort(key=lambda p: (-p.led, -p.figures["impressions"], p.address))


def _add_own(workspace, site_id, period: Period, ids: dict[int, str], shared: list[Shared]) -> bool:
    """Whether it has any."""
    rows = query.rows_of(workspace, site_id, _question(period, "query"))
    if any(f.name == "address" for f in rows.model._meta.get_fields()):
        return False
    # Counted by one property, which has a single number for each search.
    summed = query.summed(rows.filter(query_id__in=list(ids)), [period], "query_id")
    found = {ids[row.pop("query_id")]: query.answers(row, [period]) for row in summed}
    for one in shared:
        one.own = found.get(one.query)
    return True
