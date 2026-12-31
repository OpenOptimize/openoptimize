"""Pages by month: each page in every calendar month, shaded against its own best. See
docs/decisions/0156."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from googledata import history, performance
from googledata.history import History
from googledata.models import Source
from googledata.sitepages import Period

from .by_position import MISSING_MOST
from .registry import Answer, Ask, Card, Choice, Column, Number, Report, Row
from .rows import narrowed, ordered, paged
from .words import tenth

KEY = "pages-by-month"
# With fewer days than this, how the month will go can't be told from them.
PACE_LEAST = 7
CLICKS, IMPRESSIONS, POSITION = "clicks", "impressions", "position"
ALL = "all"

SETTINGS = (
    Choice(
        "measure", "Show", CLICKS, ((CLICKS, "Clicks"), (IMPRESSIONS, "Impressions"), (POSITION, "Position"))
    ),
    Number("months", "Months", 12, 2, 24, help="As many of these as are stored, with the one under way."),
)


@dataclass(frozen=True)
class Month:
    # The first day of the month and the last, or the newest day held for the one under way.
    start: date
    end: date
    # Whether figures began after its first day.
    late: bool = False

    @property
    def key(self) -> str:
        return f"{self.start:%Y-%m}"

    @property
    def label(self) -> str:
        return f"{self.start:%b} ’{self.start:%y}"

    @property
    def name(self) -> str:
        return f"{self.start:%B %Y}"

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def full(self) -> int:
        return monthrange(self.end.year, self.end.month)[1]

    @property
    def over(self) -> bool:
        return self.end.day == self.full

    @property
    def whole(self) -> bool:
        return self.over and not self.late


@dataclass
class Found:
    # Oldest first.
    months: list[Month]
    # In each, what the whole site got. None when too much of it is missing.
    site: list[int | None] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    # Whether a page has a month with some of its days missing, and one with too many.
    part: bool = False
    blank: bool = False


def _months(ask: Ask) -> list[Month]:
    """The first can have begun before there were figures. With too little of it, it isn't there at all."""
    found: list[Month] = []
    end = ask.last
    while end and ask.first and end >= ask.first and len(found) < ask.settings["months"]:
        month = Month(end.replace(day=1), end, ask.first > end.replace(day=1))
        before = max(0, (ask.first - month.start).days)
        if before > MISSING_MOST * month.days:
            break
        found.append(month)
        end = month.start - timedelta(days=1)
    return found[::-1]


def _site(ask: Ask, months: list[Month]) -> list[int | None]:
    # What each month got is only known in clicks and impressions: positions don't add up.
    measure = ask.settings["measure"] if ask.settings["measure"] != POSITION else CLICKS
    first = max(months[0].start, ask.first)
    points = performance.daily(ask.workspace, ask.site.id, Source.WEB, first, months[-1].end)
    got: dict[str, list[int]] = {m.key: [] for m in months}
    for point in points:
        if point.now is not None:
            got[f"{point.start:%Y-%m}"].append(point.now[measure])
    return [sum(got[m.key]) if m.days - len(got[m.key]) <= MISSING_MOST * m.days else None for m in months]


def _found(ask: Ask, *, pages: bool = True) -> Found:
    found = Found(_months(ask))
    if not found.months:
        return found
    found.site = _site(ask, found.months)
    if not pages:
        return found
    periods: list[Period] = [(m.start, m.end) for m in found.months]
    gaps = history.gaps(ask.workspace, ask.site.id, periods)
    known: dict[frozenset[date], list[int]] = {}
    for page in history.by_page(ask.workspace, ask.site.id, periods, gaps.of):
        gone = gaps.of(page.addresses)
        if gone not in known:
            known[gone] = [_held(m, gone, ask.first) for m in found.months]
        found.rows.append(_row(found, page, known[gone], ask.settings["measure"]))
    return found


def _held(month: Month, gone: frozenset[date], first: date) -> int:
    """How many of its days have come in."""
    start = max(month.start, first)
    return (month.end - start).days + 1 - sum(start <= day <= month.end for day in gone)


def _row(found: Found, page: History, held: list[int], measure: str) -> Row:
    values: dict[str, Any] = {}
    shown = []
    # What each month comes to: one under way, or with days missing, is taken to go on at the same pace.
    rates: dict[str, float] = {}
    for month, days, said in zip(found.months, held, page.figures, strict=True):
        missing = month.days - days
        if missing > MISSING_MOST * month.days:
            found.blank = True
            values[month.key] = None
            continue
        found.part = found.part or missing > 0
        shown.append(said)
        value = values[month.key] = said[measure]
        if value is not None and (month.over or days >= PACE_LEAST):
            rates[month.key] = 1 / value if measure == POSITION else value * month.full / days
    most = max(rates.values(), default=0)
    shades = {key: round(rate / most, 3) for key, rate in rates.items()} if most else {}
    # Only of the months that are drawn, or they wouldn't add up to it.
    impressions = sum(said["impressions"] for said in shown)
    if measure == POSITION:
        weighed = sum(s["position"] * s["impressions"] for s in shown if s["position"] is not None)
        values[ALL] = round(weighed / impressions, 2) if impressions else None
        values[IMPRESSIONS] = impressions if shown else None
    else:
        values[ALL] = sum(said[measure] for said in shown) if shown else None
    return Row(page.address, "page", values, page.address, _why(found, values, measure), shades=shades)


