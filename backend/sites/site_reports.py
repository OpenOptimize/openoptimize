"""The internal links report (docs/decisions/0206), for the Reports screen (0150).

What is counted is in `linkreport`; this says it the way every report does.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from googledata import sitepages
from reports import registry
from reports.registry import Answer, Ask, Card, Choice, Column, Number, Report, Row
from reports.rows import matching, ordered, paged
from reports.words import counted

from . import linkreport

# Each view: what its headline counts, in one and many, and the column it is ordered by, without
# Search Console figures.
_VIEWS = {
    "none": ("page with no link in its text", "pages with no link in their text", "in_any"),
    "few": ("page with few links", "pages with few links", "in_text"),
    "broken": ("broken link", "broken links", "name"),
    "redirected": ("link through a redirect", "links through a redirect", "name"),
    "deep": ("page far from the home page", "pages far from the home page", "depth"),
    "words": ("page linked with words", "pages linked with words", "wordings"),
    "most": ("page with links to it", "pages with links to them", "in_text"),
}
# Columns first sorted from the least.
_UPWARD = {("none", "in_any"), ("few", "in_text"), ("broken", "name"), ("redirected", "name")}


def _short(address: str, home: str) -> str:
    """The path alone for an address on the site's own host."""
    parts = urlsplit(address)
    if parts.netloc != urlsplit(home).netloc:
        return address
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def _figures(ask: Ask) -> dict | None:
    if not ask.periods or _coming_in(ask):
        return None
    return sitepages.figures_by_page(ask.workspace, ask.site.id, ask.periods[:1])


def _coming_in(ask: Ask) -> bool:
    """An import lists days before it reads them, and a page would show 0 impressions until then."""
    if not sitepages.standing(ask.workspace, ask.site.id).importing:
        return False
    start, end = ask.periods[0]
    missing = sitepages.left_out(ask.workspace, ask.site.id, ask.periods[:1])["missing"]
    return len(missing) * 4 > (end - start).days + 1


def _rows(ask: Ask, which: str, columns: list, found: list) -> list[Row]:
    home = ask.site.home
    rows = []
    for row in found:
        values = {c.key: row.values.get(c.key) for c in columns}
        name = _short(row.address, home)
        for key in ("link", "final"):
            if values.get(key):
                values[key] = _short(values[key], home)
        # A page with several bad links is on several rows, each needing its own name.
        if "link" in values:
            name = f"{name} → {values['link']}"
        rows.append(Row(name, "page", values, row.address, row.why))
    return rows


def _card(built: linkreport.Built, which: str, total: int) -> Card:
    one, many, _ = _VIEWS[which]
    cover = built.coverage
    if not cover.read:
        return Card(None, many, "Read the site’s pages to see its links.")
    if which == "deep" and built.home is None:
        return Card(None, many, "The home page wasn’t read, so clicks from it aren’t known.")
    said = f"From the links on {cover.read:,} of {counted(cover.listed, 'page')}."
    if which in ("broken", "redirected") and built.unchecked:
        said += f" {counted(built.unchecked, 'address', 'addresses')} not checked."
    return Card(total, one if total == 1 else many, said)


def work(ask: Ask) -> Answer:
    which, few, deep = ask.settings["show"], ask.settings["few"], ask.settings["deep"]
    built = linkreport.build(ask.workspace.id, ask.site)
    figures = _figures(ask)
    columns, found = linkreport.show(built, figures, which, few=few, deep=deep)
    rows = _rows(ask, which, columns, found)

    listing = ask.listing
    keys = {"name", *(c.key for c in columns)}
    if listing.sort in keys:
        sort, down = listing.sort, listing.descending
        down = down if down is not None else sort not in ("name", "link", "final", "place", "words")
    else:
        sort = _VIEWS[which][2] if which == "most" or figures is None else "impressions"
        down = (which, sort) not in _UPWARD
    match = matching(rows, listing.search)
    total = len(match)
    in_order = ordered(match, sort, down, ties="impressions")
    # A page with no path to it at all is the farthest, and would otherwise come last.
    if which == "deep" and sort == "depth" and down:
        in_order.sort(key=lambda r: r.values.get("depth") is not None)
    return Answer(
        card=_card(built, which, len(rows)),
        columns=[Column(c.key, c.label, c.kind, c.help) for c in columns],
        rows=paged(in_order, listing),
        on="page",
        total=total,
        sort=sort,
        descending=down,
        how=_how(which, few, deep),
        left_out=linkreport.left_out(built),
        empty=_empty(built, which),
    )


def _empty(built: linkreport.Built, which: str) -> str:
    if not built.coverage.read:
        return "Read the site’s pages to see its links"
    if which == "deep" and built.home is None:
        return "The home page wasn’t read"
    return f"No {_VIEWS[which][1]}"


def _how(which: str, few: int, deep: int) -> list[str]:
    said = ["Links are read from the site’s own pages, and count only between pages the site lists."]
    text = "A link is in the text when it is in the page’s main text, not a menu, header, footer or sidebar."
    by_view = {
        "none": [text, "Pages that no other page read links to in its text. The home page is left out."],
        "few": [text, f"Pages that 1 to {few} other pages link to in their text, and that Google showed."],
        "broken": ["Links to an address that answers 404 or 410, one row for each page holding one."],
        "redirected": ["Links to an address that sends the reader on, one row for each page holding one."],
        "deep": [f"Pages {deep} or more links from the home page, or with no path from it, by any link."],
        "words": [text, "The words of links in other pages’ text."],
        "most": [text, "Pages by how many other pages link to them."],
    }
    ten = "Ten links from one page count as one."
    return [*said, *by_view[which], *([] if which in ("broken", "redirected") else [ten])]


REPORT = Report(
    key="internal-links",
    title="Internal links",
    about="Pages short of links, broken links and the words used to link",
    order=2000,
    work=work,
    settings=(
        Choice("show", "Show", "none", linkreport.SHOWS),
        Number("few", "Few means up to", 2, 1, 100),
        Number("deep", "Far means at least", 4, 2, 50, help="Links to follow from the home page."),
    ),
    needs_search=False,
)

registry.add(REPORT)
