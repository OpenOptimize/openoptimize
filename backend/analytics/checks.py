"""What alerts say about a site's Google Analytics figures. See docs/decisions/0147.

`visits.py` reads the figures and says which days are missing. Every rule here is fixed and worked out
from days Google has finished counting, so the same figures always give the same alerts.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from math import sqrt
from statistics import median
from uuid import UUID

from django.utils import timezone
from ninja import Field, Schema

from accounts.models import Workspace
from alerts import registry
from alerts.registry import LOOK, CannotSay, Figure, Found, Item, Look, Point, What
from googledata import query
from googledata.query import YEAR
from googledata.sitepages import Period, days_in
from sites.models import Page, SitePage

from . import figures, upkeep, visits
from .importing import UNCOUNTED
from .models import Kind
from .properties import SOURCE, name_of, of_site

DAY = timedelta(days=1)
WEEK = 7
# A change smaller than this many times the square root of the count could be chance.
CHANCE = 3
# How long something can stay as it is before that is how things are now.
SETTLED = 56 * DAY
CHART_DAYS = 91
# One problem at its limit would come and go every day, so an open one is over at half of it.
EASIER = 0.5
# Counting has stopped when what comes in is no more than this much of the usual, and works again
# once it is this much.
STOPPED, BACK = 0.05, 0.25
# A check adds up more than a screen does. Well under what a job may take without a sign of life.
SECONDS = 240
TOO_MUCH = "There are too many figures to work this out in time."


def newest_day(workspace: Workspace, site_id: UUID) -> date | None:
    """The newest day every one of the site's properties has, once Google has finished counting it."""
    found = of_site(workspace, site_id)
    if not found:
        return None
    held: dict[date, set[UUID]] = defaultdict(set)
    for id_, day in figures.days_held(workspace, found).values_list("property_id", "day"):
        held[day].add(id_)
    now = timezone.now()
    settled = min(visits._today(p, now) for p in found) - (UNCOUNTED + 1) * DAY
    for day in sorted((d for d in held if d <= settled), reverse=True):
        if all(p.id in held[day] or (p.since and p.since > day) or _has_none(p) for p in found):
            return day
    if any(p.imported_at is None for p in found):
        raise CannotSay("The first import hasn't finished.")
    return None


def _has_none(p) -> bool:
    """Whether an import found nothing in it at all."""
    return p.since is None and p.imported_at is not None


def _check(run: Callable[[Look], list[Found]]) -> Callable[[Look], list[Found]]:
    def checked(look: Look) -> list[Found]:
        try:
            with query.answering(TOO_MUCH, SECONDS):
                return run(look)
        except query.Refused as e:
            raise CannotSay(str(e)) from None

    return checked


# --- reading ------------------------------------------------------------------------------


def _span(last: date, days: int) -> Period:
    return last - (days - 1) * DAY, last


class _Days:
    """One figure for each day, and which days nothing is known about."""

    def __init__(self, look: Look, period: Period, metric: str) -> None:
        site = look.workspace, look.site.id
        cover = visits.coverage(*site, Kind.LANDING, [period])
        self.unknown = set(cover["gaps"]) | cover["partly"]
        rows = visits._by_day(*site, Kind.LANDING, period, visits.Asked([period]))
        self.values = {day: row[metric] or 0 for day, row in rows.items()}

    def at(self, day: date) -> float | None:
        return None if day in self.unknown else self.values.get(day, 0)

    def week(self, last: date) -> float | None:
        days = [self.at(day) for day in days_in([_span(last, WEEK)])]
        return None if None in days else sum(d for d in days if d is not None)

    def usual(self, began: date) -> tuple[float, float] | None:
        """The middle one of the four weeks before, and the lowest. None with fewer than three."""
        weeks = [w for n in range(4) if (w := self.week(began - (n * WEEK + 1) * DAY)) is not None]
        return (median(weeks), min(weeks)) if len(weeks) >= 3 else None

    def series(self, last: date) -> list[Point]:
        return [Point(day, self.at(day)) for day in sorted(days_in([_span(last, CHART_DAYS)]))]


