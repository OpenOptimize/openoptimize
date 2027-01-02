"""A site's Search Console figures as Search Console itself shows them: one chart over one table. See
docs/decisions/0113.

`query.py` answers, as it does for the public API and agents, so the two can't disagree. This only
turns what is on the screen into questions.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import KW_ONLY, dataclass, field, replace
from datetime import date
from typing import Any
from uuid import UUID

from sites import addresses as site_addresses
from sites.models import PageUrl, SitePage

from . import figures, kinds, query, sitepages
from .models import Kind, SearchAddress, SearchPart, Source
from .properties import BUSY, of_site
from .sitepages import Period

# What each list is grouped by. `dates` is worked out from the days themselves.
LISTS = {"queries": "query", "pages": "page", "countries": "country", "devices": "device"}
# How far down the results a query came. Google's first page is about ten.
BANDS: dict[str, tuple[float, float]] = {
    "3": (0, 3.5),
    "10": (3.5, 10.5),
    "20": (10.5, 20.5),
    "more": (20.5, 1e9),
}
PAGES_SHOWN = 10
# More rows than any site has, for an export.
EVERY = 10**9
# A split Google refuses reads as one that isn't there, and never as nought.
NOT_GIVEN = {"partial": True, "absent": True}
NO_ROWS = {
    "rows": [],
    "total": 0,
    "clicks": 0,
    "counted": "",
    "missing": [],
    "reach": query.Reach([False]),
    "gaps": [],
    **NOT_GIVEN,
}
NO_CHART = {
    **{"clicks": 0, "impressions": 0, "ctr": None, "position": None, "previous": None},
    **{"counted": "", "points": [], "changing": [], "missing": [], "lacking": [], "rare_left_out": False},
    **NOT_GIVEN,
}


@dataclass(frozen=True)
class Asked:
    """What the whole screen is set to."""

    source: Source
    periods: list[Period]
    # The rest by name: one taken for another could show what a link leaves out.
    _: KW_ONLY
    country: str = ""
    device: str = ""
    # Which of Google's rows count, in the chart and every list (docs/decisions/0160).
    narrow: query.Narrow = field(default_factory=query.Narrow)
    # They end on the newest final day, so the days after it can follow on.
    to_the_last: bool = True
    # Queries or pages everything is kept to, for a link that shows only part of a site.
    only: tuple[query.Filter, ...] = ()
    # Days that would have been compared with, had anything been known of them.
    unknown: frozenset[date] = frozenset()

    @property
    def even(self) -> bool:
        return sitepages.even(self.periods)

    def question(self, **more: Any) -> query.Question:
        filters = [
            query.Filter(name, "equals", [value])
            for name, value in (("country", self.country), ("device", self.device))
            if value
        ]
        return query.Question(
            source=self.source,
            start=self.periods[0][0],
            end=self.periods[0][1],
            compare=self.periods[1] if len(self.periods) > 1 else None,
            filters=[*filters, *self.only, *more.pop("filters", [])],
            narrow=more.pop("narrow", self.narrow),
            **more,
        )


@dataclass(frozen=True)
class Listed:
    """What the table is set to."""

    by: str
    search: str = ""
    band: str = ""
    # `growing` or `declining` in clicks, or everything.
    show: str = ""
    # Which of its rows are shown, by their figures, and the same for a list the database doesn't make.
    narrow: query.Narrow = field(default_factory=query.Narrow)
    passes: Callable[[dict, dict | None], bool] = lambda _now, _before: True
    # Left out: the most clicks, the biggest change, or the newest day.
    sort: str = ""
    descending: bool | None = None


def lists(source: Source) -> list[str]:
    """What the source can be split by, in Search Console's order."""
    left = {"queries"} if source in sitepages.UNNAMED else set()
    if not kinds.SOURCES[source].devices:
        left.add("devices")
    return [name for name in (*LISTS, "dates") if name not in left]


def places(source: Source) -> bool:
    """Whether Google gives a position."""
    return kinds.SOURCES[source].feed.position


