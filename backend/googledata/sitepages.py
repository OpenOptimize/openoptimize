"""A site's pages with their Search Console figures, for the Pages screen. See
docs/decisions/0110.

`figures.py` decides what counts for a site and `query.py` what an answer leaves out. This joins
that to the site's pages, then searches, filters, sorts and pages the whole list.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import permutations
from typing import Any
from uuid import UUID

from django.db import connection
from django.db.models import QuerySet

from sites.models import Page, PageScore, PageUrl, Site, SitePage, SiteScope

from . import figures, keywords, query, upkeep
from .models import Kind, Property, SearchAddress, Source
from .properties import BUSY, covers, of_site

Period = tuple[date, date]
# The last is as long as Google itself keeps figures: 16 months.
MONTH = 28
LENGTHS = (7, MONTH, 91, 182, 365, 487)
# A line of more points than this can't be read, so it is drawn by the week.
POINTS_MAX = 100
SEARCHES_SHOWN = 100
# Google's reports name no queries for these (docs/decisions/0113).
UNNAMED = frozenset(s for s in Source if s.endswith("-ai")) | {
    Source.MULTIMODAL,
    Source.DISCOVER,
    Source.GOOGLE_NEWS,
}
FIGURES = ("clicks", "impressions", "ctr", "position", "queries")
CHANGES = ("clicks_change", "impressions_change", "position_change")
TEXTS = ("title", "address", "keyword")


# --- dates --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Dates:
    """The dates asked for, or the nearest the figures can answer, and what else they could."""

    # One of `spans`, or two days as `given_days` reads them.
    range: str
    # `previous`, `last_year`, `none`, two days, or empty with nothing to compare with.
    compare: str
    periods: list[Period]
    # The ones with a name that every day is held for.
    spans: dict[str, Period]
    # The first and last day there could be figures for.
    first: date
    last: date


def given_days(said: str, first: date, last: date) -> Period | None:
    """Two days written `2026-11-03_2026-11-30`, kept inside those held. None when that isn't what
    it says, or none of it is held."""
    try:
        start, end = (date.fromisoformat(day) for day in said.split("_"))
    except ValueError:
        return None
    start, end = max(start, first), min(end, last)
    return (start, end) if start <= end else None


def _spans(first: date, last: date) -> dict[str, Period]:
    month = last.replace(day=1)
    before = month - timedelta(days=1)
    found = {
        **{str(days): (last - timedelta(days=days - 1), last) for days in LENGTHS},
        "this_month": (month, last),
        "last_month": (before.replace(day=1), before),
        "this_year": (last.replace(month=1, day=1), last),
    }
    # The usual one is always there, however little is held.
    held = {name: span for name, span in found.items() if span[0] >= first or name == str(MONTH)}
    if (last - first).days + 1 > MONTH and (first, last) not in held.values():
        held["all"] = (first, last)
    return held


def dates(first: date, last: date, wanted: str, compare: str) -> Dates:
    """Only comparisons with every day held are made: one with half its days would look like a
    gain. Two days given for it are the person's own choice, and are kept to those held."""
    spans = _spans(first, last)
    own = given_days(wanted, first, last)
    chosen = wanted if wanted in spans else str(MONTH)
    start, end = own or spans[chosen]
    if own:
        chosen = "_".join(day.isoformat() for day in own)
    could = {"previous": timedelta(days=(end - start).days + 1), "last_year": query.YEAR}
    compares = [name for name, back in could.items() if start - back >= first]
    against = compare if compare in (*compares, "none") else next(iter(compares), "")
    periods = [(start, end)]
    if beside := given_days(compare, first, last):
        against = "_".join(day.isoformat() for day in beside)
        periods.append(beside)
    elif against in could:
        periods.append((start - could[against], end - could[against]))
    return Dates(chosen, against, periods, spans, first, last)


# --- what the figures leave out -----------------------------------------------------------


