"""The All sites screen. See docs/decisions/0220.

Anyone who sees every brief sees the workspace's sites. Search Console figures are for owners
and admins, as everywhere (docs/decisions/0071)."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import AliasChoices, StringConstraints

from accounts.access import Action
from accounts.api import allowed
from accounts.models import hold_workspace
from briefs.models import GROUP_NAME_MAX
from googledata import query
from googledata.countries import two_letters
from googledata.sitepages_api import Compare, NumbersOut, PeriodOut, PointOut, Range
from googledata.sites_api import GONE
from sites.models import Site

from . import across, attention, counting, groups, moves, reading, totals
from .models import SiteChoice

router = Router(auth=django_auth)
NO_GROUP = "That group is gone."
NO_MOVE = "That move is gone, or one of its sites is."
NOT_YOURS = "Only the person who made this group, an owner or an admin can do that."


class DatesOut(Schema):
    range: str
    compare: str
    spans: dict[str, PeriodOut]
    first: date
    last: date
    period: PeriodOut
    before: PeriodOut | None
    # How many days each point of a chart is.
    step: int


class SiteFiguresOut(Schema):
    id: UUID
    state: Literal["importing", "waiting", "counting", "ready"]
    importing: bool
    days_done: int
    days_total: int
    problem: str
    first: date | None
    last: date | None
    now: NumbersOut | None
    before: NumbersOut | None
    # Why there is nothing to compare, or no figures at all: imports have stopped, or began too late,
    # some days between never came in, or none of these dates is held.
    unfair: Literal["", "stopped", "started", "gaps", "none"]
    # Whether it can be too low.
    partial: bool
    # Clicks at each point, oldest first, and at the same place in the dates compared with. None is unknown.
    clicks: list[int | None]
    clicks_before: list[int | None]


class ChoiceOut(Schema):
    site_id: UUID
    pinned: bool
    hidden: bool


class GroupOut(Schema):
    id: UUID
    name: str
    shared: bool
    # Whether this person can change or delete it, and whether they made it.
    can_change: bool
    mine: bool
    sites: list[UUID]


class LeftOut(Schema):
    site_id: UUID
    # Counted already as part of others (`by`), partly so, without figures yet, or without every day.
    why: Literal["inside", "overlaps", "waiting", "stopped", "started", "gaps", "none"]
    by: list[UUID]


class TotalOut(Schema):
    now: NumbersOut | None
    before: NumbersOut | None
    points: list[PointOut]
    partial: bool
    counted: list[UUID]
    left: list[LeftOut]


class MoveOut(Schema):
    id: UUID
    old: UUID = Field(validation_alias=AliasChoices("old_id", "old"))
    new: UUID = Field(validation_alias=AliasChoices("new_id", "new"))
    moved_on: date


class AllSitesOut(Schema):
    # None without any figures, or for someone who may not see them.
    dates: DatesOut | None
    # Those with a Search Console property.
    sites: list[SiteFiguresOut]
    choices: list[ChoiceOut]
    groups: list[GroupOut]
    # Of the group asked for. None without one, or for someone who may not see figures.
    total: TotalOut | None
    # Sites that moved, newest first, for those who may see figures.
    moves: list[MoveOut]
    # Whether some are still to be added up, for the first time or again, so more is on its way.
    counting: bool


class AskedIn(Schema):
    range: Range = "28"
    compare: Compare = "previous"
    # Only the sites of this group, on dates their own days decide.
    group: UUID | None = None


class ChoiceIn(Schema):
    pinned: bool
    hidden: bool


def _clicks(points: list[dict | None]) -> list[int | None]:
    return [None if p is None else p.get("clicks_0") or 0 for p in points]


def _site(row: reading.Row) -> dict:
    return {
        **{name: getattr(row, name) for name in SiteFiguresOut.model_fields if hasattr(row, name)},
        "clicks": _clicks([p.now for p in row.points]),
        "clicks_before": _clicks([p.before for p in row.points]) if row.before else [],
    }


def _dates(answer: reading.Answer) -> dict | None:
    dates = answer.dates
    if dates is None:
        return None
    spans = [_period(period) for period in dates.periods]
    return {
        "range": dates.range,
        "compare": dates.compare,
        "spans": {name: _period(span) for name, span in dates.spans.items()},
        "first": dates.first,
        "last": dates.last,
        "period": spans[0],
        "before": spans[1] if len(spans) > 1 else None,
        "step": answer.step,
    }


def _period(period: tuple[date, date]) -> dict:
    return {"start": period[0], "end": period[1]}


def _choices(workspace, user_id) -> list[SiteChoice]:
    return list(SiteChoice.objects.in_workspace(workspace).filter(user_id=user_id).order_by("site_id"))


def _groups(place, user_id) -> list[dict]:
    found = list(groups.seen(place.workspace, user_id))
    sites, manages = groups.sites_of(place.workspace, found), place.allows(Action.MANAGE)
    return [
        {
            "id": group.id,
            "name": group.name,
            "shared": group.shared,
            "can_change": groups.may_change(group, user_id, manages),
            "mine": group.owner_id == user_id,
            "sites": sites[group.id],
        }
        for group in found
    ]


@router.get("/all-sites", response=AllSitesOut)
def all_sites(request: HttpRequest, asked: Query[AskedIn]):
    """Every site over the same dates."""
    place = allowed(request, Action.SEE_ALL)
    listed = _groups(place, request.user.pk)
    own = {"choices": _choices(place.workspace, request.user.pk), "groups": listed}
    group = next((g for g in listed if g["id"] == asked.group), None)
    if asked.group and group is None:
        raise HttpError(404, NO_GROUP)
    if not place.allows(Action.MANAGE):
        return {**own, "dates": None, "sites": [], "total": None, "moves": [], "counting": False}
    counting.nudge(place.workspace, patient=True)
    try:
        with query.answering():
            only = set(group["sites"]) if group else None
            answer = reading.answer(place.workspace, asked.range, asked.compare, only)
            total = totals.total(place.workspace, group["sites"], answer) if group else None
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "dates": _dates(answer),
        "sites": [_site(row) for row in answer.rows],
        **own,
        "total": total,
        "moves": list(moves.listed(place.workspace)),
        "counting": answer.counting,
    }


class ProblemOut(Schema):
    said: str
    sites: list[UUID]


class LostOut(Schema):
    address: str
    clicks: int


class FallOut(Schema):
    site_id: UUID
    period: PeriodOut
    against: PeriodOut
    now: NumbersOut
    before: NumbersOut
    lost: int
    # Those beyond what it lost at this time last year, which is a share in percent.
    beyond: int
    last_year: int | None
    # Shown less often, or clicked less often when shown.
    cause: Literal["shown", "clicked", "both"]
    # Its last day with figures, which can be before the end of these dates.
    last: date
    page: LostOut | None


class AttentionOut(Schema):
    problems: list[ProblemOut]
    falls: list[FallOut]
    # Fell no more than last year at this time.
    seasonal: list[UUID]


@router.get("/all-sites/attention", response=AttentionOut)
def needs_attention(request: HttpRequest, group: UUID | None = None):
    """What to look at first, over each site's own last 28 days. Sites this person hides are left
    out, except in a group, which lists them."""
    place = allowed(request, Action.SEE_ALL)
    held = None
    if group:
        held = next((g for g in _groups(place, request.user.pk) if g["id"] == group), None)
        if held is None:
            raise HttpError(404, NO_GROUP)
    if not place.allows(Action.MANAGE):
        return {"problems": [], "falls": [], "seasonal": []}
    hidden = {c.site_id for c in _choices(place.workspace, request.user.pk) if c.hidden}
    try:
        with query.answering():
            if held:
                found = attention.look(place.workspace, set(held["sites"]))
            else:
                found = attention.look(place.workspace, without=hidden)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "problems": found.problems,
        "falls": [
            {**vars(fall), "period": _period(fall.period), "against": _period(fall.against)}
            for fall in found.falls
        ],
        "seasonal": found.seasonal,
    }


class OfSiteOut(Schema):
    site_id: UUID
    now: NumbersOut
    before: NumbersOut | None


class ChangedOut(Schema):
    name: str
    now: int
    before: int
    # The sites with clicks from it on either dates, the one that changed most first.
    sites: list[OfSiteOut]


class SharedOut(Schema):
    name: str
    # Google's three letters for it.
    country: str
    # The two letters most lists name it by. Empty when Google names none.
    short: str
    clicks: int
    impressions: int
    # Those with a real share of it, the one shown most first.
    sites: list[OfSiteOut]


class AcrossOut(Schema):
    dates: DatesOut | None
    groups: list[GroupOut]
    # The searches or pages that changed, or the searches the sites compete for.
    moved: list[ChangedOut]
    shared: list[SharedOut]
    page: int
    size: int
    total: int
    counted: list[UUID]
    left: list[LeftOut]
    # Whether both dates are as long as each other. Nothing rose or fell otherwise.
    even: bool
    # Searches left out as the sites that share them are all near the top.
    top: int
    partial: bool
    counting: bool


@router.get("/all-sites/across", response=AcrossOut)
def across_sites(
    request: HttpRequest,
    asked: Query[AskedIn],
    what: Literal["searches", "pages", "competing"] = "searches",
    way: Literal["fell", "rose"] = "fell",
    q: str = Query("", max_length=200),
    page: int = Query(1, ge=1, le=100_000),
):
    """The searches and pages that changed most in all the sites taken together, or in those of a group,
    and the searches two of them compete for. Sites this person hides are left out, except in a group."""
    place = allowed(request, Action.MANAGE)
    named = _groups(place, request.user.pk)
    group = next((g for g in named if g["id"] == asked.group), None)
    if asked.group and group is None:
        raise HttpError(404, NO_GROUP)
    counting.nudge(place.workspace, patient=True)
    try:
        with query.answering("That took too long. Choose fewer days, or a group of fewer sites."):
            answer = reading.answer(
                place.workspace, asked.range, asked.compare, set(group["sites"]) if group else None
            )
            if group:
                sites = group["sites"]
            else:
                hidden = {c.site_id for c in _choices(place.workspace, request.user.pk) if c.hidden}
                sites = [row.id for row in answer.rows if row.id not in hidden]
            if what == "competing":
                found = across.competing(place.workspace, sites, answer, page, q.strip())
            else:
                found = across.moved(place.workspace, sites, answer, what, way, page, q.strip())
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    said = vars(found)
    rows = said.pop("rows")
    return {
        **said,
        "dates": _dates(answer),
        "groups": named,
        "moved": [] if what == "competing" else rows,
        "shared": [{**vars(row), "short": two_letters(row.country)} for row in rows]
        if what == "competing"
        else [],
        "page": page,
        "size": across.SIZE,
        "counting": answer.counting,
    }


@router.put("/all-sites/{site_id}/choice", response=list[ChoiceOut])
def choose(request: HttpRequest, site_id: UUID, payload: ChoiceIn):
    """Pin a site to the top of this person's own screen, or hide it there."""
    workspace = allowed(request, Action.SEE_ALL).workspace
    own = SiteChoice.objects.in_workspace(workspace)
    with transaction.atomic():
        # The workspace, the site, then its rows, as decision 0040 has it. Two clicks at once take turns.
        if not hold_workspace(workspace.id):
            raise HttpError(404, GONE)
        site = Site.objects.in_workspace(workspace).select_for_update(no_key=True).filter(id=site_id)
        if site.first() is None:
            raise HttpError(404, GONE)
        if payload.pinned or payload.hidden:
            own.update_or_create(
                site_id=site_id,
                user_id=request.user.pk,
                defaults={"workspace_id": workspace.id, "pinned": payload.pinned, "hidden": payload.hidden},
            )
        else:
            own.filter(site_id=site_id, user_id=request.user.pk).delete()
    return _choices(workspace, request.user.pk)


