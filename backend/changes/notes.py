"""Notes people add to a site's charts. See docs/decisions/0170."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from uuid import UUID

from django.db.models import Exists, OuterRef, Q, QuerySet

from accounts.models import User, Workspace
from sites.models import Page, PageUrl, SitePage

from .marks import Asked, Mark, key_of, page_keys
from .models import Note, NotePage


class NoPage(Exception):
    """One of the pages isn't the site's any more."""


def _rows(asked: Asked) -> QuerySet[Note]:
    days = Q()
    if asked.last is not None:
        days &= Q(start__lte=asked.last)
    if asked.first is not None:
        days &= Q(end__gte=asked.first)
    rows = Note.objects.in_workspace(asked.workspace).filter(days, site=asked.site)
    if asked.page is None:
        return rows
    named = NotePage.objects.in_workspace(asked.workspace).filter(
        note=OuterRef("id"), key__in=page_keys(asked)
    )
    return rows.filter(Q(about=Note.About.SITE) | Exists(named))


def count(asked: Asked) -> int:
    return _rows(asked).count()


def marks(asked: Asked) -> list[Mark]:
    rows = list(_rows(asked).select_related("author").order_by("-start", "-id")[: asked.newest])
    about: dict[UUID, dict[str, str]] = defaultdict(dict)
    pages = NotePage.objects.in_workspace(asked.workspace).filter(note__in=[row.id for row in rows])
    for note_id, key, address in pages.values_list("note_id", "key", "address"):
        about[note_id][key] = address
    return [
        Mark(
            kind="note",
            id=str(row.id),
            start=row.start,
            end=row.end,
            title=row.text,
            pages=about[row.id] if row.about == Note.About.PAGES else None,
            by=(row.author.name or row.author.email) if row.author else "",
        )
        for row in rows
    ]


def write(
    workspace: Workspace,
    site_id: UUID,
    note: Note | None,
    *,
    text: str,
    start: date,
    end: date,
    pages: list[UUID] | None,
    author: User,
) -> Note:
    """Make a note, or change one. Call it in a transaction that holds the workspace and the site,
    and the note if there is one. `pages` of None is the whole site."""
    kept: dict[str, str] = {}
    if note is not None:
        own = NotePage.objects.in_workspace(workspace).filter(note=note)
        kept = dict(own.values_list("key", "address"))
    chosen = addresses_of(workspace, site_id, pages, kept) if pages is not None else {}
    fields = {
        "about": Note.About.SITE if pages is None else Note.About.PAGES,
        "start": start,
        "end": end,
        "text": text,
    }
    if note is None:
        note = Note.objects.create(workspace=workspace, site_id=site_id, author=author, **fields)
    else:
        Note.objects.in_workspace(workspace).filter(id=note.id).update(**fields)
        gone = kept.keys() - chosen.keys()
        if gone:
            NotePage.objects.in_workspace(workspace).filter(note=note, key__in=gone).delete()
    NotePage.objects.bulk_create(
        NotePage(workspace=workspace, note=note, key=key, address=address)
        for key, address in chosen.items()
        if key not in kept
    )
    return note


def addresses_of(
    workspace: Workspace, site_id: UUID, pages: list[UUID], kept: dict[str, str]
) -> dict[str, str]:
    """Each chosen page's address, by key. A page the note has already keeps the addresses it was
    written for, and may have left the site since."""
    wanted = set(pages)
    had: dict[UUID, dict[str, str]] = defaultdict(dict)
    urls = PageUrl.objects.in_workspace(workspace).filter(key__in=list(kept), page_id__in=wanted)
    for key, page_id in urls.values_list("key", "page_id"):
        had[page_id][key] = kept[key]
    found = {key: address for addresses in had.values() for key, address in addresses.items()}
    new = wanted - had.keys()
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page_id__in=new)
    rows = Page.objects.in_workspace(workspace).filter(id__in=listed.values("page_id"))
    addresses = [
        (key, address) for address in rows.values_list("address", flat=True) if (key := key_of(address))
    ]
    if len(addresses) != len(new) or not wanted:
        raise NoPage
    return found | dict(addresses)


def remove_for_site(workspace: Workspace, site_id: UUID) -> None:
    """For a site being deleted, in its transaction. Row by row, as the rest of the site goes."""
    own = Note.objects.in_workspace(workspace).filter(site_id=site_id)
    held = list(own.select_for_update().order_by("id").values_list("id", flat=True))
    about = NotePage.objects.in_workspace(workspace).filter(note_id__in=held)
    pages = list(about.select_for_update().order_by("id").values_list("id", flat=True))
    for model, ids in ((NotePage, pages), (Note, held)):
        gone = model._base_manager.filter(workspace=workspace, id__in=ids)
        gone._raw_delete(gone.db)
