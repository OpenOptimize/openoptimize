"""A site's internal links, as the app reads them. See docs/decisions/0205 to 0209."""

from __future__ import annotations

from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed
from googledata import sitepages

from . import inbound, linkgraph, pagelinks
from .models import Site, SitePage

router = Router(auth=django_auth)

NO_SITE = "That site is no longer there. Reload and try again."
NO_PAGE = "That page is no longer one of the site's."


class LinkInOut(Schema):
    page: UUID
    address: str
    title: str
    words: list[str]
    # False when only a menu, footer or sidebar has it.
    in_text: bool


class LinkOutOut(Schema):
    # None when no page is known at the address.
    page: UUID | None
    address: str
    title: str
    words: list[str]
    in_text: bool
    # None when the address wasn't asked for.
    status: int | None
    broken: bool
    redirected: bool
    # Where a redirect ends, when known.
    final: str


class PageLinksOut(Schema):
    into: list[LinkInOut]
    # None when the page's own links aren't known.
    out: list[LinkOutOut] | None
    # How many of the site's pages were read for their links, and how many it lists.
    read: int
    listed: int


# The dates impressions are given for.
RANGE = "91"


class LinkerOut(Schema):
    page: UUID
    address: str
    title: str
    # The page's phrase that was found, and where it came from.
    phrase: str
    source: str
    # The words to link, as the other page writes them, and their sentence.
    words: str
    sentence: str
    # None for someone who may not see Search Console figures, or with none to give.
    impressions: int | None


class LinkersOut(Schema):
    # `no_site`, `no_words` when the page has no name of its own to look for, or `ready`.
    state: str
    matches: list[LinkerOut]
    # How many of the site's pages were read for their links, and how many it lists.
    read: int
    listed: int


def figures_of(workspace, site_id: UUID, only: list[UUID]) -> dict[UUID, dict] | None:
    """Each page's Search Console figures over the last months, for those allowed to see them."""
    stand = sitepages.standing(workspace, site_id)
    if stand.first is None or stand.last is None:
        return None
    periods = sitepages.dates(stand.first, stand.last, RANGE, "none").periods
    if stand.importing:
        # An import lists days before it reads them, and a page would show 0 impressions until then.
        start, end = periods[0]
        missing = sitepages.left_out(workspace, site_id, periods[:1])["missing"]
        if len(missing) * 4 > (end - start).days + 1:
            return None
    return sitepages.figures_by_page(workspace, site_id, periods, only=only)


def linkers(workspace, found: inbound.Found, site_id: UUID, *, figures: bool) -> dict:
    """What `inbound` found, for whoever is asking: the most seen pages first."""
    seen = figures_of(workspace, site_id, [m["page"] for m in found.matches]) if figures else None
    matches = [
        {
            **m,
            # A search is only said to be one to those who may see them (decision 0122).
            "source": "other" if m["source"] == "search" and not figures else m["source"],
            # A page Google has nothing on was shown no times, as on the Pages screen.
            "impressions": None if seen is None else (seen.get(m["page"]) or {}).get("impressions", 0),
        }
        for m in found.matches
    ]
    matches.sort(key=lambda m: -(m["impressions"] or 0))
    return {
        "state": found.state,
        "matches": matches,
        "read": found.coverage.read,
        "listed": found.coverage.listed,
    }


def site_page(workspace, site_id: UUID, page_id: UUID) -> Site:
    """The site, when the page is one it lists."""
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise HttpError(404, NO_SITE)
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site.id, page_id=page_id)
    if not listed.filter(page_id__in=linkgraph.listed(workspace.id, site)).exists():
        raise HttpError(404, NO_PAGE)
    return site


@router.get("/sites/{site_id}/pages/{page_id}/links", response=PageLinksOut)
def page_links(request: HttpRequest, site_id: UUID, page_id: UUID):
    workspace = allowed(request, Action.SEE_ALL).workspace
    site = site_page(workspace, site_id, page_id)
    return pagelinks.of(workspace.id, site, page_id)


@router.get("/sites/{site_id}/pages/{page_id}/linkers", response=LinkersOut)
def page_linkers(request: HttpRequest, site_id: UUID, page_id: UUID):
    place = allowed(request, Action.SEE_ALL)
    workspace = place.workspace
    site = site_page(workspace, site_id, page_id)
    found = inbound.find(workspace, site, page_id)
    return linkers(workspace, found, site.id, figures=place.allows(Action.MANAGE))
