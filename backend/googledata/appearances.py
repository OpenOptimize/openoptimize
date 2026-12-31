"""Which searches a site appears for in one period and not in another, and when it last did. See
docs/decisions/0153."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from datetime import date

from django.db.models import Max, Q

from sites.models import PageUrl

from . import history, keywords, query
from .models import SearchQuery, Source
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


def searches(workspace, site_id, now: Period, before: Period, changed: int = 0) -> Said:
    """The figures of every search in either period, but for those with an operator: they are people
    looking for the site itself. With `changed`, others than those shown that many times in only one of the
    periods can be left out, which is quicker."""
    asked = query.Question(source=Source.WEB, start=now[0], end=now[1], compare=before, by=["query"])
    rows = query.rows_of(workspace, site_id, asked)
    # A search is stored once for each property, so it is only told which it is once they are added up.
    sums_of = query.summed(rows, [now, before], "query_id")
    if changed and len(of_site(workspace, site_id)) == 1:
        none_now, none_before = Q(impressions_0=0), Q(impressions_1=0)
        enough = Q(impressions_0__gte=changed) | Q(impressions_1__gte=changed)
        sums_of = sums_of.filter(none_now | none_before).filter(enough)
    grouped = {row.pop("query_id"): row for row in sums_of}
    texts = SearchQuery.objects.in_workspace(workspace).filter(id__in=list(grouped))
    sums: dict[str, dict] = defaultdict(dict)
    for query_id, text in texts.values_list("id", "query"):
        history.add(sums[text], grouped[query_id])
    return {
        text: query.answers(defaultdict(lambda: None, row), [now, before])
        for text, row in sums.items()
        if not keywords.has_operators(text)
    }


def shown_on(workspace, site_id, day: date, searches: Collection[str]) -> set[str]:
    """Which of some searches were shown on a day."""
    return set(seen(workspace, site_id, (day, day), day, searches))


def pages_shown_on(workspace, site_id, day: date) -> set[str]:
    """The addresses shown on a day."""
    rows = _of_pages(workspace, site_id, [(day, day)]).filter(impressions__gt=0).order_by()
    return set(rows.values_list("address__address", flat=True))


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