def types(workspace, site_id) -> list[Source]:
    """The kinds of search the site has any figures for, on any date. Web is always one."""
    properties = of_site(workspace, site_id)
    parts = SearchPart.objects.in_workspace(workspace).filter(property__in=properties, kind=Kind.TOTAL)
    held = set(parts.values_list("source", flat=True).distinct())
    ever = [(date.min, date.max)]

    def has(source: Source) -> bool:
        if source not in held:
            return False
        found = figures.kind_figures(workspace, site_id, source, Kind.TOTAL, Kind.PAGE_TOTAL, ever)
        return found is not None and found.rows.filter(impressions__gt=0).exists()

    return [source for source in Source if source == Source.WEB or has(source)]


def filling(workspace, site_id) -> bool:
    """Whether an import is under way, so that what is missing may only be on its way."""
    return any(p.status in BUSY for p in of_site(workspace, site_id))


def first_day(workspace, site_id, source: Source, first: date) -> date:
    """The first day the source can answer for, of a site with web figures from `first`."""
    first = max(first, kinds.SOURCES[source].since)
    if source != Source.WEB and filling(workspace, site_id):
        # Days come in newest first, and one that isn't in yet must not pass for a quiet one.
        first = max([first, *_oldest(workspace, site_id, source)])
    return first


def empty_days(workspace, site_id, source: Source, first: date, last: date) -> list[date]:
    """The days between those with nothing listed for the source."""
    listed = figures.listed_days(workspace, of_site(workspace, site_id), source)
    return sorted(sitepages.days_in([(first, last)]) - listed)


def _oldest(workspace, site_id, source: Source) -> list[date]:
    days = figures.listed_days(workspace, of_site(workspace, site_id), source)
    return [min(days)] if days else []


# --- the chart ----------------------------------------------------------------------------


def chart(workspace, site_id, asked: Asked) -> dict:
    """The totals and the figures over time, from the same rows."""
    try:
        said = query.ask(workspace, site_id, asked.question())
    except query.NotGiven:
        return NO_CHART
    if absent(said):
        return {**NO_CHART, "missing": sorted(_missing(said)), "lacking": sorted(_lacking(said))}
    held = _held(workspace, site_id, asked, said)
    rows = query.rows_of(workspace, site_id, asked.question())
    # A filter can need a split that rare searches are left out of, which is no fault of the days.
    of = said["whole"] if asked.narrow.needs else said
    return {
        **said["matched"],
        "counted": said["counted"],
        "points": sitepages.points(rows, asked.periods, held),
        "changing": changing(workspace, site_id, asked, said["counted"]),
        "missing": sorted(_missing(said) | asked.unknown),
        "lacking": sorted(_lacking(said) | asked.unknown),
        "partial": of["partial"] or bool(asked.unknown) or bool(said["days"]["cut_short"]),
        "rare_left_out": bool(asked.narrow.needs) and said["partial"] and not of["partial"],
        "absent": False,
    }


def daily(workspace, site_id, source: Source, first: date, last: date) -> list[sitepages.Point]:
    """The site's figures on every day, with none for a day any of its properties lacks: what is made of
    these has nowhere to say that a day is too low."""
    asked = Asked(source, [(first, last)])
    said = query.ask(workspace, site_id, asked.question())
    held = sitepages.days_in(asked.periods) - _lacking(said)
    rows = query.rows_of(workspace, site_id, asked.question())
    return sitepages.points(rows, asked.periods, held, daily=True)


def _missing(said: dict) -> set[date]:
    """The days figures are missing for, from any of the site's properties, so that they can be too low."""
    days = said["days"]
    return {*days["missing"], *days["never_imported"], *days["blank"], *days["unsure"]}


def _lacking(said: dict) -> set[date]:
    """The same without the days a property may only have been quiet on."""
    days = said["days"]
    return {*days["missing"], *days["never_imported"], *days["blank"]}


def absent(said: dict) -> bool:
    """Whether there is nothing to say of the dates themselves, whatever came in for those compared. A
    day one property lacks and another has is known in part."""
    return not said["days"]["reach"].known[0]


def _dark(workspace, site_id, asked: Asked) -> set[date]:
    """The days missing from dates nothing at all is known of, and none when anything is."""
    try:
        said = query.ask(workspace, site_id, asked.question(limit=1))
    except query.NotGiven:
        return sitepages.days_in(asked.periods)
    return _missing(said) if absent(said) else set()


