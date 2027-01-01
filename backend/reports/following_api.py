"""Following a search, and one followed search day by day. See docs/decisions/0157."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed, refusal
from googledata import query, sitepages, tracked
from googledata.sitepages_api import PAGE_GONE, PointOut, Range, _asked
from googledata.tracked import Tracked
from sites import addresses
from sites import api as sites_api
from sites.models import PageUrl, SitePage

from . import following
from .api import _begin, _site
from .models import SEARCH_MAX

router = Router(auth=django_auth)

NOT_A_PAGE = "That isn’t one of this site’s pages. Paste its full address."


class FollowIn(Schema):
    searches: Annotated[list[str], Field(min_length=1, max_length=5000)]
    # One of the site's pages, by its id or its address. Neither is for the whole site.
    page: UUID | None = None
    address: str = ""
    followed: bool = True


class FollowedOut(Schema):
    followed: bool


class OneIn(Schema):
    search: str = ""
    page: UUID | None = None
    range: Range = "28"


def _place(request: HttpRequest, site_id: UUID):
    place = allowed(request, Action.SEE_ALL)
    if not place.allows(Action.MANAGE):
        raise HttpError(403, refusal(Action.MANAGE))
    _site(place, site_id)
    return place


def _page_at(workspace, site_id: UUID, address: str) -> UUID:
    try:
        key = addresses.page_key(addresses.page_address(tracked.held(address).strip()))[0]
    except addresses.Refused:
        raise HttpError(400, NOT_A_PAGE) from None
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id).values("page_id")
    urls = PageUrl.objects.in_workspace(workspace).filter(key=key, page_id__in=listed)
    page = urls.values_list("page_id", flat=True).first()
    if page is None:
        raise HttpError(400, NOT_A_PAGE)
    return page


@router.get("/sites/{site_id}/followed", response=FollowedOut)
def is_followed(request: HttpRequest, site_id: UUID, search: str = ""):
    """Whether someone chose to follow a search for the whole site."""
    place = _place(request, site_id)
    return {"followed": following.follows(place.workspace, site_id, tracked.asked(search))}


@router.put("/sites/{site_id}/followed", response={204: None})
def follow(request: HttpRequest, site_id: UUID, payload: FollowIn):
    """Follow some searches, or stop."""
    place = _place(request, site_id)
    searches = [said for text in payload.searches if (said := tracked.asked(text))]
    if not searches:
        raise HttpError(400, "Type at least one search")
    if longest := next((s for s in searches if len(s) > SEARCH_MAX), None):
        raise HttpError(400, f"A search can be up to {SEARCH_MAX} characters. Shorten “{longest[:40]}…”")
    page, on = payload.page, payload.followed
    if page is None and payload.address.strip():
        page = _page_at(place.workspace, site_id, payload.address)
    target = following.targeted(place.workspace, site_id, searches, page, not on) if page else {}
    with transaction.atomic():
        _begin(request, place, site_id, Action.MANAGE)
        if page is not None:
            try:
                sites_api.page_held(place.workspace.id, site_id, page)
            except HttpError:
                if on:
                    raise HttpError(404, PAGE_GONE) from None
                # One that left the site can still be stopped, and isn't a target any more.
                target = {}
        following.decide(place.workspace, site_id, searches, page, on, target)
    return Status(204, None)


@router.get("/sites/{site_id}/followed/days", response=list[PointOut])
def get_days(request: HttpRequest, site_id: UUID, given: Query[OneIn]):
    """One search's figures on each day of the dates asked for. A day with none is one it wasn't seen on, and
    a day of None hasn't come in. Nothing at all without any figures."""
    place = _place(request, site_id)
    try:
        with query.answering():
            asked = _asked(request, site_id, given.range, "none")
            if not asked.periods or asked.stand is None or asked.stand.first is None:
                return []
            over = (asked.stand.first, asked.stand.last)
            wanted = Tracked(tracked.asked(given.search), given.page)
            rows, held = tracked.one(place.workspace, site_id, over, wanted)
            return sitepages.points(rows, asked.periods, held, daily=True)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
