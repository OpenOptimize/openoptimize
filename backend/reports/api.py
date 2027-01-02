"""The Reports screen. See docs/decisions/0150.

Nothing here knows any one report: what each needs and answers is in `registry.py`."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Annotated, Any, Literal
from uuid import UUID

from django.db import IntegrityError, transaction
from django.http import HttpRequest
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import StrictFloat, StrictInt, StrictStr

from accounts import access
from accounts.access import Action, Place
from accounts.api import allowed, refusal
from accounts.models import hold_workspace
from filters import kept, tree
from googledata import history, performance, query
from googledata.models import Source
from googledata.performance_api import with_pages
from googledata.sitepages_api import PAGE_SIZE, Asked, Range, RowOut, SearchOut, _asked, _search
from googledata.sites_api import GONE
from sites import api as sites_api
from sites import limits
from sites.models import Site
from usage import budget

from . import registry
from .models import NAME_MAX, SavedReport
from .registry import Answer, Ask, Card, Listing, Report

router = Router(auth=django_auth)

NO_REPORT = "There is no such report."
NOT_SAVED = "That saved report is no longer there. Reload and try again."
UNREADABLE = "These settings aren't valid. Reset them and try again."
NO_FIGURES = "There is no Search Console data for this site yet."
COMING_IN = Card(None, "", "Search Console data is still importing.")


class SettingOut(Schema):
    kind: str
    name: str
    label: str
    help: str
    # What it is for this site until someone changes it.
    default: float | str
    least: float | None = None
    most: float | None = None
    whole: bool | None = None
    options: list[tuple[str, str]] = []


class SavedOut(Schema):
    id: UUID
    report: str
    name: str
    settings: dict[str, float | str]
    range: str


class ReportOut(Schema):
    key: str
    title: str
    about: str
    needs_search: bool
    dates: bool
    # Whether it has something drawn above its table, which is asked for by itself.
    chart: bool
    # What its rows can be filtered by, as `filters.tree` names them.
    filters: list[str]
    settings: list[SettingOut]


class ReportsOut(Schema):
    reports: list[ReportOut]
    saved: list[SavedOut]
    # None for someone who may not see the figures.
    search: SearchOut | None


class CardOut(Schema):
    value: float | None
    kind: str
    label: str
    sentence: str


class ColumnOut(Schema):
    key: str
    label: str
    kind: str
    help: str
    shaded: bool = False


class TurnsOut(Schema):
    start: str
    addresses: list[str]
    led: list[int | None]


class FollowsOut(Schema):
    page: UUID | None


class ReportRowOut(Schema):
    # Tells it from the others, as two can have the same name.
    id: str
    name: str
    on: str
    values: dict[str, float | str | None]
    address: str
    why: str
    # Which page was first on each day, for a search several of them are shown for.
    turns: TurnsOut | None = None
    # For one that is followed, what it is followed for.
    follows: FollowsOut | None = None
    # How dark to draw each column of it, for a table that is shaded.
    shades: dict[str, float] = {}
    # None when its address isn't one of the site's own pages.
    page: RowOut | None = None


class StepOut(Schema):
    start: str
    end: str
    values: list[int] | None
    part: bool


class StackOut(Schema):
    kind: Literal["stack"]
    title: str
    parts: list[str]
    steps: list[StepOut]


class DaysOut(Schema):
    kind: Literal["days"]
    title: str
    start: str
    values: list[int | None]


class OfferOut(Schema):
    label: str
    settings: dict[str, float | str]


class AnswerOut(Schema):
    report: ReportOut
    # As they were used: a setting left out is the site's usual one.
    settings: dict[str, float | str]
    search: SearchOut | None
    # The dates it is about, when they aren't chosen.
    over: str
    # None until there are figures to make it from.
    card: CardOut | None
    columns: list[ColumnOut]
    rows: list[ReportRowOut]
    total: int
    page: int
    page_size: int
    sort: str
    direction: str
    # What the rows are: a search or a page.
    on: Literal["query", "page"]
    how: list[str]
    left_out: list[str]
    empty: str
    offer: OfferOut | None
    # As on the Pages screen.
    cost: float
    cost_paid: float


class SettingsIn(Schema):
    range: Range = "28"
    # The settings that aren't the usual ones, as JSON.
    settings: str = "{}"


class AskedIn(SettingsIn):
    q: str = ""
    # As `filters.tree` reads them.
    filters: str = "[]"
    sort: str = ""
    direction: Annotated[str, Field(pattern="^(asc|desc|)$")] = ""
    page: int = 1


# --- reading ------------------------------------------------------------------------------


def _report(place: Place, key: str) -> Report:
    report = registry.find(key)
    if report is None:
        raise HttpError(404, NO_REPORT)
    if not place.allows(report.action):
        raise HttpError(403, refusal(report.action))
    return report


def _site(place: Place, site_id: UUID) -> Site:
    site = Site.objects.in_workspace(place.workspace).filter(id=site_id).first()
    if site is None:
        raise HttpError(404, GONE)
    return site


def _given(text: str) -> dict[str, Any]:
    try:
        said = json.loads(text)
    except ValueError:
        said = None
    if not isinstance(said, dict):
        raise HttpError(400, UNREADABLE)
    return said


def _read(report: Report, given: dict[str, Any], site: Site) -> dict[str, Any]:
    try:
        return report.read(given, limits.of(site))
    except registry.Refused as e:
        raise HttpError(400, str(e)) from None


def _describe(report: Report, site: Site) -> dict:
    usual = report.usual(limits.of(site))
    return {
        "key": report.key,
        "title": report.title,
        "about": report.about,
        "needs_search": report.needs_search,
        "dates": report.dates,
        "chart": report.chart is not None,
        "filters": list(report.filters),
        "settings": [
            {
                "kind": "number",
                "least": s.least,
                "most": s.most,
                "whole": s.whole,
                "name": s.name,
                "label": s.label,
                "help": s.help,
                "default": usual[s.name],
            }
            if isinstance(s, registry.Number)
            else {
                "kind": "choice",
                "options": list(s.options),
                "name": s.name,
                "label": s.label,
                "help": s.help,
                "default": usual[s.name],
            }
            for s in report.settings
        ],
    }


def _saved_out(row: SavedReport, report: Report, site: Site) -> dict:
    return {
        "id": row.id,
        "report": row.report,
        "name": row.name,
        "settings": report.kept(row.settings, limits.of(site)),
        "range": row.range,
    }


@router.get("/sites/{site_id}/reports", response=ReportsOut)
def list_reports(request: HttpRequest, site_id: UUID):
    """The reports this person can see. Each one's figures are asked for apart, as some take longer."""
    place = allowed(request, Action.SEE_ALL)
    site = _site(place, site_id)
    try:
        with query.answering():
            search = _search(_asked(request, site_id, "28", "none"), site_id)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    seen = {report.key: report for report in registry.all_() if place.allows(report.action)}
    saved = SavedReport.objects.in_workspace(place.workspace).filter(site=site, report__in=seen)
    return {
        "reports": [_describe(report, site) for report in seen.values()],
        "saved": [_saved_out(row, seen[row.report], site) for row in saved.order_by("name", "id")],
        "search": search,
    }


