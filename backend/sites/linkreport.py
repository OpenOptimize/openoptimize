"""What is worth fixing in a site's internal links (docs/decisions/0206).

Worked out from the links kept as pages are read (`linkgraph`), by fixed rules. A count of
links to a page is a count of other pages that link to it, so ten links from one page are one.
"""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from uuid import UUID

from engine import pagefacts

from . import addresses, linkgraph
from .models import Page, Site

# How many different wordings a row names.
WORDS_SHOWN = 3


@dataclass
class Node:
    """A page the site lists, and the links to and from it."""

    id: UUID
    address: str
    title: str
    # Listed, indexable and answering: a page worth linking to.
    live: bool
    # Whether its own links are known.
    read: bool
    # The other pages that link to it, in their text and anywhere on them.
    in_text: set[UUID] = field(default_factory=set)
    in_any: set[UUID] = field(default_factory=set)
    # The pages inside the site it links to, in its text and anywhere.
    out_text: set[UUID] = field(default_factory=set)
    out_any: set[UUID] = field(default_factory=set)
    # The words used to link to it, and how many links use each.
    words: Counter = field(default_factory=Counter)
    # Clicks from the home page. None when no path to it was found.
    depth: int | None = None


@dataclass
class Fault:
    """An address inside the site that is broken or goes through a redirect, and who links to it."""

    address: str
    status: int | None
    final: str
    # The pages linking to it, and those of them that do so in their text.
    sources: set[UUID] = field(default_factory=set)
    in_text: set[UUID] = field(default_factory=set)
    words: Counter = field(default_factory=Counter)


@dataclass
class Built:
    nodes: dict[UUID, Node]
    broken: list[Fault]
    redirected: list[Fault]
    coverage: linkgraph.Coverage
    home: UUID | None
    # Addresses linked inside the site that were not asked for, so may or may not work.
    unchecked: int
    # Linked addresses not yet asked for.
    waiting: frozenset[str] = frozenset()


def build(workspace_id, site: Site) -> Built:
    pages = Page.objects.in_workspace(workspace_id).filter(id__in=linkgraph.listed(workspace_id, site))
    fields = ("id", "address", "title", "h1", "mark", "links_version", "read_at")
    nodes = {
        p["id"]: Node(
            p["id"],
            p["address"],
            " ".join((p["title"] or p["h1"]).split()),
            live=p["mark"] == "" and p["read_at"] is not None,
            read=p["links_version"] == pagefacts.LINKS_VERSION and p["mark"] in linkgraph.STANDING,
        )
        for p in pages.values(*fields).iterator(chunk_size=2000)
    }
    targets = linkgraph.resolve(workspace_id, site, linkgraph.linked(workspace_id, site))
    broken: dict[str, Fault] = {}
    redirected: dict[str, Fault] = {}
    unchecked = {address for address, t in targets.items() if not t.checked}
    worded: set[tuple[UUID, UUID, str]] = set()
    for link in linkgraph.links(workspace_id, site):
        target = targets.get(link.address)
        source = nodes.get(link.source)
        if target is None or source is None:
            continue
        in_text = link.place == "text"
        if target.broken or target.redirected:
            found = broken if target.broken else redirected
            # Two spellings of one address on a page are one link to fix.
            key = addresses.page_key(addresses.page_address(link.address))[0]
            fault = found.get(key)
            if fault is None:
                fault = found[key] = Fault(link.address, target.status, target.final)
            fault.sources.add(source.id)
            if in_text:
                fault.in_text.add(source.id)
            if link.anchor:
                fault.words[link.anchor] += 1
        page = nodes.get(target.page) if target.page else None
        if page is None or page.id == source.id or target.broken:
            continue
        page.in_any.add(source.id)
        source.out_any.add(page.id)
        if in_text:
            page.in_text.add(source.id)
            source.out_text.add(page.id)
            # What the text says to the reader: a menu's labels would drown it out.
            if link.anchor and (page.id, source.id, link.anchor) not in worded:
                worded.add((page.id, source.id, link.anchor))
                page.words[link.anchor] += 1
    home = _home(workspace_id, site, nodes)
    if home:
        _depths(nodes, home)
    return Built(
        nodes,
        list(broken.values()),
        list(redirected.values()),
        linkgraph.coverage(workspace_id, site),
        home,
        len(unchecked),
        frozenset(unchecked),
    )


