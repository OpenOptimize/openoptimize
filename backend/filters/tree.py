"""Conditions joined by and or or, the same on every screen of a site. See docs/decisions/0160.

    [part, part]                      every one holds
    {"any": [part, {"all": [...]}]}   any one holds, a group being one of them

A part is `{"on", "operator", "value"}`, with `to` for `between` and `values` for a list. Lists of
parts are how filters were first written, so addresses from before still open."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from . import patterns, words

UNREADABLE = "Those filters can't be read. Clear them and try again."
# Far more than a person writes. A pasted list is one part.
PARTS_MOST = 200
VALUES_MOST = 50_000
# Each of these is looked for inside every address or query, where a list is looked up whole.
TRIED_MOST = 200

TEXT, CHOICE, NUMBER = "text", "choice", "number"
_NOT = ("not_contains", "not_starts_with", "not_ends_with", "not_matches", "is_not", "not_in")
OPERATORS: dict[str, tuple[str, ...]] = {
    TEXT: ("contains", "starts_with", "ends_with", "is", "in", "matches", *_NOT),
    CHOICE: ("is", "is_not", "in", "not_in"),
    NUMBER: ("at_least", "at_most", "between"),
}
_CHOICES: dict[str, tuple[str, ...]] = {
    "device": ("desktop", "mobile", "tablet"),
    "query_is": tuple(words.KINDS),
    "branded": ("yes", "no"),
    "step": ("optimise", "continue"),
    "score_state": ("none", "old", "current"),
}
FIELDS: dict[str, tuple[str, str]] = {
    "query": (TEXT, "Query"),
    "query_is": (CHOICE, "Kind of query"),
    "query_words": (NUMBER, "Words in the query"),
    "branded": (CHOICE, "Branded"),
    "query_group": (CHOICE, "Keyword group"),
    "address": (TEXT, "URL"),
    "page_group": (CHOICE, "Page group"),
    "tag": (CHOICE, "Brief tag"),
    "title": (TEXT, "Title"),
    "keyword": (TEXT, "Target keyword"),
    "country": (CHOICE, "Country"),
    "device": (CHOICE, "Device"),
    "step": (CHOICE, "Next step"),
    "score": (NUMBER, "Content score"),
    "score_state": (CHOICE, "Scoring"),
    "clicks": (NUMBER, "Clicks"),
    "clicks_change": (NUMBER, "Change in clicks"),
    "impressions": (NUMBER, "Impressions"),
    "impressions_change": (NUMBER, "Change in impressions"),
    "ctr": (NUMBER, "CTR"),
    "position": (NUMBER, "Position"),
    "position_change": (NUMBER, "Change in position"),
    "keyword_position": (NUMBER, "Keyword position"),
    "queries": (NUMBER, "Queries"),
}
# What Google can split by, and so what each is a condition on.
DIMENSIONS = {
    "query": "query",
    "query_is": "query",
    "query_words": "query",
    "branded": "query",
    "query_group": "query",
    "address": "page",
    "page_group": "page",
    "tag": "page",
    "country": "country",
    "device": "device",
}
FIGURES = (
    "clicks",
    "clicks_change",
    "impressions",
    "impressions_change",
    "ctr",
    "position",
    "position_change",
)
# What each screen has to filter by. A country or device changes what is counted, which the list of
# pages can't: each page has all of its own figures there.
CONSOLE = frozenset({*DIMENSIONS, *FIGURES})
PAGES = frozenset(FIELDS) - {"country", "device"}
# What a group's own rules can use: never another group, or two could each wait for the other.
RULES = {
    "page": frozenset({"address", "tag"}),
    "query": frozenset({"query", "query_is", "query_words", "branded"}),
}


class Refused(Exception):
    """A filter that can't be used. The message says why."""


@dataclass(frozen=True)
class Part:
    on: str
    operator: str
    # Any one of them, or none of them for an operator that says not.
    values: tuple[str, ...] = ()
    low: float | None = None
    high: float | None = None

    @property
    def negative(self) -> bool:
        return self.operator in _NOT

    @property
    def test(self) -> str:
        """The operator without its not."""
        return {"is_not": "is", "not_in": "in"}.get(self.operator, self.operator.removeprefix("not_"))

    @property
    def dimension(self) -> str | None:
        return DIMENSIONS.get(self.on)

    def holds(self, value: float | None) -> bool:
        """For a number. Unknown is never within a limit."""
        return (
            value is not None
            and (self.low is None or value >= self.low)
            and (self.high is None or value <= self.high)
        )


@dataclass(frozen=True)
class Group:
    # `all` or `any`.
    join: str
    items: tuple[Part | Group, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.items)


NONE = Group("all")


def parts(item: Part | Group) -> Iterator[Part]:
    if isinstance(item, Part):
        yield item
    else:
        for each in item.items:
            yield from parts(each)


def holds(item: Part | Group, test: Callable[[Part], bool]) -> bool:
    if isinstance(item, Part):
        return test(item)
    if not item.items:
        return True
    return (all if item.join == "all" else any)(holds(each, test) for each in item.items)


def simple(group: Group) -> Group:
    """The same said with no more groups than it needs, so that what can be told apart is: an "and"
    inside an "and" is one, and a group of one thing is that thing."""
    items: list[Part | Group] = []
    for item in group.items:
        if isinstance(item, Group):
            item = simple(item)
            if len(item.items) < 2 or item.join == group.join:
                items.extend(item.items)
                continue
        items.append(item)
    if len(items) == 1:
        return items[0] if isinstance(items[0], Group) else Group("all", tuple(items))
    return Group(group.join, tuple(items))


