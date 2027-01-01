"""Filters on a site's list of pages, which is put together in Python (`googledata.sitepages`).

Figures and plain text are looked at here. Patterns and anything about queries are asked of Postgres,
so both kinds of list say the same (docs/decisions/0160). A page passes a condition on queries when
Google showed it for one that does, on the dates shown, and several in one place are about the same
query."""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import Any
from uuid import UUID

from googledata import sitepages
from googledata.sitepages import Period, Row
from sites.models import PageUrl

from .groups import GROUPED
from .places import address_test, any_of, key_of, matching
from .sql import Compiler
from .tree import FIELDS, NUMBER, TEXT, Group, Part, parts


def keep(
    rows: list[Row], group: Group, workspace: Any, site_id: UUID, periods: list[Period] | None
) -> list[Row]:
    if not group or not rows:
        return rows
    group = _together(group)
    known: dict[int, Collection[UUID]] = {}
    _look_up(group, rows, Compiler(workspace, site_id), periods, known)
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
    item: Part | Group, rows, compiler: Compiler, periods, known: dict[int, Collection[UUID]]
) -> None:
    """The pages that pass each part that only Postgres can judge."""
    if _of_queries(item):
        # Without figures, nobody can say.
        known[id(item)] = _shown_for(item, compiler, periods) if periods else ()
    elif isinstance(item, Group):
        for each in item.items:
            _look_up(each, rows, compiler, periods, known)
    elif item.on in GROUPED:
        known[id(item)] = compiler.places.passing(item).pages
    elif FIELDS[item.on][0] == TEXT:
        texts = {row.id: _text(row, item.on) for row in rows}
        if item.test == "matches":
            found = matching(set(texts.values()), item.values)
            passes = found.__contains__
        else:
            passes = _addressed(item) if item.on == "address" else _said(item)
        known[id(item)] = {id_ for id_, text in texts.items() if passes(text) != item.negative}


def _shown_for(item: Part | Group, compiler: Compiler, periods: list[Period]) -> set[UUID]:
    group = item if isinstance(item, Group) else Group("all", (item,))
    asked = compiler.counted(group)
    found = sitepages.of_queries(compiler.workspace, compiler.site_id, periods[0]).filter(asked.rows)
    keys = set(found.order_by().values_list("address__key", flat=True).distinct())
    urls = PageUrl.objects.in_workspace(compiler.workspace).values_list("key", "page_id")
    return {page_id for key, page_id in urls if key in keys}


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
    return lambda text: any_of(part, text.casefold(), values)


def _addressed(part: Part) -> Callable[[str], bool]:
    passes = address_test(part)
    return lambda address: passes(address, key_of(address))