def _home(workspace_id, site: Site, nodes: dict[UUID, Node]) -> UUID | None:
    try:
        address = addresses.page_address(site.home)
    except addresses.Refused:
        return None
    found = linkgraph.resolve(workspace_id, site, [address]).get(address)
    return found.page if found and found.page in nodes and nodes[found.page].read else None


def _depths(nodes: dict[UUID, Node], home: UUID) -> None:
    """The fewest clicks from the home page to each page, by any link."""
    nodes[home].depth = 0
    queue = deque([home])
    while queue:
        node = nodes[queue.popleft()]
        for next_id in node.out_any:
            page = nodes[next_id]
            if page.depth is None:
                page.depth = node.depth + 1
                queue.append(next_id)


# --- the views -----------------------------------------------------------------------------

# Each view's key and name, in the order they are offered.
SHOWS = (
    ("none", "No links in the text"),
    ("few", "Few links, seen in search"),
    ("broken", "Broken links"),
    ("redirected", "Links through a redirect"),
    ("deep", "Far from the home page"),
    ("words", "Words used to link"),
    ("most", "Most linked"),
)


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    # `count` or `text`.
    kind: str
    help: str


@dataclass
class Row:
    # The page to open: the one to link to, or the one holding the bad link.
    page: UUID
    address: str
    title: str
    # By column. None is unknown, never 0.
    values: dict
    why: str


IMPRESSIONS = Column("impressions", "Impressions", "count", "Times Google showed the page, on these dates")
CLICKS = Column("clicks", "Clicks", "count", "Clicks from Google on these dates")
IN_TEXT = Column("in_text", "Links in text", "count", "Other pages that link to it in their main text")
IN_ANY = Column("in_any", "Links anywhere", "count", "Other pages linking to it, menus and footers too")
DEPTH = Column("depth", "Clicks from home", "count", "The fewest links to follow from the home page")
WORDS = Column("words", "Words used", "text", "The words of links to it in other pages' text")


