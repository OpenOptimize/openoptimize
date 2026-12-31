"""Which searches a site appears for in one period and not in another, and when it last did. See
docs/decisions/0153."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from datetime import date

from django.db.models import Max, Q

from sites.models import SiteScope

from . import history, keywords, query
from .history import Gaps
from .models import SearchQuery, Source
from .properties import domain_of, of_site
from .sitepages import Period, _of_pages

Said = dict[str, dict]


def changed(workspace, site_id, now: Period, before: Period, least: int) -> tuple[Said, Said]:
    """The figures of each search shown at least `least` times in one of the periods and never in the
    other: those that are new, then those that are lost."""
    asked = query.Question(source=Source.WEB, start=now[0], end=now[1], compare=before, by=["query"])
    rows = query.rows_of(workspace, site_id, asked)
    # A search is stored once for each property, so it is only told which it is once they are added up.
    grouped = {row.pop("query_id"): row for row in query.summed(rows, [now, before], "query_id")}
    texts = SearchQuery.objects.in_workspace(workspace).filter(id__in=list(grouped))
    sums: dict[str, dict] = defaultdict(dict)
    for query_id, text in texts.values_list("id", "query"):
        history.add(sums[text], grouped[query_id])
    new, lost = {}, {}
    for text, row in sums.items():
        shown, was = row["impressions_0"], row["impressions_1"]
        if (shown and was) or max(shown, was) < least or keywords.has_operators(text):
            continue
        said = query.answers(defaultdict(lambda: None, row), [now, before])
        if shown:
            new[text] = said
        else:
            lost[text] = said["previous"]
    return new, lost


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


def missing(workspace, site_id, gaps: Gaps, period: Period) -> int:
    """How many of the period's days are missing for the part of the site that lacks the most. Whose
    pages a search was for isn't always known, so any part can hide one."""
    scopes = SiteScope.objects.in_workspace(workspace).filter(site_id=site_id, kind=SiteScope.Kind.INCLUDE)
    places = [f"https://{scope.host}{scope.path}" for scope in scopes]
    own = [p.site_url for p in of_site(workspace, site_id) if domain_of(p.site_url) is None]
    places += [url for url in own if any(url.startswith(place) for place in places)]
    return max((sum(period[0] <= day <= period[1] for day in gaps.of([at])) for at in places), default=0)
