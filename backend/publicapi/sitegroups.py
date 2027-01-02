"""The public API's groups, branded searches and anonymized queries of a site (docs/decisions/0166).
Read only, from the same answers the app shows."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from filters import anonymized, anonymized_api, brands_api, groups_api, tree
from filters.models import SiteGroup
from googledata import kinds, performance, query, sitepages
from googledata.models import Source
from sites.models import Site

from .searchdata import ComparedOut, Day, PeriodOut, _site, _workspace

router = Router()

Kind = Literal["page", "query"]


class GroupListRow(Schema):
    id: UUID = Field(description="What `page_group` and `query_group` take in a query's `where`.")
    kind: Kind
    name: str
    priority: bool
    rules: list | dict = Field(description='Written as `where` is: all of a list, or `{"any": [...]}`.')
    added: int = Field(description="How many are in it because someone chose them by hand.")
    removed: int = Field(description="How many someone took out by hand.")


class GroupsOut(Schema):
    groups: list[GroupListRow] = Field(description="Priorities first, then by name.")
    notes: list[str]


class GroupPeriodIn(Schema):
    source: Source = Field(default=Source.WEB, description="Which kind of search.")
    start: Day | None = Field(default=None, description="28 days up to `end` when left out.")
    end: Day | None = Field(default=None, description="The newest final day when left out.")
    compare: Literal["previous", "last_year"] | None = Field(
        default=None,
        description="`previous` is the same number of days just before, `last_year` 364 days earlier.",
    )
    country: str = Field(default="", pattern=r"^([A-Za-z]{3})?$", description="Three letters, such as `aus`.")
    device: Literal["", "desktop", "mobile", "tablet"] = ""


class GroupsIn(GroupPeriodIn):
    kind: Kind = Field(default="page", description="`page` for page groups, `query` for keyword groups.")


class BrandIn(GroupPeriodIn):
    by: Literal["words", "google"] = Field(
        default="words", description="`words` uses the site's own brand words, `google` is Google's split."
    )


class AnonymizedIn(GroupPeriodIn):
    of: anonymized.Of = Field(
        default="clicks", description="What the pages are ordered by: the most anonymized."
    )


class DatedOut(Schema):
    source: Source
    start: date
    end: date
    compared_with: PeriodOut | None
    notes: list[str] = Field(description="What to know before using these figures, in words.")


class GroupFigures(Schema):
    id: UUID
    name: str
    priority: bool
    count: int | None = Field(
        description="Pages in it now, or its searches that Google named on any day, not only on these dates."
    )
    figures: ComparedOut | None
    problem: str = Field(description="Why there is nothing to say of it, or empty.")


class GroupFiguresOut(DatedOut):
    kind: Kind
    groups: list[GroupFigures]


class SumOut(Schema):
    clicks: int
    impressions: int


class BrandOut(DatedOut):
    by: Literal["words", "google"]
    branded: ComparedOut | None
    other: ComparedOut | None
    neither: SumOut | None = Field(
        description="Searches on neither side, such as ones Google won't name. Null when unknown."
    )
    why: str = Field(description="Why there is no split, or empty.")


class AnonymizedSum(Schema):
    clicks: int
    impressions: int
    anonymized_clicks: int = Field(description="Of those, from searches Google counts but doesn't name.")
    anonymized_impressions: int


class AnonymizedPage(AnonymizedSum):
    page: str


class AnonymizedOut(DatedOut):
    counted: Literal["property", "page"] = Field(description="How the totals are counted.")
    total: AnonymizedSum | None = Field(description="Null when it can't be measured. `why` says why.")
    previous: AnonymizedSum | None
    days_measured: int = Field(description="How many of the days asked for the totals are from.")
    pages: list[AnonymizedPage] = Field(description="The 200 with the most anonymized.")
    pages_total: int = Field(description="How many pages have any anonymized.")
    why: str


def _known(request: HttpRequest, given: type[Schema]) -> None:
    """A misspelled one would be left out without a word, and another question answered."""
    if wrong := sorted(set(request.GET) - set(given.model_fields)):
        raise HttpError(422, f"There is no {wrong[0]} to ask by here. Use {', '.join(given.model_fields)}.")


def _asked(workspace: Workspace, site: Site, given: GroupPeriodIn) -> tuple[performance.Asked, list[str]]:
    """The dates that can be answered, and what was changed about them. The app picks other dates when it
    has none of those asked for. Here nobody would see that."""
    stand = sitepages.standing(workspace, site.id)
    if stand.state == "connect":
        raise query.Refused("This site has no Search Console property. Choose one in Settings, Sites.")
    if stand.first is None or stand.last is None:
        raise query.Refused("This site has no Search Console figures yet.")
    if given.source not in performance.types(workspace, site.id):
        raise query.Refused(f"There are no figures for {given.source.label} yet.")
    if given.device and not kinds.SOURCES[given.source].devices:
        raise query.Refused(f"Google gives no devices for {given.source.label}.")
    first = min(performance.first_day(workspace, site.id, given.source, stand.first), stand.last)
    end = given.end or max(stand.last, given.start or stand.last)
    start = given.start or end - timedelta(days=query.SHOWN_DAYS - 1)
    if start > end:
        raise query.Refused("The first day is after the last.")
    if start > stand.last or end < first:
        raise query.Refused(f"There are only figures from {first} to {stand.last}.")
    notes = []
    held = max(start, first), min(end, stand.last)
    if held != (start, end):
        notes.append(f"There are only figures from {first} to {stand.last}, so other days are not included.")
    periods = [held]
    if given.compare:
        length = held[1] - held[0] + timedelta(days=1)
        back = query.YEAR if given.compare == "last_year" else length
        if held[0] - back < first:
            notes.append(f"Not compared: the first day held is {first}, after the first to compare with.")
        else:
            periods.append((held[0] - back, held[1] - back))
    return performance.Asked(given.source, periods, country=given.country.lower(), device=given.device), notes


def _dated(asked: performance.Asked, notes: list[str]) -> dict:
    [start, end] = asked.periods[0]
    against = None
    if len(asked.periods) > 1:
        against = dict(zip(("start", "end"), asked.periods[1], strict=True))
    return {"source": asked.source, "start": start, "end": end, "compared_with": against, "notes": notes}


def _figures(now: dict | None, before: dict | None) -> dict | None:
    if now is None:
        return None
    change = None
    if before:
        both = now["position"] is not None and before["position"] is not None
        change = {
            "clicks": now["clicks"] - before["clicks"],
            "impressions": now["impressions"] - before["impressions"],
            "position": round(now["position"] - before["position"], 2) if both else None,
        }
    return {**now, "previous": before, "change": change}


def _days(count: int) -> str:
    return "1 day" if count == 1 else f"{count} days"


@contextmanager
def _answering() -> Iterator[None]:
    try:
        with query.answering("That took too long. Ask for fewer days."):
            yield
    except (query.Refused, tree.Refused) as e:
        raise HttpError(400, str(e)) from None


@router.get("/sites/{site_id}/groups", response=GroupsOut, summary="List a site's groups")
def list_groups(request: HttpRequest, site_id: UUID):
    """Its page groups and keyword groups, with their rules. New pages and searches join by themselves."""
    workspace = _workspace(request, Action.SEE_ALL)
    if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
        raise HttpError(404, "Site not found")
    rows = SiteGroup.objects.in_workspace(workspace).filter(site_id=site_id)
    notes = []
    if not access.can(request.auth.created_by_id, Action.MANAGE, workspace):
        # What people searched for is only for who may see Search Console.
        rows = rows.filter(kind=SiteGroup.Kind.PAGE)
        notes.append("Keyword groups are left out: only an owner's or admin's token can see them.")
    return {
        "groups": [
            {
                "id": row.id,
                "kind": row.kind,
                "name": row.name,
                "priority": row.priority,
                "rules": row.rules,
                "added": len(row.added),
                "removed": len(row.removed),
            }
            for row in rows.order_by("kind", "-priority", "name")
        ],
        "notes": notes,
    }


@router.get("/sites/{site_id}/groups/figures", response=GroupFiguresOut, summary="How each group did")
def group_figures(request: HttpRequest, site_id: UUID, given: Query[GroupsIn]):
    """Clicks, impressions, click rate and average position of each page group or keyword group. For what
    is in one, or a group over time, query with `where` set to the group."""
    _known(request, GroupsIn)
    workspace, site = _site(request, site_id)
    with _answering():
        asked, notes = _asked(workspace, site, given)
        rows = SiteGroup.objects.in_workspace(workspace).filter(site_id=site_id, kind=given.kind)
        rows = list(rows.order_by("-priority", "name"))
        said = groups_api.with_figures(workspace, site_id, given.kind, rows, asked)
    notes.append("A page or search can be in more than one group, so never add groups up.")
    if given.kind == "query":
        notes.append("Google doesn't name rare searches, so they are in no keyword group.")
    # The others are about a total, and there is none here.
    notes += [note for note in said["notes"] if "`whole`" not in note]
    if len(asked.periods) > 1 and (said["missing"] or said["missing_before"]):
        notes.append("Nothing is compared, because days are missing.")
    found = {one["id"]: one for one in said["rows"]}
    return {
        **_dated(asked, notes),
        "kind": given.kind,
        "groups": [
            {
                "id": row.id,
                "name": row.name,
                "priority": row.priority,
                "count": found[row.id].get("count"),
                "figures": _figures(found[row.id].get("now"), found[row.id].get("before")),
                "problem": found[row.id].get("problem")
                or ("" if found[row.id].get("now") else "None of these dates are imported."),
            }
            for row in rows
        ],
    }


@router.get("/sites/{site_id}/branded", response=BrandOut, summary="Branded searches and the rest")
def branded(request: HttpRequest, site_id: UUID, given: Query[BrandIn]):
    """Told apart by the site's own brand words, or as Google does it. The two can disagree."""
    _known(request, BrandIn)
    workspace, site = _site(request, site_id)
    with _answering():
        asked, notes = _asked(workspace, site, given)
        said = brands_api.split(workspace, site_id, given.by, asked)
    sides = {}
    for name in ("branded", "other"):
        side = said.get(name)
        sides[name] = side and _figures(side["now"], side["before"])
    if sides["branded"] is not None:
        if given.by == "words":
            notes.append("Google doesn't name rare searches, so the two add up to less than the total.")
        if said["neither"] is None:
            notes.append("How many searches are on neither side can't be told.")
        if said["missing"]:
            notes.append(f"Some or all of this is missing on {_days(said['missing'])}, so it can be too low.")
        if len(asked.periods) > 1 and said["branded"]["before"] is None:
            notes.append("Not compared, because days are missing.")
    return {
        **_dated(asked, notes),
        "by": given.by,
        **sides,
        "neither": said.get("neither"),
        "why": said.get("why", ""),
    }


