"""Pages that moved: which addresses are one page, saying so, and undoing it. See docs/decisions/0174.

Everyone who sees the site's changes sees these. Joining two pages changes every figure shown for them, on
every site that has them, so it is for those who manage sites."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest
from ninja import Field, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from sites import finding
from sites.models import SiteScope

from . import marks, moves
from .api import Day, PageOut, _site
from .models import Move

router = Router(auth=django_auth)

PAGE_SIZE = 50
# Each takes several queries, and nothing else can change the pages meanwhile. The app sends a longer list
# in parts.
MOVES_MOST = 100
MOVE_GONE = "That is no longer there."


class MoveOut(Schema):
    id: UUID
    old: str
    # The page it is now, which may have moved again since.
    page: PageOut
    how: Literal["redirect", "person"]
    # When it moved, or was first seen to. None when it isn't known.
    day: date | None
    by: str
    # Taken apart by someone, so a redirect between them joins nothing.
    apart: bool


class MovesOut(Schema):
    rows: list[MoveOut]
    total: int
    page: int
    page_size: int


class PairIn(Schema):
    # One that is no address, or too long for one, is said with the pair it is in.
    old: str
    new: str


class MovesIn(Schema):
    moves: Annotated[list[PairIn], Field(min_length=1, max_length=MOVES_MOST)]
    day: Day | None = None


class ProblemOut(Schema):
    old: str
    new: str
    why: str


class JoinedOut(Schema):
    joined: int
    # Those that weren't. The rest still are.
    problems: list[ProblemOut]
    # Of those joined, how many have an old address the site doesn't cover, so it has no figures to add.
    outside: int


def shown(workspace: Workspace, rows: list[Move]) -> list[dict]:
    found = [marks.Mark("move", str(m.id), date.min, None, "", pages={m.new_key: m.new}) for m in rows]
    pages = marks.shown(workspace, found)
    return [
        {
            **{name: getattr(m, name) for name in ("id", "how", "day", "apart")},
            "old": moves.old_of(m, said["pages"][0]["address"]),
            "page": said["pages"][0],
            "by": (m.author.name or m.author.email) if m.author else "",
        }
        for m, said in zip(rows, pages, strict=True)
    ]


@router.get("/sites/{site_id}/moves", response=MovesOut)
def list_moves(request: HttpRequest, site_id: UUID, page_id: UUID | None = None, page: int = 1):
    """The newest first: of the site, or of one of its pages."""
    workspace = allowed(request, Action.SEE_ALL).workspace
    rows = moves.of_site(workspace, _site(workspace, site_id), page_id)
    if page_id is not None:
        rows = rows.filter(apart=False)
    total = rows.count()
    page = min(max(page, 1), max(1, -(-total // PAGE_SIZE)))
    rows = rows.select_related("author").order_by("-created", "old_key", "id")
    return {
        "rows": shown(workspace, list(rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE])),
        "total": total,
        "page": page,
        "page_size": PAGE_SIZE,
    }


@contextmanager
def _managing(request: HttpRequest) -> Iterator[Workspace]:
    workspace = allowed(request, Action.MANAGE).workspace
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.MANAGE, workspace):
            raise HttpError(403, refusal(Action.MANAGE))
        yield workspace


@router.post("/sites/{site_id}/moves", response=JoinedOut)
def join_pages(request: HttpRequest, site_id: UUID, payload: MovesIn):
    """Say that pages moved, one or a list of them. One that can't be joined holds up none of the rest."""
    with _managing(request) as workspace:
        site = _site(workspace, site_id)
        pairs, problems = [], []
        keys: set[str] = set()
        for pair in payload.moves:
            try:
                keys |= {moves.address_of(site, text)[1] for text in (pair.old, pair.new)}
                pairs.append(pair)
            except moves.Refused as e:
                problems.append({"old": pair.old, "new": pair.new, "why": str(e)})
        moves.hold(workspace, keys)
        # Deleted while this waited.
        site = _site(workspace, site_id)
        scopes = list(SiteScope.objects.in_workspace(workspace).filter(site=site))
        counted = finding.Rules(scopes, [], [], {})
        outside = 0
        for pair in pairs:
            try:
                moves.join(workspace, site, pair.old, pair.new, day=payload.day, author=request.user)
                outside += not counted.in_scope(*moves.address_of(site, pair.old)[2:])
            except moves.Refused as e:
                problems.append({"old": pair.old, "new": pair.new, "why": str(e)})
    return {"joined": len(payload.moves) - len(problems), "problems": problems, "outside": outside}


def _held(workspace: Workspace, site_id: UUID, move_id: UUID) -> Move:
    def find() -> Move:
        own = moves.of_site(workspace, _site(workspace, site_id)).filter(id=move_id)
        move = own.select_related("was").first()
        if move is None:
            raise HttpError(404, MOVE_GONE)
        return move

    move = find()
    moves.hold(workspace, [move.old_key, move.new_key])
    return find()


@router.post("/sites/{site_id}/moves/{move_id}/apart", response=MoveOut)
def take_apart(request: HttpRequest, site_id: UUID, move_id: UUID):
    """Undo it, whether a person or a redirect joined them. Reading the site again won't join them."""
    with _managing(request) as workspace:
        move = _held(workspace, site_id, move_id)
        try:
            moves.part(workspace, move)
        except moves.Refused as e:
            raise HttpError(409, str(e)) from None
        return shown(workspace, [move])[0]


@router.post("/sites/{site_id}/moves/{move_id}/together", response=MoveOut)
def join_again(request: HttpRequest, site_id: UUID, move_id: UUID):
    """Undo the undoing."""
    with _managing(request) as workspace:
        move = _held(workspace, site_id, move_id)
        try:
            move = moves.join(
                workspace,
                _site(workspace, site_id),
                move.old,
                move.new,
                day=move.day,
                author=move.author,
                how=Move.How(move.how),
            )
        except moves.Refused as e:
            raise HttpError(409, str(e)) from None
        return shown(workspace, [move])[0]
