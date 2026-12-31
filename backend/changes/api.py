"""What changed on a site: marks for its charts, the Changes list, and notes. See
docs/decisions/0170.

Everyone who sees every brief can see these, as they hold no figures. Whoever can change a brief
can write a note, and change or delete anyone's."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest
from ninja import Field, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from sites import addresses
from sites import api as sites_api
from sites.models import Page, Site, SitePage

from . import marks, notes
from .models import NOTE_MAX, Note, NotePage

router = Router(auth=django_auth)

PAGE_SIZE = 50
NAMES_SHOWN = 20
NOTE_GONE = "That note is no longer there. Someone may have deleted it."
PAGE_GONE = "One of those pages is no longer in the site. Choose the pages again."
# Far from where counting on from one could run out of days.
Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 1, 1))]


class PageOut(Schema):
    # None for an address that is none of the pages known here.
    id: UUID | None
    title: str
    address: str


class MarkOut(Schema):
    kind: str
    id: str
    start: date
    # None while it is still going on.
    end: date | None
    title: str
    whole_site: bool
    pages: list[PageOut]
    at: datetime | None
    by: str
    # For a page sent from here: the brief, and the draft's revision and content score then.
    brief: UUID | None
    revision: int | None = None
    score: float | None = None


class MarksOut(Schema):
    marks: list[MarkOut]


class ChangesOut(Schema):
    rows: list[MarkOut]
    total: int
    # How many there are of each kind, whichever are shown.
    kinds: dict[str, int]
    page: int
    page_size: int


class NoteIn(Schema):
    text: str = Field(min_length=1, max_length=NOTE_MAX)
    start: Day
    # Left out, the same day.
    end: Day | None = None
    # Left out, the whole site.
    pages: list[UUID] | None = None


class NameOut(Schema):
    id: UUID
    title: str
    address: str


def _site(workspace: Workspace, site_id: UUID) -> Site:
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise HttpError(404, sites_api.GONE)
    return site


@router.get("/sites/{site_id}/marks", response=MarksOut)
def list_marks(
    request: HttpRequest,
    site_id: UUID,
    start: Day | None = None,
    end: Day | None = None,
    page: UUID | None = None,
):
    """For a chart of these days: of the site, or of one of its pages. Either end can be left open."""
    place = allowed(request, Action.SEE_ALL)
    asked = marks.Asked(place.workspace, _site(place.workspace, site_id), start, end)
    found = marks.find(asked, page_id=page)
    return {"marks": marks.shown(place.workspace, found, sends_whole=place.allows(Action.CHANGE))}


@router.get("/sites/{site_id}/changes", response=ChangesOut)
def list_changes(request: HttpRequest, site_id: UUID, kind: str = "", page: int = 1):
    """Everything known to have changed, the newest first."""
    place = allowed(request, Action.SEE_ALL)
    workspace = place.workspace
    found = marks.find(marks.Asked(workspace, _site(workspace, site_id)))
    kinds = {name: sum(mark.kind == name for mark in found) for name in marks.SOURCES}
    if kind:
        found = [mark for mark in found if mark.kind == kind]
    page = min(max(page, 1), max(1, -(-len(found) // PAGE_SIZE)))
    rows = found[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    return {
        "rows": marks.shown(workspace, rows, sends_whole=place.allows(Action.CHANGE)),
        "total": len(found),
        "kinds": kinds,
        "page": page,
        "page_size": PAGE_SIZE,
    }


@router.get("/sites/{site_id}/page-names", response=list[NameOut])
def page_names(request: HttpRequest, site_id: UUID, q: str = ""):
    """The site's pages by title or address, a few at a time, for choosing some."""
    workspace = allowed(request, Action.SEE_ALL).workspace
    listed = SitePage.objects.in_workspace(workspace).filter(site=_site(workspace, site_id))
    rows = Page.objects.in_workspace(workspace).filter(id__in=listed.values("page_id"), excluded=False)
    if words := q.replace("\x00", "").strip():
        rows = rows.filter(Q(title__icontains=words) | Q(h1__icontains=words) | Q(address__icontains=words))
    return [
        {"id": page.id, "title": marks.name_of(page), "address": page.address}
        for page in rows.order_by("address").only("id", "title", "h1", "address")[:NAMES_SHOWN]
    ]


# --- notes --------------------------------------------------------------------------------


@contextmanager
def _writing(request: HttpRequest, site_id: UUID) -> Iterator[Workspace]:
    """The workspace, then the site, held as every write that points at them does."""
    workspace = allowed(request, Action.CHANGE).workspace
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.CHANGE, workspace):
            raise HttpError(403, refusal(Action.CHANGE))
        try:
            sites_api.hold(workspace.id, site_id)
        except HttpError:
            raise HttpError(404, sites_api.GONE) from None
        yield workspace


def _held(workspace: Workspace, site_id: UUID, note_id: UUID) -> Note:
    own = Note.objects.in_workspace(workspace).filter(site_id=site_id, id=note_id)
    note = own.select_for_update(no_key=True).first()
    if note is None:
        raise HttpError(404, NOTE_GONE)
    return note


def _save(
    request: HttpRequest, workspace: Workspace, site_id: UUID, note: Note | None, given: NoteIn
) -> dict:
    text = " ".join(given.text.split())
    if not text or addresses.has_control(text):
        raise HttpError(400, "Write what changed")
    end = given.end or given.start
    if end < given.start:
        raise HttpError(400, "The last day can't be before the first")
    if given.pages == []:
        raise HttpError(400, "Choose at least one page, or the whole site")
    try:
        saved = notes.write(
            workspace,
            site_id,
            note,
            text=text,
            start=given.start,
            end=end,
            pages=given.pages,
            author=request.user,
        )
    except notes.NoPage:
        raise HttpError(400, PAGE_GONE) from None
    asked = marks.Asked(workspace, _site(workspace, site_id), given.start, end)
    mine = [mark for mark in marks.find(asked, ["note"]) if mark.id == str(saved.id)]
    return marks.shown(workspace, mine)[0]


@router.post("/sites/{site_id}/notes", response={201: MarkOut})
def add_note(request: HttpRequest, site_id: UUID, payload: NoteIn):
    with _writing(request, site_id) as workspace:
        return Status(201, _save(request, workspace, site_id, None, payload))


@router.put("/sites/{site_id}/notes/{note_id}", response=MarkOut)
def change_note(request: HttpRequest, site_id: UUID, note_id: UUID, payload: NoteIn):
    with _writing(request, site_id) as workspace:
        return _save(request, workspace, site_id, _held(workspace, site_id, note_id), payload)


@router.delete("/sites/{site_id}/notes/{note_id}", response={204: None})
def delete_note(request: HttpRequest, site_id: UUID, note_id: UUID):
    with _writing(request, site_id) as workspace:
        note = _held(workspace, site_id, note_id)
        NotePage.objects.in_workspace(workspace).filter(note=note).delete()
        Note.objects.in_workspace(workspace).filter(id=note.id).delete()
    return Status(204, None)
