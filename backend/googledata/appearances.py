"""Which searches a site appears for in one period and not in another, and when it last did. See
docs/decisions/0153."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from datetime import date

from django.db import connection
from django.db.models import Max, Q

from . import history, keywords, query
from .models import SearchQuery, Source
from .properties import of_site
from .sitepages import Period, _of_pages

Said = dict[str, dict]


def changed(workspace, site_id, now: Period, before: Period, least: int) -> tuple[Said, Said]:
    """The figures of each search shown at least `least` times in one of the periods and never in the
    other: those that are new, then those that are lost."""
    new, lost = {}, {}
    for text, said in searches(workspace, site_id, now, before).items():
        was = said["previous"]
        if (said["impressions"] and was["impressions"]) or max(
            said["impressions"], was["impressions"]
        ) < least:
            continue
        if said["impressions"]:
            new[text] = said
        else:
            lost[text] = was
    return new, lost


def searches(workspace, site_id, now: Period, before: Period) -> Said:
    """The figures of every search in either period, but for those with an operator: they are people
    looking for the site itself."""
    asked = query.Question(source=Source.WEB, start=now[0], end=now[1], compare=before, by=["query"])
    rows = query.rows_of(workspace, site_id, asked)
    # A search is stored once for each property, so it is only told which it is once they are added up.
    grouped = {row.pop("query_id"): row for row in query.summed(rows, [now, before], "query_id")}
    texts = SearchQuery.objects.in_workspace(workspace).filter(id__in=list(grouped))
    sums: dict[str, dict] = defaultdict(dict)
    for query_id, text in texts.values_list("id", "query"):
        history.add(sums[text], grouped[query_id])
    return {
        text: query.answers(defaultdict(lambda: None, row), [now, before])
        for text, row in sums.items()
        if not keywords.has_operators(text)
    }


# Searches are numbered, as adding up by their text takes several times as long.
_IN_BANDS = """
SELECT step, {counts} FROM (
  SELECT width_bucket(r.day, %s::date[]) AS step, {search} AS search, SUM(r.impressions) AS shown,
         ROUND((SUM(r.position * r.impressions) FILTER (WHERE r.position IS NOT NULL)
           / NULLIF(SUM(r.impressions) FILTER (WHERE r.position IS NOT NULL), 0))::numeric, 2) AS position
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


def in_bands(
    workspace, site_id, periods: list[Period], bands: list[tuple[float, float]], least: int
) -> list[list[int]]:
    """How many searches had an average position in each band, in each of some periods that follow on
    from each other. Each was shown at least `least` times in that period."""
    ordered = sorted(periods)
    asked = query.Question(source=Source.WEB, start=ordered[0][0], end=ordered[-1][1], by=["query"])
    rows = query.rows_of(workspace, site_id, asked).order_by()
    sql, params = rows.values_list("query_id", "day", "impressions", "position").query.sql_with_params()
    properties = [p.id for p in of_site(workspace, site_id)]
    several = len(properties) > 1
    stored = SearchQuery.objects.in_workspace(workspace).filter(property__in=properties)
    marked = Q()
    for mark in (":", '"', "{", "}"):
        marked |= Q(query__contains=mark)
    operators = [
        i for i, text in stored.filter(marked).values_list("id", "query") if keywords.has_operators(text)
    ]
    counts = ", ".join("COUNT(*) FILTER (WHERE position >= %s AND position < %s)" for _ in bands)
    text = _IN_BANDS.format(
        counts=counts, rows=sql, search="q.one" if several else "r.query_id", join=_ONE if several else ""
    )
    given = [edge for band in bands for edge in band]
    given += [[start for start, _end in ordered], *params]
    given += [workspace.id, properties] if several else []
    with connection.cursor() as cursor:
        cursor.execute(text, [*given, operators, max(least, 1)])
        found = {step: list(counted) for step, *counted in cursor.fetchall()}
    return [found.get(ordered.index(period) + 1, [0] * len(bands)) for period in periods]


def seen(workspace, site_id, held: Period, before: date, searches: Collection[str]) -> dict[str, tuple]:
    """The last day each search was shown before a day, and the last of all."""
    asked = query.Question(source=Source.WEB, start=held[0], end=held[1], by=["query"])
    ids = SearchQuery.objects.in_workspace(workspace).filter(
        property__in=of_site(workspace, site_id), query__in=list(searches)
    )
    texts = dict(ids.values_list("id", "query"))
    rows = query.rows_of(workspace, site_id, asked).filter(query_id__in=list(texts))
    return _latest(rows, "query_id", before, lambda query_id: texts[query_id])


def pages_seen(workspace, site_id, held: Period, before: date, addresses: Collection[str]) -> dict:
    """The same for addresses."""
    rows = _of_pages(workspace, site_id, [held]).filter(address__address__in=list(addresses))
    return _latest(rows, "address__address", before, lambda address: address)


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