def fairly(workspace, site_id, asked: Asked) -> Asked:
    """Without the dates compared with when nothing is known of them: nothing rose or fell from that."""
    if len(asked.periods) == 1:
        return asked
    dark = _dark(workspace, site_id, replace(asked, periods=asked.periods[1:]))
    return replace(asked, periods=asked.periods[:1], unknown=frozenset(dark)) if dark else asked


def _held(workspace, site_id, asked: Asked, said: dict) -> set[date]:
    """The days there is something to say of. Google doesn't list a day with nothing on it."""
    return sitepages.days_in(asked.periods) - set(said["days"]["blank"])


def changing(workspace, site_id, asked: Asked, counted: str) -> list[dict]:
    """The days after the last final one, which Google hasn't finished with. Only when they can be
    drawn on the end of the line: one point a day, for everything, counted as the rest is."""
    first, last = asked.periods[0]
    if (
        not asked.to_the_last
        or asked.country
        or asked.device
        or asked.only
        or asked.narrow.needs
        or (last - first).days + 1 > sitepages.POINTS_MAX
    ):
        return []
    try:
        newest = query.Question(source=asked.source, by=["day"], newest=True)
        said = query.ask(workspace, site_id, newest)
    except query.Refused:
        return []
    if said["counted"] != counted:
        return []
    return [
        {"day": row["day"], **{m: row[m] for m in query.METRICS}}
        for row in said["rows"]
        if date.fromisoformat(row["day"]) > last
    ]


def countries(workspace, site_id, asked: Asked) -> list[str]:
    """Those to choose from, most shown first, whatever else is chosen."""
    asked = replace(asked, country="", device="", narrow=query.Narrow(), periods=asked.periods[:1])
    question = asked.question(by=["country"], sort="impressions", limit=EVERY)
    return [row["country"] for row in _given(workspace, site_id, question)]


def _given(workspace, site_id, question: query.Question) -> list[dict]:
    """The rows, which are none when Google won't split it that way."""
    try:
        return query.ask(workspace, site_id, question)["rows"]
    except query.NotGiven:
        return []


# --- the table ----------------------------------------------------------------------------


def _question(asked: Asked, listed: Listed, *, banded: bool = True, **more: Any) -> query.Question:
    by = LISTS[listed.by]
    filters: list[query.Filter] = []
    limits: list[query.Limit] = []
    if listed.search and listed.by in ("queries", "pages"):
        filters += [query.Filter(by, "contains", [word]) for word in listed.search.split()]
    if banded and listed.band:
        low, high = BANDS[listed.band]
        limits.append(query.Limit("position", at_least=low, below=high))
    sort, down = listed.sort, listed.descending
    if asked.even and listed.show:
        growing = listed.show == "growing"
        limits.append(
            query.Limit("clicks_change", at_least=1) if growing else query.Limit("clicks_change", at_most=-1)
        )
        if not sort:
            sort, down = "clicks_change", growing
    sort = by if sort == "name" else sort
    narrow = replace(asked.narrow, shown=listed.narrow.shown, metrics=listed.narrow.metrics)
    more.update(filters=filters, limits=limits, narrow=narrow)
    return asked.question(by=[by], sort=sort, descending=down, **more)


def table(workspace, site_id, asked: Asked, listed: Listed, limit: int, offset: int) -> dict:
    """A page of the table: `rows`, each with its `name`, and how many there are in all."""
    if listed.by == "dates":
        return _dates(workspace, site_id, asked, listed, limit, offset)
    question = _question(asked, listed, limit=limit, offset=offset)
    try:
        said = query.ask(workspace, site_id, question)
    except query.NotGiven:
        return NO_ROWS
    if absent(said):
        return {**NO_ROWS, "missing": sorted(_missing(said))}
    by = LISTS[listed.by]
    return {
        "rows": [{"name": row[by], **_beside(row)} for row in said["rows"]],
        "total": said["total_rows"],
        "clicks": said["matched"]["clicks"],
        "counted": said["counted"],
        "absent": False,
        "partial": said["partial"],
        "missing": sorted(_missing(said)),
        "reach": said["days"]["reach"],
        "gaps": said["days"]["gaps"],
    }


def _beside(row: dict) -> dict:
    return {"now": {m: row[m] for m in query.METRICS}, "before": row["previous"]}


