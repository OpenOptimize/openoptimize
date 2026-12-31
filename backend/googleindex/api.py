"""Whether Google has a site's pages in its index, for owners and admins, as everything from
Search Console is (docs/decisions/0071). See docs/decisions/0195."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed, refusal
from googledata import connections, properties

from . import checking

router = Router(auth=django_auth)

GONE = "That site no longer exists. Reload and try again."
NO_PROPERTY = "Choose the site's Search Console property first. Google is asked through it."


class ThroughOut(Schema):
    """The pages checked through one of the site's Search Console properties."""

    site_url: str
    pages: int
    # How many of these pages can be checked by themselves in a day, as the property's allowance
    # is shared with every other site here that uses it.
    share: int
    # Asked about by themselves today, whether or not Google answered.
    checked_today: int
    # What Google allows for the property in a day, and what this install has used of it today.
    limit: int
    used: int
    problem: Literal["", "connect", "reconnect", "keys", "api-off", "no-access", "quota", "unreachable"]
    paused_until: datetime | None


class CheckingOut(Schema):
    # `connect` when the site has no property to ask through.
    state: Literal["connect", "off", "on"]
    checking: bool
    next_due: datetime | None
    pages: int
    # Those Google has answered for. The rest are unknown, not left out of its index.
    checked: int
    indexed: int
    # Pages in none of the site's properties, which Google can't be asked about.
    outside: int
    # Days until every page has been checked once more. None when none can be.
    round_days: int | None
    has_figures: bool
    properties: list[ThroughOut]


class AutomaticIn(Schema):
    on: bool


@router.get("/sites/{site_id}/google-index", response=CheckingOut)
def get_checking(request: HttpRequest, site_id: UUID):
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    return checking.standing(workspace, site_id)


@router.put("/sites/{site_id}/google-index/automatic", response=CheckingOut)
def set_automatic(request: HttpRequest, site_id: UUID, payload: AutomaticIn):
    """Have Google asked about the site's pages by itself from now on, or no more."""
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        checking.switch(workspace, request.user.pk, site_id, payload.on)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except checking.NoProperty:
        raise HttpError(400, NO_PROPERTY) from None
    return checking.standing(workspace, site_id)