def _ask(asked: Asked, site: Site, settings: dict[str, Any], listing: Listing) -> Ask:
    first, last = (asked.stand.first, asked.stand.last) if asked.stand else (None, None)
    return Ask(asked.workspace, site, settings, asked.periods or [], first, last, listing)


@router.get("/sites/{site_id}/reports/{key}/card", response=CardOut)
def get_card(request: HttpRequest, site_id: UUID, key: str, given: Query[SettingsIn]):
    """The headline figure alone."""
    place = allowed(request, Action.SEE_ALL)
    report, site = _report(place, key), _site(place, site_id)
    settings = _read(report, _given(given.settings), site)
    try:
        with query.answering():
            asked = _asked(request, site_id, given.range if report.dates else "28", report.compare)
            if report.needs_search and not asked.periods:
                raise HttpError(400, NO_FIGURES)
            if report.needs_search and _coming_in(asked, site_id):
                return _card(COMING_IN)
            ask = _ask(asked, site, settings, Listing(limit=0))
            return _card(report.card(ask) if report.card else report.work(ask).card)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


@router.get("/sites/{site_id}/reports/{key}/chart", response=StackOut | DaysOut | None)
def get_chart(request: HttpRequest, site_id: UUID, key: str, given: Query[SettingsIn]):
    """What is drawn above the table. Nothing for a report without one, or with too little to draw."""
    place = allowed(request, Action.SEE_ALL)
    report, site = _report(place, key), _site(place, site_id)
    settings = _read(report, _given(given.settings), site)
    if report.chart is None:
        return None
    try:
        with query.answering():
            asked = _asked(request, site_id, given.range if report.dates else "28", report.compare)
            if report.needs_search and not asked.periods:
                return None
            ask = _ask(asked, site, settings, Listing(limit=0))
            chart = report.chart(ask)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    _keep(ask)
    return chart