@dataclass(frozen=True)
class Standing:
    """How a site stands with Search Console."""

    # `connect` with no property, `importing` or `waiting` before there is any day, or `ready`.
    state: str
    importing: bool = False
    days_done: int = 0
    days_total: int = 0
    # What is keeping figures from coming in.
    problem: str = ""
    first: date | None = None
    last: date | None = None
    # The days between those that Google listed nothing for, or that never came in.
    empty: list[date] = field(default_factory=list)


def standing(workspace, site_id) -> Standing:
    properties = of_site(workspace, site_id)
    if not properties:
        return Standing("connect")
    busy = [p for p in properties if p.status in BUSY]
    days = figures.listed_days(workspace, properties, Source.WEB)
    said = upkeep.warnings(workspace, properties)
    return Standing(
        "ready" if days else "importing" if busy else "waiting",
        # Figures by device and the like come after every page has its own.
        importing=any(p.stage != "rest" for p in busy),
        days_done=sum(p.days_done for p in busy),
        days_total=sum(p.days_total for p in busy),
        problem=next((said[p.id] for p in properties if p.id in said), ""),
        first=min(days, default=None),
        last=max(days, default=None),
        empty=sorted(days_in([(min(days), max(days))]) - days) if days else [],
    )


def left_out(workspace, site_id, periods: list[Period], source: Source = Source.WEB) -> dict:
    """Which days are missing from figures by page, and whether any can be too low."""
    compare = periods[1] if len(periods) > 1 else None
    start, end = periods[0]
    asked = query.Question(source=source, start=start, end=end, compare=compare, by=["page"], limit=0)
    said = query.ask(workspace, site_id, asked)
    days = said["days"]
    return {
        "partial": said["partial"] or bool(days["cut_short"]),
        "cut_short": bool(days["cut_short"]),
        "missing": sorted({*days["missing"], *days["never_imported"], *days["unsure"]}),
        "reach": days["reach"],
    }


# --- the list -----------------------------------------------------------------------------


# What the list can be put in order of from Google Analytics.
VISITS = ("sessions", "key_events", "revenue")


@dataclass
class Row:
    id: UUID
    address: str
    title: str
    brief: UUID | None = None
    # As `query.answers` gives them. None without Search Console, or when none of the dates ever came
    # in: that is unknown, which is not 0.
    found: dict | None = None
    # The same of the dates they are compared with.
    before: dict | None = None
    queries: int = 0
    target: keywords.Target = keywords.Target()
    # How it did for its target keyword, on the dates shown.
    placed: keywords.Placed | None = None
    # Another page of the site has the same target keyword.
    shared: bool = False
    score: int | None = None
    measured: datetime | None = None
    # What it was scored for, and why the last try failed, if it did.
    scored_for: str = ""
    score_error: str = ""
    # Why it is worth working on, and the clicks that could bring (docs/decisions/0114).
    why: tuple[str, ...] = ()
    potential: int | None = None
    # Google Analytics' figures on the same dates, as `analytics.visits.ByPage` gives them.
    visits: dict | None = None

    @property
    def keyword_position(self) -> float | None:
        return self.placed.position if self.placed else None

    @property
    def score_old(self) -> bool:
        """Scored for a keyword that is no longer its target."""
        wanted = keywords.spelled(self.target.keyword)
        return self.score is not None and bool(wanted) and wanted != keywords.spelled(self.scored_for)

    def value(self, name: str) -> Any:
        if name == "title":
            return (self.title or self.address).casefold()
        if name == "address":
            return self.address.casefold()
        if name == "keyword":
            return self.target.keyword.casefold()
        if name == "keyword_position":
            return self.keyword_position
        if name == "why":
            return self.why
        if name == "potential":
            return self.potential
        if name == "score":
            return self.score
        if name == "score_state":
            return "none" if self.score is None else "old" if self.score_old else "current"
        if name == "step":
            return "continue" if self.brief else "optimise"
        if name in VISITS:
            now = self.visits and self.visits["now"]
            return now[name] if now else None
        if self.found is None:
            return None
        if name == "queries":
            return self.queries
        if name.endswith("_change"):
            return (self.found["change"] or {}).get(name.removesuffix("_change"))
        return self.found[name]


