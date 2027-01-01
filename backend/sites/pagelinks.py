"""One page's links inside its site: in, out, and the words used (docs/decisions/0207)."""

from __future__ import annotations

from uuid import UUID

from engine import pagefacts

from . import linkgraph
from .models import Page, Site


def of(workspace_id, site: Site, page_id: UUID) -> dict:
    """The pages that link to it and the addresses it links to, those in its text first. `out` is
    None when the page's own links aren't known."""
    targets = linkgraph.resolve(workspace_id, site, linkgraph.linked(workspace_id, site))
    coming: dict[UUID, dict] = {}
    going: dict[object, dict] = {}
    for link in linkgraph.links(workspace_id, site):
        target = targets.get(link.address)
        if target is None:
            continue
        if target.page == page_id and link.source != page_id and not target.broken:
            row = coming.setdefault(link.source, {"page": link.source, "words": [], "in_text": False})
            _count(row, link)
        if link.source == page_id and target.page != page_id:
            # A page's addresses are one page, unless one of them needs fixing.
            key = link.address if target.broken or target.redirected or not target.page else target.page
            row = going.setdefault(
                key,
                {
                    "page": target.page,
                    "address": link.address,
                    "words": [],
                    "in_text": False,
                    "status": target.status,
                    "broken": target.broken,
                    "redirected": target.redirected,
                    "final": target.final,
                },
            )
            _count(row, link)
    named = {
        id_: (address, " ".join((title or h1).split()).removesuffix(site.title_suffix or ""))
        for id_, address, title, h1 in Page.objects.in_workspace(workspace_id)
        .filter(id__in=[*coming, *(r["page"] for r in going.values() if r["page"]), page_id])
        .values_list("id", "address", "title", "h1")
    }
    for row in coming.values():
        row["address"], row["title"] = named[row["page"]]
    for row in going.values():
        row["title"] = named[row["page"]][1] if row["page"] in named else ""
    listed = Page.objects.in_workspace(workspace_id).filter(id__in=linkgraph.listed(workspace_id, site))
    known = listed.filter(
        id=page_id, mark__in=linkgraph.STANDING, links_version=pagefacts.LINKS_VERSION
    ).exists()

    def order(row: dict) -> tuple:
        return (not row["in_text"], row["title"].casefold(), row["address"])

    broken_first = sorted(going.values(), key=lambda r: (not r["broken"], not r["redirected"], *order(r)))
    cover = linkgraph.coverage(workspace_id, site)
    return {
        "into": sorted(coming.values(), key=order),
        "out": broken_first if known else None,
        "read": cover.read,
        "listed": cover.listed,
    }


def _count(row: dict, link: linkgraph.Link) -> None:
    row["in_text"] = row["in_text"] or link.place == "text"
    if link.anchor and link.anchor not in row["words"]:
        row["words"].append(link.anchor)
