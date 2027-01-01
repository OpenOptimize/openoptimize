"""Core Web Vitals for a site and its pages, for owners and admins, as they stand beside clicks
from Search Console (docs/decisions/0071). See docs/decisions/0199."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts.access import Action
from accounts.api import allowed, refusal
from googledata import connections, properties
from sites.models import Site

from . import listing, reading

router = Router(auth=django_auth)

GONE = "That site no longer exists. Reload and try again."
PAGE_GONE = "That page is no longer in the site."
NO_KEY = "This install has no Google key for Core Web Vitals."
PAGE_SIZE = 50
Rating = Literal["", "good", "improve", "poor"]


class RatingsOut(Schema):
    lcp: Rating
    inp: Rating
    cls: Rating


class WeekOut(Schema):
    """The 28 days up to `day`."""

    day: date
    lcp: float | None
    inp: float | None
    cls: float | None


class FiguresOut(Schema):
    state: listing.State
    lcp: int | None
    inp: int | None
    cls: float | None


class VitalsOut(FiguresOut):
    ratings: RatingsOut
    # The parts of visits that were good, needed improving and were poor.
    spread: dict[str, list[float]]
    first_day: date | None
    last_day: date | None
    # The address the figures are for, when it isn't the one asked about.
    measured: str
    checked: datetime | None
    error: Literal["", "no-answer", "bad-address"]
    history: list[WeekOut]


class BothOut(Schema):
    phone: VitalsOut
    desktop: VitalsOut


class CountsOut(Schema):
    passes: int
    fails: int
    unsure: int
    none: int
    unknown: int


class ShareOut(Schema):
    pages: CountsOut
    # Of the last 28 days with figures. None without Search Console's.
    clicks: CountsOut | None


class SharesOut(Schema):
    phone: ShareOut
    desktop: ShareOut


class StandingOut(Schema):
    # Whether the install has a key to ask Google with.
    ready: bool
    on: bool
    reading: bool
    problem: Literal["", "key", "api-off", "quota", "unreachable"]
    pages: int
    # The host all the site's figures together are for.
    origin: str
    site: BothOut
    shares: SharesOut


class RowOut(FiguresOut):
    id: UUID
    address: str
    title: str
    clicks: int | None
    ratings: RatingsOut


class ListOut(Schema):
    rows: list[RowOut]
    total: int
    page: int
    page_size: int


class PageOut(BothOut):
    id: UUID
    address: str
    title: str
    clicks: int | None


class AutomaticIn(Schema):
    on: bool


def _site(workspace, site_id: UUID) -> Site:
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise HttpError(404, GONE)
    return site


@router.get("/sites/{site_id}/web-vitals", response=StandingOut)
def get_standing(request: HttpRequest, site_id: UUID):
    """How the whole site does, and what part of its pages and clicks pass."""
    workspace = allowed(request, Action.MANAGE).workspace
    return listing.standing(workspace, _site(workspace, site_id))


@router.put("/sites/{site_id}/web-vitals/automatic", response=StandingOut)
def set_automatic(request: HttpRequest, site_id: UUID, payload: AutomaticIn):
    """Have Google asked about the site and its pages each week from now on, or no more."""
    workspace = allowed(request, Action.MANAGE).workspace
    _change(lambda: reading.switch(workspace, request.user.pk, site_id, payload.on))
    return listing.standing(workspace, _site(workspace, site_id))


@router.post("/sites/{site_id}/web-vitals/again", response={202: StandingOut})
def try_again(request: HttpRequest, site_id: UUID):
    """Go on now, after what was in the way is put right."""
    workspace = allowed(request, Action.MANAGE).workspace
    _change(lambda: reading.again(workspace, request.user.pk, site_id))
    return Status(202, listing.standing(workspace, _site(workspace, site_id)))


def _change(work) -> None:
    try:
        work()
    except properties.Gone:
        raise HttpError(404, GONE) from None
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except reading.NoKey:
        raise HttpError(400, NO_KEY) from None


@router.get("/sites/{site_id}/web-vitals/pages", response=ListOut)
def list_pages(
    request: HttpRequest,
    site_id: UUID,
    form: Literal["phone", "desktop"] = "phone",
    q: Annotated[str, Field(max_length=200)] = "",
    state: Literal["", listing.State] = "",
    sort: listing.Sort | None = None,
    direction: Literal["", "asc", "desc"] = "",
    page: Annotated[int, Query(ge=1)] = 1,
):
    """The site's pages with their figures on one kind of device."""
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    everything = listing.everything(workspace, site_id)
    sort = sort or ("clicks" if any(row.clicks is not None for row in everything) else "title")
    # The slowest first, as those are what someone sorts by a figure to find.
    descending = direction == "desc" if direction else sort != "title"
    rows = listing.ordered(listing.narrowed(everything, q, form, state), sort, form, descending)
    # The last page when the one asked for has gone, as rows leave a filtered list.
    page = min(page, max(1, -(-len(rows) // PAGE_SIZE)))
    return {
        "rows": [
            {
                **listing.shown(row.known.get(form), whole=False),
                "id": row.id,
                "address": row.address,
                "title": row.title,
                "clicks": row.clicks,
            }
            for row in rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        ],
        "total": len(rows),
        "page": page,
        "page_size": PAGE_SIZE,
    }


@router.get("/sites/{site_id}/web-vitals/pages/{page_id}", response=PageOut)
def get_page(request: HttpRequest, site_id: UUID, page_id: UUID):
    """One page's figures on both kinds of device, and how they went."""
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    found = listing.one(workspace, site_id, page_id)
    if found is None:
        raise HttpError(404, PAGE_GONE)
    return found
