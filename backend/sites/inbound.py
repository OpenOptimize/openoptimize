"""The pages that could link to one page: they write its name or target keyword and don't link
to it (docs/decisions/0208). The scorer does all the matching; this gathers what it reads.

The page can be one of the site's, or a draft that isn't published yet, known only by what it
calls itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import batched
from uuid import UUID

from briefs import links as brief_links
from engine import scorer

from . import linkgraph
from .models import Page, PageLink, Site

# Pages whose text goes to the scorer in one call.
BATCH = 500
# Stands for the address of a draft that has none yet. Nothing is ever read from it.
UNPUBLISHED = "https://draft.invalid/"


@dataclass(frozen=True)
class Found:
    # `no_words` when nothing the page is called is its own to be linked by, or `ready`.
    state: str
    # Each a page id, address, title, the phrase, where it came from, the words and sentence.
    matches: list[dict] = field(default_factory=list)
    coverage: linkgraph.Coverage = linkgraph.Coverage(0, 0)


def find(workspace, site: Site, page_id: UUID | None, draft: dict | None = None) -> Found:
    """For the site's page `page_id`, or for `draft`: a title, a keyword and, when it has one, a
    heading. `page_id` wins when both are given."""
    coverage = linkgraph.coverage(workspace.id, site)
    pages = brief_links.pages_of(workspace, site)
    wanted = _named(workspace, pages, page_id, draft)
    target = scorer.inbound_target(wanted, pages) if wanted else None
    if target is None:
        return Found("no_words", coverage=coverage)
    sources = _sources(workspace, site, page_id)
    matches: list[dict] = []
    for ids in batched(sources, BATCH, strict=False):
        read = _read(workspace, ids)
        by_address = {page["address"]: id_ for id_, page in read}
        for match in scorer.inbound_links(target, [page for _, page in read]):
            matches.append({**match, "page": by_address[match["address"]]})
    titles = dict(
        Page.objects.in_workspace(workspace)
        .filter(id__in=[m["page"] for m in matches])
        .values_list("id", "title")
    )
    for match in matches:
        match["title"] = " ".join(titles[match["page"]].split()).removesuffix(site.title_suffix or "")
    matches.sort(key=lambda m: (m["title"].casefold(), m["address"]))
    return Found("ready", matches, coverage)


def _named(workspace, pages: list[dict], page_id: UUID | None, draft: dict | None) -> dict | None:
    """The page as the scorer reads one."""
    if page_id is not None:
        address = (
            Page.objects.in_workspace(workspace).filter(id=page_id).values_list("address", flat=True).first()
        )
        return next((p for p in pages if p["address"] == address), None)
    assert draft is not None
    anchors = [{"text": draft["title"], "sources": ["title"]}]
    if draft.get("h1"):
        anchors.append({"text": draft["h1"], "sources": ["h1"]})
    out = {"address": UNPUBLISHED, "title": draft["title"], "profile": {"anchors": anchors, "terms": []}}
    if draft.get("keyword"):
        out["keyword"] = {"text": draft["keyword"]}
    return out


def _sources(workspace, site: Site, page_id: UUID | None) -> list[UUID]:
    """The pages that could take a link: standing, read, not the page itself, and with no link to
    it in their text already."""
    pages = Page.objects.in_workspace(workspace).filter(
        id__in=linkgraph.listed(workspace.id, site), mark="", read_at__isnull=False
    )
    ids = list(pages.exclude(text="").order_by("id").values_list("id", flat=True))
    if page_id is None:
        return ids
    linking = set()
    targets = linkgraph.resolve(workspace.id, site, linkgraph.linked(workspace.id, site))
    to_it = {address for address, target in targets.items() if target.page == page_id}
    for link in linkgraph.links(workspace.id, site):
        if link.place == "text" and link.address in to_it:
            linking.add(link.source)
    return [id_ for id_ in ids if id_ != page_id and id_ not in linking]


def _read(workspace, ids) -> list[tuple[UUID, dict]]:
    """Those pages' text in blocks, and the words of the links in it already."""
    anchors: dict[UUID, list[str]] = {}
    rows = PageLink.objects.in_workspace(workspace).filter(page_id__in=ids, place="text").exclude(anchor="")
    for page_id, anchor in rows.values_list("page_id", "anchor"):
        anchors.setdefault(page_id, []).append(anchor)
    out = []
    pages = Page.objects.in_workspace(workspace).filter(id__in=ids).order_by("id")
    for id_, address, h1, headings, text in pages.values_list("id", "address", "h1", "headings", "text"):
        headed = {" ".join(h["text"].split()) for h in headings}
        title = " ".join(h1.split())
        blocks = []
        for part in filter(None, text.split("\n\n")):
            plain = " ".join(part.split())
            # No link goes in the title, and links in subheadings are not offered.
            kind = "h1" if not blocks and plain == title else "h2" if plain in headed else "p"
            blocks.append({"type": kind, "text": part})
        out.append((id_, {"address": address, "blocks": blocks, "anchors": anchors.get(id_, [])}))
    return out
