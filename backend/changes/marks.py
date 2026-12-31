"""What to mark on a site's charts, from everything that knows of a change. See docs/decisions/0170.

A source is a function that gives its marks for a site and some days. Add one to `SOURCES` and it is
on every chart and in the Changes list. Nothing here is stored a second time.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from accounts.models import Workspace
from sites import addresses
from sites.models import Page, PageUrl, Site

# One query names at most this many addresses.
BATCH = 1000


@dataclass(frozen=True)
class Asked:
    workspace: Workspace
    site: Site
    # Either end can be left open.
    first: date | None = None
    last: date | None = None
    # For one of its pages alone, and what is about the whole site.
    page: UUID | None = None

    def covers(self, start: date, end: date | None) -> bool:
        """Whether any of these days was asked for. One with no end is still going on."""
        if self.last is not None and start > self.last:
            return False
        return self.first is None or end is None or end >= self.first


@dataclass
class Mark:
    kind: str
    id: str
    # Days as Google counts them (docs/decisions/0170).
    start: date
    end: date | None
    title: str
    # What it is about: these addresses, by key, or with None the whole site.
    pages: dict[str, str] | None = None
    # About more pages than it names. The title says how many.
    many: bool = False
    # The moment, for what has one.
    at: datetime | None = None
    by: str = ""
    brief: UUID | None = None
    more: dict = field(default_factory=dict)


SOURCES: dict[str, Callable[[Asked], list[Mark]]] = {}
# Sources that gave only the page's own marks when asked for a page. It may have no address by now.
OWN = ("page",)


def find(asked: Asked, kinds: Iterable[str] | None = None) -> list[Mark]:
    """The newest first. For one page: what is about it, and what is about the whole site."""
    wanted = SOURCES if kinds is None else [kind for kind in SOURCES if kind in set(kinds)]
    found = [mark for kind in wanted for mark in SOURCES[kind](asked)]
    if asked.page is not None:
        urls = PageUrl.objects.in_workspace(asked.workspace).filter(page_id=asked.page)
        keys = set(urls.values_list("key", flat=True))
        found = [mark for mark in found if mark.pages is None or mark.kind in OWN or keys & mark.pages.keys()]
    # The order never depends on which source answered first.
    found.sort(key=lambda m: (m.start, m.at.timestamp() if m.at else 0.0, m.kind, m.id), reverse=True)
    return found


def name_of(page: Page) -> str:
    """As the Pages list has it."""
    return " ".join((page.title or page.h1).split())


def key_of(address: str) -> str | None:
    """The address as `PageUrl` spells it, or None for one no site could hold."""
    try:
        return addresses.page_key(addresses.page_address(address))[0]
    except addresses.Refused:
        return None


def pages_of(workspace: Workspace, found: list[Mark]) -> dict[str, Page]:
    """The page that has each address now. An address nobody has read yet has none."""
    keys = sorted({key for mark in found for key in mark.pages or ()})
    pages: dict[str, Page] = {}
    for n in range(0, len(keys), BATCH):
        urls = (
            PageUrl.objects.in_workspace(workspace)
            .filter(key__in=keys[n : n + BATCH], page__workspace=workspace)
            .select_related("page")
            .only("key", "page__id", "page__address", "page__title", "page__h1")
        )
        pages.update({url.key: url.page for url in urls})
    return pages


def shown(workspace: Workspace, found: list[Mark], *, sends_whole: bool = True) -> list[dict]:
    """The marks as the app gives them, each page once under the address it has now. Without
    `sends_whole`, a send says no more than its brief's history does to people who only read."""
    page_of = pages_of(workspace, found)
    said = []
    for mark in found:
        pages: dict[str, dict] = {}
        for key, address in (mark.pages or {}).items():
            page = page_of.get(key)
            pages[str(page.id) if page else key] = (
                {"id": page.id, "title": name_of(page), "address": page.address}
                if page
                else {"id": None, "title": "", "address": address}
            )
        whole = sends_whole or mark.kind != "send"
        said.append(
            {
                "kind": mark.kind,
                "id": mark.id,
                "start": mark.start,
                "end": mark.end,
                "title": mark.title,
                "whole_site": mark.pages is None and not mark.many,
                "pages": sorted(pages.values(), key=lambda p: (p["title"] or p["address"], p["address"])),
                "at": mark.at,
                "by": mark.by if whole else "",
                "brief": mark.brief,
                **(mark.more if whole else {}),
            }
        )
    return said
