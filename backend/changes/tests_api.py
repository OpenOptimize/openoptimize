"""SEO tests: starting one, and what it found. See docs/decisions/0173.

Whoever can change a brief can start or delete one, as with a note. That there is one is for everyone
who sees the site's changes. What it found is Search Console figures, so for owners and admins."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from django.db import IntegrityError, transaction
from django.http import HttpRequest
from ninja import Field, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed
from briefs.models import Brief
from googledata import query, sitepages
from googledata.sitepages_api import NumbersOut
from publishing.models import Publication, PublishAttempt
from sites import addresses
from sites.models import Page, Site

from . import effect, marks, notes, seotests, seotests_gone
from .api import PAGE_GONE, Day, PageOut, _site, _writing
from .models import TEST_NAME_MAX, SeoTest
from .sends import UPDATED

router = Router(auth=django_auth)

PAGE_SIZE = 20
PAGES_MOST = 200
TEST_GONE = "That test is no longer there. Someone may have deleted it."
SEND_GONE = "That page wasn't updated from here, or the send is no longer kept."
PAGE_UNREAD = "That page isn’t in the site’s list of pages yet. Read the site’s pages, then start the test."
AGAIN = (
    "A page has one test for each day it changed, so that trying other lengths can’t find an effect by luck."
)
ONE_ALREADY = "There is already a test of that update."


class TestOut(Schema):
    id: UUID
    name: str
    changed: date
    weeks: int
    # The last day of figures it waits for.
    ready: date
    # Whether the figures reach that day.
    over: bool
    pages: list[PageOut]
    by: str
    # For one of a page sent from here: the brief, the draft's revision, and its content score before
    # and after. None when it isn't known.
    brief: UUID | None
    revision: int | None
    score: float | None
    score_before: float | None


class TestsOut(Schema):
    rows: list[TestOut]
    total: int
    page: int
    page_size: int


class BesideOut(Schema):
    page: PageOut
    now: NumbersOut
    before: NumbersOut


class WeeksOut(Schema):
    start: date
    end: date


class ChangeOut(Schema):
    day: date
    page: PageOut


class ResultOut(Schema):
    # `effect.Effect`, or `gone` when no page has the test's addresses.
    state: str
    before: WeeksOut
    after: WeeksOut
    # The likely effect on clicks is somewhere from `low` to `high`: 0.1 is a tenth more than there would
    # have been.
    low: float | None
    high: float | None
    # How similar pages' clicks moved over the same weeks.
    similar_change: float | None
    # Weeks before the change that ordinary ups and downs were read from.
    weeks: int
    now: NumbersOut | None
    was: NumbersOut | None
    pages: list[BesideOut]
    similar: list[BesideOut]
    # Tested pages left out, as they had too few weeks of figures before the change.
    young: list[PageOut]
    # Days on which Google gave no more rows, so its smallest pages may be missing.
    cut_short: int
    # Of the similar pages, how many weren't read on both sides, so a change may have been missed.
    unread: int
    # What else happened in these weeks.
    updates: list[str]
    changes: list[ChangeOut]


class TestIn(Schema):
    name: Annotated[str, Field(max_length=TEST_NAME_MAX)]
    weeks: int
    # The day of the change and the pages, or an update sent from here, which says both.
    changed: Day | None = None
    pages: Annotated[list[UUID], Field(max_length=PAGES_MOST)] = []
    send: UUID | None = None


class OfferOut(Schema):
    """An update sent from here that could be tested."""

    site: UUID
    send: UUID
    day: date
    page: PageOut


def _page(page: Page) -> dict:
    return {"id": page.id, "title": marks.name_of(page), "address": page.address}


def shown(workspace, rows: list[SeoTest], *, sends_whole: bool = True) -> list[dict]:
    """Without `sends_whole`, no more of a send than its brief's history says to people who only read."""
    of_send = ("brief", "revision", "score", "score_before")
    if not rows:
        return []
    asked = marks.Asked(workspace, rows[0].site)
    about = {said["id"]: said for said in marks.shown(workspace, marks.find(asked, ["test"]))}
    last = sitepages.standing(workspace, rows[0].site_id).last
    return [
        {
            **{name: getattr(row, name) for name in ("id", "name", "changed", "weeks")},
            **{name: getattr(row, name) if sends_whole or name == "brief" else None for name in of_send},
            "ready": seotests.ready(row),
            "over": last is not None and last >= seotests.ready(row),
            "pages": about[str(row.id)]["pages"],
            "by": about[str(row.id)]["by"],
        }
        for row in rows
    ]


