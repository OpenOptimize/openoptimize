"""The Usage screen, the monthly budget and each brief's cost (decision 0050)."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts.models import User, Workspace, hold_workspace, workspace_for
from briefs.models import Brief
from publicapi.models import ApiToken

from . import access
from .budget import _money, budget_of, month_start
from .budget import spent as spent_this_month
from .models import Budget, CostRecord

router = Router(auth=django_auth)

MONTH = re.compile(r"^(\d{4})-(\d{2})$")
# How many earlier months the screen lists.
MONTHS_SHOWN = 12
STALE = "This page is out of date. Reload it and check which workspace you are changing."


class KindsOut(Schema):
    search: float
    answers: float
    pages: float


class CostOut(Schema):
    total: float
    kinds: KindsOut
    calls: int
    cached: int


class BriefCostOut(CostOut):
    brief_id: UUID | None
    label: str
    # Whether the brief is still in the workspace. A deleted brief's spend stays.
    exists: bool


class PersonCostOut(CostOut):
    user_id: UUID | None
    token_id: UUID | None
    label: str


class MonthOut(Schema):
    month: str
    total: float


class BudgetOut(Schema):
    usd: float | None
    spent: float
    left: float | None


class UsageOut(Schema):
    workspace_id: UUID
    month: str
    current_month: str
    total: CostOut
    briefs: list[BriefCostOut]
    people: list[PersonCostOut]
    months: list[MonthOut]
    budget: BudgetOut
    can_manage_budget: bool


class BudgetIn(Schema):
    # The workspace the page was loaded for, so a tab left open never changes another's.
    workspace: UUID
    # US dollars a month. None turns the budget off.
    usd: Decimal | None = Field(default=None, ge=0, le=1_000_000, max_digits=9, decimal_places=2)


def _viewer(request: HttpRequest) -> tuple[Workspace, str | None]:
    workspace = workspace_for(request.user)
    if workspace is None:
        raise HttpError(403, "This account has no workspace")
    role = access.role(request.user.pk, workspace)
    if not access.can_see_usage(role):
        raise HttpError(403, "Only an owner can see usage")
    return workspace, role


def _cost(row: dict) -> dict:
    return {
        "total": _money(row["total"] or Decimal(0)),
        "kinds": {k: _money(row[k] or Decimal(0)) for k in ("search", "answers", "pages")},
        "calls": row["calls"],
        "cached": row["cached"],
    }


_SPLIT = {
    "total": Sum("usd"),
    "search": Sum("usd", filter=Q(kind=CostRecord.Kind.SEARCH)),
    "answers": Sum("usd", filter=Q(kind=CostRecord.Kind.ANSWERS)),
    "pages": Sum("usd", filter=Q(kind=CostRecord.Kind.PAGES)),
    "calls": Count("id"),
    "cached": Count("id", filter=Q(cached=True)),
}


def _kinds(rows) -> dict:
    """Totals of a set of records, split by kind."""
    return _cost(rows.aggregate(**_SPLIT))


def _month(raw: str) -> tuple[datetime, datetime, str]:
    current = month_start()
    if not raw:
        start = current
    else:
        found = MONTH.match(raw)
        if not found or not 1 <= int(found.group(1)) <= 9998 or not 1 <= int(found.group(2)) <= 12:
            raise HttpError(400, "Give the month as YYYY-MM")
        start = current.replace(year=int(found.group(1)), month=int(found.group(2)))
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, end, start.strftime("%Y-%m")


def brief_cost(workspace: Workspace, brief_id: UUID) -> dict:
    """Everything a brief's builds and imports have cost, split by kind."""
    return _kinds(CostRecord.objects.in_workspace(workspace).filter(brief_id=brief_id))


