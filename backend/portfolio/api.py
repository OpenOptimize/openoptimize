"""The All sites screen. See docs/decisions/0220.

Anyone who sees every brief sees the workspace's sites. Search Console figures are for owners
and admins, as everywhere (docs/decisions/0071)."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed
from accounts.models import hold_workspace
from googledata import query
from googledata.sitepages_api import Compare, NumbersOut, PeriodOut, Range
from googledata.sites_api import GONE
from sites.models import Site

from . import counting, reading
from .models import SiteChoice

router = Router(auth=django_auth)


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


class AllSitesOut(Schema):
    # None without any figures, or for someone who may not see them.
    dates: DatesOut | None
    # Those with a Search Console property.
    sites: list[SiteFiguresOut]
    choices: list[ChoiceOut]
    # Whether some are still to be added up, for the first time or again, so more is on its way.
    counting: bool


class AskedIn(Schema):
    range: Range = "28"
    compare: Compare = "previous"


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
    spans = [{"start": start, "end": end} for start, end in dates.periods]
    return {
        "range": dates.range,
        "compare": dates.compare,
        "spans": {name: {"start": start, "end": end} for name, (start, end) in dates.spans.items()},
        "first": dates.first,
        "last": dates.last,
        "period": spans[0],
        "before": spans[1] if len(spans) > 1 else None,
        "step": answer.step,
    }


def _choices(workspace, user_id) -> list[SiteChoice]:
    return list(SiteChoice.objects.in_workspace(workspace).filter(user_id=user_id).order_by("site_id"))


@router.get("/all-sites", response=AllSitesOut)
def all_sites(request: HttpRequest, asked: Query[AskedIn]):
    """Every site over the same dates."""
    place = allowed(request, Action.SEE_ALL)
    choices = _choices(place.workspace, request.user.pk)
    if not place.allows(Action.MANAGE):
        return {"dates": None, "sites": [], "choices": choices, "counting": False}
    counting.nudge(place.workspace, patient=True)
    try:
        with query.answering():
            answer = reading.answer(place.workspace, asked.range, asked.compare)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "dates": _dates(answer),
        "sites": [_site(row) for row in answer.rows],
        "choices": choices,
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