@router.get(
    "/sites/{site_id}/anonymized-queries",
    response=AnonymizedOut,
    summary="How much search Google anonymizes",
)
def anonymized_queries(request: HttpRequest, site_id: UUID, given: Query[AnonymizedIn]):
    """The clicks and impressions of searches Google counts but doesn't name, in all and by page."""
    _known(request, AnonymizedIn)
    workspace, site = _site(request, site_id)
    with _answering():
        asked, notes = _asked(workspace, site, given)
        said = anonymized_api.answer(workspace, site_id, asked, given.of)
    now = said.get("now")
    days, of = said.get("days", 0), len(sitepages.days_in(asked.periods[:1]))
    if now:
        if days < of:
            notes.append(f"These are from {days} of the {_days(of)}. The others can't be measured.")
        if len(asked.periods) > 1 and said["before"] is None:
            notes.append("Not compared, because not every day can be measured.")
        if said["pages_why"]:
            notes.append(f"No pages: {said['pages_why']}")
        elif said["pages_days"] != days:
            notes.append(
                f"The pages are from {_days(said['pages_days'])}, so don't set them against the total."
            )
        if said["counted"] == "property" and said["pages"]:
            notes.append("Pages count an impression for each page shown, so they can add up to more.")
    return {
        **_dated(asked, notes),
        "counted": said.get("counted", "property"),
        "total": now,
        "previous": said.get("before"),
        "days_measured": days,
        "pages": [{"page": page["address"], **page} for page in said.get("pages", [])],
        "pages_total": said.get("pages_total", 0),
        "why": said.get("why", ""),
    }
