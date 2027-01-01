"""The checks there are. Any app can add one: see README.md beside this.

    from alerts import registry

    class Settings(Schema):
        percent: float = Field(default=20, gt=0, le=100, title="Fell by at least (%)")

    def run(look: registry.Look) -> list[registry.Found]:
        ...

    registry.source("bing", "Bing", newest_day)
    registry.register("bing.clicks-fell", "Clicks from Bing fell", Settings, run, source="bing")

Call these from `AppConfig.ready`, and `runs.queue(workspace, site_ids, "bing")` whenever the
source has been brought up to date.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from ninja import Schema

from accounts.models import Workspace
from sites.models import Site

from .models import CHECK_MAX, SUBJECT_MAX, Alert

Severity = Alert.Severity
LOOK, WATCH, GOOD = Severity.LOOK, Severity.WATCH, Severity.GOOD
_NAME = re.compile(r"[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)?")


class CannotSay(Exception):
    """The data can't answer today, such as with days missing. Nothing is opened or resolved, and
    the check is asked again when the source is next looked at. The message says why, for people."""


@dataclass(frozen=True)
class Figure:
    # As shown, such as "Clicks".
    name: str
    now: float | None
    before: float | None = None
    # "", "%", or "position", where less is better.
    unit: str = ""
    # "more" or "less", so a change can be shown as good or bad. Left empty, it is shown as neither.
    better: Literal["", "more", "less"] = ""


class What(StrEnum):
    PAGE = "page"
    SEARCH = "search"
    OTHER = "other"


@dataclass(frozen=True)
class Item:
    """Something behind an alert."""

    kind: What
    # A page's address, a search, or a name.
    name: str
    figures: list[Figure] = field(default_factory=list)
    # The site's page (`sites.Page`), so it can be opened and optimized.
    page: UUID | None = None


@dataclass(frozen=True)
class Point:
    day: date
    # None for a day nothing is known about. Never 0 for that.
    value: float | None


@dataclass(frozen=True)
class Found:
    """A problem the check sees now. Return it every time for as long as it lasts."""

    title: str
    severity: Severity
    # The same for the same problem every time, and no other. Not a figure or a date.
    subject: str = ""
    what: str = ""
    figures: list[Figure] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    # Of an alert about several that began together, what tells each apart (`groups.grouped`).
    members: list[str] = field(default_factory=list)
    # For the chart, oldest first, with what it shows, such as "Clicks". A unit as for a figure.
    series: list[Point] = field(default_factory=list)
    series_name: str = ""
    series_unit: str = ""
    notes: list[str] = field(default_factory=list)
    # The first day it shows in the data. Kept from the first time it was found.
    began: date | None = None


@dataclass(frozen=True)
class Going:
    """An alert of the check's, as last stored."""

    status: Alert.Status
    began: date | None
    # The day of data it was first found in.
    since: date | None
    members: list[str]
    # Members it had that were over in the last 7 days.
    left: Collection[str]
    # As stored: the fields of `Item`, and no more than 200 of them.
    items: list[dict]


@dataclass(frozen=True)
class Look:
    """What a check is asked about."""

    workspace: Workspace
    site: Site
    # The newest day of data. None only for a check of the source itself, before it has any.
    day: date | None
    # An instance of the check's own settings.
    settings: Any
    # What it has found and not yet said is over, by subject, so it can ask for more before it says so.
    # A problem right at its limit would otherwise come and go every day.
    going: Mapping[str, Going] = field(default_factory=dict)
    # Those over within the last 7 days: found again under the same subject, it is the same alert.
    ended: Mapping[str, Going] = field(default_factory=dict)
    # Add a subject here when nothing can be said about it today: its alert stays as it is.
    unsure: set[str] = field(default_factory=set)
    # Call it now and then in a check that can take many minutes, outside any transaction, so the run
    # isn't taken for one that stopped.
    alive: Callable[[], None] = lambda: None

    def was(self, subject: str) -> Going | None:
        """The alert it has for this one now, if there is one."""
        return self.going.get(subject_of(subject))


@dataclass(frozen=True)
class Source:
    name: str
    title: str
    # The newest day whose figures are all in. None when the site has no such data, which ends its
    # alerts. `CannotSay` when it is still to come, which leaves them as they are.
    newest: Callable[[Workspace, UUID], date | None]


@dataclass(frozen=True)
class Check:
    name: str
    title: str
    settings: type[Schema]
    run: Callable[[Look], list[Found]]
    source: str
    # How it decides, in a sentence or two, for people.
    about: str
    on: bool
    every_look: bool
    # Whether it is among the checks to turn on and off. One with settings of its own elsewhere isn't.
    listed: bool


def subject_of(subject: str) -> str:
    """As it is stored, and given in `Look.going`: one too long for its column by its digest."""
    if len(subject) <= SUBJECT_MAX:
        return subject
    return "sha256:" + hashlib.sha256(subject.encode()).hexdigest()


SOURCES: dict[str, Source] = {}
CHECKS: dict[str, Check] = {}


def source(name: str, title: str, newest: Callable[[Workspace, UUID], date | None]) -> None:
    """Somewhere data comes from."""
    SOURCES[name] = Source(name, title, newest)


def register(
    name: str,
    title: str,
    settings: type[Schema],
    run: Callable[[Look], list[Found]],
    *,
    source: str,
    about: str = "",
    on: bool = True,
    every_look: bool = False,
    listed: bool = True,
) -> None:
    """Add a check. It runs once for each new day of its source's data. With `every_look` it runs each
    time the source is looked at, new day or not, for problems with the source itself.

    `name` is stored, so never change it. Every setting is a number and needs a default."""
    if not _NAME.fullmatch(name) or len(name) > CHECK_MAX:
        raise ValueError(f"{name!r} can't name a check: use words like bing.clicks-fell")
    if source not in SOURCES:
        raise ValueError(f"Add the source {source!r} before its checks")
    if (had := CHECKS.get(name)) is not None and had.run is not run:
        raise ValueError(f"There are two checks named {name}")
    # The site's settings have a number box for each, and nothing else.
    for field_name, value in settings().model_dump().items():
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"The setting {field_name} of {name} has to be a number")
    CHECKS[name] = Check(name, title, settings, run, source, about, on, every_look, listed)
