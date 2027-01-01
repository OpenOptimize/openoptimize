"""Whether Google has a site's pages in its index, for owners and admins, as everything from
Search Console is (docs/decisions/0071). See docs/decisions/0195."""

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

from . import allowance, checking, chosen, listing, sitemaps

router = Router(auth=django_auth)

GONE = "That site no longer exists. Reload and try again."
PAGE_GONE = "That page is no longer in the site."
BUSY = "The pages chosen before are still being checked. Wait for those first."
PAGE_SIZE = 50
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


class NowOut(Schema):
    """The pages someone last chose to check, while they are being checked or if it failed."""

    state: Literal["queued", "running", "done", "failed"]
    total: int
    done: int
    error: str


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
    # Pages in one of them that Google hasn't answered for yet.
    waiting: int
    # Days until every page has been checked once more. None when none can be.
    round_days: int | None
    has_figures: bool
    properties: list[ThroughOut]
    now: NowOut | None


class AutomaticIn(Schema):
    on: bool


class ChosenIn(Schema):
    pages: list[UUID] = Field(min_length=1, max_length=allowance.A_DAY)


Stands = Literal["indexed", "not-indexed", "unknown"]


class RowOut(Schema):
    id: UUID
    address: str
    title: str
    # `unknown` until Google has answered for the page.
    status: Stands
    # In Google's words.
    reason: str
    # In the last 28 days with figures. None without any.
    clicks: int | None
    crawled: datetime | None
    checked: datetime | None
    changed: datetime | None
    # The address Google shows instead of this one, and the one the page names. Empty when it is this one.
    google_address: str
    own_address: str
    rich: str
    rich_types: list[str]
    # When it was first seen out of the index after being in it, and what wants looking at.
    dropped: datetime | None
    needs: list[listing.Need]
    # The property it is asked about through, whose allowance it uses. Empty when none has it.
    site_url: str


class ReasonOut(Schema):
    reason: str
    indexed: bool
    pages: int
    # What it means. Empty for one we don't know.
    meaning: str


class NeedOut(Schema):
    need: listing.Need
    # None when it can't be said: the site's sitemaps have not been read, say.
    pages: int | None
    # There may be more than that.
    least: bool
    # What is missing is Search Console's figures.
    figures: bool


class DayOut(Schema):
    day: date
    pages: int
    checked: int
    indexed: int


class CountsOut(Schema):
    indexed: int
    not_indexed: int
    unknown: int


class ListOut(Schema):
    rows: list[RowOut]
    total: int
    page: int
    page_size: int
    # Of every page of the site, whatever the list is narrowed to.
    counts: CountsOut
    reasons: list[ReasonOut]
    needs: list[NeedOut]
    # The address of the sitemap the list is narrowed to. Empty when it is to none, or that has gone.
    sitemap: str
    days: list[DayOut]


class IssueOut(Schema):
    message: str
    error: bool


class RichOut(Schema):
    type: str
    items: int
    issues: list[IssueOut]


class ChangeOut(Schema):
    seen: datetime
    # The address it was about, when the page has moved since.
    address: str
    status: Stands
    reason: str
    google_address: str
    own_address: str
    robots: str
    indexing: str
    fetch: str
    rich: str


class PageOut(Schema):
    row: RowOut
    meaning: str
    robots: str
    indexing: str
    fetch: str
    crawled_as: str
    google_canonical: str
    user_canonical: str
    first_checked: datetime | None
    error: str
    sitemaps: list[str]
    linked_from: list[str]
    # Google's own link to the page in Search Console.
    link: str
    rich: list[RichOut]
    # The newest first.
    history: list[ChangeOut]


class SitemapOut(Schema):
    id: UUID
    address: str
    # The index it is in, if it isn't one submitted on its own.
    within: UUID | None
    index: bool
    kind: str
    pending: bool
    submitted: datetime | None
    downloaded: datetime | None
    warnings: int
    errors: int
    # How many pages Google found in it.
    google_pages: int | None
    # When its file was last read here, why it couldn't be the last time, and what it held. None
    # until it has been read.
    read: datetime | None
    error: str
    holds: int | None
    # How many of those aren't in the site's list. None for an index, as its files can share some.
    away: int | None
    # The site's pages in it, by what Google last said of each.
    indexed: int | None
    not_indexed: int | None
    unknown: int | None
    link: str


class SitemapsOut(Schema):
    connected: bool
    reading: bool
    # When Search Console last answered for the whole site.
    checked: datetime | None
    problem: Literal["", "connect", "reconnect", "keys", "api-off", "no-access", "quota", "unreachable"]
    sitemaps: list[SitemapOut]