def _said(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _between(period: Period) -> str:
    return f"{_said(period[0])} to {_said(period[1])}"


def _number(value: float) -> str:
    return f"{round(value):,}"


# --- counting stopped ---------------------------------------------------------------------


class CountingStopped(Schema):
    least: int = Field(default=20, ge=5, title="Fewest visits usual on those days")


# How many days in a row with next to nothing.
QUIET_DAYS = 2


def _usual_day(days: _Days, day: date, began: date) -> float | None:
    """The quietest of the same weekday in the four weeks before it began. A site that is closed on
    weekends has none then."""
    back = (day - began).days // WEEK * WEEK
    same = [days.at(day - (back + n * WEEK) * DAY) for n in range(1, 5)]
    known = [d for d in same if d is not None]
    return min(known) if len(known) >= 3 else None


def _stopped_since(look: Look, days: _Days, least: float, began: date | None) -> date | None:
    """The day counting stopped, or None while it works. `began` when it was already said."""
    if began:
        usual, now = _usual_day(days, look.day, began), days.at(look.day)
        if usual is None or now is None:
            raise CannotSay("Some of the days it compares are missing.")
        # On a weekday that is always quiet, nothing coming in says nothing.
        return None if now > usual * BACK else began
    first = look.day
    while look.day - first < SETTLED:
        usual, now = _usual_day(days, first, first), days.at(first)
        if usual is None or now is None or now > usual * STOPPED or (not usual and now):
            break
        first -= DAY
    first += DAY
    quiet = sorted(days_in([(first, look.day)])) if first <= look.day else []
    expected = sum(_usual_day(days, day, first) or 0 for day in quiet)
    return first if len(quiet) >= QUIET_DAYS and expected >= least else None


def _window(look: Look, began: date) -> Period:
    return min(began, look.day) - (5 * WEEK) * DAY - SETTLED, look.day


@_check
def counting_stopped(look: Look) -> list[Found]:
    going = next(iter(look.going.values()), None)
    said = going.began if going else None
    if said and look.day - said >= SETTLED:
        return []
    days = _Days(look, _window(look, said or look.day), "sessions")
    if not said and any(days.at(look.day - n * DAY) is None for n in range(QUIET_DAYS)):
        raise CannotSay("Some of the newest days are missing.")
    began = _stopped_since(look, days, look.settings.least, said)
    if began is None:
        return []
    quiet = sorted(days_in([(began, look.day)]))
    now = sum(days.at(day) or 0 for day in quiet)
    before = sum(_usual_day(days, day, began) or 0 for day in quiet)
    return [
        Found(
            subject=next(iter(look.going), str(began)),
            title="Google Analytics stopped counting visits",
            severity=LOOK,
            what=f"Almost no visits since {_said(began)}. The website may have lost its Google tag, or a "
            "cookie banner may be blocking it. If the site itself is down, that would do it too.",
            figures=[Figure("Visits since then", round(now), round(before))],
            series=days.series(look.day),
            series_name="Visits",
            notes=[
                "Compared with the quietest of the same weekdays in the four weeks before.",
                "Visits that weren't counted can't be added later.",
            ],
            began=began,
        )
    ]


# --- fewer than usual ---------------------------------------------------------------------


class VisitsFell(Schema):
    percent: float = Field(default=25, ge=5, le=100, title="Fell by at least (%)")
    least: int = Field(default=30, ge=1, title="Fewest visits lost in a week")


class KeyEventsFell(Schema):
    percent: float = Field(default=30, ge=5, le=100, title="Fell by at least (%)")
    least: int = Field(default=10, ge=1, title="Fewest key events lost in a week")


def _fell(metric: str, name: str) -> Callable[[Look], list[Found]]:
    def run(look: Look) -> list[Found]:
        day, limits = look.day, look.settings
        going = next(iter(look.going.values()), None)
        # Against the weeks before it began, or a fall would be measured from itself.
        began = going.began if going and going.began else day - (WEEK - 1) * DAY
        if going and day - began >= SETTLED:
            return []
        days = _Days(look, (min(began, day) - 4 * WEEK * DAY - YEAR, day), metric)
        now, before = days.week(day), days.usual(began)
        if now is None or before is None:
            raise CannotSay("Some of the weeks it compares aren't in yet, or never came in.")
        usual, lowest = before
        expected = usual
        last_year, then = days.week(day - YEAR), days.usual(began - YEAR)
        notes = ["A usual week is the middle one of the four before the fall."]
        if last_year is None or then is None or then[0] < limits.least:
            notes.append("There are too few figures for last year to tell whether it falls every year.")
        elif then[0] - last_year >= CHANCE * sqrt(then[0]):
            # No further than last year's own dip explains.
            expected = usual * last_year / then[0]
            notes.append("It fell last year at this time too, but by less.")
        lost = expected - now
        easier = EASIER if going else 1
        wrong = lost >= limits.least * easier and lost * 100 >= expected * limits.percent * easier
        if not going:
            wrong = wrong and now < lowest and lost >= CHANCE * sqrt(expected)
        if not wrong:
            return []
        if not going and _is_stopped(look):
            # That is said on its own, and is why.
            return []
        week_now, week_before = _span(day, WEEK), _span(began - DAY, WEEK)
        items = _events(look, week_now, week_before) if metric == "key_events" else []
        return [
            Found(
                subject=_fall(look, began),
                title=f"{name} fell {round(100 * (usual - now) / usual)}%",
                severity=LOOK,
                what=f"{name} from {_between(week_now)}: {_number(now)}. A usual week before that had "
                f"{_number(usual)}.",
                figures=[Figure(f"{name} in a week", round(now), round(usual))],
                items=items or _pages(look, week_now, week_before, metric),
                series=days.series(day),
                series_name=name,
                notes=[*notes, *_channels(look, week_now, week_before, metric)],
                began=began,
            )
        ]

    return _check(run)


def _is_stopped(look: Look) -> bool:
    days = _Days(look, _window(look, look.day), "sessions")
    return _stopped_since(look, days, CountingStopped().least, None) is not None


def _fall(look: Look, began: date) -> str:
    """The fall it was, unless that one had its eight weeks: another after it is a new one."""
    if look.going:
        return next(iter(look.going))
    back = [s for s, had in look.ended.items() if had.began and look.day - had.began < SETTLED]
    return back[-1] if back else str(began)


def _lists(look: Look, now: Period, before: Period, by: str, metric: str) -> list[tuple[str, float, float]]:
    """What fell the most in one of the lists. Nothing when a day of it is missing."""
    asked = visits.Asked([now, before])
    said = visits.table(look.workspace, look.site.id, asked, visits.Listed(by), None, 0)
    if said["absent"] or said["missing"]:
        return []
    # One with nothing in the newer week isn't left out of the rows: both weeks are in them.
    rows = [(r["name"], r["now"][metric], r["before"][metric]) for r in said["rows"] if r["before"]]
    return sorted((r for r in rows if r[1] < r[2]), key=lambda r: (r[1] - r[2], r[0]))


def _channels(look: Look, now: Period, before: Period, metric: str) -> list[str]:
    fallen = [r for r in _lists(look, now, before, "channels", metric)[:3] if r[0]]
    if not fallen:
        return []
    each = ", ".join(f"{name} from {_number(was)} to {_number(is_)}" for name, is_, was in fallen)
    return [f"The channels that fell most, against the week before it began: {each}."]


def _events(look: Look, now: Period, before: Period) -> list[Item]:
    return [
        Item(What.OTHER, name, [Figure("Key events", round(is_, 2), round(was, 2))])
        for name, is_, was in _lists(look, now, before, "events", "key_events")
    ]


def _pages(look: Look, now: Period, before: Period, metric: str) -> list[Item]:
    """The site's own pages that fell the most, against the last week before it began."""
    found = visits.by_page(look.workspace, look.site.id, [now, before])
    if found is None or not found.compared:
        return []
    fallen = {
        id_: (said["now"][metric], said["before"][metric])
        for id_, said in found.pages.items()
        if said["now"][metric] < said["before"][metric]
    }
    listed = SitePage.objects.in_workspace(look.workspace).filter(site=look.site, page__in=fallen)
    pages = Page.objects.in_workspace(look.workspace).filter(id__in=listed.values("page_id"), excluded=False)
    names = dict(pages.values_list("id", "address"))
    order = sorted(names, key=lambda id_: (fallen[id_][0] - fallen[id_][1], names[id_]))
    title = "Visits" if metric == "sessions" else "Key events"
    return [
        Item(What.PAGE, names[id_], [Figure(title, *(round(n, 2) for n in fallen[id_]))], page=id_)
        for id_ in order
    ]


# --- the source itself --------------------------------------------------------------------


class Imports(Schema):
    hours: int = Field(default=48, ge=0, le=720, title="Hours without a finished import")


# Nothing puts these right but someone doing something, so they are said at once.
AT_ONCE = {upkeep.NOT_CONNECTED, upkeep.NO_KEYS, upkeep.KEYS, upkeep.RECONNECT}


def imports(look: Look) -> list[Found]:
    """A property nothing comes in for. An import that failed once is tried again by itself, so it is
    said only when none has finished for a while."""
    found = of_site(look.workspace, look.site.id)
    said = {id_: text for id_, (text, stops) in upkeep.warnings(look.workspace, found).items() if stops}
    quiet = timezone.now() - timedelta(hours=look.settings.hours)
    return [
        Found(
            subject=str(p.id),
            title="Google sign-in ended"
            if said[p.id] == upkeep.RECONNECT
            else "Google Analytics figures stopped coming in",
            severity=LOOK,
            what=said[p.id],
            items=[Item(What.OTHER, name_of(p))],
            notes=["Other alerts can wait until figures come in again."],
        )
        for p in found
        if p.id in said and (said[p.id] in AT_ONCE or (p.imported_at or p.first_asked_at or quiet) <= quiet)
    ]


# --- registering --------------------------------------------------------------------------


def register() -> None:
    registry.source(SOURCE, "Google Analytics", newest_day)

    def add(name: str, title: str, settings: type[Schema], run: Callable, about: str, **more: bool) -> None:
        registry.register(f"{SOURCE}.{name}", title, settings, run, source=SOURCE, about=about, **more)

    week = "Compares the last 7 days with a usual week: the middle one of the four before."
    add("visits-fell", "Visits fell", VisitsFell, _fell("sessions", "Visits"), week)
    add("key-events-fell", "Key events fell", KeyEventsFell, _fell("key_events", "Key events"), week)
    add(
        "counting-stopped",
        "Google Analytics stopped counting",
        CountingStopped,
        counting_stopped,
        "Finds two days or more with almost no visits, when those weekdays usually have some.",
    )
    add(
        "imports",
        "Figures stopped coming in",
        Imports,
        imports,
        "Says when the Google sign-in ended, or no import has finished for a while.",
        every_look=True,
    )
