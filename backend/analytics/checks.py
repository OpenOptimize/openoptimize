"""What alerts say about a site's Google Analytics figures. See docs/decisions/0147.

`visits.py` reads the figures and says which days are missing. Every rule here is fixed and worked out
from days Google has finished counting, so the same figures always give the same alerts.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import sqrt
from statistics import median
from uuid import UUID

from django.utils import timezone
from ninja import Field, Schema

from accounts.models import Workspace
from alerts import registry
from alerts.models import SiteCheck
from alerts.registry import LOOK, CannotSay, Figure, Found, Item, Look, Point, What
from googledata import query
from googledata.query import YEAR
from googledata.sitepages import Period, days_in
from sites.models import Page, SitePage

from . import figures, upkeep, visits
from .importing import counted, zone_of
from .models import AnalyticsProperty, Kind
from .properties import BUSY, SOURCE, name_of, of_site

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
    """The newest day every one of the site's properties has, as read once Google had counted it."""
    found = of_site(workspace, site_id)
    if not found:
        return None
    held = _counted(workspace, found)
    for day in sorted(held, reverse=True):
        if all(p.id in held[day] or (p.since and p.since > day) or _has_none(p) for p in found):
            return day
    if any(p.imported_at is None for p in found):
        raise CannotSay("The first import hasn't finished.")
    return None


def _counted(workspace: Workspace, found: list[AnalyticsProperty]) -> dict[date, set[UUID]]:
    """The properties that have each day. One last read while Google was counting it doesn't: with half
    a day's visits it would look like a fall."""
    zones = {p.id: zone_of(p) for p in found}
    held: dict[date, set[UUID]] = defaultdict(set)
    rows = figures.days_held(workspace, found).values_list("property_id", "day", "asked")
    for id_, day, asked in rows:
        if counted(day, asked.astimezone(zones[id_]).date()):
            held[day].add(id_)
    return held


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

    def usual(self, began: date, out: Collection[date]) -> tuple[float, float, Period] | None:
        """The middle one of the four weeks before, the lowest, and the days of the newest. None with
        fewer than three. A week with a day counting had stopped on isn't one of them."""
        lasts = [began - (n * WEEK + 1) * DAY for n in range(BACK_WEEKS)]
        four = [last for last in lasts if not days_in([_span(last, WEEK)]) & set(out)][:4]
        known = [(w, _span(last, WEEK)) for last in four if (w := self.week(last)) is not None]
        weeks = [w for w, _span_of in known]
        return (median(weeks), min(weeks), known[0][1]) if len(known) >= 3 else None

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


# How many days with next to nothing.
QUIET_DAYS = 2
# How far back counting is looked through: the newest time it stopped, and a whole one before it.
LOOKED = 3 * SETTLED
# A weekday that usually has fewer visits than this says nothing, whatever comes in on it.
TELLING = 4
# How far back what is usual is looked for, past the days counting had stopped on.
BACK_WEEKS = 24


@dataclass(frozen=True)
class _Outage:
    """A time when next to nothing was counted. Days that say nothing are in between, not among these."""

    # Each with what came in and what is usual.
    days: list[tuple[date, float, float]]
    # Whether it still goes on.
    lasts: bool
    # Whether it had its eight weeks. It is how things are then, and part of what is usual.
    settled: bool = False

    @property
    def began(self) -> date:
        return self.days[0][0]


def _usual_day(days: _Days, day: date, began: date, out: set[date]) -> float | None:
    """The quietest of the last four of the same weekday before it began, without those counting had
    stopped on. A site that is closed on weekends has none then."""
    same = day - (day - began).days // WEEK * WEEK * DAY
    before = [d for n in range(1, BACK_WEEKS + 1) if (d := same - n * WEEK * DAY) not in out]
    known = [v for d in before[: 2 * 4] if (v := days.at(d)) is not None][:4]
    return min(known) if len(known) >= 3 else None


def _outages(days: _Days, last: date, least: float, settles: bool = True) -> list[_Outage]:
    """Every time counting stopped, oldest first, worked out from the figures alone. It starts far
    enough back to have the whole of one before the one that matters. Without `settles`, each goes on
    until visits come back, however long that takes."""
    found: list[_Outage] = []
    out: set[date] = set()
    quiet: list[tuple[date, float, float]] = []

    def is_one() -> bool:
        return len(quiet) >= QUIET_DAYS and sum(usual for _day, _now, usual in quiet) >= least

    for day in sorted(days_in([(last - LOOKED, last)])):
        if settles and is_one() and day - quiet[0][0] >= SETTLED:
            found.append(_Outage(quiet, lasts=False, settled=True))
            quiet = []
        now, usual = days.at(day), _usual_day(days, day, quiet[0][0] if quiet else day, out)
        if now is None or usual is None or usual < TELLING:
            continue
        # Harder to be over than to begin, or it would come and go.
        if now <= usual * (BACK if is_one() else STOPPED):
            quiet.append((day, now, usual))
            continue
        if is_one():
            found.append(_Outage(quiet, lasts=False))
            out |= days_in([(quiet[0][0], quiet[-1][0])])
        quiet = []
    return [*found, _Outage(quiet, lasts=True)] if is_one() else found


def _all_days(look: Look, more: timedelta = timedelta(0)) -> _Days:
    return _Days(look, (look.day - more - LOOKED - BACK_WEEKS * WEEK * DAY, look.day), "sessions")


