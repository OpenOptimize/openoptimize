"""The public API's view of Google's index and Core Web Vitals (docs/decisions/0200). It only reads
what is stored, so it never calls Google and uses none of a property's allowance.

By the same rule as Search Console's figures: a token whose maker is an owner or an admin.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from accounts.models import Workspace
from googleindex import checking, listing, sitemaps
from sites import addresses
from webvitals import listing as vitals
from webvitals import reading

from .searchdata import _site

router = Router()

Stands = Literal["indexed", "not-indexed", "unknown"]
Device = Literal["phone", "desktop"]
Search = Annotated[str, Field(max_length=200, description="Words the title or address has to hold.")]
Limit = Annotated[int, Query(ge=1, le=5000)]
Offset = Annotated[int, Query(ge=0, le=1_000_000_000)]
Direction = Literal["", "asc", "desc"]
Address = Annotated[str, Field(min_length=1, max_length=2048, description="The page's full address.")]
NOTES = Field(description="What to know before using these figures, in words.")
CLICKS = Field(description="In the last 28 days with figures. Null without Search Console figures.")


class ReasonRow(Schema):
    reason: str = Field(description="In Google's words.")
    indexed: bool
    pages: int
    meaning: str = Field(description="What it means. Empty for one we don't know.")


class NeedRow(Schema):
    need: listing.Need
    pages: int | None = Field(description="Null when it can't be told yet.")
    least: bool = Field(description="Whether there can be more than that.")


class DayRow(Schema):
    day: date
    pages: int
    checked: int
    indexed: int


class IndexOut(Schema):
    checking: bool = Field(description="Whether Google is asked by itself, in turn.")
    pages: int
    indexed: int
    not_indexed: int
    unknown: int = Field(description="Pages Google hasn't answered for. In neither of the others.")
    round_days: int | None = Field(description="Days until each page has been checked once more.")
    reasons: list[ReasonRow]
    needs: list[NeedRow] = Field(description="How many pages want looking at, by what for.")
    days: list[DayRow] = Field(description="How it stood on each day something was checked.")
    notes: list[str] = NOTES


class IndexedPage(Schema):
    id: UUID
    address: str
    title: str
    status: Stands
    reason: str = Field(description="In Google's words.")
    clicks: int | None = CLICKS
    crawled: datetime | None = Field(description="When Google last read it, as of `checked`.")
    checked: datetime | None = Field(description="When Google last answered for it.")
    tried: datetime | None = Field(description="When Google was last asked, with an answer or not.")
    error: Literal["", "no-answer", "bad-address"] = Field(
        description="Why there was no answer that time: none came, or Google doesn't take the address."
    )
    changed: datetime | None
    google_address: str = Field(description="The address Google shows instead. Empty when it is this one.")
    own_address: str = Field(description="The address its canonical tag names. Empty when it is this one.")
    dropped: datetime | None = Field(description="When it was first seen out of the index after being in it.")
    needs: list[listing.Need]


class IndexedPagesOut(Schema):
    total_rows: int
    rows: list[IndexedPage]
    notes: list[str] = NOTES


class IssueRow(Schema):
    message: str
    error: bool


class RichRow(Schema):
    type: str
    items: int
    issues: list[IssueRow]


class ChangeRow(Schema):
    seen: datetime = Field(description="When it was noticed, which can be later than it happened.")
    address: str = Field(description="The address it was about, when the page has moved since.")
    status: Stands
    reason: str
    google_address: str
    own_address: str
    robots: str
    indexing: str
    fetch: str
    rich: str


class IndexedPageOut(IndexedPage):
    meaning: str
    robots: str
    indexing: str
    fetch: str
    crawled_as: str
    sitemaps: list[str] = Field(description="Those Google says it is in.")
    linked_from: list[str] = Field(description="Some pages Google says link to it, not all.")
    rich: list[RichRow]
    link: str = Field(description="The page in Search Console, where a person can ask for it to be indexed.")
    history: list[ChangeRow] = Field(description="Each change, the newest first.")
    notes: list[str] = NOTES


class SitemapRow(Schema):
    id: UUID
    address: str
    within: UUID | None = Field(description="The index it is in.")
    index: bool
    submitted: datetime | None
    downloaded: datetime | None = Field(description="When Google last read it.")
    warnings: int
    errors: int
    google_pages: int | None = Field(description="How many pages Google found in it.")
    read: datetime | None = Field(description="When its file was last read here.")
    holds: int | None = Field(description="How many addresses the file held then.")
    error: str = Field(description="Why the file couldn't be read the last time, if it couldn't.")
    away: int | None = Field(description="How many of them aren't among the site's pages.")
    indexed: int | None
    not_indexed: int | None
    unknown: int | None


class SitemapsOut(Schema):
    checked: datetime | None = Field(description="When Search Console last answered for the site.")
    sitemaps: list[SitemapRow]
    notes: list[str] = NOTES


class CountsOut(Schema):
    passes: int
    fails: int
    unsure: int = Field(description="Google has figures, but not both LCP and CLS.")
    none: int = Field(description="Google has no figures. Not slow, and not fast: nobody knows.")
    unknown: int = Field(description="Google hasn't answered yet.")


class RatingsOut(Schema):
    lcp: Literal["", "good", "improve", "poor"]
    inp: Literal["", "good", "improve", "poor"]
    cls: Literal["", "good", "improve", "poor"]


class MeasuredOut(Schema):
    state: vitals.State = Field(description="Whether it passes, by Google's rule, or why it can't be told.")
    lcp: int | None = Field(description="Largest Contentful Paint in ms, at the 75th percentile.")
    inp: int | None = Field(description="Interaction to Next Paint in ms, at the 75th percentile.")
    cls: float | None = Field(description="Cumulative Layout Shift, at the 75th percentile.")
    ratings: RatingsOut


class WeekRow(Schema):
    day: date = Field(description="The last of the 28 days these are for.")
    lcp: float | None
    inp: float | None
    cls: float | None


class VitalsWholeOut(MeasuredOut):
    first_day: date | None
    last_day: date | None
    checked: datetime | None
    measured: str = Field(description="The address the figures are for, when Google shortened it.")
    history: list[WeekRow] = Field(description="One for each week, the oldest first.")


class DeviceOut(VitalsWholeOut):
    pages: CountsOut
    clicks: CountsOut | None = Field(
        description="Google clicks by how the page they went to stands, from every kind of device, "
        "in the last 28 days with figures. Null without Search Console figures."
    )


class VitalsOut(Schema):
    checking: bool = Field(description="Whether Google is asked by itself, once a week.")
    origin: str = Field(description="The whole site's figures are for all of this host.")
    pages: int
    phone: DeviceOut
    desktop: DeviceOut
    notes: list[str] = NOTES


class VitalsPage(MeasuredOut):
    id: UUID
    address: str
    title: str
    clicks: int | None = CLICKS


class VitalsPagesOut(Schema):
    device: Device
    total_rows: int
    rows: list[VitalsPage]
    notes: list[str] = NOTES


class VitalsPageOut(Schema):
    id: UUID
    address: str
    title: str
    clicks: int | None = CLICKS
    phone: VitalsWholeOut
    desktop: VitalsWholeOut
    notes: list[str] = NOTES


# --- words --------------------------------------------------------------------------------


def _pages(n: int, one: str, many: str) -> str:
    return f"{n:,} page {one}" if n == 1 else f"{n:,} pages {many}"


STUCK = {
    "connect": "its Google connection is gone",
    "reconnect": "the Google account has to be connected again",
    "keys": "the install's Google keys were refused",
    "api-off": "the Search Console API is off in the install's Google project",
    "no-access": "the Google account can no longer see it",
    "quota": "Google's limit for it is used up for now",
    "unreachable": "Google isn't answering",
}
OFF = "Checking is off, so {} can be out of date. It is turned on in the site's {} screen."
# What is kept is a sentence for the app.
ERRORS = {checking.BAD_ADDRESS: "bad-address", checking.NO_ANSWER: "no-answer"}
NO_CLICKS = "There are no Search Console figures for the site, so clicks are null."


def _index_notes(standing: dict) -> list[str]:
    notes = []
    if standing["state"] == "connect":
        notes.append("The site has no Search Console property, so Google can't be asked about its pages.")
    elif standing["state"] == "off":
        notes.append(OFF.format("these", "Indexing"))
    if unknown := standing["pages"] - standing["checked"]:
        notes.append(
            _pages(unknown, "has no answer from Google, so it is", "have no answer from Google, so they are")
            + " neither indexed nor not indexed."
        )
    if standing["outside"]:
        notes.append(
            _pages(standing["outside"], "is", "are")
            + " in none of the site's Search Console properties, so Google can't be asked about them."
        )
    notes += [
        f"Pages in {p['site_url']} aren't being checked: {STUCK[p['problem']]}."
        for p in standing["properties"]
        if p["problem"]
    ]
    if standing["state"] == "on" and (standing["round_days"] or 0) > 1:
        notes.append(
            f"Checking every page takes about {standing['round_days']} days, so a change can show that late."
        )
    if not standing["has_figures"]:
        notes.append(NO_CLICKS)
    return notes


def _vitals_notes(standing: dict, *devices: str) -> list[str]:
    notes = []
    if not standing["ready"]:
        notes.append("This install has no Google key for Core Web Vitals, so nothing new comes in.")
    elif not standing["on"]:
        notes.append(OFF.format("these", "Core Web Vitals"))
    elif standing["problem"]:
        notes.append("Google couldn't be asked the last time, so these can be out of date.")
    for device in devices:
        counts = standing["shares"][device]["pages"]
        on = f"on {'phones' if device == 'phone' else 'desktops'}"
        if counts["none"]:
            notes.append(
                f"Google has no figures {on} for {counts['none']:,} of {standing['pages']:,} pages, usually "
                "as too few people visit them. They may be fast or slow."
            )
        if counts["unknown"]:
            notes.append(
                f"Google hasn't answered {on} for {counts['unknown']:,} of {standing['pages']:,} pages yet."
            )
    if standing["shares"]["phone"]["clicks"] is None:
        notes.append(NO_CLICKS)
    else:
        notes.append("Clicks are from every kind of device, not only the one the figures are for.")
    return notes


# --- Google's index -----------------------------------------------------------------------


@router.get("/sites/{site_id}/indexing", response=IndexOut, summary="See how many pages Google has indexed")
def index_standing(request: HttpRequest, site_id: UUID):
    """How the site's pages stand in Google's index, why the rest aren't in it, what wants looking at
    and how it stood over time. It is what Google last said of each page, not a test of the page."""
    workspace, site = _site(request, site_id)
    rows = listing.everything(workspace, site.id)
    standing = checking.standing(workspace, site.id)
    counts = {status: sum(row.status == status for row in rows) for status in ("indexed", "not-indexed")}
    return {
        "checking": standing["state"] == "on",
        "pages": len(rows),
        "indexed": counts["indexed"],
        "not_indexed": counts["not-indexed"],
        "unknown": len(rows) - sum(counts.values()),
        "round_days": standing["round_days"],
        "reasons": listing.by_reason(rows),
        "needs": listing.needing(rows),
        "days": listing.over_time(workspace, site.id),
        "notes": _index_notes(standing),
    }


@router.get(
    "/sites/{site_id}/indexing/pages", response=IndexedPagesOut, summary="List a site's pages by indexing"
)
def index_pages(
    request: HttpRequest,
    site_id: UUID,
    q: Search = "",
    status: Literal["", Stands] = "",
    reason: Annotated[str, Field(max_length=300)] = "",
    need: Literal["", listing.Need] = "",
    sitemap: UUID | None = None,
    sort: listing.Sort | None = None,
    direction: Direction = "",
    limit: Limit = 100,
    offset: Offset = 0,
):
    """What Google last said of each page. Most clicks first, or by title without any."""
    workspace, site = _site(request, site_id)
    rows = listing.everything(workspace, site.id)
    among = None
    if sitemap is not None:
        held = sitemaps.members(workspace, site.id)
        if sitemap not in held:
            raise HttpError(404, "Sitemap not found")
        among = held[sitemap]
    sort = sort or ("clicks" if any(row.clicks is not None for row in rows) else "title")
    descending = direction == "desc" if direction else sort not in listing.FIRST_UP
    found = listing.ordered(listing.narrowed(rows, q, status, reason, need, among), sort, descending)
    notes = _index_notes(checking.standing(workspace, site.id))
    if sitemap is not None:
        own = next(r for r in sitemaps.standing(workspace, site.id)["sitemaps"] if r["id"] == sitemap)
        if own["holds"] is None:
            notes.append("That sitemap hasn't been read whole, so which pages are in it isn't fully known.")
    for row in listing.needing(rows) if need else []:
        if row["need"] == need and (row["pages"] is None or row["least"]):
            notes.append("It isn't known of every page whether it needs this, so there can be more.")
    return {
        "total_rows": len(found),
        "rows": [_indexed(row) for row in found[offset : offset + limit]],
        "notes": notes,
    }


def _indexed(row: listing.Row) -> dict:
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
        "tried": known.tried if known else None,
        "error": ERRORS.get(known.error, "") if known else "",
        "changed": known.changed if known else None,
        "google_address": row.google_address,
        "own_address": row.own_address,
        "dropped": row.dropped,
        "needs": row.needs,
    }


def _page(workspace: Workspace, site_id: UUID, address: str) -> UUID:
    """The site's page at an address, however it is spelled."""
    try:
        wanted = addresses.page_key(addresses.page_address(address))
    except ValueError:
        raise HttpError(400, "That isn't a page's full address") from None
    pages = list(checking.listed(workspace, site_id).values_list("id", "address"))
    for id_, held in pages:
        if held == address:
            return id_
    for id_, held in pages:
        try:
            if addresses.page_key(held) == wanted:
                return id_
        except ValueError:
            continue
    raise HttpError(404, "The site has no page at that address")