@router.get("/usage", response=UsageOut)
def usage(request: HttpRequest, month: str = ""):
    workspace, role = _viewer(request)
    start, end, label = _month(month)
    rows = CostRecord.objects.in_workspace(workspace).filter(at__gte=start, at__lt=end)

    by_brief = list(
        rows.values("brief_id")
        .annotate(keyword=Max("brief_keyword"), **_SPLIT)
        .order_by("-total", "brief_id")
    )
    ids = [r["brief_id"] for r in by_brief if r["brief_id"]]
    briefs = {
        b["id"]: b["title"] or b["keyword"]
        for b in Brief.objects.in_workspace(workspace).filter(id__in=ids).values("id", "title", "keyword")
    }

    by_person = list(rows.values("user_id", "token_id").annotate(**_SPLIT).order_by("-total", "user_id"))
    people = {
        u["id"]: u["name"] or u["email"]
        for u in User.objects.filter(id__in={r["user_id"] for r in by_person if r["user_id"]}).values(
            "id", "name", "email"
        )
    }
    tokens = dict(
        ApiToken.objects.in_workspace(workspace)
        .filter(id__in={r["token_id"] for r in by_person if r["token_id"]})
        .values_list("id", "name")
    )

    def person(row: dict) -> str:
        who = people.get(row["user_id"], "Someone no longer here")
        if row["token_id"]:
            name = tokens.get(row["token_id"], "a deleted token")
            return f"API token “{name}” ({who})"
        return who

    current = month_start()
    earlier = (
        CostRecord.objects.in_workspace(workspace)
        .filter(at__lt=current)
        .annotate(month=TruncMonth("at"))
        .values("month")
        .annotate(total=Sum("usd"))
        .order_by("-month")[:MONTHS_SHOWN]
    )
    budget = budget_of(workspace)
    spent = spent_this_month(workspace, current)
    return {
        "workspace_id": workspace.id,
        "month": label,
        "current_month": current.strftime("%Y-%m"),
        "total": _kinds(rows),
        "briefs": [
            {
                **_cost(r),
                "brief_id": r["brief_id"],
                "label": briefs.get(r["brief_id"]) or r["keyword"] or "No brief",
                "exists": r["brief_id"] in briefs,
            }
            for r in by_brief
        ],
        "people": [
            {**_cost(r), "user_id": r["user_id"], "token_id": r["token_id"], "label": person(r)}
            for r in by_person
        ],
        "months": [{"month": m["month"].strftime("%Y-%m"), "total": _money(m["total"])} for m in earlier],
        "budget": {
            "usd": _money(budget),
            "spent": _money(spent),
            "left": _money(None if budget is None else budget - spent),
        },
        "can_manage_budget": access.can_manage_budget(role),
    }


@router.put("/usage/budget", response=BudgetOut)
def set_budget(request: HttpRequest, payload: BudgetIn):
    workspace = workspace_for(request.user)
    if workspace is None:
        raise HttpError(403, "This account has no workspace")
    if payload.workspace != workspace.id:
        raise HttpError(409, STALE)
    if not access.can_manage_budget(access.role(request.user.pk, workspace)):
        raise HttpError(403, "Only an owner can set the budget")
    with transaction.atomic():
        # The workspace first (decision 0040, rule 1), then its budget row.
        if not hold_workspace(workspace.id):
            raise HttpError(404, "This workspace no longer exists")
        # Make the row if there is none, so two owners saving the first budget at once both find
        # it, rather than both inserting and one failing on the one-budget rule.
        Budget.objects.bulk_create([Budget(workspace=workspace)], ignore_conflicts=True)
        row = Budget.objects.in_workspace(workspace).select_for_update().get()
        row.usd = payload.usd
        row.save()
    spent = spent_this_month(workspace)
    return {
        "usd": _money(row.usd),
        "spent": _money(spent),
        "left": _money(None if row.usd is None else row.usd - spent),
    }


@router.get("/briefs/{brief_id}/cost", response=CostOut)
def get_brief_cost(request: HttpRequest, brief_id: UUID):
    workspace, _role = _viewer(request)
    if not Brief.objects.in_workspace(workspace).filter(id=brief_id).exists():
        raise HttpError(404, "Brief not found")
    return brief_cost(workspace, brief_id)
