"""The public API's sites and their Search Console figures (docs/decisions/0094). Read only.

Reached with a token, like the rest of `v1`, and only by a token whose maker can see these in the
app: an owner or an admin.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from pydantic import ConfigDict, Field, model_validator

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from crawlers.models import LogDay
from filters import tree
from filters.sql import Compiler
from googledata import figures, kinds, properties, query
from googledata.models import Kind, SiteProperty, Source
from sites.models import Site

router = Router()

Dimension = Literal[
    "day", "week", "month", "hour", "page", "query", "country", "device", "appearance", "brand"
]
Filtered = Literal["page", "query", "country", "device", "appearance", "brand"]
Operator = Literal[
    "equals",
    "not_equals",
    "contains",
    "not_contains",
    "starts_with",
    "not_starts_with",
    "matches",
    "not_matches",
]
Metric = Literal["clicks", "impressions", "ctr", "position"]
Change = Literal["clicks_change", "impressions_change", "position_change"]


# Far from where counting back from one could run out of days.
Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 1, 1))]


class SiteRow(Schema):
    id: UUID
    name: str
    home: str = Field(description="The address of its home page.")
    is_default: bool
    search_console: bool = Field(description="Whether it has a Search Console property to ask about.")
    crawlers: bool = Field(description="Whether anything from a crawler has come in, to ask about.")


class PropertyRow(Schema):
    id: UUID
    site_url: str = Field(description="As Search Console names it. `sc-domain:` is a whole domain.")
    status: str = Field(description="Where its import stands: `done`, or what it is doing.")
    imported_at: datetime | None
    counts_as_site: bool = Field(
        description="Whether it covers exactly what the site does, so its own totals can be the site's."
    )


class SplitRow(Schema):
    dimensions: list[str] = Field(description="What it is split by, besides the day. Empty for totals.")
    by_page: bool = Field(description="Whether it is counted by page. If not, by property.")
    days: int
    first: date | None
    last: date | None


class SourceRow(Schema):
    source: Source
    name: str
    first: date
    last: date = Field(description="The newest final day.")
    days: int
    splits: list[SplitRow]


class DataOut(Schema):
    properties: list[PropertyRow]
    sources: list[SourceRow]


class Strict(Schema):
    """Refuses a field it doesn't know. One that was only misspelled would otherwise be left out without a
    word, and the answer would be to another question (docs/decisions/0117)."""

    model_config = ConfigDict(extra="forbid")


class PeriodIn(Strict):
    start: Day
    end: Day


class PeriodOut(Schema):
    start: date
    end: date


class FilterIn(Strict):
    dimension: Filtered
    operator: Operator = Field(
        default="equals", description="`matches` takes a regular expression. Only `equals` minds capitals."
    )
    values: list[str] = Field(
        min_length=1,
        max_length=1000,
        description="Any one of these, or with a `not_` operator, none of them. Countries are three "
        "letters (`aus`), devices `mobile`, `desktop` or `tablet`, brand `branded` or `non_branded`.",
    )


On = Literal[
    "query",
    "query_is",
    "query_words",
    "branded",
    "query_group",
    "address",
    "page_group",
    "tag",
    "country",
    "device",
]
Test = Literal[
    "contains",
    "not_contains",
    "starts_with",
    "not_starts_with",
    "ends_with",
    "not_ends_with",
    "matches",
    "not_matches",
    "is",
    "is_not",
    "in",
    "not_in",
    "at_least",
    "at_most",
    "between",
]


class ConditionIn(Strict):
    on: On = Field(
        description="`page_group` and `query_group` take an id, or `priority` for every group marked "
        "as one. `tag` takes a brief tag's id. `branded` takes `yes` or `no`, by the site's own brand words."
    )
    operator: Test = Field(
        description="Text takes all but the last three, `query_words` only those, and the rest `is`, "
        "`is_not`, `in` and `not_in`."
    )
    value: str | int | float | None = None
    to: float | None = Field(default=None, description="The higher end of `between`.")
    values: list[str] | None = Field(
        default=None, description="In place of `value`: any one of these, or none of them for a `not`."
    )

    @model_validator(mode="after")
    def _as_text(self):
        """A search such as 2024 can come as a number."""
        if isinstance(self.value, int | float) and self.on != "query_words":
            whole = isinstance(self.value, float) and self.value.is_integer()
            self.value = str(int(self.value) if whole else self.value)
        return self


class AllIn(Strict):
    all: list[ConditionIn] = Field(min_length=1)


class AnyIn(Strict):
    any: list[ConditionIn] = Field(min_length=1)


class EveryIn(Strict):
    all: list[ConditionIn | AllIn | AnyIn]


class EitherIn(Strict):
    # None of them would be everything, and not nothing.
    any: list[ConditionIn | AllIn | AnyIn] = Field(min_length=1)


class LimitIn(Strict):
    metric: Metric | Change
    at_least: float | None = Field(default=None, allow_inf_nan=False)
    at_most: float | None = Field(default=None, allow_inf_nan=False)


class QueryIn(Strict):
    source: Source = Field(
        default=Source.WEB, description="Which kind of search. Those ending `-ai` are part of the others."
    )
    start: Day | None = Field(default=None, description="28 days up to `end` when left out.")
    end: Day | None = Field(default=None, description="The newest final day when left out.")
    compare: Literal["previous", "last_year"] | PeriodIn | None = Field(
        default=None,
        description="`previous` is the same number of days just before, `last_year` 364 days earlier.",
    )
    dimensions: list[Dimension] = Field(
        default=[], max_length=6, description="What to split by. With none, only `matched` is given."
    )
    filters: list[FilterIn] = Field(default=[], max_length=20, description="A row has to pass them all.")
    where: list[ConditionIn | AllIn | AnyIn] | EveryIn | EitherIn = Field(
        default=[],
        description="Conditions joined as in the app, beside `filters`: a list where all must hold, or "
        '`{"any": [...]}`, with one more level inside. Can ask for groups and the site\'s brand words.',
    )
    limits: list[LimitIn] = Field(
        default=[], max_length=10, description="Only rows with figures between these."
    )
    sort: Metric | Change | Dimension | None = Field(
        default=None, description="Most clicks first when left out, or oldest first by day."
    )
    descending: bool | None = Field(
        default=None, description="True when left out, but for days, weeks, months and hours in order."
    )
    limit: int = Field(default=100, ge=1, le=5000)
    offset: int = Field(default=0, ge=0, le=1_000_000_000)
    property_id: UUID | None = Field(
        default=None, description="Ask for one of the site's properties whole, instead of the site."
    )
    newest: bool = Field(
        default=False,
        description="The days after the last final one, which Google is still counting: by day and page.",
    )


class FiguresOut(Schema):
    clicks: int
    impressions: int
    ctr: float | None = Field(description="Clicks for each impression: 0.05 is 5%.")
    position: float | None = Field(description="The average, 1 being the top. Null where Google has none.")


class ChangeOut(Schema):
    clicks: int
    impressions: int
    position: float | None = Field(description="Below zero is better: nearer the top.")


class ComparedOut(FiguresOut):
    previous: FiguresOut | None = Field(
        description="None with nothing to compare with, or when none of those dates ever came in."
    )
    change: ChangeOut | None


class WholeOut(ComparedOut):
    counted: Literal["property", "page"]
    partial: bool = Field(description="Whether days or pages are missing from the total too.")


class RowOut(ComparedOut):
    day: str | None = None
    week: str | None = Field(default=None, description="Its Monday.")
    month: str | None = Field(default=None, description="Its first day.")
    hour: str | None = None
    page: str | None = None
    query: str | None = None
    country: str | None = None
    device: str | None = None
    appearance: str | None = None
    brand: str | None = None


class DaysOut(Schema):
    held: int = Field(description="How many of the days asked for have this split.")
    missing: list[date] = Field(description="Days there are figures for that lack some or all of it here.")
    cut_short: list[date] = Field(description="Days Google gave less than all of.")
    last_final: date | None
    still_changing: list[date]


class QueryOut(Schema):
    source: Source
    start: date
    end: date
    compared_with: PeriodOut | None
    final: bool = Field(description="False for `newest`: these can still change.")
    counted: Literal["property", "page"] = Field(
        description="How impressions are counted. Never compare one with the other."
    )
    partial: bool = Field(
        description="Whether these can fall short of everything the site had: rare searches or days left out."
    )
    days: DaysOut
    whole: WholeOut | None = Field(description="The total for the same days, with no split or filter.")
    matched: ComparedOut | None = Field(
        description="Every row that matches added up, not only those given. Null by appearance, "
        "and when none of the dates came in."
    )
    total_rows: int
    rows: list[RowOut]
    notes: list[str] = Field(description="What to know before using these figures, in words.")


def _workspace(request: HttpRequest, action: Action) -> Workspace:
    token = request.auth
    if not access.can(token.created_by_id, action, token.workspace):
        raise HttpError(403, "The person who made this token can't do that in this workspace")
    return token.workspace


def _site(request: HttpRequest, site_id: UUID) -> tuple[Workspace, Site]:
    workspace = _workspace(request, Action.MANAGE)
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise HttpError(404, "Site not found")
    return workspace, site


@router.get("/sites", response=list[SiteRow], summary="List the workspace's sites")
def list_sites(request: HttpRequest):
    workspace = _workspace(request, Action.SEE_ALL)
    linked = set(SiteProperty.objects.in_workspace(workspace).values_list("site_id", flat=True))
    crawled = set(LogDay.objects.in_workspace(workspace).values_list("log__site_id", flat=True).distinct())
    return [
        {
            "id": s.id,
            "name": s.name,
            "home": s.home,
            "is_default": s.is_default,
            "search_console": s.id in linked,
            "crawlers": s.id in crawled,
        }
        for s in Site.objects.in_workspace(workspace).order_by("name", "id")
    ]


@router.get(
    "/sites/{site_id}/search-console",
    response=DataOut,
    summary="What Search Console data a site has",
)
def search_console(request: HttpRequest, site_id: UUID):
    """Its properties, and for each kind of search the days and splits there are to query."""
    workspace, site = _site(request, site_id)
    try:
        with query.answering("That took too long. Try again in a few minutes."):
            return _held(workspace, site)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


def _held(workspace: Workspace, site: Site) -> dict:
    found = properties.of_site(workspace, site.id)
    exact = figures.exact(workspace, site.id, found)
    spans = figures.spans(workspace, found)
    sources = []
    for source in kinds.SOURCES:
        listed = figures.listed_days(workspace, found, source)
        if not listed:
            continue
        sources.append(
            {
                "source": source,
                "name": source.label,
                "first": min(listed),
                "last": max(listed),
                "days": len(listed),
                "splits": [
                    {
                        "dimensions": sorted(query.split(source, kind)),
                        "by_page": query.by_page(kind),
                        "days": span.days,
                        "first": span.first,
                        "last": span.last,
                    }
                    for kind in Kind
                    if query.given(source, kind) and (span := spans.get((source, kind)))
                ],
            }
        )
    return {
        "properties": [
            {
                "id": p.id,
                "site_url": p.site_url,
                "status": p.status,
                "imported_at": p.imported_at,
                "counts_as_site": p.id in exact,
            }
            for p in found
        ],
        "sources": sources,
    }


@router.post(
    "/sites/{site_id}/search-console/query",
    response=QueryOut,
    exclude_unset=True,
    summary="Query a site's Search Console figures",
)
def ask(request: HttpRequest, site_id: UUID, payload: QueryIn):
    """Clicks, impressions, click rate and average position, split and filtered as you like, and
    compared with another period. It only reads what has been imported, so it never calls Google.

    A split leaves out searches Google won't name, so it adds up to less than the total: `partial`
    says so and `whole` gives the total. Read `notes` before using the figures."""
    workspace, site = _site(request, site_id)
    try:
        with query.answering():
            return _answer(workspace, site, payload)
    except (query.Refused, tree.Refused) as e:
        raise HttpError(400, str(e)) from None


def _answer(workspace: Workspace, site: Site, payload: QueryIn) -> dict:
    compare = payload.compare
    where = payload.model_dump(exclude_unset=True).get("where", [])
    group = tree.from_json(where, frozenset(tree.DIMENSIONS))
    if group and payload.property_id is not None:
        raise query.Refused("`where` is about the site. Leave out `property_id`, or use `filters`.")
    asked = query.Question(
        source=payload.source,
        start=payload.start,
        end=payload.end,
        compare=(compare.start, compare.end) if isinstance(compare, PeriodIn) else compare,
        by=list(payload.dimensions),
        filters=[query.Filter(f.dimension, f.operator, f.values) for f in payload.filters],
        limits=[query.Limit(x.metric, x.at_least, x.at_most) for x in payload.limits],
        sort=payload.sort or "",
        descending=payload.descending,
        limit=payload.limit,
        offset=payload.offset,
        property_id=payload.property_id,
        newest=payload.newest,
        narrow=Compiler(workspace, site.id).counted(group),
    )
    return query.ask(workspace, site.id, asked)
