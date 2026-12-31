"""The public API's search reports (docs/decisions/0158). Read only.

The same reports as the app's Reports screen, from the same registry, so one added there is here too."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from pydantic import Field, StrictFloat, StrictInt, StrictStr

from accounts import access
from accounts.models import Workspace
from googledata import query, sitepages
from googledata.sitepages_api import Asked, asked_of
from reports import registry
from reports.api import COMING_IN, NO_FIGURES, NO_REPORT, _ask, _coming_in, _describe, _keep, _read
from reports.registry import Answer, Card, Listing, Report
from sites.models import Site

from .searchdata import Day, PeriodOut, Strict, _site

router = Router()

DEFAULT_DAYS = 28


class ReportOptionOut(Schema):
    value: str
    label: str


class ReportSettingOut(Schema):
    name: str
    label: str
    kind: Literal["number", "choice"]
    default: float | str = Field(description="What it is for this site when left out.")
    least: float | None = Field(description="For a number.")
    most: float | None
    whole: bool | None = Field(description="Whether it has to be a whole number.")
    options: list[ReportOptionOut] = Field(description="What a choice takes.")
    help: str


class ReportOut(Schema):
    key: str
    title: str
    about: str
    dates: bool = Field(description="Whether it takes `start` and `end`. The others look over what is held.")
    chart: bool = Field(description="Whether it has a `chart` to ask for.")
    settings: list[ReportSettingOut]


class ReportIn(Strict):
    # Strict, so that `true` isn't taken for 1.
    settings: dict[str, StrictInt | StrictFloat | StrictStr] = Field(
        default={}, description="By name, those that aren't to be the site's usual ones."
    )
    start: Day | None = Field(default=None, description="28 days up to `end` when left out.")
    end: Day | None = Field(default=None, description="The newest final day when left out.")
    search: str = Field(default="", max_length=300, description="Only rows with this in the name or address.")
    sort: str = Field(
        default="", max_length=100, description="A column's `key`, or `name`. The report's own when left out."
    )
    descending: bool | None = None
    limit: StrictInt = Field(default=50, ge=1, le=1000)
    offset: StrictInt = Field(default=0, ge=0, le=1_000_000_000)
    chart: bool = Field(default=False, description="Give `chart` too, for a report that has one.")


class ReportHeadlineOut(Schema):
    value: float | None = Field(description="Null when it can't be known, which is never the same as 0.")
    label: str
    sentence: str


class ReportColumnOut(Schema):
    key: str
    label: str
    kind: Literal["count", "average", "change", "position", "percent", "text", "date"] = Field(
        description="A `percent` of 0.05 is 5%."
    )
    help: str


class ReportLedOut(Schema):
    start: str = Field(description="The first day.")
    pages: list[str]
    led: list[int | None] = Field(
        description="By day, which of `pages` was first, from 0, or one past the last for some other page. "
        "Null on a day the search wasn't shown or that hasn't come in."
    )


class ReportRowOut(Schema):
    name: str = Field(description="The search, or the page's address.")
    page: str = Field(description="The page to work on. Empty when there is none.")
    values: dict[str, float | str | None] = Field(description="By column. Null is unknown, and never 0.")
    why: str = Field(description="Why it is here, in words.")
    led: ReportLedOut | None = None


class ReportStepOut(Schema):
    start: str
    end: str
    values: list[int] | None = Field(description="One for each of `parts`. Null when too much is missing.")
    part: bool = Field(description="Whether some of its days are missing.")


class ReportStepsOut(Schema):
    kind: Literal["stack"]
    title: str
    parts: list[str]
    steps: list[ReportStepOut]


class ReportDaysOut(Schema):
    kind: Literal["days"]
    title: str
    start: str = Field(description="The first day. There is a value for each day from it.")
    values: list[int | None] = Field(description="Null on a day that hasn't come in.")


class ReportAnswer(Schema):
    report: str
    title: str
    settings: dict[str, float | str] = Field(description="All of them, as they were used.")
    start: date | None = Field(
        description="Null for a report that takes no dates. `over` says what it covers."
    )
    end: date | None
    compared_with: PeriodOut | None
    over: str
    headline: ReportHeadlineOut
    columns: list[ReportColumnOut]
    rows_are: Literal["query", "page"]
    total_rows: int
    sort: str
    descending: bool
    rows: list[ReportRowOut]
    how: list[str] = Field(description="How it was worked out.")
    notes: list[str] = Field(description="What it leaves out. Read these before using the figures.")
    chart: ReportStepsOut | ReportDaysOut | None = None


def _sees(request: HttpRequest, workspace: Workspace, report: Report) -> bool:
    return access.can(request.auth.created_by_id, report.action, workspace)


@router.get("/sites/{site_id}/reports", response=list[ReportOut], summary="List the search reports")
def list_reports(request: HttpRequest, site_id: UUID):
    """What each report shows and the settings it takes, with this site's usual ones."""
    workspace, site = _site(request, site_id)
    return [_about(report, site) for report in registry.all_() if _sees(request, workspace, report)]


