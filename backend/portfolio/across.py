"""Searches and pages across several sites: those that rose and fell most, and the searches two of
the sites compete for. See docs/decisions/0225.

Everything is counted by page, for every site alike, and only for sites that share no page, so
clicks of two sites can be added up."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from django.db.models import Q, QuerySet, Sum

from googledata import figures, keywords, query, sitepages
from googledata.models import Kind, Source
from googledata.sitepages import Period

from . import overlap, reading, totals
from .models import CountedDay
from .totals import Left

SIZE = 50
# Two sites compete for a search in a country when together they were shown this often for it,
LEAST = 100
# and each had this share of that, in percent. As pages of one site do (docs/decisions/0225).
SHARE = 20
# Up here both have one of the best places, and there is nothing to win.
TOP = 3

What = Literal["searches", "pages"]
Way = Literal["fell", "rose"]


@dataclass
class Of:
    """What one site has of a search or a page."""

    site_id: UUID
    now: dict
    before: dict | None


@dataclass
class Moved:
    name: str
    now: int
    before: int
    sites: list[Of]


@dataclass
class Shared:
    """A search in one country that more than one of the sites is shown for."""

    name: str
    country: str
    clicks: int
    impressions: int
    sites: list[Of]


@dataclass
class Found:
    # `Moved` or `Shared`.
    rows: list = field(default_factory=list)
    total: int = 0
    counted: list[UUID] = field(default_factory=list)
    left: list[Left] = field(default_factory=list)
    # Whether the dates can be compared: two periods as long as each other.
    even: bool = True
    # Searches where the sites have two of the best places.
    top: int = 0
    # Whether some of the days were cut short by Google.
    partial: bool = False


def _taking_part(workspace, site_ids: Iterable[UUID], answer: reading.Answer, periods: list[Period]) -> Found:
    """The sites whose pages are all in on every one of these days, less those that share pages with
    another. The others are named, with why."""
    rows = {row.id: row for row in answer.rows}
    lacking, cut = set(), set()
    days = CountedDay.objects.in_workspace(workspace).filter(property=None, site__in=list(rows))
    within = Q()
    for first, last in periods:
        within |= Q(day__gte=first, day__lte=last)
    short = days.filter(within).filter(Q(known=False) | Q(whole=False))
    for site_id, known in short.values_list("site_id", "known").distinct():
        (cut if known else lacking).add(site_id)
    found, known = Found(), []
    for site_id in site_ids:
        row = rows.get(site_id)
        if row is None or row.state != "ready":
            found.left.append(Left(site_id, "waiting"))
        elif row.now is None or (len(periods) > 1 and row.before is None):
            found.left.append(Left(site_id, row.unfair or "none"))
        elif len(periods) > 1 and site_id in lacking:
            found.left.append(Left(site_id, "gaps"))
        else:
            known.append(site_id)
    out = overlap.left_out(totals.scopes_of(workspace, known))
    found.left += [Left(site_id, "inside" if o.whole else "overlaps", o.by) for site_id, o in out.items()]
    found.counted = [site_id for site_id in known if site_id not in out]
    # There is no row for a day before a site's first or after its last.
    ends = {
        row.id
        for row in rows.values()
        if row.first and row.last
        for first, last in periods
        if row.first > first or max(row.last, row.reach or row.last) < last
    }
    found.partial = bool((cut | lacking | ends) & set(found.counted))
    return found


def _kept(workspace, site_id: UUID, kind: Kind, periods: list[Period]) -> QuerySet:
    said = figures.kind_figures(workspace, site_id, Source.WEB, None, kind, periods)
    assert said is not None
    return said.rows


def moved(
    workspace, site_ids: Iterable[UUID], answer: reading.Answer, what: What, way: Way, page: int, text: str
) -> Found:
    """The searches or pages whose clicks changed most, all the sites taken together."""
    periods = answer.dates.periods if answer.dates else []
    if not sitepages.even(periods):
        return Found(even=False)
    found = _taking_part(workspace, site_ids, answer, periods)
    kind, by = (Kind.QUERY, "query") if what == "searches" else (Kind.PAGE_TOTAL, "address")
    name = f"{by}__{by}"
    sign = 1 if way == "fell" else -1
    # By site, then clicks by name. Only days with a click say anything of a change in clicks, and
    # they are few beside the rest. The other figures are for the rows shown alone: adding them all
    # up for every search of twenty sites takes far too long.
    kept, ids = {}, defaultdict(list)
    change: dict[str, int] = defaultdict(int)
    clicks = {f"clicks_{n}": Sum("clicks", filter=Q(day__range=dates)) for n, dates in enumerate(periods)}
    for site_id in found.counted:
        kept[site_id] = _kept(workspace, site_id, kind, periods)
        rows = kept[site_id].filter(clicks__gt=0)
        if text:
            rows = rows.filter(**{f"{name}__icontains": text})
        # A search or a page has an id in each property that has it.
        for row in rows.order_by().values(f"{by}_id", name).annotate(**clicks):
            change[row[name]] += sign * ((row["clicks_0"] or 0) - (row["clicks_1"] or 0))
            ids[row[name]].append((site_id, row[f"{by}_id"]))
    listed = sorted(
        (said for said, moved in change.items() if moved < 0), key=lambda said: (change[said], said)
    )
    found.total = len(listed)
    shown = listed[(page - 1) * SIZE : page * SIZE]
    of_site: dict[UUID, set[int]] = defaultdict(set)
    for said in shown:
        for site_id, one in ids[said]:
            of_site[site_id].add(one)
    sums: dict[str, list[tuple[UUID, dict]]] = defaultdict(list)
    for site_id, those in of_site.items():
        for row in query.summed(kept[site_id].filter(**{f"{by}__in": those}), periods, name):
            sums[row[name]].append((site_id, row))

    def least(pair: tuple[UUID, dict]) -> tuple[int, str]:
        return sign * (pair[1]["clicks_0"] - pair[1]["clicks_1"]), str(pair[0])

    for said in shown:
        own = sorted(sums[said], key=least)
        now, before = (sum(row[f"clicks_{n}"] for _site, row in own) for n in (0, 1))
        found.rows.append(Moved(said, now, before, [_of(site_id, row, periods) for site_id, row in own]))
    return found


def _of(site_id: UUID, row: dict, periods: list[Period]) -> Of:
    said = query.answers(row, periods)
    return Of(site_id, {m: said[m] for m in query.METRICS}, said["previous"])


def competing(workspace, site_ids: Iterable[UUID], answer: reading.Answer, page: int, text: str) -> Found:
    """The searches that more than one of the sites has a real share of, country by country: a site
    for each country isn't in the other's way."""
    if not answer.dates:
        return Found()
    periods = answer.dates.periods[:1]
    found = _taking_part(workspace, site_ids, answer, periods)
    kept = {site_id: _kept(workspace, site_id, Kind.QUERY, periods) for site_id in found.counted}
    impressions: dict[tuple[str, str], dict[UUID, int]] = defaultdict(dict)
    for site_id, rows in kept.items():
        if text:
            rows = rows.filter(query__query__icontains=text)
        by = rows.order_by().values("query__query", "country").annotate(shown=Sum("impressions"))
        # One shown less than this can't have the share, though it counts in what the share is of.
        for row in by.filter(shown__gte=LEAST * SHARE // 100):
            impressions[row["query__query"], row["country"]][site_id] = row["shown"]
    # Most searches are one site's alone, so the other figures are only added up for the rest.
    likely = {at for at, own in impressions.items() if len(own) > 1}
    those = {said for said, _country in likely}
    sums: dict[tuple[str, str], list[tuple[UUID, dict]]] = defaultdict(list)
    for site_id, rows in kept.items() if those else ():
        for row in query.summed(rows.filter(query__query__in=those), periods, "query__query", "country"):
            if (row["query__query"], row["country"]) in likely:
                sums[row["query__query"], row["country"]].append((site_id, row))
    listed = []
    for (said, country), own in sums.items():
        shown = sum(row["impressions_0"] for _site, row in own)
        real = [(site_id, row) for site_id, row in own if row["impressions_0"] * 100 >= shown * SHARE]
        # With an operator, such as `site:`, it is someone checking on a site.
        if len(real) < 2 or shown < LEAST or keywords.has_operators(said):
            continue
        sites = [_of(site_id, row, periods) for site_id, row in real]
        if all((one.now["position"] or TOP + 1) <= TOP for one in sites):
            found.top += 1
            continue
        sites.sort(key=lambda one: (-one.now["impressions"], str(one.site_id)))
        clicks = sum(row["clicks_0"] for _site, row in own)
        listed.append(Shared(said, country, clicks, shown, sites))
    listed.sort(key=lambda one: (-one.clicks, -one.impressions, one.name, one.country))
    found.total = len(listed)
    found.rows = listed[(page - 1) * SIZE : page * SIZE]
    return found
