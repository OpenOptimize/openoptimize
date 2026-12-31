"""What a link to a site shows: chosen when it is made, and kept with it. See docs/decisions/0232."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal
from uuid import UUID

from ninja import Field, Schema

from accounts.models import Workspace
from googledata import performance, query, sitepages
from googledata.models import Source
from googledata.sitepages_api import Compare, Range

Measure = Literal["clicks", "impressions", "ctr", "position"]
ONLY_MOST = 10


class Only(Schema):
    """Leave out every figure that isn't for these queries or pages."""

    on: Literal["query", "page"]
    operator: Literal["contains", "not_contains"]
    value: str = Field(min_length=1, max_length=200, pattern=r"\S")


class Shows(Schema):
    # Of `screens.SCREENS`, in the order they are shown.
    screens: list[str] = Field(min_length=1, max_length=50)
    measures: list[Measure] = Field(min_length=1, max_length=4)
    type: Source = Source.WEB
    range: Range = "28"
    compare: Compare = "previous"
    country: str = Field("", pattern=r"^[a-z]{0,3}$")
    device: Literal["", "desktop", "mobile", "tablet"] = ""
    only: list[Only] = Field([], max_length=ONLY_MOST)
    # Whether whoever opens it can look at other dates. All of them, then.
    choose_dates: bool = False
    # The small "Made with OpenOptimize" at the foot.
    mark: bool = True


@dataclass(frozen=True)
class View:
    """What there is to show, worked out for one request."""

    workspace: Workspace
    site_id: UUID
    shows: Shows
    measures: list[str]
    dates: sitepages.Dates | None = None
    asked: performance.Asked | None = None
    # Days without any figures, among those a visitor may choose from.
    empty: list[date] = field(default_factory=list)

    def numbers(self, found: dict | None) -> dict[str, Any] | None:
        """Only the figures chosen. The rest never leave the server."""
        return None if found is None else {m: found[m] for m in self.measures}


def view(workspace: Workspace, site_id, shows: Shows, range_: str = "", compare: str = "") -> View:
    """`range_` and `compare` are what the visitor asked for, which counts only where the link lets
    them choose. A link for dates there are no figures for shows none: never other dates."""
    range_ = (shows.choose_dates and range_) or shows.range
    compare = (shows.choose_dates and compare) or shows.compare
    source = shows.type
    placed = performance.places(source)
    measures = [m for m in query.METRICS if m in shows.measures and (placed or m != "position")]
    nothing = View(workspace, site_id, shows, measures)
    stand = sitepages.standing(workspace, site_id)
    if stand.first is None or stand.last is None:
        return nothing
    first = min(performance.first_day(workspace, site_id, source, stand.first), stand.last)
    dates = sitepages.dates(first, stand.last, range_, compare)
    periods = dates.periods
    if not shows.choose_dates:
        own = sitepages.given_days(range_, first, stand.last)
        if range_ == "all":
            periods = [(first, stand.last), *periods[1:]] if dates.range == "all" else [(first, stand.last)]
        elif own is None and dates.range != range_:
            return nothing
        beside = sitepages.given_days(compare, first, stand.last)
        if beside is None and dates.compare != compare:
            periods = periods[:1]
    device = shows.device if "devices" in performance.lists(source) else ""
    asked = performance.Asked(
        source,
        periods,
        shows.country,
        device,
        periods[0][1] == dates.last,
        tuple(filters(shows.only)),
    )
    empty = [day for day in stand.empty if day > first]
    return View(workspace, site_id, shows, measures, dates, asked, empty)


def filters(only: Iterable[Only]) -> Iterable[query.Filter]:
    return (query.Filter(part.on, part.operator, [part.value.strip()]) for part in only)