class GroupIn(Schema):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=GROUP_NAME_MAX)]
    shared: bool = False
    sites: list[UUID]


def _save(request: HttpRequest, group_id: UUID | None, payload: GroupIn) -> dict:
    place = allowed(request, Action.SEE_ALL)
    try:
        group = groups.save(
            place.workspace,
            request.user.pk,
            group_id,
            **payload.dict(),
            manages=place.allows(Action.MANAGE),
            shares=place.allows(Action.CHANGE),
        )
    except groups.Gone:
        raise HttpError(404, NO_GROUP) from None
    except groups.NotAllowed:
        raise HttpError(403, NOT_YOURS) from None
    # Someone else can have deleted it, or made it private, since.
    said = next((g for g in _groups(place, request.user.pk) if g["id"] == group.id), None)
    if said is None:
        raise HttpError(404, NO_GROUP)
    return said


@router.post("/site-groups", response={201: GroupOut})
def make_group(request: HttpRequest, payload: GroupIn):
    return Status(201, _save(request, None, payload))


@router.put("/site-groups/{group_id}", response=GroupOut)
def change_group(request: HttpRequest, group_id: UUID, payload: GroupIn):
    return _save(request, group_id, payload)


@router.delete("/site-groups/{group_id}", response={204: None})
def delete_group(request: HttpRequest, group_id: UUID):
    """The group goes. Its sites stay."""
    place = allowed(request, Action.SEE_ALL)
    try:
        groups.delete(place.workspace, request.user.pk, group_id, place.allows(Action.MANAGE))
    except groups.Gone:
        raise HttpError(404, NO_GROUP) from None
    except groups.NotAllowed:
        raise HttpError(403, NOT_YOURS) from None
    return Status(204, None)


