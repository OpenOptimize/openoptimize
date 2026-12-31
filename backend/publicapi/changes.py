"""What changed on a site and what it did, through the public API (docs/decisions/0175). Read only.

A token sees what its maker sees in the app: the changes with every brief, and anything worked out from
Search Console figures only as an owner or admin. The notes say in words what an answer leaves out."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from django.conf import settings
from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from changes import marks, moves, moves_api, pages_api, rereading, tests_api, updates_api
from changes.models import SeoTest, UpdateFeed
from googledata import query
from sites.models import Site, SitePage

from .searchdata import Day, _workspace

router = Router()

PAGE_SIZE_MOST = 200
Kind = Literal["note", "send", "update", "page", "test", "move"]
What = Literal[
    "blocked",
    "status",
    "redirect",
    "address",
    "title",
    "description",
    "headings",
    "text",
    "links",
    "canonical",
    "robots",
]
OF_A_PAGE = (
    "The address of one of the site's pages, to have only what is about it. A page that moved can be asked "
    "for by any address it had."
)
NO_PAGE = "That address isn't one of this site's pages."

READ_AS_FOUND = (
    "A page change happened some time between `since` and `found`, the two reads it was seen in. Something "
    "changed and changed back between two reads isn't here."
)
NOT_READ = "None of this site's pages have been read yet, so changes to them aren't known."
NOT_REREAD = "This site's pages aren't read again by themselves, so later changes to them aren't known."
UNKNOWN_WEEKS = (
    "Clicks go up and down for many reasons. `up` and `down` say only that the change is bigger than this "
    "site's clicks ordinarily change, not that the update did it."
)
OFF = "This install doesn't read Google's list of updates, so newer ones can be missing."
NEVER = "Google's list of updates hasn't been read yet."
FAILED = "Google's list of updates couldn't be read last time, so the newest can be missing."
MIGHT = (
    "About one test in twenty of a change that did nothing says it did something. Pages picked because "
    "they had just done badly tend to recover by themselves."
)
YOUNG = "Left out, with too few weeks of figures before the change: {}."
CUT_SHORT = (
    "On {} of the days read, Google gave no more rows, so pages with the fewest clicks may be missing "
    "and count as having none."
)
UNREAD = "{} of the similar pages weren't read on both sides, so they may have changed too."
FIRST_SEEN = "The day of a redirect is when it was first seen, which can be after it was made."


class PageOut(Schema):
    address: str
    title: str = Field(description="Empty for an address that is none of the pages known here.")


class SiteChangeOut(Schema):
    kind: Kind = Field(
        description="`note` someone wrote, `send` to WordPress from here, `update` to Google Search, `page` "
        "changes found by reading, SEO `test`, or pages that `move`d."
    )
    id: str
    start: date
    end: date | None = Field(description="Null while it is still going on.")
    title: str
    whole_site: bool
    pages: list[PageOut] = Field(description="The pages it is about, when not the whole site.")
    by: str
    brief: UUID | None = Field(description="For a page sent from here.")
    score: float | None = Field(default=None, description="The content score the draft had when sent.")


class Listed(Schema):
    total: int
    page: int
    page_size: int
    notes: list[str] = Field(description="What to know before using these, in words.")


class ChangesOut(Listed):
    items: list[SiteChangeOut]


class PageChangeOut(Schema):
    id: UUID
    page: PageOut
    found: datetime = Field(description="When it was first read like this.")
    since: datetime | None = Field(description="When it was last read as it was before.")
    changed: list[What]
    words: int | None = Field(description="Words now, when the text changed. Null when not known.")
    words_before: int | None


class PageChangesOut(Listed):
    items: list[PageChangeOut]


class SaidOut(Schema):
    address: str
    blocked: bool = Field(description="Whether robots.txt says not to read it. Then nothing else is known.")
    status: int | None
    redirect: str
    title: str | None
    description: str | None
    headings: list[tuple[int, str]] | None = Field(description="Each as its level and its words.")
    words: int | None
    text: str | None
    links: list[tuple[str, str]] | None = Field(description="Each as its address and its words.")
    canonical: str | None
    robots: str | None


class PageChangeDetailOut(PageChangeOut):
    was: SaidOut = Field(description="What the page said before. Null is what wasn't learned, not nothing.")
    now: SaidOut


class WeeksOut(Schema):
    start: date
    end: date


class OrdinaryOut(Schema):
    low: float
    high: float
    count: int = Field(description="How many ordinary changes it is read from.")


class UpdateOut(Schema):
    id: str
    name: str
    link: str
    announced: date | None
    start: date | None
    end: date | None
    source: str = Field(description="The kind of search its clicks are from: `web` or `discover`.")
    state: Literal["announced", "running", "early", "missing", "few", "short", "up", "down", "none"] = Field(
        description="`up` or `down`: clicks changed by more than is ordinary here. `none`: they didn't. The "
        "rest say why it can't tell: only `announced`, still `running`, too `early`, `missing` days, too "
        "`few` clicks, or too `short` a history."
    )
    ready: date | None = Field(description="For one too early to judge: the last day needed.")
    before: WeeksOut | None
    after: WeeksOut | None
    clicks_before: int | None
    clicks_after: int | None
    change: float | None = Field(description="As a part of the clicks before: -0.1 is a tenth fewer.")
    ordinary: OrdinaryOut | None = Field(description="How much clicks change here with no update.")
    also: list[str] = Field(description="Other updates in the same weeks, which can't be told apart.")


class UpdatesOut(Schema):
    items: list[UpdateOut]
    read: datetime | None = Field(description="When Google's list was last read.")
    notes: list[str] = Field(description="What to know before using these, in words.")


class TestOut(Schema):
    id: UUID
    name: str
    changed: date = Field(description="The day the pages changed.")
    weeks: int = Field(description="How many weeks are compared on each side of it.")
    ready: date = Field(description="The last day of figures it waits for.")
    over: bool = Field(description="Whether there are figures up to that day.")
    pages: list[PageOut]
    by: str
    brief: UUID | None = Field(description="For a test of an update sent from here.")
    score: float | None = Field(
        description="Its content score then. Null when not known, or the token's maker can only read."
    )
    score_before: float | None


class TestsOut(Listed):
    items: list[TestOut]


class NumbersOut(Schema):
    clicks: int
    impressions: int
    ctr: float | None = Field(description="Clicks for each impression: 0.05 is 5%.")
    position: float | None = Field(description="The average, 1 being the top. Null where Google has none.")


class BesideOut(Schema):
    page: PageOut
    now: NumbersOut
    before: NumbersOut


class OtherOut(Schema):
    day: date
    page: PageOut


class ResultOut(Schema):
    state: Literal["early", "missing", "few", "short", "alone", "gone", "up", "down", "none"] = Field(
        description="`up` or `down`: the likely effect on clicks is all on one side of nothing. `none`: no "
        "clear effect. The rest say why it can't tell: too `early`, `missing` days, too `few` clicks, too "
        "`short` a history, `alone` with too few similar pages, or its pages are `gone`."
    )
    before: WeeksOut
    after: WeeksOut
    low: float | None = Field(
        description="The likely effect on clicks is from `low` to `high`: 0.1 is a tenth more than there "
        "would have been. Give both, never the middle alone."
    )
    high: float | None
    similar_change: float | None = Field(description="How similar pages' clicks moved over those weeks.")
    pages: list[BesideOut]
    similar: list[BesideOut] = Field(description="The similar pages it was compared with.")
    updates: list[str] = Field(description="Google's updates in those weeks.")
    changes: list[OtherOut] = Field(description="Other changes to the tested pages in those weeks.")
    notes: list[str] = Field(description="What to know before using this, in words.")


class MoveOut(Schema):
    id: UUID
    old: str
    page: PageOut = Field(description="The page it is now.")
    how: Literal["redirect", "person"]
    day: date | None = Field(description="Null when it isn't known.")
    by: str
    apart: bool = Field(description="Someone separated the two, so each has its own figures.")


class MovesOut(Listed):
    items: list[MoveOut]


Of = Annotated[str, Query("", description=OF_A_PAGE)]
Page = Annotated[int, Query(1, ge=1, le=1_000_000)]
Size = Annotated[int, Query(50, ge=1, le=PAGE_SIZE_MOST)]


def _site(request: HttpRequest, site_id: UUID, action: Action = Action.SEE_ALL) -> tuple[Workspace, Site]:
    workspace = _workspace(request, action)
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise HttpError(404, "Site not found")
    return workspace, site


def _page(workspace: Workspace, site: Site, address: str) -> UUID | None:
    if not address.strip():
        return None
    try:
        key = moves.address_of(site, address)[1]
    except moves.Refused as e:
        raise HttpError(400, str(e)) from None
    found = moves.holder(workspace, key)
    listed = SitePage.objects.in_workspace(workspace).filter(site=site, page_id=found)
    if found is None or not listed.filter(page__excluded=False).exists():
        raise HttpError(404, NO_PAGE)
    return found


def _reading_notes(site: Site, workspace: Workspace) -> list[str]:
    if site.indexed_at is None:
        return [NOT_READ]
    turn = rereading.turn(workspace, site)
    return [READ_AS_FOUND] if turn is not None and turn.on else [READ_AS_FOUND, NOT_REREAD]


def _feed_notes(feed: UpdateFeed | None) -> list[str]:
    if not settings.SEARCH_UPDATES:
        return [OFF]
    if feed is None or feed.read is None:
        return [NEVER]
    return [FAILED] if feed.failed else []


@router.get("/sites/{site_id}/changes", response=ChangesOut, summary="List what changed on a site")
def list_changes(
    request: HttpRequest,
    site_id: UUID,
    kind: Annotated[list[Kind] | None, Query(None, description="Only these kinds.")] = None,
    start: Day | None = None,
    end: Day | None = None,
    address: Of = "",
    page: Page = 1,
    page_size: Size = 50,
):
    """Notes, pages sent to WordPress from here, Google's search updates, changes found on pages, SEO
    tests and pages that moved: the newest first. With `address`, what is about the whole site too."""
    workspace, site = _site(request, site_id)
    if start and end and start > end:
        raise HttpError(400, "The first day is after the last")
    kinds: Iterable[str] | None = kind or None
    asked = marks.Asked(workspace, site, start, end, _page(workspace, site, address))
    found = marks.find(asked, kinds)
    whole = access.can(request.auth.created_by_id, Action.CHANGE, workspace)
    first = (page - 1) * page_size
    notes = _reading_notes(site, workspace) if not kind or "page" in kind else []
    if not kind or "update" in kind:
        notes += _feed_notes(UpdateFeed.objects.filter(id=1).first())
    if any(mark.kind == "move" for mark in found):
        notes.append(FIRST_SEEN)
    return {
        "items": marks.shown(workspace, found[first : first + page_size], sends_whole=whole),
        "total": len(found),
        "page": page,
        "page_size": page_size,
        "notes": notes,
    }


@router.get(
    "/sites/{site_id}/page-changes", response=PageChangesOut, summary="List how a site's pages changed"
)
def list_page_changes(
    request: HttpRequest,
    site_id: UUID,
    address: Of = "",
    what: Annotated[What | None, Query(None, description="Only where this changed.")] = None,
    page: Page = 1,
    page_size: Size = 50,
):
    """What was different each time a page was read, the newest first."""
    workspace, site = _site(request, site_id)
    rows = pages_api.found(workspace, site, _page(workspace, site, address), what or "")
    first = (page - 1) * page_size
    return {
        "items": pages_api.shown(workspace, list(rows[first : first + page_size])),
        "total": rows.count(),
        "page": page,
        "page_size": page_size,
        "notes": _reading_notes(site, workspace),
    }


@router.get(
    "/sites/{site_id}/page-changes/{change_id}",
    response=PageChangeDetailOut,
    summary="Read what a page said before and after a change",
)
def get_page_change(request: HttpRequest, site_id: UUID, change_id: UUID):
    workspace, site = _site(request, site_id)
    return pages_api.change(workspace, site, change_id)


@router.get(
    "/sites/{site_id}/search-updates",
    response=UpdatesOut,
    summary="List Google's search updates and what each did to a site's clicks",
)
def list_search_updates(request: HttpRequest, site_id: UUID):
    """Those since the site's figures begin, the newest first. The four weeks before each are compared
    with the four after, and with how much clicks change here ordinarily."""
    workspace, _site_ = _site(request, site_id, Action.MANAGE)
    try:
        with query.answering():
            items = updates_api.effects(workspace, site_id)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    feed = UpdateFeed.objects.filter(id=1).first()
    notes = [UNKNOWN_WEEKS, *_feed_notes(feed)]
    return {"items": items, "read": feed and feed.read, "notes": notes}


@router.get("/sites/{site_id}/seo-tests", response=TestsOut, summary="List a site's SEO tests")
def list_seo_tests(request: HttpRequest, site_id: UUID, page: Page = 1, page_size: Size = 50):
    """The latest change first. Ask for one to have what it found."""
    workspace, site = _site(request, site_id)
    rows = SeoTest.objects.in_workspace(workspace).filter(site=site)
    whole = access.can(request.auth.created_by_id, Action.CHANGE, workspace)
    first = (page - 1) * page_size
    ordered = rows.select_related("site").order_by("-changed", "-created", "id")
    return {
        "items": tests_api.shown(workspace, list(ordered[first : first + page_size]), sends_whole=whole),
        "total": rows.count(),
        "page": page,
        "page_size": page_size,
        "notes": [],
    }


@router.get("/sites/{site_id}/seo-tests/{test_id}", response=ResultOut, summary="Read what an SEO test found")
def get_seo_test(request: HttpRequest, site_id: UUID, test_id: UUID):
    """The tested pages' clicks before and after, set against similar pages that didn't change. It is
    worked out from the figures there are now."""
    workspace, _site_ = _site(request, site_id, Action.MANAGE)
    found = tests_api.result(workspace, site_id, test_id)
    notes = [MIGHT] if found["state"] in ("up", "down", "none") else []
    if found["young"]:
        notes.append(YOUNG.format(", ".join(page["address"] for page in found["young"])))
    if found["cut_short"]:
        notes.append(CUT_SHORT.format(found["cut_short"]))
    if found["unread"]:
        notes.append(UNREAD.format(found["unread"]))
    return found | {"notes": notes}


@router.get("/sites/{site_id}/moves", response=MovesOut, summary="List a site's pages that moved")
def list_moves(request: HttpRequest, site_id: UUID, address: Of = "", page: Page = 1, page_size: Size = 50):
    """Each old address and the page it is now. Unless `apart`, the two have one history."""
    workspace, site = _site(request, site_id)
    rows = moves.of_site(workspace, site, _page(workspace, site, address))
    first = (page - 1) * page_size
    ordered = rows.select_related("author").order_by("-created", "old_key", "id")
    return {
        "items": moves_api.shown(workspace, list(ordered[first : first + page_size])),
        "total": rows.count(),
        "page": page,
        "page_size": page_size,
        "notes": [FIRST_SEEN],
    }
