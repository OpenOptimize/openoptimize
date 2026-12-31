"""The public API's internal links (docs/decisions/0206). Read only, for the same people as the
Search Console figures, and by the same code as the app's screens."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from accounts.models import Workspace
from googledata import query
from sites import addresses, inbound, linkgraph, linkreport, links_api, pagelinks
from sites.models import PageUrl, Site, SitePage

from .searchdata import _site

router = Router()

PAGE_SIZE = 100
Show = Literal["none", "few", "broken", "redirected", "deep", "words", "most"]


class ReportRow(Schema):
    page_id: UUID = Field(description="The page to act on: the one short of links, or holding the bad link.")
    address: str
    title: str
    values: dict[str, float | str | None] = Field(description="By column key. Null is not known, never 0.")
    why: str


class ReportColumn(Schema):
    key: str
    label: str
    help: str


class LinksReportOut(Schema):
    show: Show
    columns: list[ReportColumn]
    rows: list[ReportRow]
    total: int
    page: int
    pages_read: int = Field(description="How many of the site's pages were read for their links.")
    pages_listed: int
    notes: list[str] = Field(description="What to know before using these, in words.")


def _page(workspace: Workspace, site: Site, address: str) -> UUID:
    try:
        key = addresses.page_key(addresses.page_address(address))[0]
    except addresses.Refused:
        raise HttpError(404, "The site has no page at that address") from None
    found = PageUrl.objects.in_workspace(workspace).filter(key=key).values_list("page_id", flat=True)
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site.id, page_id__in=list(found))
    page_id = listed.filter(page_id__in=linkgraph.listed(workspace.id, site)).values_list(
        "page_id", flat=True
    )
    if not (first := page_id.first()):
        raise HttpError(404, "The site has no page at that address")
    return first


@router.get(
    "/sites/{site_id}/internal-links",
    response=LinksReportOut,
    summary="What to fix in a site's internal links",
)
def internal_links(request: HttpRequest, site_id: UUID, show: Show = "none", page: int = 1):
    """Pages with no or few links in the text, broken and redirected links, pages far from the home
    page, the words used to link, and the most linked. Most impressions over the last three months
    first, where there are Search Console figures."""
    workspace, site = _site(request, site_id)
    try:
        with query.answering("That took too long. Try again in a few minutes."):
            built = linkreport.build(workspace.id, site)
            figures = links_api.figures_of(workspace, site.id, list(built.nodes))
            columns, rows = linkreport.show(built, figures, show)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    page = max(page, 1)
    return {
        "show": show,
        "columns": [{"key": c.key, "label": c.label, "help": c.help} for c in columns],
        "rows": [
            {"page_id": r.page, "address": r.address, "title": r.title, "values": r.values, "why": r.why}
            for r in rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        ],
        "total": len(rows),
        "page": page,
        "pages_read": built.coverage.read,
        "pages_listed": built.coverage.listed,
        "notes": linkreport.left_out(built),
    }


@router.get("/sites/{site_id}/page-links", response=links_api.PageLinksOut, summary="A page's internal links")
def page_links(request: HttpRequest, site_id: UUID, address: str = ""):
    """The pages that link to it and what it links to, with the words used."""
    workspace, site = _site(request, site_id)
    return pagelinks.of(workspace.id, site, _page(workspace, site, address))


@router.get(
    "/sites/{site_id}/page-linkers", response=links_api.LinkersOut, summary="Pages that should link to a page"
)
def page_linkers(request: HttpRequest, site_id: UUID, address: str = ""):
    """Pages that already write its title or target keyword and don't link to it, with the sentence."""
    workspace, site = _site(request, site_id)
    found = inbound.find(workspace, site, _page(workspace, site, address))
    return links_api.linkers(workspace, found, site.id, figures=True)