def _keep(ask: Ask) -> None:
    if not ask.keep:
        return
    with transaction.atomic():
        # Gone since, or going: then there is nothing to keep it for.
        if not hold_workspace(ask.workspace.id, wait=False):
            return
        site = Site.objects.in_workspace(ask.workspace).filter(id=ask.site.id)
        if site.select_for_update(no_key=True).exists():
            for write in ask.keep:
                write()


def _coming_in(asked: Asked, site_id: UUID) -> bool:
    """An import lists every day before it reads what was searched on them. Until most of the days asked
    for are read, a report would find nothing or too little, and nothing isn't what is known."""
    if not asked.periods or asked.stand is None or not asked.stand.importing:
        return False
    start, end = asked.periods[0]
    # What another property has of the same pages is no loss.
    return history.missing(asked.workspace, site_id, [(start, end)])[0] * 4 > (end - start).days + 1


def _card(card: Card) -> dict:
    return {"value": card.value, "kind": card.kind, "label": card.label, "sentence": card.sentence}


@router.get("/sites/{site_id}/reports/{key}", response=AnswerOut)
def get_report(request: HttpRequest, site_id: UUID, key: str, given: Query[AskedIn]):
    place = allowed(request, Action.SEE_ALL)
    report, site = _report(place, key), _site(place, site_id)
    settings = _read(report, _given(given.settings), site)
    page = max(given.page, 1)
    answer, rows = None, []
    try:
        with query.answering():
            asked = _asked(request, site_id, given.range if report.dates else "28", report.compare)
            search = _search(asked, site_id)
            if asked.periods or not report.needs_search:
                answer, page = _answer(report, asked, site, settings, given, page)
                if report.needs_search and _coming_in(asked, site_id):
                    answer = replace(answer, card=COMING_IN, empty="Search Console data is still importing")
                rows = _rows(asked, site_id, answer)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "report": _describe(report, site),
        "settings": settings,
        "search": search,
        "over": answer.over if answer else "",
        "card": _card(answer.card) if answer else None,
        "columns": answer.columns if answer else [],
        "rows": rows,
        "total": answer.total if answer else 0,
        "page": page,
        "page_size": PAGE_SIZE,
        "sort": answer.sort if answer else "",
        "direction": "desc" if answer and answer.descending else "asc",
        "on": answer.on if answer else "query",
        "how": answer.how if answer else [],
        "left_out": answer.left_out if answer else [],
        "empty": answer.empty if answer else "",
        "offer": answer.offer if answer else None,
        "cost": budget.estimate_build("build_brief", None) + budget.estimate_import(),
        "cost_paid": budget.estimate_import(),
    }


