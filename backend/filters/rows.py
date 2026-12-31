"""Filters on rows a screen already holds, such as a report's. See docs/decisions/0159.

A row is asked for its text and its figures by the names in `tree.FIELDS`. Patterns and kinds of query are
asked of Postgres, as on every other screen (docs/decisions/0160)."""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import Any

from django.db import connection

from . import words
from .pages import _address, _said, matching
from .tree import FIELDS, NUMBER, Group, Part, holds, parts

# As Search Console's lists round them.
_PLACES = {"ctr": 4, "position": 2}


def passing[R](rows: list[R], group: Group, value: Callable[[R, str], Any]) -> list[R]:
    """Those the filters let through. `value` gives a row's text or figure, or None when it isn't known."""
    if not group or not rows:
        return rows
    tests = {id(part): _test(part, rows, value) for part in parts(group)}
    return [row for row in rows if holds(group, lambda part, row=row: tests[id(part)](row))]


def _test[R](part: Part, rows: list[R], value: Callable[[R, str], Any]) -> Callable[[R], bool]:
    if part.on == "query_words":
        return lambda row: part.holds(len(value(row, "query").split()))
    if FIELDS[part.on][0] == NUMBER:
        return lambda row: part.holds(_rounded(part.on, value(row, part.on)))
    on = "query" if part.on == "query_is" else part.on
    if part.on == "query_is":
        found = _of_kinds({value(row, on) for row in rows}, part.values)
        passes: Callable[[str], bool] = found.__contains__
    elif part.test == "matches":
        passes = matching({value(row, on) for row in rows}, part.values).__contains__
    else:
        passes = _address(part) if on == "address" else _said(part)
    return lambda row: passes(value(row, on)) != part.negative


def _rounded(on: str, figure: float | None) -> float | None:
    return figure if figure is None or on not in _PLACES else round(figure, _PLACES[on])


def _of_kinds(texts: Collection[str], kinds: Collection[str]) -> set[str]:
    found: set[str] = set()
    with connection.cursor() as cursor:
        for kind in kinds:
            cursor.execute(
                "SELECT t FROM unnest(%s::text[]) AS t WHERE t ~* %s", [list(texts), words.KINDS[kind]]
            )
            found.update(text for (text,) in cursor.fetchall())
    return found
