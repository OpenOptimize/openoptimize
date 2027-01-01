"""The Bing screen's figures (docs/decisions/0181). Worked out from what is stored; nothing here
asks Bing.

Bing gives two things that never add up to each other: daily totals for the whole site, with no
position, and lists of searches and pages, by date, with positions. Neither is split by country,
device or kind of search.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from django.db.models import F, Max, Min, Q, Sum

from googledata import sitepages
from sites.models import PageUrl, SitePage

from . import position, state
from .models import (
    Address,
    BingPage,
    BingQuery,
    BingSite,
    PageQueryStat,
    PageStat,
    QueryStat,
    QueryTrafficDay,
    TotalDay,
)

PAGE_SIZE = 50
# A search's or page's own list.
INSIDE = 20
# What each list is made of: its rows, the thing named, and what that is called.
LISTS = {"queries": (QueryStat, "query", "query__query"), "pages": (PageStat, "page", "page__address")}

Period = sitepages.Period


def numbers(clicks: int, impressions: int, place: float | None = None) -> dict:
    ctr = clicks / impressions if impressions else None
    return {"clicks": clicks, "impressions": impressions, "ctr": ctr, "position": place}


def dates(workspace, row: BingSite, wanted: str, compare: str) -> sitepages.Dates | None:
    """The dates asked for, within those Bing has given anything for."""
    ends: list[date] = []
    for model in (TotalDay, QueryStat, PageStat):
        span = (
            model.objects.in_workspace(workspace).filter(bing_site=row).aggregate(a=Min("day"), b=Max("day"))
        )
        ends += [day for day in span.values() if day is not None]
    return sitepages.dates(min(ends), max(ends), wanted, compare) if ends else None


def _within(period: Period) -> Q:
    return Q(day__gte=period[0], day__lte=period[1])


# --- the totals and the chart -------------------------------------------------------------


@dataclass(frozen=True)
class Chart:
    now: dict | None
    # None when the two sets of dates don't hold as many figures, or nothing was compared.
    before: dict | None
    points: list[sitepages.Point]
    # Why there is a comparison to make and none was.
    uneven: bool
    # Days of the dates shown that have no total, when the totals are by day.
    missing: list[date]
    grain: str


def chart(workspace, row: BingSite, periods: list[Period]) -> Chart:
    found = TotalDay.objects.in_workspace(workspace).filter(bing_site=row)
    held = {day: (clicks, shown) for day, clicks, shown in found.values_list("day", "clicks", "impressions")}
    grain = state.grain(list(held))

    def of(start: date, end: date) -> tuple[dict | None, int]:
        days = [day for day in held if start <= day <= end]
        if not days:
            return None, 0
        return numbers(sum(held[d][0] for d in days), sum(held[d][1] for d in days)), len(days)

    inside = [[day for day in held if start <= day <= end] for start, end in periods]
    even = len(periods) > 1 and len(inside[0]) == len(inside[1]) > 0
    if grain == "week":
        # One point a date Bing gave: anything finer would be gaps it never had.
        points = [sitepages.Point(d, d, of(d, d)[0], part=False) for d in sorted(inside[0])]
        if even:
            for point, day in zip(points, sorted(inside[1]), strict=True):
                point.before, point.before_start, point.before_end = of(day, day)[0], day, day
        missing: list[date] = []
    else:
        points = sitepages.over_time(periods, of)
        if not even:
            for point in points:
                point.before = point.before_start = point.before_end = None
        # Days after the last total Bing has given aren't gaps yet.
        missing = sorted(
            d for d in sitepages.days_in(periods[:1]) - set(held) if held and min(held) <= d <= max(held)
        )
    return Chart(
        now=of(*periods[0])[0],
        before=of(*periods[1])[0] if even else None,
        points=points,
        uneven=len(periods) > 1 and not even and any(inside),
        missing=missing,
        grain=grain,
    )


def empty_days(workspace, row: BingSite, first: date, last: date) -> list[date]:
    """For the calendar: the days with no total, when the totals are by day."""
    held = set(TotalDay.objects.in_workspace(workspace).filter(bing_site=row).values_list("day", flat=True))
    if state.grain(list(held)) != "day":
        return []
    every = (first + timedelta(days=n) for n in range((last - first).days + 1))
    return [day for day in every if day not in held]


# --- the lists ----------------------------------------------------------------------------


def _summed(rows, group: str) -> dict:
    """Figures for each of `group`, with a position weighted by how often it was shown."""
    placed = Q(position_raw__gte=1)
    found = rows.values(group).annotate(
        c=Sum("clicks"),
        i=Sum("impressions"),
        w=Sum(F("position_raw") * F("impressions"), filter=placed),
        p=Sum("impressions", filter=placed),
    )
    return {r[group]: numbers(r["c"], r["i"], position.average(r["w"], r["p"])) for r in found}


def _compared(rows, periods: list[Period]) -> bool:
    """Whether Bing dated as many lists in each, so that a change means a gain or a loss."""
    if len(periods) < 2:
        return False
    held = [rows.filter(_within(p)).values("day").distinct().count() for p in periods]
    return held[0] == held[1] > 0


@dataclass(frozen=True)
class Listed:
    rows: list[dict]
    # Whether rows carry figures for the dates compared.
    compared: bool


def listed(workspace, row: BingSite, by: str, periods: list[Period], search: str = "") -> Listed:
    """Every search or page Bing listed on the dates shown. One it didn't list on the dates
    compared has no figures to set beside: unknown, not nought."""
    model, field, name = LISTS[by]
    rows = model.objects.in_workspace(workspace).filter(bing_site=row)
    if search:
        rows = rows.filter(**{f"{name}__icontains": search})
    compared = _compared(model.objects.in_workspace(workspace).filter(bing_site=row), periods)
    now = _summed(rows.filter(_within(periods[0])), name)
    before = _summed(rows.filter(_within(periods[1])), name) if compared else {}
    return Listed([{"name": n, "now": v, "before": before.get(n)} for n, v in now.items()], compared)


def arranged(found: Listed, show: str, sort: str, descending: bool | None) -> list[dict]:
    rows = found.rows

    def change(r: dict) -> int | None:
        return None if r["before"] is None else r["now"]["clicks"] - r["before"]["clicks"]

    if show and found.compared:
        up = show == "growing"
        rows = [r for r in rows if (c := change(r)) is not None and (c > 0 if up else c < 0)]
        if not sort:
            return sorted(rows, key=lambda r: (-abs(change(r) or 0), r["name"]))
    sort = sort or "clicks"
    if descending is None:
        descending = sort not in ("name", "position")
    if sort == "name":
        return sorted(rows, key=lambda r: r["name"].lower(), reverse=descending)
    sign = -1 if descending else 1
    # One with no figure comes last either way.
    return sorted(
        rows,
        key=lambda r: (
            r["now"][sort] is None,
            sign * (r["now"][sort] or 0),
            -r["now"]["impressions"],
            r["name"],
        ),
    )


def pages_of(workspace, site_id, addresses: list[str], model: type[Address] = BingPage) -> dict[str, dict]:
    """Which of the site's own pages each address Bing gave is: its id, and the address the site
    has for it, which is what the Pages screen searches."""
    keys = dict(
        model.objects.in_workspace(workspace)
        .filter(address__in=addresses)
        .exclude(key="")
        .values_list("address", "key")
    )
    urls = PageUrl.objects.in_workspace(workspace).filter(key__in=set(keys.values()))
    page_of = dict(urls.values_list("key", "page_id"))
    # The Pages screen leaves excluded pages out, so there is nothing to open for one.
    own = SitePage.objects.in_workspace(workspace).filter(
        site_id=site_id, page__in=page_of.values(), page__excluded=False
    )
    held = dict(own.values_list("page_id", "page__address"))
    return {
        a: {"page_id": str(page_of[k]), "page_address": held[page_of[k]]}
        for a, k in keys.items()
        if page_of.get(k) in held
    }


# --- one search or one page ---------------------------------------------------------------


@dataclass(frozen=True)
class One:
    points: list[sitepages.Point]
    now: dict | None
    # The pages of a search, or the searches of a page.
    rows: list[dict]


def one(workspace, row: BingSite, by: str, name: str, periods: list[Period]) -> One | None:
    model, field, _ = LISTS[by]
    if by == "queries":
        thing = BingQuery.objects.in_workspace(workspace).filter(bing_site=row, query=name).first()
        other = "page__address"
    else:
        thing = BingPage.objects.in_workspace(workspace).filter(bing_site=row, address=name).first()
        other = "query__query"
    if thing is None:
        return None
    own = model.objects.in_workspace(workspace).filter(bing_site=row, **{field: thing})
    by_day = _summed(own, "day")
    # One search's days, which Bing gives only for its top ones, are finer than the list's.
    if by == "queries":
        daily = QueryTrafficDay.objects.in_workspace(workspace).filter(bing_site=row, query=thing)
        traffic = {
            d: numbers(c, i)
            for d, c, i in daily.filter(_within(periods[0])).values_list("day", "clicks", "impressions")
        }
        # Unless they stop short of what the list has, as when it drops out of the top ones.
        listed = max((d for d in by_day if periods[0][0] <= d <= periods[0][1]), default=None)
        if traffic and (listed is None or max(traffic) >= listed):
            by_day = traffic
    points = [
        sitepages.Point(day, day, by_day[day], part=False)
        for day in sorted(by_day)
        if periods[0][0] <= day <= periods[0][1]
    ]
    pairs = PageQueryStat.objects.in_workspace(workspace).filter(bing_site=row, **{field: thing})
    inside = _summed(pairs.filter(_within(periods[0])), other)
    rows = [{"name": n, "now": v} for n, v in inside.items()]
    rows.sort(key=lambda r: (-r["now"]["clicks"], -r["now"]["impressions"], r["name"]))
    totals = _summed(own.filter(_within(periods[0])), field)
    now = next(iter(totals.values()), None)
    # A short range can hold days and none of the list's dates. The days are then what is known.
    if now is None and points:
        held = [by_day[p.start] for p in points]
        now = numbers(sum(v["clicks"] for v in held), sum(v["impressions"] for v in held))
    return One(points, now, rows[:INSIDE])