def _stops(look: Look) -> tuple[bool, list[_Outage], set[date]]:
    """Whether the site has the check for it on, every time counting stopped, by its own limit, and
    the days it had stopped on around this time last year."""
    name = f"{SOURCE}.counting-stopped"
    row = SiteCheck.objects.in_workspace(look.workspace).filter(site=look.site, check_name=name).first()
    least = CountingStopped(**(row.limits if row else {})).least
    days = _all_days(look, YEAR)
    # A little past that week, or one that began at the end of it would be too short to tell.
    then = _outages(days, look.day - YEAR + 2 * WEEK * DAY, least, settles=False)
    return not (row and row.on is False), _outages(days, look.day, least), _out(then)


def _out(stops: list[_Outage]) -> set[date]:
    return days_in([(one.began, one.days[-1][0]) for one in stops])


@_check
def counting_stopped(look: Look) -> list[Found]:
    days = _all_days(look)
    if days.at(look.day) is None:
        raise CannotSay("The newest day is missing.")
    # One that had its eight weeks doesn't last any more.
    now = next((one for one in _outages(days, look.day, look.settings.least) if one.lasts), None)
    if now is None:
        had = look.was("")
        young = had and had.began and look.day - had.began < SETTLED
        if young and _usual_day(days, look.day, had.began, set()) is None:
            raise CannotSay("Some of the days it compares are missing.")
        return []
    return [
        Found(
            title="Google Analytics stopped counting visits",
            severity=LOOK,
            what=f"Almost no visits since {_said(now.began)}. The website may have lost its Google tag, or "
            "a cookie banner may be blocking it. If the site itself is down, that would do it too.",
            figures=[
                Figure(
                    "Visits since then",
                    round(sum(came for _day, came, _usual in now.days)),
                    round(sum(usual for _day, _came, usual in now.days)),
                )
            ],
            series=days.series(look.day),
            series_name="Visits",
            notes=[
                "Compared with the quietest of the same weekdays in the four weeks before. Days with no "
                "figures, and weekdays that are always quiet, are left out.",
                "Visits that weren't counted can't be added later.",
            ],
            began=now.began,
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
        days = _Days(look, (began - BACK_WEEKS * WEEK * DAY - YEAR, day), metric)
        says, stops, out_then = _stops(look)
        # With these in what is usual, one that came back with less would never be said.
        out = _out([one for one in stops if not one.lasts and not one.settled])
        now, before = days.week(day), days.usual(began, out)
        if now is None or before is None:
            raise CannotSay("Some of the weeks it compares aren't in yet, or never came in.")
        usual, lowest, week_before = before
        expected = usual
        last_year, then = days.week(day - YEAR), days.usual(began - YEAR, out_then)
        had_stopped = bool(days_in([_span(day - YEAR, WEEK)]) & out_then)
        notes = ["A usual week is the middle one of the four before the fall that were counted whole."]
        if had_stopped:
            notes.append(
                "Counting had stopped at this time last year, so nothing tells if it falls every year."
            )
        elif last_year is None or then is None or then[0] < limits.least:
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
        if not going and says and any(one.days[-1][0] > day - WEEK * DAY for one in stops):
            # That is said on its own, and is why.
            return []
        week_now = _span(day, WEEK)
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
    return [f"The channels that fell most, against {_between(before)}: {each}."]


def _events(look: Look, now: Period, before: Period) -> list[Item]:
    return [
        Item(What.OTHER, name, [Figure("Key events", round(is_, 2), round(was, 2))])
        for name, is_, was in _lists(look, now, before, "events", "key_events")
    ]


def _pages(look: Look, now: Period, before: Period, metric: str) -> list[Item]:
    """The site's own pages that fell the most, against the last whole week before it began."""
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


# How far one property can be behind the site's others before that is said.
FAR_BEHIND = timedelta(days=10)
# Nothing puts these right but someone doing something, so they are said at once.
AT_ONCE = {upkeep.NOT_CONNECTED, upkeep.NO_KEYS, upkeep.KEYS, upkeep.RECONNECT}


def imports(look: Look) -> list[Found]:
    """A property nothing comes in for. An import that failed once is tried again by itself, so it is
    said only when none has finished for a while."""
    found = of_site(look.workspace, look.site.id)
    said = {id_: text for id_, (text, stops) in upkeep.warnings(look.workspace, found).items() if stops}
    quiet = timezone.now() - timedelta(hours=look.settings.hours)
    return [
        *(_behind(look, p) for p in _held_up(look.workspace, found) if p.id not in said),
        *_failing(found, said, look, quiet),
    ]


def _held_up(workspace: Workspace, found: list[AnalyticsProperty]) -> list[AnalyticsProperty]:
    """The properties far behind the site's others. The site's visits can't be compared without them."""
    newest: dict[UUID, date] = {}
    for day, ids in _counted(workspace, found).items():
        for id_ in ids:
            newest[id_] = max(day, newest.get(id_, day))
    return [
        p
        for p in found
        if p.id in newest and p.status not in BUSY and max(newest.values()) - newest[p.id] > FAR_BEHIND
    ]


def _behind(look: Look, p: AnalyticsProperty) -> Found:
    return Found(
        subject=str(p.id),
        title="One Google Analytics property is behind the others",
        severity=LOOK,
        what="This site adds up several properties, and new days don't come in for this one. Until they do, "
        "alerts can't compare the site's visits. Turn on its automatic imports, or take it off the site.",
        items=[Item(What.OTHER, name_of(p))],
    )


def _failing(
    found: list[AnalyticsProperty], said: dict[UUID, str], look: Look, quiet: datetime
) -> list[Found]:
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
        "Says when the Google sign-in ended, no import has finished for a while, or one property is far "
        "behind the site's others.",
        every_look=True,
    )
