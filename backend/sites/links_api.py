"""A site's internal links, as the app reads them. See docs/decisions/0205 to 0209."""

from __future__ import annotations

from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed

from . import linkgraph, pagelinks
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
