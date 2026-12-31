"""Searching, sorting and paging a report's rows once it has them all."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .registry import Listing, Row


def matching(rows: Iterable[Row], search: str) -> list[Row]:
    words = search.casefold().split()
    return [r for r in rows if all(w in r.name.casefold() or w in r.address.casefold() for w in words)]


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
