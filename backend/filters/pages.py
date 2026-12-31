"""Filters on a site's list of pages, which is put together in Python (`googledata.sitepages`).

Figures and plain text are looked at here. Patterns and anything about queries are asked of Postgres,
so both kinds of list say the same (docs/decisions/0160). A page passes a condition on queries when
Google showed it for one that does, on the dates shown, and several in one place are about the same
query."""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import Any
from uuid import UUID

from django.db import connection

from googledata import sitepages
from googledata.sitepages import Period, Row
from sites.addresses import page_key
from sites.models import PageUrl

from . import patterns
from .places import ascii_path, spelled
from .sql import Compiler
from .tree import FIELDS, NUMBER, TEXT, Group, Part, parts


def keep(
    rows: list[Row], group: Group, workspace: Any, site_id: UUID, periods: list[Period] | None
) -> list[Row]:
    if not group or not rows:
        return rows
    group = _together(group)
    known: dict[int, Collection[UUID]] = {}
    _look_up(group, rows, workspace, site_id, periods, known)
    return [row for row in rows if _passes(group, row, known)]


def _of_queries(item: Part | Group) -> bool:
    return all(part.dimension == "query" for part in parts(item))


def _together(group: Group) -> Group:
    """What all has to hold of queries as one group, so that it is about one query."""
    items = tuple(_together(item) if isinstance(item, Group) else item for item in group.items)
    group = Group(group.join, items)
    if group.join == "any":
        return group
    asked = tuple(item for item in items if _of_queries(item))
    rest = tuple(item for item in items if not _of_queries(item))
    return Group("all", (*rest, Group("all", asked))) if asked else group


def _look_up(
    item: Part | Group, rows, workspace, site_id, periods, known: dict[int, Collection[UUID]]
) -> None:
    """The pages that pass each part that only Postgres can judge."""
    if _of_queries(item):
        # Without figures, nobody can say.
        known[id(item)] = _shown_for(item, workspace, site_id, periods) if periods else ()
    elif isinstance(item, Group):
        for each in item.items:
            _look_up(each, rows, workspace, site_id, periods, known)
    elif FIELDS[item.on][0] == TEXT:
        texts = {row.id: _text(row, item.on) for row in rows}
        if item.test == "matches":
            found = matching(set(texts.values()), item.values)
            passes = found.__contains__
        else:
            passes = _address(item) if item.on == "address" else _said(item)
        known[id(item)] = {id_ for id_, text in texts.items() if passes(text) != item.negative}


def _shown_for(item: Part | Group, workspace, site_id, periods: list[Period]) -> set[UUID]:
    group = item if isinstance(item, Group) else Group("all", (item,))
    asked = Compiler(workspace, site_id).counted(group)
    found = sitepages.of_queries(workspace, site_id, periods[0]).filter(asked.rows)
    keys = set(found.order_by().values_list("address__key", flat=True).distinct())
    urls = PageUrl.objects.in_workspace(workspace).values_list("key", "page_id")
    return {page_id for key, page_id in urls if key in keys}


def matching(texts: Collection[str], written: Collection[str]) -> set[str]:
    """Those of the texts any of the patterns is found in, told by Postgres."""
    found: set[str] = set()
    with connection.cursor() as cursor:
        for one in written:
            pattern = patterns.read(one)
            sign = "~" if pattern.capitals else "~*"
            cursor.execute(
                f"SELECT t FROM unnest(%s::text[]) AS t WHERE t {sign} %s", [list(texts), pattern.text]
            )
            found.update(text for (text,) in cursor.fetchall())
    return found


def _text(row: Row, on: str) -> str:
    return {"title": row.title or row.address, "address": row.address, "keyword": row.target.keyword}[on]


def _passes(item: Part | Group, row: Row, known: dict[int, Collection[UUID]]) -> bool:
    if id(item) in known:
        return row.id in known[id(item)]
    if isinstance(item, Group):
        return (all if item.join == "all" else any)(_passes(each, row, known) for each in item.items)
    value = row.value(item.on)
    if FIELDS[item.on][0] == NUMBER:
        return item.holds(value)
    return (value in item.values) != item.negative


def _said(part: Part) -> Callable[[str], bool]:
    values = [value.casefold() for value in part.values]
    if part.test in ("is", "in"):
        wanted = set(values)
        return lambda text: text.casefold() in wanted
    return lambda text: _any(part, text.casefold(), values)


def _address(part: Part) -> Callable[[str], bool]:
    typed = [spelled(value, whole=part.test != "starts_with") for value in part.values]
    if part.test in ("is", "in"):
        keys, paths = {s.key for s in typed if s.key}, {s.path for s in typed if s.path}

        def one_of(address: str) -> bool:
            key, _host, path = page_key(address)
            return ascii_path(key) in keys or ascii_path(path) in paths

        return one_of
    if part.test == "starts_with":
        starts = tuple(s.key.casefold() for s in typed if s.key)
        under = tuple(s.path.casefold() for s in typed if s.path)

        def begins(address: str) -> bool:
            key, _host, path = page_key(address)
            return ascii_path(key).casefold().startswith(starts) or ascii_path(path).casefold().startswith(
                under
            )

        return begins
    values = [ascii_path(value).casefold() for value in part.values]
    return lambda address: _any(part, ascii_path(address).casefold(), values)


def _any(part: Part, text: str, values: list[str]) -> bool:
    tests = {"contains": str.__contains__, "starts_with": str.startswith, "ends_with": str.endswith}
    return any(tests[part.test](text, value) for value in values)