def everything(workspace, site_id, periods: list[Period] | None, last: date | None = None) -> list[Row]:
    """Every page of the site, with its figures when there are periods to give them for. `last` is
    the newest day held, which keywords are suggested from."""
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id).values("page_id")
    pages = Page.objects.in_workspace(workspace).filter(id__in=listed, excluded=False)
    rows = {
        id_: Row(id_, address, " ".join((title or h1).split()))
        for id_, address, title, h1 in pages.values_list("id", "address", "title", "h1")
    }
    of_brief: dict[UUID, str] = {}
    for page_id, (brief_id, keyword) in keywords.of_briefs(workspace, listed).items():
        if page_id in rows:
            rows[page_id].brief, of_brief[page_id] = brief_id, keyword
    site = Site.objects.in_workspace(workspace).get(id=site_id)
    asked = [(row.id, row.title, row.address) for row in rows.values()]
    targets = keywords.targets(workspace, site, asked, of_brief, last)
    used = Counter(keywords.spelled(t.keyword) for t in targets.values() if t.keyword)
    for row in rows.values():
        row.target = targets[row.id]
        row.shared = used[keywords.spelled(row.target.keyword)] > 1
    scores = PageScore.objects.in_workspace(workspace).filter(site_id=site_id)
    for page_id, *said in scores.values_list("page_id", "score", "measured", "keyword", "error"):
        if page_id in rows:
            row = rows[page_id]
            row.score, row.measured, row.scored_for, row.score_error = said
    if periods:
        found = figures_by_page(workspace, site_id, periods)
        counts = _queries(workspace, site_id, periods[0])
        wanted = {row.id: row.target.keyword for row in rows.values()}
        placed = keywords.placed(workspace, site_id, periods[0], wanted)
        _give(workspace, site_id, rows, found, periods, Source.WEB)
        for row in rows.values():
            row.queries = counts.get(row.id, 0)
            row.placed = placed.get(row.id)
    return list(rows.values())


def figures_by_page(
    workspace,
    site_id,
    periods: list[Period],
    source: Source = Source.WEB,
    only: Collection[UUID] | None = None,
    without: Collection[date] = (),
) -> dict[UUID, dict]:
    """By page. One known by several addresses has the figures of all of them. `without` leaves
    days out."""
    sums = _sums_by_page(workspace, site_id, periods, source, only, without)
    return {page_id: query.answers(have, periods) for page_id, have in sums.items()}


def each_period(
    workspace, site_id, periods: list[Period], without: Collection[date] = ()
) -> Iterator[tuple[UUID, list[dict]]]:
    """The same for any number of periods: each page's clicks and impressions in every one, in their order.
    A page at a time, as many periods of many pages are too much to hold twice."""
    sums = _sums_by_page(workspace, site_id, periods, Source.WEB, None, without, positions=False)
    while sums:
        page_id, have = sums.popitem()
        yield page_id, query.each(have, periods)


def _sums_by_page(
    workspace,
    site_id,
    periods: list[Period],
    source: Source,
    only: Collection[UUID] | None,
    without: Collection[date],
    positions: bool = True,
) -> dict[UUID, dict]:
    urls = PageUrl.objects.in_workspace(workspace)
    found = _of_pages(workspace, site_id, periods, source)
    if without:
        found = found.exclude(day__in=without)
    if only is not None:
        urls = urls.filter(page_id__in=only)
    page_of = dict(urls.values_list("key", "page_id"))
    if only is not None:
        found = found.filter(address__key__in=list(page_of))
    sums: dict[UUID, dict] = {}
    for row in query.summed(found, periods, "address__key", positions=positions).iterator():
        page_id = page_of.get(row.pop("address__key"))
        if page_id is None:
            continue
        have = sums.setdefault(page_id, defaultdict(lambda: None))
        for name, value in row.items():
            if value is not None:
                have[name] = (have[name] or 0) + value
    return sums