def _answer(
    report: Report, asked: Asked, site: Site, settings: dict[str, Any], given: AskedIn, page: int
) -> tuple[Answer, int]:
    """The page asked for, or the last one when there are fewer by now."""
    down = {"asc": False, "desc": True}.get(given.direction)
    try:
        filters = kept.read(asked.workspace, site.id, given.filters, frozenset(report.filters))
    except tree.Refused as e:
        raise HttpError(400, str(e)) from None

    def of(page: int) -> Answer:
        listing = Listing(given.q, given.sort, down, PAGE_SIZE, (page - 1) * PAGE_SIZE, filters)
        return report.work(_ask(asked, site, settings, listing))

    answer = of(page)
    if answer.sort not in ("name", *(c.key for c in answer.columns)):
        raise HttpError(400, "This report can't be sorted by that.")
    pages = max(1, -(-answer.total // PAGE_SIZE))
    return (answer, page) if page <= pages else (of(pages), pages)


def _rows(asked: Asked, site_id: UUID, answer: Answer) -> list[dict]:
    """Each with the site's own page, so that it can be optimized from here."""
    rows = [
        {
            "id": r.id or r.name,
            "name": r.name,
            "on": r.on,
            "values": r.values,
            "address": r.address,
            "why": r.why,
            "turns": r.turns,
            "follows": r.follows,
            "page_id": r.follows.page if r.follows else None,
            "shades": r.shades,
        }
        for r in answer.rows
    ]
    # A report that needs no Search Console leads to the site's pages without it too.
    screen = performance.Asked(Source.WEB, asked.periods or [])
    last = asked.stand.last if asked.stand else None
    return with_pages(asked.workspace, site_id, screen, last, rows)


# --- saving -------------------------------------------------------------------------------


class SaveIn(Schema):
    name: Annotated[str, Field(min_length=1, max_length=NAME_MAX)]
    range: Range = "28"
    # Strict, so that `true` isn't taken for 1.
    settings: dict[str, StrictInt | StrictFloat | StrictStr] = {}


class SaveNewIn(SaveIn):
    report: str


def _begin(request: HttpRequest, place: Place, site_id: UUID, action: Action) -> None:
    """The workspace, then the site, as every write that points at them."""
    if not hold_workspace(place.workspace.id):
        raise HttpError(404, "Workspace not found")
    if not access.held_can(request.user.pk, action, place.workspace):
        raise HttpError(403, refusal(action))
    try:
        sites_api.hold(place.workspace.id, site_id)
    except HttpError:
        raise HttpError(404, GONE) from None


def _write(row: SavedReport, payload: SaveIn, settings: dict[str, Any]) -> None:
    # Postgres can't hold a NUL.
    name = " ".join(payload.name.replace("\0", " ").split())
    if not name:
        raise HttpError(400, "Give it a name")
    row.name, row.range, row.settings = name, payload.range, settings
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError as e:
        raise HttpError(409, f"This site already has a report called {name}") from e


@router.post("/sites/{site_id}/saved-reports", response={201: SavedOut})
def save_report(request: HttpRequest, site_id: UUID, payload: SaveNewIn):
    """Keep a report with its settings and dates under a name, for everyone who can see it."""
    place = allowed(request, Action.SEE_ALL)
    report, site = _report(place, payload.report), _site(place, site_id)
    settings = _read(report, payload.settings, site)
    with transaction.atomic():
        _begin(request, place, site_id, report.action)
        row = SavedReport(workspace=place.workspace, site_id=site_id, report=report.key)
        _write(row, payload, settings)
    return Status(201, _saved_out(row, report, site))


def _held(place: Place, site_id: UUID, saved_id: UUID) -> SavedReport:
    rows = SavedReport.objects.in_workspace(place.workspace).select_for_update()
    row = rows.filter(site_id=site_id, id=saved_id).first()
    if row is None:
        raise HttpError(404, NOT_SAVED)
    return row


def _saved(place: Place, site_id: UUID, saved_id: UUID) -> Report:
    rows = SavedReport.objects.in_workspace(place.workspace).filter(site_id=site_id, id=saved_id)
    key = rows.values_list("report", flat=True).first()
    if key is None:
        raise HttpError(404, NOT_SAVED)
    return _report(place, key)


@router.put("/sites/{site_id}/saved-reports/{saved_id}", response=SavedOut)
def change_saved_report(request: HttpRequest, site_id: UUID, saved_id: UUID, payload: SaveIn):
    place = allowed(request, Action.SEE_ALL)
    site, report = _site(place, site_id), _saved(place, site_id, saved_id)
    settings = _read(report, payload.settings, site)
    with transaction.atomic():
        _begin(request, place, site_id, report.action)
        row = _held(place, site_id, saved_id)
        _write(row, payload, settings)
    return _saved_out(row, report, site)


@router.delete("/sites/{site_id}/saved-reports/{saved_id}", response={204: None})
def delete_saved_report(request: HttpRequest, site_id: UUID, saved_id: UUID):
    place = allowed(request, Action.SEE_ALL)
    report = _saved(place, site_id, saved_id)
    with transaction.atomic():
        _begin(request, place, site_id, report.action)
        _held(place, site_id, saved_id).delete()
    return Status(204, None)
