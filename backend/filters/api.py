"""Saved filters, and those too long for an address. See docs/decisions/0161."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest
from ninja import Field, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from sites import api as sites_api
from sites.models import Site

from . import kept, tree
from .models import NAME_MAX, SavedFilter

router = Router(auth=django_auth)

SITE_GONE = "Site not found"
FILTER_GONE = "Saved filter not found"
ANY = frozenset(tree.FIELDS)


class SaveIn(Schema):
    name: str = Field(min_length=1, max_length=NAME_MAX)
    # As an address writes them, or `kept:` and an id.
    filters: str
    shared: bool = False


class ChangeIn(Schema):
    name: str | None = Field(None, min_length=1, max_length=NAME_MAX)
    filters: str | None = None
    shared: bool | None = None


class SavedOut(Schema):
    id: UUID
    name: str
    filters: str
    shared: bool
    mine: bool
    # Whether this person may rename, change or delete it.
    can_change: bool


class KeepIn(Schema):
    filters: str


class KeptOut(Schema):
    id: UUID


class ConditionsOut(Schema):
    filters: str


def _place(request: HttpRequest, site_id: UUID):
    place = allowed(request, Action.SEE_ALL)
    if not Site.objects.in_workspace(place.workspace).filter(id=site_id).exists():
        raise HttpError(404, SITE_GONE)
    return place


@contextmanager
def _writing(request: HttpRequest, workspace: Workspace, site_id: UUID) -> Iterator[None]:
    """The workspace, the person, then the site, as every write that points at one holds them."""
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.SEE_ALL, workspace):
            raise HttpError(403, refusal(Action.SEE_ALL))
        try:
            sites_api.hold(workspace.id, site_id)
        except HttpError:
            raise HttpError(404, SITE_GONE) from None
        yield


def _conditions(workspace: Workspace, site_id: UUID, text: str) -> Any:
    """What was sent, once it is known to be readable and to say something."""
    try:
        if text.startswith(kept.PREFIX):
            return kept.find(workspace, site_id, text.removeprefix(kept.PREFIX))
        if not tree.read(text, ANY):
            raise HttpError(400, "Add a filter first.")
        return tree.tidy(text)
    except tree.Refused as e:
        raise HttpError(400, str(e)) from None


def _name(text: str) -> str:
    name = " ".join(text.replace("\x00", "").split())
    if not name:
        raise HttpError(400, "Give it a name.")
    return name


def _out(row: SavedFilter, request: HttpRequest, manages: bool) -> dict:
    mine = row.made_by_id == request.user.pk
    return {
        "id": row.id,
        "name": row.name,
        "filters": json.dumps(row.conditions, separators=(",", ":"), ensure_ascii=False),
        "shared": row.shared,
        "mine": mine,
        "can_change": mine or manages,
    }


def _seen(request: HttpRequest, workspace: Workspace, site_id: UUID):
    rows = SavedFilter.objects.in_workspace(workspace).filter(site_id=site_id)
    return rows.filter(Q(shared=True) | Q(made_by=request.user.pk))


def _changeable(request: HttpRequest, workspace: Workspace, site_id: UUID, filter_id: UUID) -> SavedFilter:
    row = _seen(request, workspace, site_id).select_for_update(of=("self",)).filter(id=filter_id).first()
    if row is None:
        raise HttpError(404, FILTER_GONE)
    if row.made_by_id != request.user.pk and not access.can(request.user.pk, Action.MANAGE, workspace):
        raise HttpError(403, "Only whoever saved it, an owner or an admin can change this.")
    return row


def _may_share(request: HttpRequest, workspace: Workspace) -> None:
    if not access.can(request.user.pk, Action.CHANGE, workspace):
        raise HttpError(403, refusal(Action.CHANGE))


@router.get("/sites/{site_id}/saved-filters", response=list[SavedOut])
def list_saved(request: HttpRequest, site_id: UUID):
    """This person's own, and those shared with the workspace."""
    place = _place(request, site_id)
    rows = _seen(request, place.workspace, site_id).order_by("name", "id")
    return [_out(row, request, place.allows(Action.MANAGE)) for row in rows]


@router.post("/sites/{site_id}/saved-filters", response={201: SavedOut})
def save(request: HttpRequest, site_id: UUID, payload: SaveIn):
    place = _place(request, site_id)
    name = _name(payload.name)
    conditions = _conditions(place.workspace, site_id, payload.filters)
    try:
        with _writing(request, place.workspace, site_id):
            if payload.shared:
                _may_share(request, place.workspace)
            row = SavedFilter.objects.create(
                workspace=place.workspace,
                site_id=site_id,
                name=name,
                conditions=conditions,
                shared=payload.shared,
                made_by=request.user,
            )
    except IntegrityError:
        raise HttpError(409, f"You already have a filter named “{name}”.") from None
    return Status(201, _out(row, request, place.allows(Action.MANAGE)))


@router.patch("/sites/{site_id}/saved-filters/{filter_id}", response=SavedOut)
def change(request: HttpRequest, site_id: UUID, filter_id: UUID, payload: ChangeIn):
    place = _place(request, site_id)
    name = None if payload.name is None else _name(payload.name)
    new = None if payload.filters is None else _conditions(place.workspace, site_id, payload.filters)
    try:
        with _writing(request, place.workspace, site_id):
            row = _changeable(request, place.workspace, site_id, filter_id)
            if name not in (None, row.name) and row.made_by_id != request.user.pk:
                # A name already taken by one of theirs would give away that it is there.
                raise HttpError(403, "Only whoever saved it can rename it.")
            if payload.shared is not None and payload.shared != row.shared:
                _may_share(request, place.workspace)
                row.shared = payload.shared
            row.name = name or row.name
            row.conditions = row.conditions if new is None else new
            row.save(update_fields=["name", "conditions", "shared", "updated"])
    except IntegrityError:
        raise HttpError(409, f"There is already a filter named “{name}”.") from None
    return _out(row, request, place.allows(Action.MANAGE))


@router.delete("/sites/{site_id}/saved-filters/{filter_id}", response={204: None})
def delete(request: HttpRequest, site_id: UUID, filter_id: UUID):
    place = _place(request, site_id)
    with _writing(request, place.workspace, site_id):
        _changeable(request, place.workspace, site_id, filter_id).delete()
    return Status(204, None)


@router.post("/sites/{site_id}/kept-filters", response={201: KeptOut})
def keep(request: HttpRequest, site_id: UUID, payload: KeepIn):
    """Filters too long for an address, which then names them by this id."""
    place = _place(request, site_id)
    conditions = _conditions(place.workspace, site_id, payload.filters)
    with _writing(request, place.workspace, site_id):
        return Status(201, {"id": kept.keep(place.workspace, site_id, conditions)})


@router.get("/sites/{site_id}/kept-filters/{kept_filter_id}", response=ConditionsOut)
def get_kept(request: HttpRequest, site_id: UUID, kept_filter_id: UUID):
    place = _place(request, site_id)
    try:
        found = kept.find(place.workspace, site_id, str(kept_filter_id))
    except tree.Refused as e:
        raise HttpError(404, str(e)) from None
    return {"filters": json.dumps(found, separators=(",", ":"), ensure_ascii=False)}
