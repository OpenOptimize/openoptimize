"""How much of a site's search Google won't name. See docs/decisions/0163. Only for owners and admins."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.security import django_auth

from accounts.models import Workspace
from googledata import performance, sitepages
from googledata.performance_api import PerformanceIn, _answering, _needed

from . import anonymized
from .brands_api import _site

router = Router(auth=django_auth)


class AnonymizedIn(PerformanceIn):
    of: anonymized.Of = "clicks"


class AmountOut(Schema):
    clicks: int
    impressions: int
    anonymized_clicks: int
    anonymized_impressions: int


class PointOut(Schema):
    start: date
    end: date
    # None when no day of it could be measured.
    now: AmountOut | None


class PageOut(AmountOut):
    address: str


class AnonymizedOut(Schema):
    """Without `now`, `why` says why there is none."""

    now: AmountOut | None = None
    before: AmountOut | None = None
    points: list[PointOut] = []
    # Most anonymized first.
    pages: list[PageOut] = []
    pages_total: int = 0
    # Days of these dates the figures are from, of so many. The rest are missing a part here, or Google
    # gave only the top rows.
    days: int = 0
    days_asked: int = 0
    days_missing: int = 0
    days_cut: int = 0
    # The same for the pages, which Google gives apart.
    pages_days: int = 0
    # How the totals are counted. The pages always are by page.
    counted: Literal["property", "page"] = "property"
    # Why there are no pages, when there are totals.
    pages_why: str = ""
    why: str = ""


def _out(amount: anonymized.Amount | None) -> dict | None:
    if amount is None:
        return None
    return {
        "clicks": amount.clicks,
        "impressions": amount.impressions,
        "anonymized_clicks": amount.anonymized("clicks"),
        "anonymized_impressions": amount.anonymized("impressions"),
    }


@router.get("/sites/{site_id}/performance/anonymized", response=AnonymizedOut)
def get_anonymized(request: HttpRequest, site_id: UUID, given: Query[AnonymizedIn]):
    workspace, _ = _site(request, site_id)
    with _answering():
        asked, _last = _needed(workspace, site_id, given)
        return answer(workspace, site_id, asked, given.of)


def answer(workspace: Workspace, site_id: UUID, asked: performance.Asked, of: anonymized.Of) -> dict:
    """For the app and the public API alike."""
    if why := anonymized.why_not(asked):
        return {"why": why}
    found = anonymized.by_day(workspace, site_id, asked)
    shown = sitepages.days_in(asked.periods[:1])
    now = found and anonymized.total(found.days, asked.periods[0])
    if found is None or now is None:
        if found is None:
            return {"why": anonymized.why_none(asked), "days_asked": len(shown)}
        why = anonymized.why_none(asked, found.missing, found.cut)
        days = {"days_asked": len(shown), "days_missing": found.missing, "days_cut": found.cut}
        return {"why": why, **days}
    before = None
    # A share of fewer days isn't the same share.
    if len(asked.periods) > 1 and set(found.days) == sitepages.days_in(asked.periods):
        before = anonymized.total(found.days, asked.periods[1])
    pages, total, days, pages_why = anonymized.by_page(workspace, site_id, asked, of)
    return {
        "now": _out(now),
        "before": _out(before),
        "points": [
            {"start": s, "end": e, "now": _out(n)}
            for s, e, n in anonymized.points(found.days, asked.periods[0])
        ],
        "pages": [{"address": page["address"], **(_out(page["amount"]) or {})} for page in pages],
        "pages_total": total,
        "days": len(shown & set(found.days)),
        "days_asked": len(shown),
        "days_missing": found.missing,
        "days_cut": found.cut,
        "pages_days": days,
        "counted": "page" if found.by_page else "property",
        "pages_why": pages_why,
    }