def daily(workspace, site_id, pages: Collection[UUID], period: Period) -> dict[date, dict]:
    """What the pages had together on each day they had anything."""
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id__in=pages)
    rows = _of_pages(workspace, site_id, [period]).filter(
        address__key__in=list(urls.values_list("key", flat=True))
    )
    return {row["day"]: query.answers(row, [period]) for row in query.summed(rows, [period], "day")}


def some(
    workspace, site_id, pages: Collection[UUID], periods: list[Period], last: date | None, source: Source
) -> dict[UUID, Row]:
    """Those of the pages the site has, with their figures from one kind of search."""
    rows = {row.id: row for row in everything(workspace, site_id, None, last) if row.id in pages}
    if not periods:
        return rows
    found = figures_by_page(workspace, site_id, periods, source, list(rows))
    _give(workspace, site_id, rows, found, periods, source)
    return rows


def _give(
    workspace, site_id, rows: dict[UUID, Row], found: dict[UUID, dict], periods: list[Period], source: Source
) -> None:
    """Each its figures, and 0 where the dates came in without it."""
    now, *then = _known(workspace, site_id, rows, periods, source)
    none = query.answers(defaultdict(lambda: None), periods)
    for row in rows.values():
        said = found.get(row.id, none)
        row.before = said["previous"] if then and row.id in then[0] else None
        row.found = {**said, "change": said["change"] if row.before else None} if row.id in now else None


def _holding(workspace, properties: list[Property], urls: QuerySet[PageUrl]) -> dict[UUID, set[UUID]]:
    """The properties that could have figures of each page. A site can use both `http` and `https`, and
    then the one Google has never given the page's address in says nothing of it."""
    twins: dict[UUID, UUID] = {}
    for one_, other in permutations(properties, 2):
        if "://" in one_.site_url and one_.site_url.partition("://")[2] == other.site_url.partition("://")[2]:
            twins[one_.id] = other.id
    given: dict[str, set[UUID]] = defaultdict(set)
    if twins:
        seen = SearchAddress.objects.in_workspace(workspace).filter(property__in=twins)
        seen = seen.filter(key__in=urls.values("key"))
        for key, property_id in seen.values_list("key", "property_id").iterator():
            given[key].add(property_id)
    found: dict[UUID, set[UUID]] = defaultdict(set)
    for page_id, key, host, path in urls.values_list("page_id", "key", "host", "path").iterator():
        ids = {p.id for p in properties if figures.could_hold(p.site_url, host, path)}
        has = given.get(key, set())
        found[page_id] |= {id_ for id_ in ids if id_ in has or twins.get(id_) not in has}
    return found


def _known(
    workspace, site_id, pages: Collection[UUID], periods: list[Period], source: Source
) -> list[set[UUID]]:
    """For each of the periods, the pages there is anything to say of. When one of the site's
    properties lacks one, that is so of the pages it alone could have. A page with figures from
    several is compared only when the same of them are known on both sides."""
    reach = left_out(workspace, site_id, periods, source)["reach"]
    found = [set(pages) if known else set() for known in reach.known]
    if reach.known_by is None:
        return found
    properties = of_site(workspace, site_id)
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id__in=pages)
    could = _holding(workspace, properties, urls)
    apart: dict[UUID, set[UUID]] = {}
    for page_id, ids in could.items():
        now, *then = (ids & known for known in reach.known_by)
        if ids and not now:
            found[0].discard(page_id)
        if ids and then and not (now and then[0]):
            found[1].discard(page_id)
        elif then and then[0] != now:
            apart[page_id] = then[0] ^ now
    if apart:
        # One that has nothing of the page, as `http` beside `https`, takes nothing from it.
        kept = urls.filter(page_id__in=apart).values_list("key", "page_id")
        page_of = dict(kept.iterator())
        rows = _of_pages(workspace, site_id, periods, source).filter(
            property__in=set().union(*apart.values())
        )
        for key, property_id in rows.order_by().values_list("address__key", "property_id").distinct():
            if property_id in apart.get(page_of.get(key), ()):
                found[1].discard(page_of[key])
    return found


