"""The monthly budget, what the month has spent, and the estimate shown before paid work.

The budget is off unless an owner or admin sets one. With one set, work that could take
the month over it asks first: the person sees the estimate and what is left, and only an
owner or admin can go ahead. Nothing is stopped part way, and nothing is refused without saying why.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from accounts.models import Workspace
from engine import build as engine_build

from . import access
from .models import Budget, CostRecord

# What each part of the work can cost when nothing it needs is cached, in US dollars,
# rounded up from what the services charge (decision 0050). The estimate is "at most"
# by design: a rebuild usually reads everything from the cache and costs nothing.
SEARCH_USD = Decimal("0.02")  # a search, its AI Overview, a deeper search and its links
ANSWERS_USD = Decimal("0.06")  # the main keyword's AI answers: 13 at US$0.004, rounded up
# One fact looked for in one text, for the AI search score. Facts are asked about four at a time, at about
# US$0.0009 a request. This covers asking about every one of them again
# alone, once, as one left out of a reply is. A second time is rare enough to leave out.
CHECK_FACT_USD = Decimal("0.0012")
PAGE_USD = Decimal("0.005")  # a page the plain read could not get, from the paid fallback


def month_start(now: datetime | None = None) -> datetime:
    """The start of the month, in UTC. A month's spend runs from here to the next."""
    now = timezone.now() if now is None else now
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def spent(workspace: Workspace, since: datetime | None = None) -> Decimal:
    """What the workspace has spent since the start of the month. A plain read."""
    total = (
        CostRecord.objects.in_workspace(workspace)
        .filter(at__gte=since or month_start())
        .aggregate(total=Sum("usd"))["total"]
    )
    return total or Decimal(0)


def budget_of(workspace: Workspace) -> Decimal | None:
    return Budget.objects.in_workspace(workspace).values_list("usd", flat=True).first()


def estimate_build(job_kind: str, also: list[str] | None, chosen: int = 0) -> Decimal:
    """The most a build or page search can cost if nothing it needs is cached.

    `chosen` is how many pages were picked by hand, which has no upper limit."""
    extra = len(also or [])
    searches = SEARCH_USD * (1 + extra)
    if job_kind == "find_pages":
        return searches
    pages = PAGE_USD * max(chosen, engine_build.MAX_FETCHES + engine_build.EXTRA_PAGES_WANTED * extra)
    return searches + ANSWERS_USD + pages


def estimate_searches(keywords: int) -> Decimal:
    """The most these new keywords' searches can cost. Those already made come from the cache."""
    return SEARCH_USD * keywords


def estimate_import() -> Decimal:
    return PAGE_USD


def estimate_check(facts: int, pages: int) -> Decimal:
    """A draft's AI check, and the ranking pages checked beside it the first time."""
    return CHECK_FACT_USD * facts * (1 + pages)


@dataclass(frozen=True)
class Standing:
    budget: Decimal | None
    spent: Decimal
    estimate: Decimal
    month: str

    @property
    def left(self) -> Decimal | None:
        return None if self.budget is None else self.budget - self.spent

    @property
    def over(self) -> bool:
        return self.budget is not None and self.spent + self.estimate > self.budget

    def out(self, can_go_ahead: bool) -> dict:
        return {
            "month": self.month,
            "budget": _money(self.budget),
            "spent": _money(self.spent),
            "left": _money(self.left),
            "estimate": _money(self.estimate),
            "can_go_ahead": can_go_ahead,
        }


def _money(value: Decimal | None) -> float | None:
    return None if value is None else float(round(value, 6))


def standing(workspace: Workspace, estimate: Decimal) -> Standing:
    start = month_start()
    return Standing(budget_of(workspace), spent(workspace, start), estimate, start.strftime("%Y-%m"))


class OverBudget(Exception):
    """Work that would take the month over its budget, not yet agreed to by an owner."""

    def __init__(self, standing: Standing, can_go_ahead: bool, refused: bool):
        self.standing = standing
        self.can_go_ahead = can_go_ahead
        # Asked to go ahead by someone who may not.
        self.refused = refused
        super().__init__(self.message)

    @property
    def message(self) -> str:
        if self.refused:
            return "Only an owner or admin can go over the monthly budget."
        if self.can_go_ahead:
            return "This could take the workspace over its monthly budget. Go ahead anyway?"
        return (
            "This could take the workspace over its monthly budget. "
            "Ask an owner or admin to go ahead or raise it."
        )

    def out(self) -> dict:
        return {"detail": self.message, "budget": self.standing.out(self.can_go_ahead)}


def guard(workspace: Workspace, user_id: uuid.UUID | str | None, estimate: Decimal, go_ahead: bool) -> None:
    """Raise OverBudget when the work could take the month over budget, unless an owner or admin said
    to go ahead. Plain reads only, so it fits inside any transaction (decision 0040)."""
    now = standing(workspace, estimate)
    if not now.over:
        return
    allowed = access.can_go_over_budget(access.role(user_id, workspace))
    if go_ahead and allowed:
        return
    raise OverBudget(now, can_go_ahead=allowed, refused=go_ahead)
