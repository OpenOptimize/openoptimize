"""Who is in a page group or has a tag, for every list that asks. See docs/decisions/0164.

A page is one page whatever addresses Google has had for it, so a rule is held against the address it
has now, and an address no page is known by is held against as it is. Lists of pages and Search
Console's rows are both answered from here, and so can't come to different pages."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any
from uuid import UUID

from briefs.models import Brief, Tag
from googledata.models import SearchAddress
from googledata.properties import of_site
from sites.models import Page, PageUrl

from . import tree
from .models import SiteGroup
from .places import address_test, ascii_path, key_of, matching, path_of, spelled
from .tree import Group, Part, Refused

PAGE, QUERY = SiteGroup.Kind.PAGE, SiteGroup.Kind.QUERY
# What is looked up here and not in the text of an address.
GROUPED = frozenset({"page_group", "tag"})
# In place of a group's id: every group that is a priority.
PRIORITY = "priority"
REMOVE = " Remove the filter that uses it."
_NAMES = {PAGE: "page group", QUERY: "keyword group"}


@dataclass(frozen=True)
class Place:
    """A page by the address it has now, or an address without one."""

    address: str
    key: str
    page: UUID | None = None
    # Every other way it has been known.
    keys: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Members:
    pages: set[UUID] = field(default_factory=set)
    # Rows of `SearchAddress`.
    addresses: list[int] = field(default_factory=list)


def named(workspace: Any, site_id: UUID, part: Part) -> list[SiteGroup]:
    """The groups a condition names. Refused when one is gone: "in none" and "in all" would both be
    wrong answers."""
    kind = PAGE if part.on == "page_group" else QUERY
    rows = SiteGroup.objects.in_workspace(workspace).filter(site_id=site_id, kind=kind)
    found: dict[UUID, SiteGroup] = {}
    for value in part.values:
        if value == PRIORITY:
            these = list(rows.filter(priority=True))
            if not these:
                raise Refused(f"No {_NAMES[kind]} is a priority yet.")
        else:
            these = list(rows.filter(id=_id(value)))
            if not these:
                raise Refused(f"That {_NAMES[kind]} was deleted.{REMOVE}")
        found.update((row.id, row) for row in these)
    return list(found.values())


@contextmanager
def naming(row: SiteGroup) -> Iterator[None]:
    """A filter by a group, or by every priority, says which one is in the way."""
    try:
        yield
    except Refused as e:
        why = str(e).removesuffix(REMOVE)
        raise Refused(f"The {_NAMES[row.kind]} “{row.name}” can't be used. {why}") from None


def _id(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def rules_of(row: SiteGroup) -> Group:
    return tree.from_json(row.rules, tree.RULES[row.kind])


class Places:
    """The site's pages and the addresses Google gave for it, looked up once for all that asks."""

    def __init__(self, workspace: Any, site_id: UUID) -> None:
        self.workspace, self.site_id = workspace, site_id

    @cached_property
    def pages(self) -> dict[UUID, Place]:
        keys: dict[UUID, set[str]] = {}
        for key, page_id in self._page_of.items():
            keys.setdefault(page_id, set()).add(key)
        rows = Page.objects.in_workspace(self.workspace).values_list("id", "address")
        return {
            id_: Place(address, key_of(address), id_, frozenset(keys.get(id_, ()))) for id_, address in rows
        }

    @cached_property
    def _page_of(self) -> dict[str, UUID]:
        return dict(PageUrl.objects.in_workspace(self.workspace).values_list("key", "page_id"))

    @cached_property
    def searched(self) -> list[tuple[int, Place]]:
        properties = [p.id for p in of_site(self.workspace, self.site_id)]
        rows = SearchAddress.objects.in_workspace(self.workspace).filter(property__in=properties)
        found = []
        for id_, address, key in rows.values_list("id", "address", "key"):
            page = self.pages.get(self._page_of[key]) if key in self._page_of else None
            found.append((id_, page or Place(address, key)))
        return found

    def passing(self, part: Part) -> Members:
        """Those that pass a condition on a group or a tag."""
        return self._members(self._test(part))

    def _members(self, passes: Callable[[Place], bool]) -> Members:
        return Members(
            {place.page for place in self.pages.values() if passes(place) and place.page},
            [id_ for id_, place in self.searched if passes(place)],
        )

    def of(self, row: SiteGroup) -> Members:
        return self._members(self.test(row))

    def _test(self, part: Part) -> Callable[[Place], bool]:
        if part.on == "tag":
            tagged = self._tagged(part)
            passes = lambda place: place.page in tagged  # noqa: E731
        elif part.on == "page_group":
            tests = []
            for row in named(self.workspace, self.site_id, part):
                with naming(row):
                    tests.append(self.test(row))
            passes = lambda place: any(test(place) for test in tests)  # noqa: E731
        elif part.test == "matches":
            every = {p.address for p in self.pages.values()} | {p.address for _, p in self.searched}
            found = matching(every, part.values)
            passes = lambda place: place.address in found  # noqa: E731
        else:
            test = address_test(part)
            passes = lambda place: test(place.address, place.key)  # noqa: E731
        return lambda place: passes(place) != part.negative

    def test(self, row: SiteGroup) -> Callable[[Place], bool]:
        """Whether a place is in the group, saved or not."""
        rules = rules_of(row)
        tests = {id(part): self._test(part) for part in tree.parts(rules)}
        added, removed = _chosen(row.added), _chosen(row.removed)

        def inside(place: Place) -> bool:
            if removed(place):
                return False
            # A group without rules has only what was added, and not everything.
            ruled = bool(rules) and tree.holds(rules, lambda part: tests[id(part)](place))
            return ruled or added(place)

        return inside

    def _tagged(self, part: Part) -> set[UUID]:
        wanted = {_id(value) for value in part.values}
        if Tag.objects.in_workspace(self.workspace).filter(id__in=wanted - {None}).count() != len(wanted):
            raise Refused(f"That tag was deleted.{REMOVE}")
        rows = Brief.objects.in_workspace(self.workspace).filter(tags__in=wanted, page__isnull=False)
        return set(rows.values_list("page_id", flat=True))


def _chosen(texts: list[str]) -> Callable[[Place], bool]:
    """Those picked by hand, by any address the page has had."""
    typed = [spelled(text) for text in texts]
    keys, paths = {s.key for s in typed if s.key}, {s.path for s in typed if s.path}
    if not keys and not paths:
        return lambda _place: False

    def one_of(place: Place) -> bool:
        for key in (place.key or place.address, *place.keys):
            key = ascii_path(key)
            if key in keys or (paths and path_of(key) in paths):
                return True
        return False

    return one_of