def _of_pages(workspace, site_id, periods: list[Period], source: Source = Source.WEB) -> QuerySet:
    found = figures.kind_figures(workspace, site_id, source, None, Kind.PAGE_TOTAL, periods)
    assert found is not None
    return found.rows


def of_queries(workspace, site_id, period: Period, source: Source = Source.WEB) -> QuerySet:
    found = figures.kind_figures(workspace, site_id, source, None, Kind.QUERY, [period])
    assert found is not None
    return found.rows


def _queries(workspace, site_id, period: Period) -> dict[UUID, int]:
    """How many different searches showed each page. Counted by the database, as a search that
    showed two of a page's addresses is one, and a site can have millions."""
    rows = of_queries(workspace, site_id, period).order_by().values("address__key", "query_id").distinct()
    sql, params = rows.query.sql_with_params()
    urls = PageUrl._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT u.page_id, COUNT(DISTINCT q.query_id) FROM ({sql}) AS q(key, query_id) "
            f'JOIN "{urls}" u ON u.key = q.key AND u.workspace_id = %s GROUP BY u.page_id',
            [*params, getattr(workspace, "pk", workspace)],
        )
        return dict(cursor.fetchall())


def searched(rows: list[Row], search: str) -> list[Row]:
    words = search.casefold().split()
    return [row for row in rows if all(any(w in row.value(text) for text in TEXTS) for w in words)]


def shown_as(sort: str, titles: bool) -> str:
    """What the first column is in order of, by whether it shows titles or addresses."""
    return "address" if sort == "title" and not titles else sort


def ordered(rows: list[Row], sort: str, descending: bool) -> list[Row]:
    """Those with nothing to sort by come last either way, and ties are settled the same way
    each time, so a page is never on two pages of the list."""
    rows = sorted(rows, key=lambda row: (-(row.value("impressions") or 0), row.address))
    have = [row for row in rows if row.value(sort) not in (None, "")]
    have.sort(key=lambda row: row.value(sort), reverse=descending)
    return have + [row for row in rows if row.value(sort) in (None, "")]


# --- one page -----------------------------------------------------------------------------


@dataclass
class Point:
    start: date
    end: date
    # None when no day of it is held.
    now: dict | None
    before: dict | None = None
    before_start: date | None = None
    before_end: date | None = None
    # Some of its days are missing, or it is shorter than the others.
    part: bool = field(default=False)
    # The same of the one it is beside.
    part_before: bool = field(default=False)


def points(rows: QuerySet, periods: list[Period], held: set[date], *, daily: bool = False) -> list[Point]:
    """The figures over time, each beside the one it is compared with: by day, or by week when there
    are too many days to draw and `daily` isn't asked for."""

    def answer(sums: dict, period: Period) -> dict:
        said = query.answers(sums, [period])
        return {k: said[k] for k in query.METRICS}

    by_day = {row.pop("day"): row for row in query.summed(rows, [(date.min, date.max)], "day")}
    return from_days(by_day, answer, periods, held, daily=daily)


def from_days(
    by_day: dict[date, dict],
    answer: Callable[[dict, Period], dict],
    periods: list[Period],
    held: set[date],
    *,
    daily: bool = False,
) -> list[Point]:
    """`points` for figures that come by the day: `answer` says what the sums of some of them come to."""

    def of(start: date, end: date) -> tuple[dict | None, int]:
        days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        have = [d for d in days if d in held]
        if not have:
            return None, 0
        sums: dict = defaultdict(lambda: None)
        for d in have:
            for name, value in by_day.get(d, {}).items():
                if value is not None:
                    sums[name] = (sums[name] or 0) + value
        return answer(sums, (start, end)), len(have)

    return over_time(periods, of, daily=daily)


