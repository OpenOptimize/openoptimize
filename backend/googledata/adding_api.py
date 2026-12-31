"""Adding sites, for owners and admins. See docs/decisions/0096."""

from __future__ import annotations

from django.http import HttpRequest
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts.access import Action
from accounts.api import allowed, refusal
from sites import addresses
from sites.api import MarketIn, ScopeIn, SiteIn, SiteOut
from sites.api import add as add_sites
from sites.models import ADDRESS_MAX, SITE_NAME_MAX

from . import adding, connections, properties
from .sites_api import BEING_DELETED, PropertyIn

router = Router(auth=django_auth)

MOVED = "The Google connection changed while the site was being added. Nothing was added. Try again."
NOT_READABLE = "The connected Google account can't read that property. Nothing was added."


class FolderOut(Schema):
    home: str
    name: str
    country: str


class AboutOut(Schema):
    home: str
    name: str
    # Where most clicks come from, or null when Google can't say or no site can be for it.
    country: str | None
    # A site for each country the property has a folder for, when there are two or more.
    folders: list[FolderOut]


class NewSiteIn(Schema):
    name: str = Field(min_length=1, max_length=SITE_NAME_MAX)
    home: str = Field(min_length=1, max_length=ADDRESS_MAX)
    country: str = Field(min_length=2, max_length=2)


class AddIn(Schema):
    sites: list[NewSiteIn] = Field(min_length=1)
    # The property all of them take their figures from.
    property: PropertyIn | None = None
    # Off leaves the figures to be imported later, by someone pressing Import.
    import_figures: bool = True


@router.post("/search-console/about", response=AboutOut)
def about(request: HttpRequest, payload: PropertyIn):
    """What a property says about a site made from it. Asks Google."""
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        return adding.describe(workspace, request.user.pk, payload.level, payload.site_url)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None


def _whole(site: NewSiteIn) -> SiteIn:
    try:
        home = addresses.page_address(site.home)
    except addresses.Refused as e:
        raise HttpError(400, f"{site.home.strip()[:200]}: {e}") from None
    # Built without the schemas' checks, which would answer 500 here. `sites.api` checks it all.
    return SiteIn.model_construct(
        name=site.name,
        home=home,
        scopes=[ScopeIn.model_construct(**scope) for scope in adding.scopes_for(home)],
        markets=[MarketIn.model_construct(country=site.country, language="en", is_primary=True)],
    )


@router.post("/new-sites", response={201: list[SiteOut]})
def add(request: HttpRequest, payload: AddIn):
    """Add every site or none, give them the property, and start finding their pages and,
    unless told not to, importing their figures. None of it costs anything."""
    workspace = allowed(request, Action.MANAGE).workspace
    wanted = [_whole(site) for site in payload.sites]
    source = payload.property
    try:
        asked = (
            properties.readable(workspace, request.user.pk, source.level, source.site_url) if source else None
        )

        def adopt(made) -> None:
            if source:
                adding.adopt(
                    workspace,
                    request.user.pk,
                    made,
                    source.level,
                    source.site_url,
                    asked,
                    payload.import_figures,
                )

        return Status(201, add_sites(request, workspace, wanted, adopt))
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except properties.NotReadable:
        raise HttpError(400, NOT_READABLE) from None
    except properties.Changed:
        raise HttpError(409, MOVED) from None
    except properties.BeingDeleted:
        raise HttpError(409, BEING_DELETED) from None
