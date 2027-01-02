"""Filters on a list `googledata.query` answers. See docs/decisions/0160.

A condition on a page, a query, a country or a device says which of Google's rows are counted, so it
changes the totals and every list. One on a figure picks rows of the list. The two can only be
joined by "or" when the condition is on what the list itself is of: a query has 10 clicks or it
contains a word, but no row of a list of queries is both in one country and out of it."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from django.db.models import Q, QuerySet
from django.db.models.expressions import RawSQL

from googledata.models import SearchAddress, SearchQuery
from googledata.properties import of_site
from googledata.query import Narrow

from . import brands, groups, patterns, words
from .models import BrandWords, SiteGroup
from .places import ascii_path, spelled
from .tree import DIMENSIONS, FIELDS, NONE, Group, Part, Refused, parts

NEVER = Q(pk__in=[])
# An empty Q would be dropped from an "any", and take what it lets in with it.
ALWAYS = ~NEVER


@dataclass(frozen=True)
class Split:
    """Which rows are counted, and which rows of the list are shown."""

    rows: Group = NONE
    listed: Group = NONE


def split(group: Group) -> Split:
    """Conditions on figures and on nothing else can be told from the rest wherever all must hold."""
    if group.join == "any":
        return Split(rows=group) if not _figures(group) else Split(listed=group)
    rows = [item for item in group.items if not _figures(item)]
    listed = [item for item in group.items if _figures(item)]
    return Split(Group("all", tuple(rows)), Group("all", tuple(listed)))


def _figures(item: Part | Group) -> bool:
    return any(part.dimension is None for part in parts(item))


@dataclass(frozen=True)
class Compiler:
    workspace: object
    site_id: object
    _known: dict = field(default_factory=dict, compare=False)

    def counted(self, group: Group) -> Narrow:
        """Only these rows are counted."""
        if not group:
            return Narrow()
        needs = frozenset(DIMENSIONS[part.on] for part in parts(group))
        if group.join == "all":
            # Each looked up apart, so the database does it once for each query or page and not for
            # each of their days.
            rows = Q()
            for item in self._joined(group.items):
                rows &= self._apart(item)
        else:
            rows = self._apart(group)
        return Narrow(needs=needs, rows=rows)

    def listed(self, group: Group, by: str | None) -> Narrow:
        """Only these rows of a list split by `by` are shown."""
        if not group:
            return Narrow()
        for part in parts(group):
            if part.dimension not in (None, by):
                raise Refused(
                    f"“{FIELDS[part.on][1]}” can't be joined with a metric by “or” in this list. "
                    "Put them in separate filters, or choose another list."
                )
        metrics = frozenset(part.on for part in parts(group) if part.dimension is None)
        return Narrow(shown=self._q(group, self._shown), metrics=metrics)

    def _joined(self, items: tuple[Part | Group, ...]) -> list[Part | Group]:
        """Those on one dimension as one group, and the rest as they are."""
        of: dict[str, list[Part | Group]] = {}
        rest: list[Part | Group] = []
        for item in items:
            on = {DIMENSIONS[part.on] for part in parts(item)}
            if len(on) == 1:
                of.setdefault(on.pop(), []).append(item)
            else:
                rest.append(item)
        return [*(Group("all", tuple(found)) for found in of.values()), *rest]

    def _apart(self, item: Part | Group) -> Q:
        on = {DIMENSIONS[part.on] for part in parts(item)}
        if on == {"query"}:
            return Q(query__in=self._ids(SearchQuery, self._q(item, self._query)))
        if on == {"page"}:
            return Q(address__in=self._ids(SearchAddress, self._q(item, self._page)))
        return self._q(item, self._row)

    def _ids(self, model, where: Q) -> QuerySet:
        rows = model.objects.in_workspace(self.workspace).filter(property__in=self._properties())
        return rows.filter(where).values("id")

    @property
    def places(self) -> groups.Places:
        if "places" not in self._known:
            self._known["places"] = groups.Places(self.workspace, self.site_id)
        return self._known["places"]

    def _page(self, part: Part, at: str = "") -> Q:
        if part.on in groups.GROUPED:
            return among(f"{at}id", self.places.passing(part).addresses)
        return address_q(part, at)

    def in_group(self, row: SiteGroup, at: str = "") -> Q:
        """The searches in a keyword group, saved or not."""
        rules = groups.rules_of(row)
        # A group without rules has only what was added, and not everything.
        found = self._q(rules, lambda part: self._query(part, at)) if rules else NEVER
        if row.added:
            found |= any_case(f"{at}query", row.added)
        if row.removed:
            found &= ~any_case(f"{at}query", row.removed)
        return found

    def _query(self, part: Part, at: str = "") -> Q:
        if part.on == "query_group":
            found = NEVER
            for row in groups.named(self.workspace, self.site_id, part):
                with groups.naming(row):
                    found |= self.in_group(row, at)
            return _signed(part, found)
        if part.on != "branded":
            return query_q(part, at)
        if "branded" not in self._known:
            self._known["branded"] = self._branded()
        if len(set(part.values)) > 1:
            return NEVER if part.negative else ALWAYS
        found = among(f"{at}id", self._known["branded"])
        return found if ("yes" in part.values) != part.negative else ~found

    def _branded(self) -> list[int]:
        own = BrandWords.objects.in_workspace(self.workspace).filter(site_id=self.site_id).first()
        if own is None or not own.words:
            raise Refused("Add this site's brand words first. They're on Search Console, under Branded.")
        every = SearchQuery.objects.in_workspace(self.workspace).filter(property__in=self._properties())
        return brands.matched(every.values_list("id", "query").iterator(), own.words, own.never)

    def _properties(self) -> list:
        if "properties" not in self._known:
            self._known["properties"] = [p.id for p in of_site(self.workspace, self.site_id)]
        return self._known["properties"]

    def _row(self, part: Part) -> Q:
        if part.dimension == "query":
            return self._query(part, "query__")
        if part.dimension == "page":
            return self._page(part, "address__")
        return _signed(part, Q((f"{part.on}__in", part.values)))

    def _shown(self, part: Part) -> Q:
        if part.dimension is None:
            # As the list of pages has it, rounded: 3.004 is a position of 3.
            found = Q()
            if part.low is not None:
                found &= Q((f"at_{part.on}__gte", _edge(part.on, part.low, up=False)))
            if part.high is not None:
                found &= Q((f"at_{part.on}__lte", _edge(part.on, part.high, up=True)))
            return found
        if part.dimension == "page":
            # A list of pages is grouped by the address alone.
            matching = self._ids(SearchAddress, self._page(part)).values("address")
            return Q(address__address__in=matching)
        if part.on in ("branded", "query_group"):
            # Nor is one of queries by anything but the text.
            matching = self._ids(SearchQuery, self._query(part)).values("query")
            return Q(query__query__in=matching)
        return self._row(part)

    def _q(self, item: Part | Group, of: Callable[[Part], Q]) -> Q:
        if isinstance(item, Part):
            return of(item)
        found = Q()
        for each in item.items:
            q = self._q(each, of)
            found = found & q if item.join == "all" else found | q
        return found


def among(field: str, ids: list[int]) -> Q:
    """As one value however many there are: Postgres takes no more than 65,535."""
    return Q((f"{field}__in", RawSQL("SELECT unnest(%s::bigint[])", (ids,))))


def any_case(field: str, texts: Sequence[str]) -> Q:
    """Any of these, made small by Postgres on both sides: Python does it otherwise for some letters."""
    return Q((f"{field}__lower__in", RawSQL("SELECT lower(unnest(%s::text[]))", (list(texts),))))


def _edge(on: str, limit: float, *, up: bool) -> float:
    """The last figure, before it is rounded, that is inside a limit once Python has rounded it. The
    limit moves and not the figure, because Postgres rounds an exact half the other way."""
    places = 4 if on == "ctr" else 2 if on.startswith("position") else None
    if places is None or abs(limit) > 1e9:
        return limit
    way = math.inf if up else -math.inf

    def inside(figure: float) -> bool:
        return round(figure, places) <= limit if up else round(figure, places) >= limit

    nearest = round(limit, places)
    if not inside(nearest):
        nearest += -(10**-places) if up else 10**-places
    edge = round(nearest, places) + (0.5 if up else -0.5) * 10**-places
    while not inside(edge):
        edge = math.nextafter(edge, -way)
    while inside(further := math.nextafter(edge, way)):
        edge = further
    return edge


def _signed(part: Part, found: Q) -> Q:
    return ~found if part.negative else found


def _matching(at: str, values: tuple[str, ...]) -> Q:
    found = Q()
    for value in values:
        pattern = patterns.read(value)
        found |= Q((f"{at}__{'regex' if pattern.capitals else 'iregex'}", pattern.text))
    return found


def counted_words(part: Part) -> str | None:
    """A pattern for a query with so many words, or None when no number is within the limits."""
    # A count of words can only be a whole number, so 4.5 at least is 5.
    low = 1 if part.low is None else max(int(-(-part.low // 1)), 1)
    high = "" if part.high is None else int(part.high // 1)
    if high != "" and high < low:
        return None
    return rf"^\s*\S+(\s+\S+){{{min(low - 1, 255)},{min(high - 1, 255) if high else ''}}}\s*$"


def query_q(part: Part, at: str = "") -> Q:
    """For `SearchQuery` itself, or with `at` for rows that name one."""
    text = f"{at}query"
    if part.on == "query_words":
        pattern = counted_words(part)
        return NEVER if pattern is None else Q((f"{text}__regex", pattern))
    if part.on == "query_is":
        found = Q()
        for kind in part.values:
            found |= Q((f"{text}__iregex", words.KINDS[kind]))
        return _signed(part, found)
    return _signed(part, text_q(part, text))


def text_q(part: Part, text: str) -> Q:
    if part.test in ("is", "in"):
        return any_case(text, part.values)
    if part.test == "matches":
        return _matching(text, part.values)
    lookup = {"contains": "icontains", "starts_with": "istartswith", "ends_with": "iendswith"}[part.test]
    found = Q()
    for value in part.values:
        found |= Q((f"{text}__{lookup}", value))
    return found


def address_q(part: Part, at: str = "") -> Q:
    """For `SearchAddress` itself, or with `at` for rows that name one."""
    if part.test == "matches":
        return _signed(part, _matching(f"{at}address", part.values))
    found = Q()
    if part.test in ("is", "in"):
        typed = [spelled(value) for value in part.values]
        found |= Q((f"{at}key__in", [s.key for s in typed if s.key]))
        found |= Q((f"{at}path__in", [s.path for s in typed if s.path]))
        return _signed(part, found)
    for value in part.values:
        if part.test == "starts_with":
            typed_ = spelled(value, whole=False)
            found |= (
                Q((f"{at}path__istartswith", typed_.path))
                if typed_.path
                else Q((f"{at}key__istartswith", typed_.key))
            )
        else:
            lookup = "icontains" if part.test == "contains" else "iendswith"
            found |= Q((f"{at}address__{lookup}", ascii_path(value)))
    return _signed(part, found)