@router.get(
    "/sites/{site_id}/indexing/page", response=IndexedPageOut, summary="Read what Google says of one page"
)
def index_page(request: HttpRequest, site_id: UUID, address: Address):
    """Google's last answer for a page, and each time it changed."""
    workspace, site = _site(request, site_id)
    page = _page(workspace, site.id, address)
    row = next((r for r in listing.everything(workspace, site.id) if r.id == page), None)
    found = listing.one(workspace, site.id, page)
    if row is None or found is None:
        raise HttpError(404, "The site has no page at that address")
    notes = []
    if row.status == "unknown":
        notes.append("Google hasn't answered for this page, so whether it is indexed isn't known.")
    if not checking.is_on(workspace, site.id):
        notes.append(OFF.format("this", "Indexing"))
    if row.clicks is None:
        notes.append(NO_CLICKS)
    return {**found, **_indexed(row), "notes": notes}


@router.get("/sites/{site_id}/indexing/sitemaps", response=SitemapsOut, summary="List a site's sitemaps")
def index_sitemaps(request: HttpRequest, site_id: UUID):
    """The sitemaps Search Console knows of, and how the site's pages in each stand."""
    workspace, site = _site(request, site_id)
    found = sitemaps.standing(workspace, site.id)
    notes = []
    if not found["connected"]:
        notes.append("The site has no Search Console property, which is where its sitemaps are listed.")
    elif found["checked"] is None and not found["problem"] and not found["sitemaps"]:
        notes.append("Search Console hasn't been asked for the site's sitemaps yet.")
    if found["problem"]:
        notes.append(f"Search Console couldn't be asked the last time: {STUCK[found['problem']]}.")
    if unread := sum(row["holds"] is None for row in found["sitemaps"]):
        what = "1 sitemap hasn't" if unread == 1 else f"{unread:,} sitemaps haven't"
        notes.append(f"{what} been read whole here, so what is in them and how it stands is null.")
    return {**found, "notes": notes}


