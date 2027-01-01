"""How a site's pages changed, and reading them again every week to see it. See
docs/decisions/0172. For everyone who sees the site's other changes: it is what its pages say in
public, with none of the site's figures."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from briefs import schedules
from sites import api as sites_api
from sites import indexing
from sites.models import Page, Site

from . import marks, moves, pagelog, rereading
from .api import PageOut, _site
from .models import PageVersion

router = Router(auth=django_auth)

PAGE_SIZE = 50
CHANGE_GONE = "That change is no longer there."
NOT_READ = "Read the site's pages once first."


class PageChangeOut(Schema):
    id: UUID
    page: PageOut
    # Read like this from here, and otherwise until `since`.
    found: datetime
    since: datetime | None
    # What is different: `pagelog.FIELDS`.
    changed: list[str]
    status: int | None
    redirect: str
    blocked: bool
    # When the text changed. None for one not known.
    words: int | None
    words_before: int | None


class PageChangesOut(Schema):
    rows: list[PageChangeOut]
    total: int
    page: int
    page_size: int
    # How many of the site's pages have a record to compare the next read with.
    recorded: int


class SaidOut(Schema):
    """What a page said. None is what isn't known."""

    address: str
    blocked: bool
    status: int | None
    redirect: str
    title: str | None
    description: str | None
    headings: list[tuple[int, str]] | None
    words: int | None
    text: str | None
    links: list[tuple[str, str]] | None
    canonical: str | None
    robots: str | None


class PageChangeDetailOut(PageChangeOut):
    was: SaidOut
    now: SaidOut


class RereadingOut(Schema):
    on: bool
    # How many pages each round asks for, and how many it leaves out as only a paid read gets them.
    pages: int
    paid: int
    # Whether anyone has had the site's pages read, which comes first.
    ready: bool
    reading: bool
    last: datetime | None
    next: datetime | None


class RereadingIn(Schema):
    on: bool


def shown(workspace: Workspace, versions: list[PageVersion]) -> list[dict]:
    """Each under the page it is now."""
    leads = moves.leads(workspace, was={v.page_id for v in versions})
    pages = Page.objects.in_workspace(workspace).filter(id__in=leads.values())
    now = {page.id: page for page in pages.only("id", "title", "h1", "address")}
    return [_row(v, now.get(leads.get(v.page_id), v.page)) for v in versions]


def _row(version: PageVersion, page: Page) -> dict:
    return {
        "page": {"id": page.id, "title": marks.name_of(page), "address": page.address},
        **{name: getattr(version, name) for name in PageChangeOut.model_fields if name != "page"},
    }


def found(workspace: Workspace, site: Site, page_id: UUID | None, what: str) -> QuerySet[PageVersion]:
    """The newest first: of the site, or of one of its pages and those joined to it."""
    rows = pagelog.of_site(workspace, site)
    if page_id is not None:
        rows = rows.filter(page_id__in=[page_id, *moves.leads(workspace, now=[page_id])])
    if what:
        rows = rows.filter(changed__contains=[what])
    return (
        rows.order_by("-found", "-id")
        .select_related("page")
        .defer("text", "links", "headings", "page__text", "page__profile", "page__headings")
    )


@router.get("/sites/{site_id}/page-changes", response=PageChangesOut)
def list_page_changes(
    request: HttpRequest, site_id: UUID, page_id: UUID | None = None, what: str = "", page: int = 1
):
    """The newest first: of the site, or of one of its pages."""
    workspace = allowed(request, Action.SEE_ALL).workspace
    site = _site(workspace, site_id)
    rows = found(workspace, site, page_id, what)
    total = rows.count()
    page = min(max(page, 1), max(1, -(-total // PAGE_SIZE)))
    return {
        "rows": shown(workspace, list(rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE])),
        "total": total,
        "page": page,
        "page_size": PAGE_SIZE,
        "recorded": pagelog.recorded(workspace, site),
    }


@router.get("/sites/{site_id}/page-changes/{change_id}", response=PageChangeDetailOut)
def page_change(request: HttpRequest, site_id: UUID, change_id: UUID):
    """What the page said before and after. The app works out the difference, as it does for drafts."""
    workspace = allowed(request, Action.SEE_ALL).workspace
    return change(workspace, _site(workspace, site_id), change_id)


def change(workspace: Workspace, site: Site, change_id: UUID) -> dict:
    rows = pagelog.of_site(workspace, site)
    version = rows.select_related("page").filter(id=change_id).first()
    if version is None:
        raise HttpError(404, CHANGE_GONE)
    was = pagelog.before(pagelog.earlier(version))
    if was is None:
        raise HttpError(404, CHANGE_GONE)
    return shown(workspace, [version])[0] | {
        "was": was,
        "now": {name: getattr(version, name) for name in SaidOut.model_fields},
    }


# --- reading them again ---------------------------------------------------------------------


def _rereading(workspace: Workspace, site: Site) -> dict:
    turn = rereading.turn(workspace, site)
    on = turn is not None and turn.on
    pages = rereading.pages(site).count()
    return {
        "on": on,
        "pages": pages,
        "paid": indexing.listed(workspace.id, site.id).count() - pages,
        "ready": site.indexed_at is not None,
        "reading": site.index_status in indexing.BUSY,
        "last": site.indexed_at,
        "next": turn.due if on else None,
    }


@router.get("/sites/{site_id}/rereading", response=RereadingOut)
def get_rereading(request: HttpRequest, site_id: UUID):
    workspace = allowed(request, Action.SEE_ALL).workspace
    return _rereading(workspace, _site(workspace, site_id))


@router.put("/sites/{site_id}/rereading", response=RereadingOut)
def set_rereading(request: HttpRequest, site_id: UUID, payload: RereadingIn):
    workspace = allowed(request, Action.MANAGE).workspace
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.MANAGE, workspace):
            raise HttpError(403, refusal(Action.MANAGE))
        try:
            sites_api.hold(workspace.id, site_id)
        except HttpError:
            raise HttpError(404, sites_api.GONE) from None
        site = _site(workspace, site_id)
        if payload.on and site.indexed_at is None:
            raise HttpError(400, NOT_READ)
        schedules.switch(workspace, rereading.JOB_KIND, site.id, payload.on)
    return _rereading(workspace, site)