class DayIn(Schema):
    moved_on: date


class MoveIn(DayIn):
    old: UUID
    new: UUID


class MovedOut(Schema):
    # Its old addresses, most clicks first, and the new one.
    old: list[str]
    more: int
    to: str | None
    by: Literal["redirect", "person", "address", ""]
    # No new page found, sent to the new home page or to a third site, a new page that doesn't open, one
    # not shown by Google yet, or shown. `waiting` until the new site has figures from after the move.
    state: moves.State
    before: int
    now_old: int | None
    now_new: int | None


class MovePointOut(Schema):
    start: date
    end: date
    old: int | None
    new: int | None
    total: int | None
    part: bool


class MoveReportOut(Schema):
    move: MoveOut
    now: PeriodOut | None
    before: PeriodOut | None
    clicks_before: int | None
    clicks_old: int | None
    clicks_new: int | None
    partial: bool
    last_year: int | None
    points: list[MovePointOut]
    # How many old pages are in each state, and the clicks they had before.
    counts: dict[str, int]
    clicks: dict[str, int]
    pages: list[MovedOut]
    page: int
    size: int
    total: int
    unread: int
    waiting: list[UUID]
    shared: bool
    counting: bool
    also: list[UUID]
    split: list[UUID]


class MoveAsked(Schema):
    # Only those not across yet, or every old page.
    show: Literal["left", "all"] = "left"
    page: int = Field(1, ge=1)


