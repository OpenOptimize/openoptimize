"""The addresses people land on that a site has no page at. See docs/decisions/0146."""

from __future__ import annotations

import csv
import io
from typing import Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.models import Workspace
from googledata import query
from googledata.sitepages_api import PAGE_SIZE, Compare, Range, SearchOut
from sharing.tables import safe
from sites.models import Page, Site

from . import notfound, properties, visits
from . import titles as wording
from .models import Kind, NotFoundTitles
from .visits_api import NONE_YET, NOT_GIVEN, VisitsIn, _address, _answering, _dates, _search, _site

router = Router(auth=django_auth)

TOO_MANY = f"Use at most {wording.TITLES_MAX} phrases."
ODD_LENGTH = f"Each phrase has to be {wording.TITLE_LEAST} to {wording.TITLE_MOST} characters long."
NO_LONGER = "You can no longer change this workspace's sites."


class NotFoundIn(Schema):
    range: Range = "28"
    compare: Compare = "previous"
    q: str = ""
    # Those AI tools led to, or those that were a page of the site.
    show: Literal["", "ai", "was_page"] = ""


class CameOut(Schema):
    # A host and a path, or an AI tool's name. Empty when Google doesn't know.
    source: str
    views: int


class NearestOut(Schema):
    id: UUID
    address: str
    title: str


class NotFoundRowOut(Schema):
    name: str
    address: str
    title: str
    views: int
    before: int | None
    came: list[CameOut]
    # How many more places people came from.
    more: int
    ai: list[CameOut]
    made_up: bool
    was_page: bool
    # The site's page with the most alike address.
    nearest: NearestOut | None


class NotFoundOut(Schema):
    search: SearchOut
    titles: list[str]
    # Whether they are the ones every site starts with.
    usual: bool
    rows: list[NotFoundRowOut]
    total: int
    views: int
    page: int
    page_size: int
    absent: bool
    refused: bool
    # Whether an import is under way that could bring what is absent.
    coming: bool
    missing: int
    # Whether both periods are whole, so that `before` is known.
    compared: bool
    partial: bool


class TitlesIn(Schema):
    # None for the usual ones again.
    titles: list[str] | None


class TitlesOut(Schema):
    titles: list[str]
    usual: bool


def _titles(workspace: Workspace, site_id: UUID) -> dict:
    titles = wording.titles_of(workspace, site_id)
    return {"titles": titles, "usual": titles == list(wording.TITLES)}


@router.get("/sites/{site_id}/not-found", response=NotFoundOut)
def get_not_found(request: HttpRequest, site_id: UUID, given: Query[NotFoundIn], page: int = 1):
    with _answering():
        workspace, site = _site(request, site_id)
        stand = visits.standing(workspace, site_id)
        dates = _dates(stand, VisitsIn(range=given.range, compare=given.compare))
        out = {
            "search": _search(stand, dates),
            **_titles(workspace, site_id),
            "rows": [],
            "total": 0,
            "views": 0,
            "page": 1,
            "page_size": PAGE_SIZE,
            "absent": True,
            "refused": False,
            "coming": any(p.status in properties.BUSY for p in properties.of_site(workspace, site_id)),
            "missing": 0,
            "compared": False,
            "partial": False,
        }
        if dates is None:
            return out
        found = notfound.table(workspace, site_id, dates.periods, query._clean(given.q), given.show)
        rows = found.pop("rows")
        page = min(max(page, 1), max(1, -(-len(rows) // PAGE_SIZE)))
        return {
            **out,
            **found,
            "rows": _with_nearest(workspace, site, rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]),
            "total": len(rows),
            "page": page,
            "refused": found["absent"] and visits._refused(workspace, site_id, Kind.NOT_FOUND),
        }


def _with_nearest(workspace: Workspace, site: Site, rows: list[dict]) -> list[dict]:
    best = notfound.nearest(workspace, site.id, [row["name"] for row in rows])
    pages = Page.objects.in_workspace(workspace).filter(id__in=best.values())
    about = {
        id_: {"id": id_, "address": a, "title": t}
        for id_, a, t in pages.values_list("id", "address", "title")
    }
    return [
        {**row, "address": _address(site, row["name"]), "nearest": about.get(best.get(row["name"]))}
        for row in rows
    ]


@router.put("/sites/{site_id}/not-found/titles", response=TitlesOut)
def set_titles(request: HttpRequest, site_id: UUID, payload: TitlesIn):
    """Change which words in a title mean there is no such page. Google is asked again for every day."""
    workspace, _ = _site(request, site_id)
    titles = None
    if payload.titles is not None:
        said = (" ".join(query._clean(t).split()) for t in payload.titles)
        # Two that differ only in their capitals are one, as first written.
        first: dict[str, str] = {}
        for title in said:
            if title:
                first.setdefault(wording.same(title), title)
        titles = list(first.values()) or None
        if titles and len(titles) > wording.TITLES_MAX:
            raise HttpError(400, TOO_MANY)
        if any(not wording.TITLE_LEAST <= len(t) <= wording.TITLE_MOST for t in titles or ()):
            raise HttpError(400, ODD_LENGTH)
    try:
        with transaction.atomic():
            held = properties._begin(workspace, request.user.pk, site_id)
            own = NotFoundTitles.objects.in_workspace(workspace)
            if titles is None or titles == list(wording.TITLES):
                own.filter(site=held).delete()
            else:
                own.update_or_create(site=held, defaults={"workspace_id": workspace.id, "titles": titles})
            for row in properties._lock_properties(workspace, held):
                new = wording.lacks(row, wording.titles_for(row))
                # One under way reads the words when it next goes on, and again before it ends.
                if new and row.first_asked_at and not row.deleting and row.status not in properties.BUSY:
                    properties.begin(workspace, row, request.user.pk)
    except properties.connections.NotAllowed:
        raise HttpError(403, NO_LONGER) from None
    except properties.Gone:
        raise HttpError(404, "That site no longer exists. Reload and try again.") from None
    return _titles(workspace, site_id)


@router.get("/sites/{site_id}/not-found.csv", response={200: None})
def export_not_found(request: HttpRequest, site_id: UUID, given: Query[NotFoundIn]):
    """The whole list, with where each could lead: a start on a list of redirects."""
    with _answering():
        workspace, site = _site(request, site_id)
        stand = visits.standing(workspace, site_id)
        dates = _dates(stand, VisitsIn(range=given.range, compare=given.compare))
        if dates is None:
            raise HttpError(400, NONE_YET)
        found = notfound.table(workspace, site_id, dates.periods, query._clean(given.q), given.show)
        if found["absent"]:
            raise HttpError(400, NOT_GIVEN)
        rows = _with_nearest(workspace, site, found["rows"])
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "Address",
            "Closest page",
            "Views",
            "Views before",
            "Title",
            "Came from most",
            "AI tools",
            "Likely made up by AI",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                safe(row["address"]),
                safe(row["nearest"]["address"]) if row["nearest"] else "",
                row["views"],
                row["before"],
                safe(row["title"]),
                safe(row["came"][0]["source"]),
                ", ".join(one["source"] for one in row["ai"]),
                "yes" if row["made_up"] else "",
            ]
        )
    response = HttpResponse("\ufeff" + out.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="pages-not-found.csv"'
    return response
