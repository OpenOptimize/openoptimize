"""What a link to a site shows: chosen when it is made, and kept with it. See docs/decisions/0232."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal
from urllib.parse import quote, unquote
from uuid import UUID

from ninja import Field, Schema
from pydantic import ValidationError

from accounts.models import Workspace
from googledata import performance, query, sitepages
from googledata.models import Source
from googledata.sitepages_api import Compare, Range

Measure = Literal["clicks", "impressions", "ctr", "position"]
ONLY_MOST = 10
IN_ADDRESS = "%!#$&'()*+,-./:;=?@[]_~"


class Only(Schema):
    """Leave out every figure that isn't for these queries or pages."""

    on: Literal["query", "page"]
    operator: Literal["contains", "not_contains"]
    value: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]*[^\s\x00][^\x00]*$")


class About(Schema):
    """Which of Google's figures, for a link or a report."""

    measures: list[Measure] = Field(min_length=1, max_length=4)
    type: Source = Source.WEB
    range: Range = "28"
    compare: Compare = "previous"
    country: str = Field("", pattern=r"^[a-z]{0,3}$")
    device: Literal["", "desktop", "mobile", "tablet"] = ""
    only: list[Only] = Field([], max_length=ONLY_MOST)
    # The small "Made with OpenOptimize" at the foot.
    mark: bool = True


class Shows(About):
    # Of `screens.SCREENS`, in the order they are shown.
    screens: list[str] = Field(min_length=1, max_length=50)
    # Whether whoever opens it can look at other dates. All of them, then.
    choose_dates: bool = False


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
    given = sitepages.given_days(range_, first, stand.last)
    if not shows.choose_dates:
        if range_ == "all":
            periods = [(first, stand.last), *periods[1:]] if dates.range == "all" else [(first, stand.last)]
        elif given is None and dates.range != range_:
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
        # The days after the last final one follow a range that moves on, never two days someone chose.
        given is None and periods[0][1] == dates.last,
        tuple(filters(shows.only)),
    )
    empty = performance.empty_days(workspace, site_id, source, first, stand.last)
    return View(workspace, site_id, shows, measures, dates, asked, empty)


def filters(only: Iterable[Only]) -> Iterable[query.Filter]:
    return (query.Filter(part.on, part.operator, spellings(part)) for part in only)


def spellings(part: Only) -> list[str]:
    """Each way the text can be written in what Google gives. One left out must not get through
    because it was typed as the app shows it: addresses come with their accents encoded, and an
    accent can be part of its letter or follow it."""
    text = part.value.strip()
    said = [text, *(unicodedata.normalize(form, text) for form in ("NFC", "NFD"))]
    if part.on == "page":
        # What an address can hold is left as it was typed, an encoded letter with it. A space can't be.
        said += [quote(one, safe=IN_ADDRESS) for one in said] + [unquote(text)]
    return list(dict.fromkeys(said))


class OnlyOut(Schema):
    on: str
    operator: str
    value: str


def told(only: list[Only]) -> list[dict]:
    """The filters, for whoever has a link. What is left out is said to be, without naming it: that is
    often why it was left out."""
    said = [part.dict() | ({"value": ""} if part.operator == "not_contains" else {}) for part in only]
    return [part for n, part in enumerate(said) if part not in said[:n]]


def kept(stored: Any) -> Shows | None:
    """What a link shows, as it was stored. None when this version can't read it: it shows nothing."""
    try:
        return Shows.model_validate(stored)
    except ValidationError:
        return None