MOVED_SIZE = 50
# How many old addresses of one new page are named.
OLD_NAMED = 3


def _moving(request: HttpRequest, work):
    try:
        return work(allowed(request, Action.MANAGE).workspace)
    except moves.Gone:
        raise HttpError(404, NO_MOVE) from None
    except moves.Refused as e:
        raise HttpError(400, str(e)) from None


@router.post("/site-moves", response={201: MoveOut})
def add_move(request: HttpRequest, payload: MoveIn):
    """Say that one site took over from another. Saying it again changes the day."""
    return Status(201, _moving(request, lambda w: moves.make(w, payload.old, payload.new, payload.moved_on)))


@router.put("/site-moves/{move_id}", response=MoveOut)
def change_move(request: HttpRequest, move_id: UUID, payload: DayIn):
    return _moving(request, lambda w: moves.redate(w, move_id, payload.moved_on))


@router.delete("/site-moves/{move_id}", response={204: None})
def delete_move(request: HttpRequest, move_id: UUID):
    """The move goes. Its sites and their figures stay."""
    _moving(request, lambda w: moves.forget(w, move_id))
    return Status(204, None)


@router.get("/site-moves/{move_id}", response=MoveReportOut)
def one_move(request: HttpRequest, move_id: UUID, asked: Query[MoveAsked]):
    """How the move went, and its old pages, most clicks lost first."""
    workspace = allowed(request, Action.MANAGE).workspace
    move = moves.listed(workspace).filter(id=move_id).first()
    if move is None:
        raise HttpError(404, NO_MOVE)
    counting.nudge(workspace, patient=True)
    try:
        with query.answering("That took too long. Try again in a minute."):
            found = moves.look(workspace, move)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    counts, clicks = Counter(), Counter()
    for page in found.pages:
        counts[page.state] += len(page.old)
        clicks[page.state] += page.before
    shown = [p for p in found.pages if asked.show == "all" or p.state not in ("across", "waiting")]
    # Pages come across, so a list kept open or bookmarked gets shorter.
    page = min(asked.page, max(1, -(-len(shown) // MOVED_SIZE)))
    start = (page - 1) * MOVED_SIZE
    return {
        **vars(found),
        "now": found.now and _period(found.now),
        "before": found.before and _period(found.before),
        "counts": counts,
        "clicks": clicks,
        "pages": [
            {**vars(p), "old": p.old[:OLD_NAMED], "more": max(0, len(p.old) - OLD_NAMED)}
            for p in shown[start : start + MOVED_SIZE]
        ],
        "page": page,
        "size": MOVED_SIZE,
        "total": len(shown),
    }
