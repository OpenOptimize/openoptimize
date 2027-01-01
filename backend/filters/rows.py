"""Filters on rows a screen already holds, such as a report's. See docs/decisions/0159.

A row is asked for its text and its figures by the names in `tree.FIELDS`. What is asked of a query is
asked of Postgres, so that it means what it does in Search Console's lists (docs/decisions/0160)."""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import Any

from django.db import connection

from . import words
from .places import address_test, key_of, matching
from .sql import counted_words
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
    if part.on in ("query", "query_is", "query_words"):
        found = _queries(part, {value(row, "query") for row in rows})
        return lambda row: (value(row, "query") in found) != part.negative
    if FIELDS[part.on][0] == NUMBER:
        return lambda row: part.holds(_rounded(part.on, value(row, part.on)))
    texts = {value(row, part.on) for row in rows}
    if part.test == "matches":
        through = matching(texts, part.values)
    else:
        passes = address_test(part)
        through = {text for text in texts if passes(text, key_of(text))}
    return lambda row: (value(row, part.on) in through) != part.negative


def _rounded(on: str, figure: float | None) -> float | None:
    return figure if figure is None or on not in _PLACES else round(figure, _PLACES[on])


def _queries(part: Part, texts: Collection[str]) -> set[str]:
    """Those the filter is true of before any "not", asked as `sql.query_q` asks it. Python and Postgres don't
    agree on capitals and spaces in every language."""
    if part.on == "query_words":
        pattern = counted_words(part)
        return _where(texts, "t ~ ANY(%s)", [] if pattern is None else [pattern])
    if part.on == "query_is":
        return _where(texts, "t ~* ANY(%s)", [words.KINDS[kind] for kind in part.values])
    if part.test == "matches":
        return matching(texts, part.values)
    if part.test in ("is", "in"):
        return _where(texts, "LOWER(t) IN (SELECT LOWER(unnest(%s::text[])))", list(part.values))
    before, after = {"contains": ("%", "%"), "starts_with": ("", "%"), "ends_with": ("%", "")}[part.test]
    like = [before + connection.ops.prep_for_like_query(value) + after for value in part.values]
    return _where(texts, "UPPER(t) LIKE ANY(ARRAY(SELECT UPPER(p) FROM unnest(%s::text[]) AS p))", like)


def _where(texts: Collection[str], test: str, given: list[str]) -> set[str]:
    """Those that pass the test with any of what is given, in one go, as there can be many texts."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT t FROM unnest(%s::text[]) AS t WHERE {test}", [list(texts), given])
        return {text for (text,) in cursor.fetchall()}
