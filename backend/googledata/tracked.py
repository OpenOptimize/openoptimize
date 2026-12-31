"""Where a site came for a few chosen searches, day by day. See docs/decisions/0157.

Only what is stored is read, so it goes back as far as the figures do, for a search chosen today as for one
chosen a year ago."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from django.db.models import QuerySet

from sites.models import PageUrl

from . import figures, history, query
from .figures import of_site
from .models import SearchAddress, SearchQuery, Source, digest_of
from .sitepages import Period

_SUMS = ("clicks", "impressions", "placed", "weighted")


def asked(text: str) -> str:
    """A search as Google gives it, from what a person typed. It keeps letters that folding case would
    change, such as the German sharp s."""
    # Postgres can't hold a NUL.
    return " ".join(text.replace("\0", " ").lower().split())


@dataclass(frozen=True)
class Tracked:
    search: str
    # None for the whole site.
    page: UUID | None = None


@dataclass
class Daily:
    """One search's figures on each day it was seen. A day that isn't here had none, or hasn't come in."""

    days: dict[date, dict] = field(default_factory=dict)

    def add(self, day: date, row: dict) -> None:
        have = self.days.setdefault(day, dict.fromkeys(_SUMS, 0))
        for name in _SUMS:
            have[name] += row[f"{name}_0"] or 0

    def over(self, period: Period) -> dict:
        """All of a period's days together, as `query.answers` gives them."""
        within = [row for day, row in self.days.items() if period[0] <= day <= period[1]]
        sums: dict = defaultdict(lambda: None)
        for name in _SUMS:
            sums[f"{name}_0"] = sum(row[name] for row in within)
        return query.answers(sums, [period])

    def placed(self, period: Period) -> dict[date, float]:
        """The average position on each day."""
        return {
            day: row["weighted"] / row["placed"]
            for day, row in self.days.items()
            if row["placed"] and period[0] <= day <= period[1]
        }


def rows_for(workspace, site_id, over: Period, texts: Collection[str], pages: bool) -> QuerySet:
    """The figures of some searches. How they are counted is decided `over` all the dates there are, so that
    an answer about a few of them agrees with one about more. Those by page always come from Google's
    figures by page, and those of the whole site from the property's own when it has them."""
    by = ["query", "page"] if pages else ["query"]
    q = query.Question(source=Source.WEB, start=over[0], end=over[1], by=by)
    known = SearchQuery.objects.in_workspace(workspace).filter(
        property__in=of_site(workspace, site_id), digest__in=[digest_of(text) for text in texts]
    )
    return query.rows_of(workspace, site_id, q).filter(query_id__in=list(known.values_list("id", flat=True)))


def daily(
    workspace, site_id, over: Period, period: Period, wanted: Collection[Tracked]
) -> dict[Tracked, Daily]:
    """The figures of each one over the period. A page's are those of all its addresses together."""
    found = {one: Daily() for one in wanted}
    whole = {one.search for one in wanted if one.page is None}
    if whole:
        rows = rows_for(workspace, site_id, over, whole, pages=False).filter(day__range=period)
        for row in query.summed(rows, [period], "query__query", "day").iterator():
            found[Tracked(row["query__query"])].add(row["day"], row)
    paired = [one for one in wanted if one.page is not None]
    if paired:
        page_of = _pages(workspace, {one.page for one in paired})
        texts = {one.search for one in paired}
        rows = rows_for(workspace, site_id, over, texts, pages=True).filter(day__range=period)
        # Which addresses they are is looked up here, as a list of thousands is slow to filter by.
        for row in query.summed(rows, [period], "query__query", "address__key", "day").iterator():
            one = found.get(Tracked(row["query__query"], page_of.get(row["address__key"])))
            if one is not None and row["address__key"] in page_of:
                one.add(row["day"], row)
    return found


def _pages(workspace, pages: Collection[UUID | None]) -> dict[str, UUID]:
    urls = PageUrl.objects.in_workspace(workspace).filter(page__in=pages)
    return dict(urls.values_list("key", "page_id"))


def one(workspace, site_id, over: Period, wanted: Tracked) -> tuple[QuerySet, set[date]]:
    """The figures of one, and the days there is something to say of: those it was seen on, and those that
    have come in for every part of the site it could have been seen on."""
    rows = rows_for(workspace, site_id, over, [wanted.search], pages=wanted.page is not None)
    days = figures.days_of(workspace, of_site(workspace, site_id), Source.WEB)
    if wanted.page is None:
        gone: set[date] = set().union(*history.lacking(workspace, site_id, [over]))
    else:
        keys = list(_pages(workspace, [wanted.page]))
        rows = rows.filter(address__key__in=keys)
        known = SearchAddress.objects.in_workspace(workspace).filter(
            property__in=of_site(workspace, site_id), key__in=keys
        )
        addresses = set(known.values_list("address", flat=True))
        gone = set(history.gaps(workspace, site_id, [over]).of(addresses)) if addresses else set()
    seen = set(rows.order_by().values_list("day", flat=True).distinct())
    return rows, (set().union(*days.values()) - gone) | seen
