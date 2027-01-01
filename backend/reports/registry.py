"""The reports there are. See docs/decisions/0150.

To add one, write a `site_reports.py` in your own app that calls `add(Report(...))`. The Reports
screen, its card, its settings, saving it and its table all come from what is said there.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal
from uuid import UUID

from accounts.access import Action
from accounts.models import Workspace
from filters.tree import NONE, Group
from googledata.sitepages import Period
from sites.limits import Limits
from sites.models import Site

# --- settings -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Number:
    name: str
    label: str
    # A number, or how to get it from the site's own limits.
    default: float | Callable[[Limits], float]
    least: float
    most: float
    whole: bool = True
    help: str = ""

    def usual(self, limits: Limits) -> float:
        """A site's own limit can be outside what the setting takes, and the nearest it takes is used."""
        said = self.default(limits) if callable(self.default) else self.default
        return min(max(said, self.least), self.most)

    def read(self, value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise Refused(f"{self.label} has to be a number")
        if not self.least <= value <= self.most:
            raise Refused(f"{self.label} has to be from {self.least:,.10g} to {self.most:,.10g}")
        if self.whole and value != int(value):
            raise Refused(f"{self.label} has to be a whole number")
        return int(value) if self.whole else value


@dataclass(frozen=True)
class Choice:
    name: str
    label: str
    default: str
    # Each value, and what it is called.
    options: tuple[tuple[str, str], ...]
    help: str = ""

    def usual(self, limits: Limits) -> str:
        return self.default

    def read(self, value: Any) -> str:
        if value not in [name for name, _label in self.options]:
            raise Refused(f"{self.label} can't be that")
        return value


Setting = Number | Choice


class Refused(ValueError):
    """Settings a report can't be made with. The message says why."""


# --- what a report is asked, and answers ----------------------------------------------------


@dataclass(frozen=True)
class Listing:
    """What the table is set to. A report with few rows can leave it to `rows.listed`."""

    search: str = ""
    # A column's key, `name`, or empty for the report's own order. A report with nothing to sort by it on
    # these dates uses its own order, and says so in the answer.
    sort: str = ""
    descending: bool | None = None
    limit: int = 50
    offset: int = 0
    # Only by what the report says it can be filtered by. `rows.narrowed` sees to it.
    filters: Group = NONE


@dataclass(frozen=True)
class Ask:
    workspace: Workspace
    site: Site
    # Every setting the report has, checked.
    settings: dict[str, Any]
    # The dates asked for, then the ones compared with when the report compares. Empty when the site has no
    # Search Console figures, which only a report without `needs_search` is ever asked.
    periods: list[Period] = field(default_factory=list)
    # The oldest and the newest day held.
    first: date | None = None
    last: date | None = None
    listing: Listing = field(default_factory=Listing)
    # What to keep for next time. An answer is made without writing anything, so each is called once it has
    # been given, in a transaction that holds the workspace and the site.
    keep: list[Callable[[], None]] = field(default_factory=list)

    @property
    def days(self) -> int:
        """How many days the dates cover, without those from before there were any figures."""
        start, end = self.periods[0]
        return (end - max(start, self.first or start)).days + 1


# An `average` has a decimal when it is small.
Kind = Literal["count", "average", "change", "position", "percent", "text", "date"]


@dataclass(frozen=True)
class Card:
    """The headline figure and one plain sentence."""

    # None when it can't be known, which is never the same as 0.
    value: float | None
    label: str
    sentence: str
    kind: Kind = "count"


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: Kind = "count"
    # Shown when pointed at.
    help: str = ""
    # Whether its cells are shaded, by each row's `shades`.
    shaded: bool = False


@dataclass(frozen=True)
class Follows:
    """That its search is one someone can stop following: for the whole site, or for one page."""

    page: UUID | None


@dataclass(frozen=True)
class Turns:
    """Which of a few pages was first on each day."""

    # The first day, as `2026-12-31`.
    start: str
    addresses: list[str]
    # By day, a number into `addresses`, or one past the last for some other page. None on a day it wasn't
    # shown, or that hasn't come in for one of them.
    led: list[int | None]


@dataclass
class Row:
    """A search or a page, and why it is here. Each one leads somewhere."""

    name: str
    on: Literal["query", "page"]
    # By column. None is unknown, and is never drawn as 0.
    values: dict[str, Any]
    # The page itself, or the best one for a search. The screen finds which of the site's pages it is.
    address: str = ""
    # In full, for beside the table.
    why: str = ""
    turns: Turns | None = None
    # Tells it from another with the same name, when the report can have several.
    id: str = ""
    follows: Follows | None = None
    # By column, how dark to draw it: from 0 to 1 for the most in this row. A column left out isn't shaded.
    shades: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Step:
    """One column of a chart: the first and the last day of it, and a figure for each part."""

    start: str
    end: str
    # None when too much of it is missing to say.
    values: list[int] | None
    # Whether some of its days are missing.
    part: bool = False


@dataclass(frozen=True)
class Stack:
    """Columns over time, each made of the same few parts, which are in an order of their own."""

    # What the columns count, such as `Searches`.
    title: str
    parts: list[str]
    # Oldest first, and as long as each other.
    steps: list[Step]
    kind: Literal["stack"] = "stack"


@dataclass(frozen=True)
class Days:
    """A figure for every day, drawn as a calendar."""

    # What is counted, such as `Clicks`.
    title: str
    # The first day, as `2026-12-31`.
    start: str
    # By day. None when it hasn't come in.
    values: list[int | None]
    kind: Literal["days"] = "days"


@dataclass(frozen=True)
class Offer:
    """Other settings that would say more, for a report with nothing in it."""

    label: str
    settings: dict[str, Any]


@dataclass(frozen=True)
class Answer:
    card: Card
    columns: list[Column]
    # Only those `listing` asks for, and how many there are in all.
    rows: list[Row]
    total: int
    # The order they are in, as `listing` names it.
    sort: str
    descending: bool
    how: list[str]
    left_out: list[str] = field(default_factory=list)
    # The dates it is about, for a report that doesn't let the person choose them.
    over: str = "Last 28 days"
    # What its rows are, for a table that has none to tell by.
    on: Literal["query", "page"] = "query"
    # Said in place of the table when nothing is in it.
    empty: str = "Nothing to show"
    offer: Offer | None = None


@dataclass(frozen=True)
class Report:
    # Kept with every saved report and in the public API, so it is never changed.
    key: str
    title: str
    # One line on what it shows.
    about: str
    # Where it comes among the others. Leave gaps.
    order: int
    work: Callable[[Ask], Answer]
    settings: tuple[Setting, ...] = ()
    # Only when it is much quicker than the whole report.
    card: Callable[[Ask], Card] | None = None
    # Drawn above the table. Asked for by itself, so that it isn't made again for each page of the table. None
    # when there is too little to draw.
    chart: Callable[[Ask], Stack | Days | None] | None = None
    # Who can see it. Search Console figures are for owners and admins (docs/decisions/0071).
    action: Action = Action.MANAGE
    needs_search: bool = True
    # Whether the person chooses the dates. One that looks over everything held says what it is about in
    # `Answer.over`.
    dates: bool = True
    # `previous`, `last_year`, or `none`.
    compare: str = "none"
    # What its rows can be filtered by, as `filters.tree` names them, the first being what a new one starts on
    # (docs/decisions/0159). None for a report that doesn't use `rows.narrowed`.
    filters: tuple[str, ...] = ()
    # What is wrong with the settings together, or nothing.
    check: Callable[[dict[str, Any]], str] | None = None

    def usual(self, limits: Limits) -> dict[str, Any]:
        return {s.name: s.usual(limits) for s in self.settings}

    def read(self, given: dict[str, Any], limits: Limits) -> dict[str, Any]:
        """All of its settings, from those given. Refuses any that it hasn't or can't use."""
        if unknown := set(given) - {s.name for s in self.settings}:
            raise Refused(f"{self.title} has no setting called {min(unknown)}")
        said = {s.name: s.read(given[s.name]) if s.name in given else s.usual(limits) for s in self.settings}
        if self.check and (problem := self.check(said)):
            raise Refused(problem)
        return said

    def kept(self, given: dict[str, Any], limits: Limits) -> dict[str, Any]:
        """The settings of one saved a while ago. What has since been taken out or can't be used is
        passed over, so an old one still opens."""
        said = {}
        for s in self.settings:
            try:
                said[s.name] = s.read(given[s.name]) if s.name in given else s.usual(limits)
            except Refused:
                said[s.name] = s.usual(limits)
        return self.usual(limits) if self.check and self.check(said) else said


_reports: dict[str, Report] = {}


def add(report: Report) -> None:
    have = _reports.get(report.key)
    if have is not None and have != report:
        raise ValueError(f"There are two reports called {report.key}")
    _reports[report.key] = report


def all_() -> list[Report]:
    return sorted(_reports.values(), key=lambda r: (r.order, r.key))


def find(key: str) -> Report | None:
    return _reports.get(key)