def _about(report: Report, site: Site) -> dict:
    said = _describe(report, site)
    empty = {"least": None, "most": None, "whole": None}
    settings = [
        {
            **empty,
            **setting,
            "options": [{"value": value, "label": label} for value, label in setting.get("options", ())],
        }
        for setting in said["settings"]
    ]
    return {
        **{name: said[name] for name in ("key", "title", "about", "dates", "chart")},
        "settings": settings,
    }


@router.post("/sites/{site_id}/reports/{key}", response=ReportAnswer, summary="Run a search report")
def run_report(request: HttpRequest, site_id: UUID, key: str, payload: ReportIn):
    """A report from the figures already stored. It changes nothing, costs nothing and never calls Google."""
    workspace, site = _site(request, site_id)
    report = registry.find(key)
    if report is None:
        raise HttpError(404, NO_REPORT)
    if not _sees(request, workspace, report):
        raise HttpError(403, "The person who made this token can't do that in this workspace")
    if not report.dates and (payload.start or payload.end):
        raise HttpError(400, f"{report.title} takes no dates. It looks over what is stored.")
    settings = _read(report, payload.settings, site)
    listing = Listing(payload.search, payload.sort, payload.descending, payload.limit, payload.offset)
    try:
        with query.answering("That took too long. Try again in a few minutes."):
            asked = _asked(workspace, site_id, report, payload)
            if report.needs_search and not asked.periods:
                raise HttpError(400, NO_FIGURES)
            ask = _ask(asked, site, settings, listing)
            answer = report.work(ask)
            if answer.sort not in ("name", *(column.key for column in answer.columns)):
                raise HttpError(400, "This report can't be sorted by that.")
            coming = report.needs_search and _coming_in(asked, site_id)
            said = _said(report, settings, asked, answer, COMING_IN if coming else answer.card)
            said["notes"] += _warnings(report, asked, site_id) if report.needs_search else []
            if payload.chart and report.chart:
                said["chart"] = report.chart(ask)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    _keep(ask)
    return said


def _asked(workspace: Workspace, site_id: UUID, report: Report, payload: ReportIn) -> Asked:
    asked = asked_of(workspace, site_id, str(DEFAULT_DAYS), report.compare)
    if not (payload.start or payload.end) or asked.stand is None or not asked.dates:
        return asked
    first, last = asked.dates.first, asked.dates.last
    end = payload.end or last
    start = payload.start or max(first, end - timedelta(days=DEFAULT_DAYS - 1))
    # The screen would show those it has instead. Here that would answer another question.
    if any(day and not first <= day <= last for day in (payload.start, payload.end)):
        raise HttpError(400, f"There are figures from {first} to {last} only")
    if start > end:
        raise HttpError(400, "The first day has to be before the last")
    return asked_of(workspace, site_id, f"{start}_{end}", report.compare)


def _said(report: Report, settings: dict[str, Any], asked: Asked, answer: Answer, card: Card) -> dict:
    periods = asked.periods if report.dates and asked.periods else []
    return {
        "report": report.key,
        "title": report.title,
        "settings": settings,
        "start": periods[0][0] if periods else None,
        "end": periods[0][1] if periods else None,
        "compared_with": {"start": periods[1][0], "end": periods[1][1]} if len(periods) > 1 else None,
        "over": "" if periods else answer.over,
        "headline": card,
        "columns": answer.columns,
        "rows_are": answer.on,
        "total_rows": answer.total,
        "sort": answer.sort,
        "descending": answer.descending,
        "rows": [
            {
                "name": row.name,
                "page": row.address,
                "values": row.values,
                "why": row.why,
                "led": row.turns
                and {"start": row.turns.start, "pages": row.turns.addresses, "led": row.turns.led},
            }
            for row in answer.rows
        ],
        "how": answer.how,
        "notes": [*answer.left_out],
    }


def _warnings(report: Report, asked: Asked, site_id: UUID) -> list[str]:
    """What the screen says above a report: the days missing, and anything wrong with the figures."""
    out = sitepages.left_out(asked.workspace, site_id, asked.periods or [])
    days, stand = out["missing"], asked.stand
    these = "these dates" if report.dates else f"the last {DEFAULT_DAYS} days"
    said = []
    if stand and stand.problem:
        said.append(f"Search Console has a problem, so new figures may not be coming in: {stand.problem}")
    if stand and stand.importing:
        said.append("An import from Google is still running, so figures can be too low.")
    if len(days) == 1:
        said.append(f"One day of {these} hasn't come in: {days[0]}.")
    elif days:
        said.append(f"{len(days)} days of {these} haven't come in, between {days[0]} and {days[-1]}.")
    # Missing days make figures partial by themselves.
    if out["cut_short"] or (out["partial"] and not days):
        said.append("Google left some pages out, so figures can be too low.")
    return said