@router.get("/sites/{site_id}/seo-tests", response=TestsOut)
def list_tests(request: HttpRequest, site_id: UUID, page: int = 1, at: UUID | None = None):
    """The latest change first, without what each found. `at` asks for the page one test is on."""
    place = allowed(request, Action.SEE_ALL)
    workspace = place.workspace
    rows = SeoTest.objects.in_workspace(workspace).filter(site=_site(workspace, site_id))
    total = rows.count()
    if at is not None:
        order = list(rows.order_by("-changed", "-created", "id").values_list("id", flat=True))
        page = order.index(at) // PAGE_SIZE + 1 if at in order else 1
    page = min(max(page, 1), max(1, -(-total // PAGE_SIZE)))
    rows = rows.select_related("site").order_by("-changed", "-created", "id")
    return {
        "rows": shown(
            workspace,
            list(rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]),
            sends_whole=place.allows(Action.CHANGE),
        ),
        "total": total,
        "page": page,
        "page_size": PAGE_SIZE,
    }


@router.post("/sites/{site_id}/seo-tests", response={201: TestOut})
def start_test(request: HttpRequest, site_id: UUID, payload: TestIn):
    name = " ".join(payload.name.split())
    if not name or addresses.has_control(name):
        raise HttpError(400, "Give the test a name")
    if payload.weeks not in effect.LENGTHS:
        raise HttpError(400, "A test can run for 2, 4, 6 or 8 weeks")
    if payload.send is None and (payload.changed is None or not payload.pages):
        raise HttpError(400, "Choose the pages and the day they changed")
    with _writing(request, site_id) as workspace:
        site = _site(workspace, site_id)
        send = None
        if payload.send is not None:
            send = next(iter(seotests.updated(workspace, site, send=payload.send)), None)
            if send is None:
                raise HttpError(404, SEND_GONE)
            if _page_of(workspace, send) is None:
                raise HttpError(400, PAGE_UNREAD)
        try:
            with transaction.atomic():
                test = seotests.start(
                    workspace,
                    site,
                    name=name,
                    changed=payload.changed or date.min,
                    weeks=payload.weeks,
                    pages=payload.pages,
                    send=send,
                    author=request.user,
                )
        except notes.NoPage:
            raise HttpError(400, PAGE_GONE) from None
        except seotests.Again:
            raise HttpError(409, AGAIN) from None
        except IntegrityError:
            raise HttpError(409, ONE_ALREADY) from None
        return Status(201, shown(workspace, [test])[0])


@router.get("/sites/{site_id}/seo-tests/{test_id}", response=ResultOut)
def test_result(request: HttpRequest, site_id: UUID, test_id: UUID):
    """What it found, worked out from the figures there are now."""
    return result(allowed(request, Action.MANAGE).workspace, site_id, test_id)


def result(workspace, site_id: UUID, test_id: UUID) -> dict:
    own = SeoTest.objects.in_workspace(workspace).filter(site_id=site_id, id=test_id)
    test = own.select_related("site").first()
    if test is None:
        raise HttpError(404, TEST_GONE)
    try:
        with query.answering():
            found = seotests.results(workspace, test)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    said = found.effect
    beside = [
        [{"page": _page(page), "now": n, "before": n["previous"]} for page, n in rows]
        for rows in (found.pages, found.similar)
    ]
    return {
        "state": said.state,
        "before": {"start": found.plan.before[0], "end": found.plan.before[1]},
        "after": {"start": found.plan.after[0], "end": found.plan.after[1]},
        "low": said.low,
        "high": said.high,
        "similar_change": said.similar,
        "weeks": said.weeks,
        "now": found.whole,
        "was": found.whole and found.whole["previous"],
        "pages": beside[0],
        "similar": beside[1],
        "young": [_page(page) for page in found.young],
        "cut_short": found.cut_short,
        "unread": found.unread,
        "updates": found.updates,
        "changes": [{"day": day, "page": _page(page)} for day, page in found.changes],
    }


@router.delete("/sites/{site_id}/seo-tests/{test_id}", response={204: None})
def delete_test(request: HttpRequest, site_id: UUID, test_id: UUID):
    with _writing(request, site_id) as workspace:
        own = SeoTest.objects.in_workspace(workspace).filter(site_id=site_id, id=test_id)
        if not own.exists():
            raise HttpError(404, TEST_GONE)
        seotests_gone.remove(workspace, [test_id])
    return Status(204, None)


@router.get("/briefs/{brief_id}/seo-test-offer", response=OfferOut | None)
def offer_test(request: HttpRequest, brief_id: UUID):
    """The brief's latest send, if it updated a page that was live already, unless it has a test."""
    workspace = allowed(request, Action.CHANGE).workspace
    if not Brief.objects.in_workspace(workspace).filter(id=brief_id).exists():
        raise HttpError(404, "Brief not found")
    # One sent somewhere else since, such as a test copy, is not the one just sent.
    ended = PublishAttempt.objects.in_workspace(workspace).filter(
        publication__brief_id=brief_id, finished__isnull=False, error="", asked="", post_id__isnull=False
    )
    latest = ended.order_by("-finished", "-id").values_list("id", flat=True).first()
    # The site it was sent to, which the brief needn't name.
    to = Publication.objects.in_workspace(workspace).filter(brief_id=brief_id).values("connection__site_id")
    sites = Site.objects.in_workspace(workspace).filter(id__in=to)
    found = [
        (sent, site)
        for site in sites
        for sent in marks.find(marks.Asked(workspace, site), ["send"])
        if UUID(sent.id) == latest
    ]
    sent, site = next(iter(found), (None, None))
    if sent is None or sent.title != UPDATED:
        return None
    page = _page_of(workspace, sent)
    if page is None or SeoTest.objects.in_workspace(workspace).filter(send=sent.id).exists():
        return None
    return {"site": site.id, "send": sent.id, "day": sent.start, "page": page}


def _page_of(workspace, sent: marks.Mark) -> dict | None:
    """The page it was sent to. None until the site's pages are known to have it."""
    [said] = marks.shown(workspace, [sent])
    page = next(iter(said["pages"]), None)
    return page if page and page["id"] else None