def _dates(workspace, site_id, asked: Asked, listed: Listed, limit: int, offset: int) -> dict:
    try:
        said = query.ask(workspace, site_id, asked.question())
    except query.NotGiven:
        return NO_ROWS
    if absent(said):
        return {**NO_ROWS, "missing": sorted(_missing(said))}
    rows = query.rows_of(workspace, site_id, asked.question())
    held = _held(workspace, site_id, asked, said)
    days = [p for p in sitepages.points(rows, asked.periods, held, daily=True) if p.now is not None]
    days = [p for p in days if listed.passes(p.now, p.before)]
    down = listed.descending is not False

    def worth(p: sitepages.Point) -> Any:
        return (p.now or {})[listed.sort] if listed.sort in query.METRICS else p.start

    have = sorted((p for p in days[::-1] if worth(p) is not None), key=worth, reverse=down)
    have += [p for p in days if worth(p) is None]
    return {
        "rows": [
            {"name": p.start.isoformat(), "now": p.now, "before": p.before}
            for p in have[offset : offset + limit]
        ],
        "total": len(have),
        "clicks": sum(p.now["clicks"] for p in have),
        "counted": said["counted"],
        "absent": False,
        "partial": said["partial"],
        "missing": sorted(_missing(said)),
        "reach": said["days"]["reach"],
        "gaps": said["days"]["gaps"],
    }


def bands(workspace, site_id, asked: Asked, listed: Listed, reach: query.Reach) -> dict[str, int]:
    """How many of the queries in the table came how far down, whichever of them are shown. `reach` is
    as the table gives it."""
    question = _question(asked, listed, banded=False)
    found = query.spread(workspace, site_id, question, "position", list(BANDS.values()), reach)
    return dict(zip(BANDS, found, strict=True))


# --- the site's own pages -----------------------------------------------------------------


def pages_at(workspace, site_id, addresses: list[str]) -> dict[str, UUID]:
    """Which of the site's pages each address is, whether Google gave it or not."""
    keys = dict(
        SearchAddress.objects.in_workspace(workspace)
        .filter(property__in=of_site(workspace, site_id), address__in=addresses)
        .exclude(key="")
        .values_list("address", "key")
    )
    # A site with no Search Console, or a report on its own pages, has addresses Google never gave.
    for address in set(addresses) - set(keys):
        try:
            keys[address] = site_addresses.page_key(site_addresses.page_address(address))[0]
        except site_addresses.Refused:
            continue
    urls = PageUrl.objects.in_workspace(workspace).filter(key__in=set(keys.values()))
    page_of = dict(urls.values_list("key", "page_id"))
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page__in=page_of.values())
    own = set(listed.values_list("page_id", flat=True))
    return {address: page_of[key] for address, key in keys.items() if page_of.get(key) in own}


def page_for(workspace, site_id, asked: Asked, queries: list[str]) -> dict[str, str]:
    """The address that got the most from each query, on the dates shown."""
    if not queries:
        return {}
    question = replace(asked, periods=asked.periods[:1]).question(
        by=["query", "page"], filters=[query.Filter("query", "equals", queries)], limit=EVERY
    )
    best: dict[str, str] = {}
    for row in _given(workspace, site_id, question):
        best.setdefault(row["query"], row["page"])
    return best


# --- one query ----------------------------------------------------------------------------


def one(workspace, site_id, asked: Asked, text: str) -> dict:
    """A query's own figures over time, and the pages Google showed for it."""
    only = [query.Filter("query", "equals", [text])]
    said = query.ask(workspace, site_id, asked.question(filters=only))
    if absent(said):
        raise query.Refused("The data for these dates hasn’t been imported yet.")
    rows = query.rows_of(workspace, site_id, asked.question(filters=only))
    now = replace(asked, periods=asked.periods[:1])
    by_page = now.question(by=["page"], filters=only, sort="impressions", limit=PAGES_SHOWN)
    shown = _given(workspace, site_id, by_page)
    return {
        **_beside(said["matched"]),
        "points": sitepages.points(rows, asked.periods, _held(workspace, site_id, asked, said)),
        "pages": [{"name": row["page"], **_beside(row)} for row in shown],
    }