def over_time(
    periods: list[Period], of: Callable[[date, date], tuple[dict | None, int]], *, daily: bool = False
) -> list[Point]:
    """`points` for any figures: `of` gives those of a run of days, and how many of them are held."""
    (first, last), before = periods[0], periods[1] if len(periods) > 1 else None
    count = (last - first).days + 1
    step = 1 if daily or count <= POINTS_MAX else 7
    found: list[Point] = []
    end = last
    while end >= first:
        # Counted from the newest day, so the last week drawn is always a whole one.
        start = max(first, end - timedelta(days=step - 1))
        now, days = of(start, end)
        point = Point(start, end, now, part=now is not None and days < step)
        if before:
            # Beside the day as far into its own dates. Those can be fewer, so some have none, and a
            # week cut short by the end of them would look like a fall.
            back = first - before[0]
            if end - back <= before[1]:
                point.before_start, point.before_end = start - back, end - back
                point.before, days = of(point.before_start, point.before_end)
                point.part_before = point.before is not None and days < step
        found.append(point)
        end = start - timedelta(days=1)
    return found[::-1]


def even(periods: list[Period]) -> bool:
    """Compared with as many days, so that more clicks means the page or query gained."""
    return len({end - start for start, end in periods}) == 1 < len(periods)


def days_in(periods: list[Period]) -> set[date]:
    """Every day of them."""
    return {first + timedelta(days=n) for first, last in periods for n in range((last - first).days + 1)}


def queries_lack(workspace, site_id, page_id, periods: list[Period], source: Source) -> set[date]:
    """The days a page's searches never came in. A day Google doesn't list had nothing on it."""
    properties = of_site(workspace, site_id)
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id=page_id)
    at = [SiteScope(host=host, path=path) for host, path in urls.values_list("host", "path")]
    days = figures.days_of(workspace, properties, source)
    unasked = figures.never_asked(workspace, site_id, properties, source, days, periods)
    absent = figures.absent(workspace, site_id, properties, source, days, periods)
    # Another property's gaps say nothing of a page it can't hold.
    gone = {day for a in absent if covers(a.property.site_url, at) for day in a.gone}
    return figures.coverage(workspace, properties, source, Kind.QUERY, periods).missing | unasked | gone


def one(
    workspace, site_id, page_id, periods: list[Period], source: Source = Source.WEB, *, every: bool = False
) -> dict:
    """A page's figures over time, and the searches that showed it, most clicked first: as many as its
    panel has room for, or every one."""
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id=page_id)
    keys = list(urls.values_list("key", flat=True))
    # Not every day Google has figures for: one whose pages never came in is a gap, not a nought.
    properties = of_site(workspace, site_id)
    # Another property's days say nothing of a page it can't hold.
    holding = _holding(workspace, properties, urls).get(page_id)
    properties = [p for p in properties if p.id in holding] if holding else properties
    whole = figures.coverage(workspace, properties, source, Kind.PAGE_TOTAL, periods)
    held = whole.held
    if source != Source.WEB:
        # A day Google doesn't list had nothing on it, unless nobody asked about it.
        days = figures.days_of(workspace, properties, source)
        unasked = figures.never_asked(workspace, site_id, properties, source, days, periods)
        late = figures.unfinished(days, periods)
        held = days_in(periods) - ((whole.missing | unasked | late) - whole.held)
    rows = _of_pages(workspace, site_id, periods, source).filter(address__key__in=keys)
    if source in UNNAMED:
        return {"points": points(rows, periods, held), "searches": []}
    asked = of_queries(workspace, site_id, periods[0], source).filter(address__key__in=keys)
    searches = query.summed(asked, periods[:1], "query__query").order_by(
        "-clicks_0", "-impressions_0", "query__query"
    )
    return {
        "points": points(rows, periods, held),
        "searches": [
            {"query": row["query__query"], **query.answers(row, periods[:1])}
            for row in searches[: None if every else SEARCHES_SHOWN]
        ],
    }