def without_changes(group: Group) -> Group:
    """Without those by a change, which are kept for when there are fair dates to compare again."""
    items: list[Part | Group] = []
    for item in group.items:
        if isinstance(item, Group):
            item = without_changes(item)
            if item:
                items.append(item)
        elif not item.on.endswith("_change"):
            items.append(item)
    return simple(Group(group.join, tuple(items)))


def read(text: str, fields: frozenset[str], name: str = "") -> Group:
    """As it is written in an address. Refused by name when the screen has no such thing. `name` is
    the field older addresses called that."""
    try:
        found = json.loads(text or "[]")
    except (ValueError, RecursionError):
        raise Refused(UNREADABLE) from None
    if name and isinstance(found, list):
        found = [{**f, "on": name} if isinstance(f, dict) and f.get("on") == "name" else f for f in found]
    return from_json(found, fields)


def from_json(found: Any, fields: frozenset[str]) -> Group:
    group = simple(_group(found, 0))
    listed = list(parts(group))
    if len(listed) > PARTS_MOST:
        raise Refused(f"Use {PARTS_MOST} filters or fewer. A pasted list counts as one.")
    for part in listed:
        if part.on not in fields:
            raise Refused(f"This list can't be filtered by {_small(FIELDS[part.on][1])}.")
    return group


def _group(found: Any, depth: int) -> Group:
    join = "all"
    if isinstance(found, dict) and len(found) == 1 and next(iter(found)) in ("all", "any"):
        [(join, found)] = found.items()
    # One level of groups says everything two would.
    if not isinstance(found, list) or depth > 1:
        raise Refused(UNREADABLE)
    items: list[Part | Group] = []
    for each in found:
        if isinstance(each, dict) and "on" in each:
            items.append(_part(each))
        else:
            group = _group(each, depth + 1)
            if group:
                items.append(group)
    return Group(join, tuple(items))


def _part(found: dict) -> Part:
    on, operator = found.get("on"), found.get("operator")
    if (
        not isinstance(on, str)
        or on not in FIELDS
        or found.keys() - {"on", "operator", "value", "to", "values"}
        or any(isinstance(found.get(key), dict | list) for key in ("value", "to"))
    ):
        raise Refused(UNREADABLE)
    kind, name = FIELDS[on]
    if operator not in OPERATORS[kind]:
        raise Refused(f"{name} can't be filtered that way.")
    if kind == NUMBER:
        return _limits(on, operator, name, found)
    values = found["values"] if "values" in found else [found.get("value")]
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise Refused(UNREADABLE)
    # Spaces in a pattern mean something.
    cleaned = [clean(v) if operator.endswith("matches") else clean(v).strip() for v in values]
    values = tuple(dict.fromkeys(v for v in cleaned if v))
    if not values:
        raise Refused(f"The filter on {_small(name)} is empty.")
    if len(values) > VALUES_MOST:
        raise Refused(f"A list can have up to {VALUES_MOST:,} lines.")
    if kind == TEXT and operator not in ("is", "is_not", "in", "not_in") and len(values) > TRIED_MOST:
        raise Refused(f"{name} can be tried against up to {TRIED_MOST} texts at once.")
    if kind == CHOICE:
        values = tuple(v.lower() for v in values)
        if on in _CHOICES and set(values) - set(_CHOICES[on]):
            raise Refused(f"{name} can't be {', '.join(sorted(set(values) - set(_CHOICES[on])))}.")
    if operator.endswith("matches"):
        for value in values:
            try:
                patterns.read(value)
            except patterns.Unreadable as e:
                raise Refused(str(e)) from None
    return Part(on, operator, values)


def _limits(on: str, operator: str, name: str, found: dict) -> Part:
    def number(key: str) -> float:
        try:
            if isinstance(found.get(key), bool):
                raise TypeError
            value = float(found.get(key))  # type: ignore[arg-type]
        except (TypeError, ValueError, OverflowError):
            raise Refused(f"Filter {_small(name)} by a number.") from None
        if not abs(value) < 1e15:
            raise Refused(f"Filter {_small(name)} by a number.")
        # A CTR is written in percent, and kept as a part of one.
        return round(value / 100, 10) if on == "ctr" else value

    low = number("value") if operator != "at_most" else None
    high = number("value") if operator == "at_most" else number("to") if operator == "between" else None
    return Part(on, operator, low=low, high=high)


def _small(name: str) -> str:
    return name if name.isupper() else name[0].lower() + name[1:]


def tidy(text: str) -> Any:
    """Conditions as they can be stored: what `read` passes over, Postgres refuses to hold."""

    def number(said: str) -> float:
        value = float(said)
        if not math.isfinite(value):
            raise Refused("A number in these filters is too large.")
        return value

    def each(found: Any) -> Any:
        if isinstance(found, dict):
            return {clean(key): each(value) for key, value in found.items()}
        if isinstance(found, list):
            return [each(value) for value in found]
        return clean(found) if isinstance(found, str) else found

    return each(json.loads(text, parse_float=number, parse_constant=number))


def clean(value: str) -> str:
    """As an import stores it: Postgres can't hold the rest."""
    return value.replace("\x00", "").encode("utf-8", "replace").decode()