def show(built: Built, figures: dict[UUID, dict] | None, which: str, few: int = 2, deep: int = 4) -> tuple:
    """One view's columns and rows, those worth fixing first. `figures` are each page's Search
    Console figures, or None for someone who may not see them or a site with none."""

    def seen(page_id: UUID, name: str) -> int | None:
        if figures is None:
            return None
        # A page Google has nothing on was shown no times, as on the Pages screen.
        return figures[page_id][name] if page_id in figures else 0

    def said(node: Node, **values) -> dict:
        found = {"impressions": seen(node.id, "impressions"), "clicks": seen(node.id, "clicks")}
        return {**found, **values}

    def worth(columns: list[Column]) -> list[Column]:
        return ([IMPRESSIONS, CLICKS] if figures is not None else []) + columns

    def first(node: Node) -> tuple:
        return (-(seen(node.id, "impressions") or 0), len(node.in_text), node.address)

    # With no page read, "nothing links here" would be a guess about every page.
    live = sorted((n for n in built.nodes.values() if n.live and built.coverage.read), key=first)
    if which in ("broken", "redirected"):
        return _faults(built, which, worth, said, first)
    rows: list[Row] = []

    def add(node: Node, values: dict, why: str) -> None:
        rows.append(Row(node.id, node.address, node.title, said(node, **values), why))

    if which == "none":
        columns = worth([IN_ANY, DEPTH])
        for n in live:
            if not n.in_text and n.id != built.home:
                why = (
                    "No page read links to it at all."
                    if not n.in_any
                    else f"Only menus, footers or sidebars link to it, on {_pages(len(n.in_any))}."
                )
                add(n, {"in_any": len(n.in_any), "depth": n.depth}, why)
    elif which == "few":
        columns = worth([IN_TEXT, WORDS])
        for n in live:
            if 0 < len(n.in_text) <= few and (figures is None or seen(n.id, "impressions")):
                why = f"Only {_pages(len(n.in_text))} link to it in the text."
                add(n, {"in_text": len(n.in_text), "words": _words(n.words)}, why)
    elif which == "most":
        columns = worth([IN_TEXT, IN_ANY])
        for n in sorted(live, key=lambda n: (-len(n.in_text), -len(n.in_any), n.address)):
            if n.in_any:
                why = f"{_pages(len(n.in_text))} link to it in the text."
                add(n, {"in_text": len(n.in_text), "in_any": len(n.in_any)}, why)
    elif which == "deep":
        columns = worth([DEPTH, IN_TEXT])
        # Without the home page read there is nothing to count from.
        for n in live if built.home else []:
            if n.depth is None or n.depth >= deep:
                why = (
                    "No path of links from the home page was found."
                    if n.depth is None
                    else f"{n.depth} clicks from the home page."
                )
                add(n, {"depth": n.depth, "in_text": len(n.in_text)}, why)
    elif which == "words":
        columns = worth([IN_TEXT, Column("wordings", "Wordings", "count", "Different words used"), WORDS])
        for n in live:
            if n.words:
                why = ", ".join(f"“{w}” ({c})" for w, c in n.words.most_common())
                values = {"in_text": len(n.in_text), "wordings": len(n.words), "words": _words(n.words)}
                add(n, values, why)
    else:
        raise ValueError(which)
    return columns, rows


def _faults(built: Built, which: str, worth, said, first) -> tuple:
    """One row for each page and bad address, as the page is where it is fixed."""
    broken = which == "broken"
    last = (
        Column("status", "Answer", "count", "The code the address answered with")
        if broken
        else Column("final", "Ends at", "text", "Where the address sends the reader: link there instead")
    )
    columns = worth(
        [
            Column("link", "Links to", "text", "The address as the page links it"),
            last,
            Column("place", "Where", "text", "In the text, or only in a menu, footer or sidebar"),
        ]
    )
    pairs = [
        (built.nodes[source], fault)
        for fault in (built.broken if broken else built.redirected)
        for source in fault.sources
    ]
    rows = []
    for node, fault in sorted(pairs, key=lambda p: (first(p[0]), p[1].address)):
        values = {
            "link": fault.address,
            "status" if broken else "final": fault.status if broken else fault.final or None,
            "place": "Text" if node.id in fault.in_text else "Menu or footer",
        }
        why = f"Links to {fault.address}, which " + (
            f"answers {fault.status}."
            if broken
            else f"sends the reader on to {fault.final or 'another address'}."
        )
        rows.append(Row(node.id, node.address, node.title, said(node, **values), why))
    return columns, rows


def _pages(count: int) -> str:
    return "1 page" if count == 1 else f"{count} pages"


def _words(words: Counter) -> str:
    named = [w for w, _ in words.most_common(WORDS_SHOWN)]
    more = len(words) - len(named)
    return ", ".join(named) + (f" and {more} more" if more else "")


def left_out(built: Built) -> list[str]:
    """What these views can't know."""
    out = []
    cover = built.coverage
    if cover.read < cover.listed:
        out.append(
            f"Links are known for {cover.read} of {cover.listed} pages. "
            "A page with none here may be linked from one not read."
        )
    if built.unchecked:
        out.append(
            f"{built.unchecked} linked {'address was' if built.unchecked == 1 else 'addresses were'} "
            "not checked, so may or may not work."
        )
    if built.home is None:
        out.append("The home page wasn't read, so clicks from it aren't known.")
    out.append("Links added by scripts, and pictures used as links, aren’t counted as links in the text.")
    return out