def _why(found: Found, values: dict[str, Any], measure: str) -> str:
    if values[ALL if measure != POSITION else IMPRESSIONS] is None:
        return "Too many of its days haven't come in yet to tell."
    # As the headline has it: by what came in.
    over = [m for m in found.months if m.whole and values[m.key] is not None]
    if not any(values[m.key] for m in over):
        return f"It has no whole month with {'a position' if measure == POSITION else measure}."
    best = max(over, key=lambda m: (-values[m.key] if measure == POSITION else values[m.key], m.start))
    value = values[best.key]
    if measure == POSITION:
        return f"Its best whole month was {best.name}, at position {tenth(value)} on average."
    more = "" if len(over) == 1 else f" In {over[-1].name} it got {values[over[-1].key]:,}."
    if best == over[-1]:
        more = ""
    named = measure if value != 1 else measure[:-1]
    return f"Its best whole month was {best.name}, with {value:,} {named}.{more}"


def _card(ask: Ask, found: Found) -> Card:
    measure = ask.settings["measure"] if ask.settings["measure"] != POSITION else CLICKS
    if not found.months:
        return Card(None, "", "This needs most of a calendar month of figures.")
    over = [(m, got) for m, got in zip(found.months, found.site, strict=True) if m.whole]
    if not over:
        return Card(None, "", "This needs a whole calendar month of figures.")
    last, got = over[-1]
    if got is None:
        return Card(None, "", f"Too many days of {last.name} haven't come in yet to tell.")
    label = f"{measure if got != 1 else measure[:-1]} in {last.name}"
    known = [(m, n) for m, n in over if n is not None]
    if len(known) == 1:
        return Card(got, label, "There is no other whole month to set it beside yet.")
    best, most = max(known, key=lambda one: (one[1], one[0].start))
    if best == last:
        return Card(got, label, f"The most in any of the last {len(known)} whole months.")
    return Card(got, label, f"The best of the last {len(known)} whole months was {best.name}, with {most:,}.")


def work(ask: Ask) -> Answer:
    found, listing, measure = _found(ask), ask.listing, ask.settings["measure"]
    at_position = measure == POSITION
    match = narrowed(found.rows, listing)
    # Another measure, or fewer months, can have taken away the column it was sorted by.
    known = {"name", ALL, *(m.key for m in found.months), *([IMPRESSIONS] if at_position else [])}
    sort = listing.sort if listing.sort in known else IMPRESSIONS if at_position else ALL
    down = listing.descending if sort == listing.sort else None
    # The best position is the lowest.
    down = down if down is not None else sort != "name" and (sort == IMPRESSIONS or not at_position)
    kind = "position" if at_position else "count"
    title = dict(SETTINGS[0].options)[measure]
    extra = [Column(IMPRESSIONS, "Impressions", help="Over all of these months")] if at_position else []
    columns = [
        Column(ALL, "Average" if at_position else "All", kind, f"{title} over all of these months"),
        *extra,
        *(
            Column(
                m.key,
                m.label,
                kind,
                f"{title} in {m.name}{'' if m.over else ' so far'}",
                shaded=True,
            )
            for m in found.months
        ),
    ]
    by_day = (
        "A month under way, or with days missing, is taken to go on at the same pace, for its shade only."
    )
    left_out = []
    if found.blank:
        left_out.append("A month with more than a quarter of its days missing for a page has a dash.")
    if found.part:
        left_out.append("Some months have a few days missing, so they are a little low.")
    return Answer(
        card=_card(ask, found),
        columns=columns,
        rows=paged(ordered(match, sort, down, ties=IMPRESSIONS if at_position else ALL), listing),
        total=len(match),
        sort=sort,
        descending=down,
        over=f"{len(found.months)} months" if len(found.months) > 1 else "",
        on="page",
        how=[
            "These are calendar months. The newest is under way until its last day has come in.",
            "Each row is shaded against its own best month. "
            + ("The best position has the strongest shade." if at_position else by_day),
            "The oldest month is left out when figures began too far into it.",
            "A page with several addresses has only the days that came in for all of them.",
        ],
        left_out=left_out,
        empty="No page was shown in these months"
        if found.months
        else "This needs most of a month of figures",
    )


REPORT = Report(
    key=KEY,
    filters=("address",),
    title="Pages by month",
    about="Each page in every month, shaded against its best",
    order=1100,
    work=work,
    card=lambda ask: _card(ask, _found(ask, pages=False)),
    settings=SETTINGS,
    dates=False,
)
