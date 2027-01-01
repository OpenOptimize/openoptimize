"""Searching, sorting and paging a report's rows once it has them all."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from filters.rows import passing
from googledata import performance
from googledata.models import Source

from .registry import Ask, Listing, Row

# What a report of searches can be filtered by without its figures. One of pages has the address.
SEARCHES = ("query", "query_is", "query_words")


def matching(rows: Iterable[Row], search: str) -> list[Row]:
    words = search.casefold().split()
    return [r for r in rows if all(w in r.name.casefold() or w in r.address.casefold() for w in words)]


def narrowed(rows: Iterable[Row], listing: Listing) -> list[Row]:
    """Those with the words searched for that the filters let through."""
    return passing(matching(rows, listing.search), listing.filters, _value)


def _value(row: Row, on: str) -> Any:
    return row.name if on == "query" else row.address if on == "address" else row.values.get(on)


def add_addresses(ask: Ask, rows: list[Row]) -> None:
    """Give each search the page that got the most from it. Slow for more than a page of them, so it is
    done last."""
    asked = performance.Asked(Source.WEB, ask.periods[:1])
    best = performance.page_for(ask.workspace, ask.site.id, asked, [row.name for row in rows])
    for row in rows:
        row.address = best.get(row.name, "")


def ordered(rows: list[Row], sort: str, descending: bool, ties: str = "") -> list[Row]:
    """Those with nothing to sort by come last either way. Ties go by `ties`, most first, then by name,
    so that a row is never on two pages of the list."""

    def value(row: Row) -> Any:
        return row.name.casefold() if sort == "name" else row.values.get(sort)

    rows = sorted(rows, key=lambda r: (-(r.values.get(ties) or 0) if ties else 0, r.name))
    have = [r for r in rows if value(r) is not None]
    have.sort(key=value, reverse=descending)
    return have + [r for r in rows if value(r) is None]


def paged(rows: list[Row], listing: Listing) -> list[Row]:
    return rows[listing.offset : listing.offset + listing.limit]