def _site(workspace, site_id: UUID) -> None:
    try:
        properties._site(workspace, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None


def _standing(workspace, site_id: UUID) -> dict:
    return {**checking.standing(workspace, site_id), "now": chosen.standing(workspace, site_id)}


@router.get("/sites/{site_id}/google-index", response=CheckingOut)
def get_checking(request: HttpRequest, site_id: UUID):
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    return _standing(workspace, site_id)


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
    return _standing(workspace, site_id)


@router.post("/sites/{site_id}/google-index/check", response={202: CheckingOut})
def check_now(request: HttpRequest, site_id: UUID, payload: ChosenIn):
    """Ask Google about these pages next, from what is left of today's allowance."""
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        chosen.start(workspace, request.user.pk, site_id, payload.pages)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except chosen.Busy:
        raise HttpError(409, BUSY) from None
    except chosen.Refused as e:
        raise HttpError(400, str(e)) from None
    return Status(202, _standing(workspace, site_id))


@router.get("/sites/{site_id}/google-index/pages", response=ListOut)
def list_pages(
    request: HttpRequest,
    site_id: UUID,
    q: Annotated[str, Field(max_length=200)] = "",
    status: Literal["", "indexed", "not-indexed", "unknown"] = "",
    reason: Annotated[str, Field(max_length=300)] = "",
    need: Literal["", listing.Need] = "",
    sitemap: UUID | None = None,
    sort: listing.Sort | None = None,
    direction: Literal["", "asc", "desc"] = "",
    page: Annotated[int, Query(ge=1)] = 1,
):
    """The site's pages by what Google last said of each, with how the site stood over time."""
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    everything = listing.everything(workspace, site_id)
    has_figures = any(row.clicks is not None for row in everything)
    sort = sort or ("clicks" if has_figures else "title")
    descending = direction == "desc" if direction else sort not in listing.FIRST_UP
    # One that has gone holds no page.
    among = sitemaps.members(workspace, site_id).get(sitemap, set()) if sitemap else None
    narrowed = listing.narrowed(everything, q, status, reason, need, among)
    rows = listing.ordered(narrowed, sort, descending)
    # The last page when the one asked for has gone, as rows leave a filtered list.
    page = min(page, max(1, -(-len(rows) // PAGE_SIZE)))
    shown = rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    answers = listing.answers(workspace, [row.id for row in shown])
    through = properties.of_site(workspace, site_id)
    counts = {"indexed": 0, "not_indexed": 0, "unknown": 0}
    for row in everything:
        counts[row.status.replace("-", "_")] += 1
    return {
        "rows": [_row(row, answers.get(row.id) or {}, through) for row in shown],
        "total": len(rows),
        "page": page,
        "page_size": PAGE_SIZE,
        "counts": counts,
        "reasons": listing.by_reason(everything),
        "needs": listing.needing(everything),
        "sitemap": sitemaps.address_of(workspace, site_id, sitemap) if sitemap else "",
        "days": listing.over_time(workspace, site_id),
    }


def _row(row: listing.Row, answer: dict, through: list) -> dict:
    known = row.known
    return {
        "id": row.id,
        "address": row.address,
        "title": row.title,
        "status": row.status,
        "reason": row.reason,
        "clicks": row.clicks,
        "crawled": known.crawled if known else None,
        "checked": known.checked if known else None,
        "changed": known.changed if known else None,
        "google_address": row.google_address,
        "own_address": row.own_address,
        "rich": known.rich if known else "",
        "rich_types": [r["type"] for r in listing.rich_of(answer)],
        "dropped": row.dropped,
        "needs": row.needs,
        "site_url": next((p.site_url for p in through if checking.holds(p.site_url, row.address)), ""),
    }


@router.get("/sites/{site_id}/google-index/pages/{page_id}", response=PageOut)
def get_page(request: HttpRequest, site_id: UUID, page_id: UUID):
    """What Google last said of one page, and each time that changed."""
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    found = listing.one(workspace, site_id, page_id)
    if found is None:
        raise HttpError(404, PAGE_GONE)
    row = next((r for r in listing.everything(workspace, site_id) if r.id == page_id), None)
    if row is None:
        raise HttpError(404, PAGE_GONE)
    answer = listing.answers(workspace, [page_id]).get(page_id) or {}
    return {**found, "row": _row(row, answer, properties.of_site(workspace, site_id))}


@router.get("/sites/{site_id}/google-index/sitemaps", response=SitemapsOut)
def get_sitemaps(request: HttpRequest, site_id: UUID):
    """The sitemaps Search Console knows of, and how the pages in each stand."""
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    return sitemaps.standing(workspace, site_id)


@router.post("/sites/{site_id}/google-index/sitemaps", response={202: SitemapsOut})
def read_sitemaps(request: HttpRequest, site_id: UUID):
    """Ask Search Console for the site's sitemaps again, and read each."""
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        sitemaps.start(workspace, request.user.pk, site_id)
    except properties.Gone:
        raise HttpError(404, GONE) from None
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except checking.NoProperty:
        raise HttpError(400, NO_PROPERTY) from None
    except sitemaps.Busy:
        # What was asked for is under way.
        pass
    return Status(202, sitemaps.standing(workspace, site_id))
