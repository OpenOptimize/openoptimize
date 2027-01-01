"""The public API's read of a site's Google Analytics figures (docs/decisions/0148). Read only, from what
is stored, and like the Search Console ones only for a token whose maker is an owner or an admin."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router
from ninja.errors import HttpError
from ninja.schema import Schema
from pydantic import Field

from accounts.models import Workspace
from analytics import notfound, notfound_api, visits
from analytics.models import Kind
from analytics.properties import of_site
from googledata import query
from googledata.query import YEAR
from googledata.sitepages import Period
from sites import addresses
from sites.models import Site

from .searchdata import Day, PeriodOut, _site

router = Router()

MOST = 1000
What = Literal["dates", "channels", "sources", "ai", "pages", "countries", "devices", "events"]
Only = Literal["channel", "source", "ai", "country", "device", "event"]
NONE_CHOSEN = "This site has no Google Analytics property. One is chosen in the app, under Settings, Sites."
NONE_YET = "No Google Analytics figures have been imported for this site yet."
TOO_LONG = "That took too long. Try fewer days, or try again in a few minutes."


class MissingIn(Schema):
    start: Day | None = Field(None, description="28 days up to `end` when left out.")
    end: Day | None = Field(None, description="The newest finished day when left out.")
    compare: Literal["previous", "last_year"] | None = Field(
        None, description="`previous` is the same number of days just before, `last_year` 364 days earlier."
    )
    q: str = Field("", max_length=500, description="Only rows whose name has all of these words.")
    limit: int = Field(100, ge=1, le=MOST)
    offset: int = Field(0, ge=0)


class AnalyticsIn(MissingIn):
    what: What = Field("dates", description="What to split visits by.")
    only: Only | None = Field(
        None, description="Count only the visits of one row of a list: `value` says which."
    )
    value: str = Field(
        "",
        max_length=500,
        description="Its name, as the list gives it. For `ai`, leave it out for every AI tool together.",
    )
    page: str = Field("", max_length=2048, description="Count only visits that began on this page's address.")
    sort: Literal["", "name", "sessions", "new_people", "engagement", "key_events", "revenue"] = ""
    descending: bool | None = None


class VisitFigures(Schema):
    sessions: int | None = Field(description="Visits. Null for a list of key events.")
    new_people: int | None
    engagement: float | None = Field(description="The part of sessions Google calls engaged, from 0 to 1.")
    time: float | None = Field(description="Seconds the site was in front of someone, for each session.")
    key_events: float | None = Field(description="Google can share one between visits.")
    revenue: float | None = Field(description="Null when any of it is unknown, never 0 for that.")


class VisitRow(Schema):
    name: str = Field(description="A day, a country in two letters, a page's address, or as Google names it.")
    now: VisitFigures
    before: VisitFigures | None


class AnalyticsOut(Schema):
    start: date
    end: date
    compared_with: PeriodOut | None
    currency: str
    total: VisitFigures = Field(description="All visits that match `only` and `page`, not the sum of `rows`.")
    total_before: VisitFigures | None
    total_rows: int
    notes: list[str] = Field(description="What the figures leave out. Read them before using the figures.")
    rows: list[VisitRow]


class CameFrom(Schema):
    source: str = Field(description="A host and path, or an AI tool. Empty when Google doesn't know.")
    views: int


class MissingRow(Schema):
    address: str
    title: str
    views: int
    before: int | None
    came_from: list[CameFrom] = Field(description="The five that led most people there.")
    ai_tools: list[CameFrom]
    likely_made_up: bool = Field(description="An AI tool led here, and the site never had such a page.")
    was_a_page: bool = Field(description="This site has had a page at this address, and may still.")
    closest_page: str | None = Field(description="The site's page with the most similar address, to check.")


class MissingOut(Schema):
    start: date
    end: date
    compared_with: PeriodOut | None
    titles: list[str] = Field(description="A page counts as not found when its title has one of these.")
    total_rows: int
    notes: list[str]
    rows: list[MissingRow]


@contextmanager
def _answering() -> Iterator[None]:
    try:
        with query.answering(TOO_LONG):
            yield
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


def _all_known(request: HttpRequest, asked: type[MissingIn]) -> None:
    """Refuse a misspelled name. Left out without a word, the answer would be to another question."""
    if odd := sorted(set(request.GET) - set(asked.model_fields)):
        raise HttpError(422, f"There is no {', '.join(f'`{name[:50]}`' for name in odd)} to ask with.")


def _days(count: int) -> str:
    return "1 day" if count == 1 else f"{count:,} days"


def _dates(
    workspace: Workspace, site: Site, given: MissingIn, kind: Kind
) -> tuple[list[Period], visits.Standing, list[str]]:
    """The dates to answer for, and what is known to be missing from them."""
    if not of_site(workspace, site.id):
        raise HttpError(404, NONE_CHOSEN)
    stand = visits.standing(workspace, site.id)
    if stand.first is None or stand.last is None:
        raise HttpError(404, NONE_YET)
    end = given.end or stand.last
    start = given.start or end - timedelta(days=27)
    if start > end:
        raise HttpError(400, "`start` is after `end`.")
    periods, notes = [(start, end)], []
    if given.compare:
        back = YEAR if given.compare == "last_year" else timedelta(days=(end - start).days + 1)
        before = start - back, end - back
        if before[0] < stand.first:
            notes.append(
                f"Not compared: figures begin on {stand.first}, so the earlier dates aren't all held."
            )
        else:
            periods.append(before)
    if stand.problem:
        notes.append(stand.problem)
    if stand.importing:
        notes.append("The first import is still going, so older days are still coming in.")
    if end > stand.last:
        notes.append(
            f"Google can still change the days after {stand.last}, and may not have counted them yet."
        )
    for name, period in zip(("these dates", "the dates compared with"), periods, strict=False):
        if gone := len(visits.coverage(workspace, site.id, kind, [period])["gaps"]):
            notes.append(f"{_days(gone)} of {name} have no figures. They are unknown, not 0.")
    return periods, stand, notes


def _left_out(cover: dict) -> list[str]:
    said = {
        "short": "only some of the site's properties are in",
        "sampled": "Google estimated the figures from a sample",
        "held_back": "Google held back small numbers so nobody can be recognized",
        "rolled_up": 'Google put the smallest rows together as "(other)"',
    }
    return [f"On {_days(cover[name])}, {what}." for name, what in said.items() if cover[name]]


def _spans(periods: list[Period]) -> dict:
    before = periods[1] if len(periods) > 1 else None
    return {
        "start": periods[0][0],
        "end": periods[0][1],
        "compared_with": {"start": before[0], "end": before[1]} if before else None,
    }


def _key(address: str) -> str:
    if "?" in address:
        raise HttpError(400, "Google leaves out what follows the ? in a page's address. Ask without it.")
    try:
        said = address if "//" in address else f"https://{address}"
        return addresses.page_key(addresses.page_address(said))[0]
    except addresses.Refused as e:
        raise HttpError(400, f"`page` isn't a page's address: {e}") from None


@router.get(
    "/sites/{site_id}/analytics", response=AnalyticsOut, summary="Read a site's Google Analytics figures"
)
def analytics(request: HttpRequest, site_id: UUID, given: Query[AnalyticsIn]):
    """Visits that began on the site's pages, split one way at a time, and compared if you like. It only
    reads what has been imported, so it never calls Google.

    These are visits from everywhere, not only from search. Read `notes` before using the figures."""
    workspace, site = _site(request, site_id)
    _all_known(request, AnalyticsIn)
    value = query._clean(given.value)
    if given.only and given.only != "ai" and not value:
        raise HttpError(400, "`only` needs a `value`: the name of a row, as its list gives it.")
    if value and not given.only:
        raise HttpError(400, "`value` needs `only`, to say what it is the name of.")
    if given.what not in (could := visits.lists(given.only or "", value)):
        raise HttpError(
            400, f"Google splits visits one way at a time. With this `only`, ask for {', '.join(could)}."
        )
    with _answering():
        asked = visits.Asked([], given.only or "", value, (_key(given.page),) if given.page else ())
        kind = asked.split(given.what).kind
        periods, _stand, notes = _dates(workspace, site, given, Kind.LANDING)
        asked = visits.Asked(periods, asked.cut, asked.value, asked.pages)
        pay = visits.money(workspace, site.id, periods)
        chart = visits.chart(workspace, site.id, asked, (), pay)
        listed = visits.Listed(given.what, given.q, "", given.sort, given.descending)
        found = visits.table(workspace, site.id, asked, listed, given.limit, given.offset, pay)
        notes += _left_out(visits.coverage(workspace, site.id, kind, periods))
        if found["absent"]:
            notes.append(
                "Google won't give this property's figures split this way."
                if found["refused"]
                else "None of these dates have figures split this way, so an empty list doesn't mean 0."
            )
        elif found["missing"]:
            notes.append(f"{_days(found['missing'])} have a total and no such split, so rows can be too low.")
        if not asked.cut and not asked.pages and (n := visits.nowhere(workspace, site.id, periods[0])):
            notes.append(f"{n:,} visits aren't counted, as Google doesn't say which page they began on.")
        if pay.why == "hidden":
            notes.append("The connected Google account isn't allowed to see some of the revenue.")
        if pay.why == "currencies":
            notes.append("Revenue is in more than one currency, which is never added up or compared.")
        if given.what == "ai" or given.only == "ai":
            notes.append(
                "The real number is higher: apps and copied links often say no source. Visits from Google's "
                "AI Overviews and AI Mode are in Organic Search and can't be told apart."
            )
    return {
        **_spans(periods),
        "currency": pay.currency,
        "total": chart["now"],
        "total_before": chart["before"],
        "total_rows": found["total"],
        "notes": notes,
        "rows": found["rows"],
    }


@router.get(
    "/sites/{site_id}/analytics/not-found",
    response=MissingOut,
    summary="List the missing pages people land on",
)
def not_found(request: HttpRequest, site_id: UUID, given: Query[MissingIn]):
    """Addresses people opened that the site has no page at, told by the page's title, the most viewed
    first. From what has been imported from Google Analytics."""
    workspace, site = _site(request, site_id)
    _all_known(request, MissingIn)
    with _answering():
        periods, _stand, notes = _dates(workspace, site, given, Kind.NOT_FOUND)
        found = notfound.table(workspace, site.id, periods, query._clean(given.q))
        rows = found["rows"][given.offset : given.offset + given.limit]
        rows = notfound_api._with_nearest(workspace, site, rows)
        if found["absent"]:
            notes.append(
                "Google won't give this list for this property."
                if visits._refused(workspace, site.id, Kind.NOT_FOUND)
                else "This list hasn't come in for these dates, so an empty one doesn't mean there are none."
            )
        elif len(periods) > 1 and not found["compared"]:
            notes.append("Views before aren't given, as some days of either period aren't in.")
        notes += _left_out(visits.coverage(workspace, site.id, Kind.NOT_FOUND, periods[:1]))
        notes.append("A missing page whose title says something else isn't here.")
    return {
        **_spans(periods),
        "titles": notfound.titles_of(workspace, site.id),
        "total_rows": len(found["rows"]),
        "notes": notes,
        "rows": [
            {
                "address": row["address"],
                "title": row["title"],
                "views": row["views"],
                "before": row["before"],
                "came_from": row["came"],
                "ai_tools": row["ai"],
                "likely_made_up": row["made_up"],
                "was_a_page": row["was_page"],
                "closest_page": row["nearest"]["address"] if row["nearest"] else None,
            }
            for row in rows
        ],
    }