# --- Core Web Vitals ----------------------------------------------------------------------


@router.get("/sites/{site_id}/web-vitals", response=VitalsOut, summary="Read a site's Core Web Vitals")
def web_vitals(request: HttpRequest, site_id: UUID):
    """How fast people using Chrome found the whole site, and what part of its pages and its Google
    clicks pass. A page without figures is counted as `none`, never as passing or failing."""
    workspace, site = _site(request, site_id)
    found = vitals.standing(workspace, site)
    return {
        "checking": found["on"],
        "origin": reading.origin_of(site),
        "pages": found["pages"],
        **{device: {**found["site"][device], **found["shares"][device]} for device in ("phone", "desktop")},
        "notes": _vitals_notes(found, "phone", "desktop"),
    }


@router.get(
    "/sites/{site_id}/web-vitals/pages", response=VitalsPagesOut, summary="List a site's Core Web Vitals"
)
def web_vitals_pages(
    request: HttpRequest,
    site_id: UUID,
    device: Device = "phone",
    q: Search = "",
    state: Literal["", vitals.State] = "",
    sort: vitals.Sort | None = None,
    direction: Direction = "",
    limit: Limit = 100,
    offset: Offset = 0,
):
    """Each page's figures on one kind of device. Most clicks first, or by title without any."""
    workspace, site = _site(request, site_id)
    rows = vitals.everything(workspace, site.id)
    sort = sort or ("clicks" if any(row.clicks is not None for row in rows) else "title")
    descending = direction == "desc" if direction else sort != "title"
    found = vitals.ordered(vitals.narrowed(rows, q, device, state), sort, device, descending)
    return {
        "device": device,
        "total_rows": len(found),
        "rows": [
            {
                "id": row.id,
                "address": row.address,
                "title": row.title,
                "clicks": row.clicks,
                **vitals.shown(row.known.get(device), whole=False),
            }
            for row in found[offset : offset + limit]
        ],
        "notes": _vitals_notes(vitals.standing(workspace, site), device),
    }


@router.get(
    "/sites/{site_id}/web-vitals/page", response=VitalsPageOut, summary="Read one page's Core Web Vitals"
)
def web_vitals_page(request: HttpRequest, site_id: UUID, address: Address):
    """A page's figures on phones and desktops, with each week's."""
    workspace, site = _site(request, site_id)
    found = vitals.one(workspace, site.id, _page(workspace, site.id, address))
    if found is None:
        raise HttpError(404, "The site has no page at that address")
    says = {
        "none": "Google has no figures for this page on {}, usually as too few people visit it. It may be "
        "fast or slow.",
        "unsure": "Google has too few figures on {} to say whether this page passes.",
        "unknown": "Google hasn't answered for this page on {} yet.",
    }
    notes = [
        says[found[device]["state"]].format(f"{device}s")
        for device in ("phone", "desktop")
        if found[device]["state"] in says
    ]
    notes += [
        f"The figures on {device}s are for {found[device]['measured']}, which Google counts together with it."
        for device in ("phone", "desktop")
        if found[device]["measured"]
    ]
    if not reading.is_on(workspace, site.id):
        notes.append(OFF.format("this", "Core Web Vitals"))
    if found["clicks"] is None:
        notes.append(NO_CLICKS)
    return {**found, "notes": notes}
