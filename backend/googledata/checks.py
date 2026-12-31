"""What alerts say about a site's Search Console figures. See docs/decisions/0211.

`figures.py` decides what counts and `query.py` what is missing. Every rule here is fixed and worked out
from the days Google has finished with, so the same figures always give the same alerts.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import sqrt
from statistics import median
from typing import Any
from uuid import UUID

from django.db.models import Q, Sum
from django.utils import timezone
from ninja import Field, Schema

from alerts import registry
from alerts.groups import grouped
from alerts.models import Alert
from alerts.registry import GOOD, LOOK, WATCH, CannotSay, Figure, Found, Item, Look, Point, What
from sites.models import Page, SitePage

from . import figures, query, sitepages, upkeep
from .models import Property, SearchDay, Source
from .properties import SOURCE, of_site
from .query import YEAR, Question
from .sitepages import Period, days_in

DAY = timedelta(days=1)
WEEK, MONTH = 7, 28
# A change smaller than this many times the square root of the clicks could be chance.
CHANCE = 3
# How long something can stay as it is before that is how things are now.
SETTLED = 56 * DAY
# How long good news is news.
NEWS = 28 * DAY
CHART_DAYS = 91
# One problem at its limit would come and go every day, so an open one is over at half of it.
EASIER = 0.5


# --- reading ------------------------------------------------------------------------------


# A check adds up far more than a screen does. Well under what a job may take without a sign of life.
SECONDS = 240
TOO_MUCH = "There are too many figures to work this out in time."


def _check(run: Callable[[Look], list[Found]]) -> Callable[[Look], list[Found]]:
    def checked(look: Look) -> list[Found]:
        try:
            with query.answering(TOO_MUCH, SECONDS):
                return run(look)
        except query.Refused as e:
            raise CannotSay(str(e)) from None

    return checked


def _span(day: date, days: int, back: int = 0) -> Period:
    """So many days up to `back` days before this one."""
    last = day - back * DAY
    return last - (days - 1) * DAY, last


def _unknown(look: Look, period: Period, by: list[str]) -> set[date]:
    """The days of it that aren't held whole. A day Google was asked about and listed nothing for was a
    quiet one, and is known."""
    first, last = period
    asked = Question(start=first, end=last, by=by)
    unknown, counted = query.unknown_days(look.workspace, look.site.id, asked)
    before = _first(look)
    unknown |= {d for d in days_in([period]) if d < before}
    if counted == figures.Counted.PAGE and "query" not in by:
        held = SearchDay.objects.in_workspace(look.workspace).filter(
            property__in=of_site(look.workspace, look.site.id)
        )
        days = held.filter(day__range=period)
        # Asked for the older way, which left rare searches out.
        unknown |= set(days.filter(by_page=False).values_list("day", flat=True))
        # Far fewer pages than Google's own total. When that is often so, it is how this site is counted.
        # Told by the three months before the last, so that a run of them now isn't taken for it.
        usual = held.filter(day__range=_span(look.day, CHART_DAYS, MONTH), short__gt=0)
        if usual.values("day").distinct().count() * 10 < CHART_DAYS:
            unknown |= set(days.filter(short__gt=0).values_list("day", flat=True))
    return unknown


def _first(look: Look) -> date:
    """The first day there are figures for. Nothing is known of those before it."""
    return min(figures.listed_days(look.workspace, of_site(look.workspace, look.site.id), Source.WEB))


def _said(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _between(period: Period) -> str:
    return f"{_said(period[0])} to {_said(period[1])}"


def _count(number: int, one: str, many: str = "") -> str:
    return f"1 {one}" if number == 1 else f"{number:,} {many or one + 's'}"


def _beyond_chance(change: float, usual: float) -> bool:
    return change >= CHANCE * sqrt(max(usual, 0))


# --- the whole site -----------------------------------------------------------------------


class ClicksFell(Schema):
    percent: float = Field(default=25, ge=5, le=100, title="Fell by at least (%)")
    least: int = Field(default=20, ge=1, title="Fewest clicks lost in a week")


class ImpressionsFell(Schema):
    percent: float = Field(default=30, ge=5, le=100, title="Fell by at least (%)")
    least: int = Field(default=500, ge=1, title="Fewest impressions lost in a week")


def _fell(metric: str) -> Callable[[Look], list[Found]]:
    def run(look: Look) -> list[Found]:
        day, limits = look.day, look.settings
        going = next(iter(look.going.values()), None)
        # Against the weeks before it began, or a fall would be measured from itself.
        began = going.began if going and going.began else day - (WEEK - 1) * DAY
        period = (min(began, day) - (4 * WEEK) * DAY - YEAR, day)
        rows = query.rows_of(
            look.workspace, look.site.id, Question(start=period[0], end=day, by=["day"])
        ).filter(day__range=period)
        by_day = {
            row["day"]: query.answers(row, [period])[metric] for row in query.summed(rows, [period], "day")
        }
        unknown = _unknown(look, period, ["day"])

        def week(last: date) -> int | None:
            days = days_in([_span(last, WEEK)])
            return None if days & unknown else sum(by_day.get(d, 0) for d in days)

        def usual(before: date) -> tuple[float, int] | None:
            weeks = [w for n in range(4) if (w := week(before - (n * WEEK + 1) * DAY)) is not None]
            return (median(weeks), min(weeks)) if len(weeks) >= 3 else None

        now, before = week(day), usual(began)
        if now is None or before is None:
            raise CannotSay("Some of the weeks it compares aren't in yet, or never came in.")
        expected, lowest = before
        last_year, then = week(day - YEAR), usual(began - YEAR)
        seasonal = False
        if (
            last_year is not None
            and then is not None
            and then[0] >= limits.least
            and _beyond_chance(then[0] - last_year, then[0])
        ):
            # No further than last year's own dip explains.
            seasonal, expected = True, expected * last_year / then[0]
        lost = expected - now
        if going:
            if day - began >= SETTLED:
                return []
            wrong = lost * 100 >= expected * limits.percent * EASIER and lost >= limits.least * EASIER
        else:
            wrong = (
                now < lowest
                and lost >= limits.least
                and lost * 100 >= expected * limits.percent
                and _beyond_chance(lost, expected)
            )
        if not wrong:
            return []
        name = metric.capitalize()
        lost_share = round(100 * (before[0] - now) / before[0])
        notes = ["A usual week is the middle one of the four before the fall."]
        if then is None or last_year is None or then[0] < limits.least:
            notes.append("There are too few figures for last year to tell whether it falls every year.")
        elif seasonal:
            notes.append("It fell last year at this time too, but by less.")
        week_now, week_before = _span(day, WEEK), _span(began - DAY, WEEK)
        return [
            Found(
                subject=_fall(look, began),
                title=f"{name} fell {lost_share}%",
                severity=LOOK if metric == "clicks" else WATCH,
                what=f"{name} from {_between(week_now)}: {now:,}. A usual week before that had "
                f"{round(before[0]):,}.",
                figures=[Figure(f"{name} in a week", now, round(before[0]), better="more")],
                items=_fallen_pages(look, week_now, week_before, metric),
                series=_series({d: by_day.get(d, 0) for d in days_in([period])}, unknown, day),
                series_name=name,
                notes=notes,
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


def _fallen_pages(look: Look, now: Period, before: Period, metric: str) -> list[Item]:
    """The pages that fell the most, against the last week before it began. None when a day of either has
    no pages, though the site's own total has it."""
    if any(_unknown(look, week, ["page"]) for week in (now, before)):
        return []
    names = _pages(look)
    found = {
        id_: f
        for id_, f in sitepages.figures_by_page(look.workspace, look.site.id, [now, before]).items()
        if id_ in names and f["change"][metric] < 0
    }
    order = sorted(found, key=lambda id_: (found[id_]["change"][metric], names[id_]))
    return [
        _page(id_, names[id_], metric, found[id_][metric], found[id_]["previous"][metric]) for id_ in order
    ]


def _series(values: dict[date, float], unknown: Collection[date], last: date) -> list[Point]:
    first = last - (CHART_DAYS - 1) * DAY
    return [Point(d, None if d in unknown else values.get(d, 0)) for d in sorted(days_in([(first, last)]))]


# --- pages --------------------------------------------------------------------------------


def _pages(look: Look) -> dict[UUID, str]:
    """The site's pages by address, but those someone left out."""
    listed = SitePage.objects.in_workspace(look.workspace).filter(site=look.site).values("page_id")
    pages = Page.objects.in_workspace(look.workspace).filter(id__in=listed, excluded=False)
    return dict(pages.values_list("id", "address"))


def _page(id_: UUID, address: str, metric: str, now: float, before: float) -> Item:
    return Item(What.PAGE, address, [Figure(metric.capitalize(), now, before, better="more")], page=id_)


@dataclass(frozen=True)
class _Moved:
    """A page or search, now and before."""

    now: float
    before: float


def _members(look: Look) -> set[str]:
    """Every page or search in one of the check's alerts now."""
    return {key for group in look.going.values() for key in group.members}


def _page_alerts(
    look: Look,
    found: dict[UUID, _Moved],
    names: dict[UUID, str],
    say: Callable[[int, list[UUID]], dict[str, Any]],
    metric: str = "clicks",
) -> list[Found]:
    """One alert for all the pages that began in the same week, most changed first."""
    if not found:
        return []
    by_key = {str(id_): id_ for id_ in found}
    chart = _span(look.day, CHART_DAYS)
    unknown = _unknown(look, chart, ["page"])
    alerts = []
    for subject, keys in grouped(look, by_key).items():
        ids = sorted(
            (by_key[k] for k in keys), key=lambda i: (-abs(found[i].now - found[i].before), names[i])
        )
        daily = sitepages.daily(look.workspace, look.site.id, ids, chart)
        alerts.append(
            Found(
                subject=subject,
                members=[str(i) for i in ids],
                items=[_page(i, names[i], metric, found[i].now, found[i].before) for i in ids],
                figures=[
                    Figure("Pages", len(ids)),
                    Figure(
                        metric.capitalize(),
                        sum(found[i].now for i in ids),
                        sum(found[i].before for i in ids),
                        better="more",
                    ),
                ],
                series=_series({d: f[metric] for d, f in daily.items()}, unknown, look.day),
                series_name=metric.capitalize(),
                **say(len(ids), ids),
            )
        )
    return alerts


class PagesLosing(Schema):
    percent: float = Field(default=40, ge=5, le=100, title="Below its best by at least (%)")
    least: int = Field(default=30, ge=1, title="Fewest clicks lost in 28 days")


# How many times 28 days back a page's best can be. Twelve more is the same weeks a year before.
BEST_OF, LAST_YEAR = 6, 13


@_check
def pages_losing(look: Look) -> list[Found]:
    day, limits = look.day, look.settings
    spans = {n: _span(day, MONTH, n * MONTH) for m in (0, LAST_YEAR) for n in range(m, m + BEST_OF + 1)}
    unknown = _unknown(look, (min(first for first, _ in spans.values()), day), ["page"])
    # One with more than a few days missing says too little.
    have = {n: span for n, span in spans.items() if len(days_in([span]) & unknown) <= 3}
    if 0 not in have or not {1, 2} & set(have):
        raise CannotSay("It needs two months of figures without gaps.")
    # A day missing from one is left out of all of them, or it would look like a fall.
    out = {(day - d).days % MONTH for span in have.values() for d in days_in([span]) & unknown}
    without = {d for span in have.values() for d in days_in([span]) if (day - d).days % MONTH in out}
    if len(out) > WEEK:
        raise CannotSay("Too many days are missing, here and there, to compare months.")
    order = sorted(have)
    earlier = [n for n in order if 0 < n <= BEST_OF]
    asked = [have[n] for n in order] + [_span(day, WEEK)]
    names = _pages(look)
    going = _members(look)
    gone, back, once_gone = _told_gone(look)
    found: dict[UUID, _Moved] = {}
    for id_, each in sitepages.each_period(look.workspace, look.site.id, asked, without):
        key = str(id_)
        # One said to have stopped appearing isn't said again here.
        if id_ not in names or key in gone:
            continue
        # Nor for the weeks it was away, once it is back, nor when it never came back.
        if key not in going and (key in back or (key in once_gone and not each[-1]["impressions"])):
            continue
        clicks = {n: each[at]["clicks"] for at, n in enumerate(order)}
        now = clicks[0]
        best = max(earlier, key=lambda n: (clicks[n], -n))
        # From before it was there, or was anything yet, it can have had any few.
        grown = next(n for n in reversed(earlier) if clicks[n] * 10 >= clicks[best])
        lowest = min(clicks[n] for n in earlier if n <= grown)
        easier = EASIER if key in going else 1
        expected = _expected(clicks, best, now, new=easier == 1)
        lost = expected - now
        if easier == 1 and (expected - 4 * each[-1]["clicks"]) * 100 < expected * limits.percent:
            # On its last week alone it is back, as after some weeks away.
            continue
        if (
            lost >= limits.least * easier
            and lost * 100 >= (lost + now) * limits.percent * easier
            # The best of six is partly luck, so a page has to be at its lowest as well.
            and (easier < 1 or (now < lowest and _beyond_chance(lost, lost + now)))
        ):
            found[id_] = _Moved(now, clicks[best])
    whole = LAST_YEAR in have
    site = _site_clicks(look, have[0], without)

    def say(count: int, ids: list[UUID]) -> dict[str, Any]:
        lost = sum(found[i].before - found[i].now for i in ids)
        weeks = 4 * len(earlier)
        notes = [f"Each page is compared with its own best 28 days of the {weeks} weeks before."]
        if out:
            notes.append(f"{_count(len(out), 'day')} of each 28 left out, as some figures are missing.")
        if not whole:
            notes.append("There are no figures for last year, so this can be a dip that comes every year.")
        return {
            "title": f"{_count(count, 'page')} losing clicks",
            # A twentieth of the site's clicks is worth stopping for.
            "severity": LOOK if lost * 20 >= site else WATCH,
            "what": f"Fewer clicks in the 28 days to {_said(day)} than in the best 28 days of the "
            f"{weeks} weeks before{', by more than the time of year explains' if whole else ''}.",
            "notes": notes,
        }

    return _page_alerts(look, found, names, say)


def _expected(clicks: dict[int, int], best: int, now: int, new: bool) -> float:
    """The page's best, less what it fell by at the same time last year."""
    same, then = clicks.get(LAST_YEAR), clicks.get(LAST_YEAR + best)
    if same is None:
        return clicks[best]
    if then is None:
        # Google keeps 16 months, so its best isn't held for last year. When it stands about where it did a
        # year ago, it is likely the season. One already said isn't taken back for that.
        if new and same >= 10 and now <= 1.5 * same and not _beyond_chance(same - now, same):
            # Unless it fell further than last year from the months that are held for both.
            both = [n for n in clicks if 0 < n <= BEST_OF and LAST_YEAR + n in clicks]
            return max([now, *(_less_dip(clicks[n], same, clicks[LAST_YEAR + n]) for n in both)])
        then = max((clicks[n] for n in clicks if n > LAST_YEAR), default=0)
    return _less_dip(clicks[best], same, then)


def _less_dip(clicks: int, same: int, then: int) -> float:
    return clicks * same / then if same < then and _beyond_chance(then - same, then) else clicks


def _told_gone(look: Look) -> tuple[set[str], set[str], set[str]]:
    """The pages said to have stopped appearing now, in the last 28 days, and ever."""
    alerts = Alert.objects.in_workspace(look.workspace).filter(site=look.site, check_name=GONE)
    now: set[str] = set()
    lately: set[str] = set()
    ever: set[str] = set()
    for members, left, day, over in alerts.values_list("members", "left", "day", "over"):
        ever.update(members, left)
        if day is not None and look.day - day < MONTH * DAY:
            lately.update(members, left)
        if over is None:
            now.update(members)
    return now, lately, ever


def _site_clicks(look: Look, period: Period, without: Collection[date]) -> int:
    rows = query.rows_of(look.workspace, look.site.id, Question(start=period[0], end=period[1], by=["page"]))
    return rows.exclude(day__in=without).aggregate(clicks=Sum("clicks"))["clicks"] or 0


class PagesRising(Schema):
    percent: float = Field(default=50, ge=5, le=1000, title="Rose by at least (%)")
    least: int = Field(default=20, ge=1, title="Fewest clicks gained in 14 days")


@_check
def pages_rising(look: Look) -> list[Found]:
    day, limits, length = look.day, look.settings, 2 * WEEK
    spans = [_span(day, length, n * length) for n in range(3)]
    unknown = _unknown(look, (spans[-1][0], day), ["page"])
    if len(unknown) > 3 or any(d in unknown for d in days_in([_span(day, 3)])):
        raise CannotSay("Some of the last six weeks aren't in yet, or never came in.")
    out = {(day - d).days % length for d in unknown}
    without = {d for d in days_in(spans) if (day - d).days % length in out}
    names = _pages(look)
    going = _members(look)
    found: dict[UUID, _Moved] = {}
    for id_, each in sitepages.each_period(look.workspace, look.site.id, spans, without):
        if id_ not in names:
            continue
        now, *earlier = (one["clicks"] for one in each)
        # The better of the two before, or one coming back from a dip would be rising.
        before = max(earlier)
        gained, easier = now - before, EASIER if str(id_) in going else 1
        if (
            gained >= limits.least * easier
            and gained * 100 >= before * limits.percent * easier
            and (easier < 1 or _beyond_chance(gained, before))
        ):
            found[id_] = _Moved(now, before)

    def say(count: int, ids: list[UUID]) -> dict[str, Any]:
        return {
            "title": f"{_count(count, 'page')} rising fast",
            "severity": GOOD,
            "what": f"More clicks in the 14 days to {_said(day)} than in either 14 days before.",
            "notes": ["Each page is compared with the better of the two before."],
        }

    return _page_alerts(look, found, names, say)


GONE = "search.pages-gone"


class PagesGone(Schema):
    least: int = Field(default=50, ge=10, title="Fewest impressions in each of the four weeks before")


@_check
def pages_gone(look: Look) -> list[Found]:
    day, limits = look.day, look.settings
    spans = [_span(day, WEEK, n * WEEK) for n in range(5)]
    unknown = _unknown(look, (spans[-1][0], day), ["page"])
    if unknown & days_in([spans[0]]):
        raise CannotSay("Some of the last 7 days aren't in yet, or never came in.")
    names = _pages(look)
    each_page = dict(sitepages.each_period(look.workspace, look.site.id, spans))
    # What one already found had is no longer in the weeks before, so it is read from before that.
    had: dict[str, int] = {}
    for group in look.going.values():
        if group.since is not None and day - group.since < SETTLED:
            week = _span(group.since, WEEK, WEEK)
            then = dict(sitepages.each_period(look.workspace, look.site.id, [week]))
            for key in group.members:
                one = then.get(UUID(key))
                had[key] = one[0]["impressions"] if one else 0
    found: dict[UUID, _Moved] = {}
    for id_ in names:
        each = each_page.get(id_)
        now = each[0]["impressions"] if each else 0
        if (before := had.get(str(id_))) is not None:
            # Shown once or twice isn't back.
            if now < limits.least * EASIER:
                found[id_] = _Moved(now, before)
        elif not now and each is not None and all(one["impressions"] >= limits.least for one in each[1:]):
            found[id_] = _Moved(0, each[1]["impressions"])

    def say(count: int, ids: list[UUID]) -> dict[str, Any]:
        return {
            "title": f"{_count(count, 'page')} stopped appearing in Google",
            "severity": LOOK,
            "what": f"Not shown, or hardly, in the 7 days to {_said(day)}, after weeks of being shown often. "
            "That happens when a page is moved, deleted or blocked, or when Google drops it.",
            "notes": ["Impressions are for 7 days, and for the last 7 days it was shown."],
        }

    return _page_alerts(look, found, names, say, "impressions")


# --- searches -----------------------------------------------------------------------------


class LostTop(Schema):
    top: int = Field(default=10, ge=1, le=50, title="Was in the top")
    least: int = Field(default=100, ge=10, title="Fewest impressions in the 28 days before")


class NewTop(Schema):
    top: int = Field(default=10, ge=1, le=50, title="Reached the top")
    least: int = Field(default=50, ge=10, title="Fewest impressions in the last 14 days")


# How far past the limit a search has to be, so that one at its edge isn't lost one day and new the next.
CLEAR = 1
# Too few to have a position worth the name.
PLACED_LEAST = 10


def _searches(look: Look, wanted: Q) -> tuple[dict[str, dict], Period]:
    """The searches wanted, in the last 14 days and the 28 before. One in an alert now is always among them
    while it was shown in either, and is compared with the 28 days before it was found."""
    now, before = _span(look.day, 2 * WEEK), _span(look.day, MONTH, 2 * WEEK)
    unknown = _unknown(look, (before[0], now[1]), ["query"])
    if len(unknown & days_in([now])) > 2 or len(unknown & days_in([before])) > WEEK:
        raise CannotSay("Some of the last six weeks aren't in yet, or never came in.")

    def read(before: Period, wanted: Q) -> dict[str, dict]:
        asked = Question(start=before[0], end=now[1], by=["query"])
        rows = query.rows_of(look.workspace, look.site.id, asked)
        # Only the two periods: between them there can be weeks.
        rows = rows.filter(Q(day__range=now) | Q(day__range=before))
        found = query.summed(rows, [now, before], "query__query").filter(wanted)
        return {row["query__query"]: query.answers(row, [now, before]) for row in found.iterator()}

    said = read(before, wanted)
    for group in look.going.values():
        then = _span(group.since or look.day, MONTH, 2 * WEEK)
        for name in group.members:
            said.pop(name, None)
        said |= read(then, Q(query__query__in=group.members))
    return {name: {"query": name, **row} for name, row in said.items()}, before


def _search_alerts(look: Look, found: dict[str, dict], say: Callable[[list[dict]], dict]) -> list[Found]:
    alerts = []
    for subject, keys in grouped(look, found).items():
        rows = sorted(
            (found[k] for k in keys),
            key=lambda r: (-max(r["impressions"], r["previous"]["impressions"]), r["query"]),
        )
        alerts.append(
            Found(
                subject=subject,
                members=[row["query"] for row in rows],
                items=[
                    Item(
                        What.SEARCH,
                        row["query"],
                        [
                            Figure(
                                "Position", row["position"], row["previous"]["position"], "position", "less"
                            ),
                            *(
                                Figure(
                                    f"{m.capitalize()} a week",
                                    *_weekly(row[m], row["previous"][m]),
                                    better="more",
                                )
                                for m in ("impressions", "clicks")
                            ),
                        ],
                    )
                    for row in rows
                ],
                figures=[Figure("Searches", len(rows))],
                notes=[
                    "Impressions and clicks are a week's average, over the last 14 days and the 28 before.",
                    "Google leaves rare searches out.",
                ],
                **say(rows),
            )
        )
    return alerts


def _weekly(now: int, before: int) -> tuple[float, float]:
    """Of 14 days and of 28, which are no fall or rise as they stand."""
    a, b = now / 2, before * WEEK / MONTH
    # One click in two weeks isn't none.
    return round(a, None if a >= 10 else 1), round(b, None if b >= 10 else 1)


def _aged(look: Look, after: timedelta) -> set[str]:
    """Those in a group that has had its time."""
    old = (g for g in look.going.values() if g.since is not None and look.day - g.since >= after)
    return {key for group in old for key in group.members}


@_check
def searches_lost(look: Look) -> list[Found]:
    limits, going, aged = look.settings, _members(look), _aged(look, SETTLED)
    rows, _before = _searches(look, Q(impressions_1__gte=limits.least))
    found = {}
    for row in rows.values():
        now, before = row["position"], row["previous"]["position"]
        if row["query"] in going:
            # Until it is back, or has been away so long that this is where it is.
            wrong = row["query"] not in aged and (now is None or now > limits.top)
        else:
            wrong = (
                before is not None
                and before <= limits.top
                and row["previous"]["impressions"] >= limits.least
                # Not shown at all says something only when it was shown often.
                and (
                    row["previous"]["impressions"] >= 2 * limits.least
                    if now is None
                    else now > limits.top + CLEAR
                    and (
                        row["impressions"] >= PLACED_LEAST
                        or row["previous"]["impressions"] >= 2 * limits.least
                    )
                )
            )
        if wrong:
            found[row["query"]] = row

    def say(rows: list[dict]) -> dict[str, Any]:
        clicks = sum(row["previous"]["clicks"] for row in rows)
        return {
            "title": f"{_count(len(rows), 'search', 'searches')} left the top {limits.top}",
            "severity": LOOK if clicks >= PLACED_LEAST else WATCH,
            "what": f"Average position in the 14 days to {_said(look.day)}, against the 28 days "
            "before they left.",
        }

    return _search_alerts(look, found, say)


@_check
def searches_new(look: Look) -> list[Found]:
    limits, going, aged = look.settings, _members(look), _aged(look, NEWS)
    rows, before = _searches(look, Q(impressions_0__gte=limits.least))
    if before[0] < _first(look):
        raise CannotSay("It needs six weeks of figures.")
    found = {}
    for row in rows.values():
        now, then = row["position"], row["previous"]["position"]
        if row["query"] in going:
            good = row["query"] not in aged and now is not None and now <= limits.top + CLEAR
        else:
            good = (
                now is not None
                and now <= limits.top
                and row["impressions"] >= limits.least
                and (then is None or then > limits.top + CLEAR)
            )
        if good:
            found[row["query"]] = row

    def say(rows: list[dict]) -> dict[str, Any]:
        return {
            "title": f"{_count(len(rows), 'search', 'searches')} reached the top {limits.top}",
            "severity": GOOD,
            "what": f"Average position in the 14 days to {_said(look.day)}. In the 28 days before that: "
            "lower, or not shown.",
        }

    return _search_alerts(look, found, say)


# --- the data itself ----------------------------------------------------------------------


class Imports(Schema):
    hours: int = Field(default=48, ge=0, le=720, title="Hours without a finished import")


# Nothing puts these right but someone doing something, so they are said at once.
AT_ONCE = {upkeep.NOT_CONNECTED, upkeep.NO_KEYS, upkeep.KEYS, upkeep.RECONNECT}


def _finished(p: Property) -> datetime | None:
    return p.imported_at or p.first_asked_at


# Imports finish and bring nothing: Google is far behind, or no longer shows the site at all.
NOTHING_NEW = upkeep.BEHIND.split("{")[0]


def _stopped(said: str) -> str:
    if said == upkeep.RECONNECT:
        return "Google sign-in ended"
    if said.startswith(NOTHING_NEW):
        return "No new figures from Google"
    return "Search Console figures stopped coming in"


def imports(look: Look) -> list[Found]:
    """A property nothing comes in for. An import that failed once is tried again by itself, so it is
    said only when none has finished for a while."""
    properties = of_site(look.workspace, look.site.id)
    said = upkeep.warnings(look.workspace, properties)
    quiet = timezone.now() - timedelta(hours=look.settings.hours)
    return [
        Found(
            subject=str(p.id),
            title=_stopped(said[p.id]),
            severity=LOOK,
            what=said[p.id],
            items=[Item(What.OTHER, p.site_url)],
            notes=["Other alerts can wait until figures come in again."],
        )
        for p in properties
        if p.id in said
        and (said[p.id] in AT_ONCE or (_finished(p) or quiet) <= quiet or said[p.id].startswith(NOTHING_NEW))
    ]


# --- registering --------------------------------------------------------------------------


def register() -> None:
    def add(name: str, title: str, settings: type[Schema], run: Callable, about: str, **more: bool) -> None:
        registry.register(f"search.{name}", title, settings, run, source=SOURCE, about=about, **more)

    week = "Compares the last 7 days with a usual week of the four before, and allows for last year's dip."
    add("clicks-fell", "Clicks fell", ClicksFell, _fell("clicks"), week)
    add("impressions-fell", "Impressions fell", ImpressionsFell, _fell("impressions"), week)
    # Before the next one, which leaves out the pages this says.
    add(
        "pages-gone",
        "Pages that stopped appearing",
        PagesGone,
        pages_gone,
        "Finds pages shown in Google every week for four weeks and then not at all for 7 days.",
    )
    add(
        "pages-losing",
        "Pages losing clicks",
        PagesLosing,
        pages_losing,
        "Compares each page's last 28 days with its best 28 of the six months before, and allows for last "
        "year's dip.",
    )
    add(
        "pages-rising",
        "Pages rising fast",
        PagesRising,
        pages_rising,
        "Compares each page's last 14 days with the better of the two 14 days before.",
    )
    add(
        "searches-lost",
        "Searches that left the top",
        LostTop,
        searches_lost,
        "Compares the average position in the last 14 days with the 28 before.",
    )
    add(
        "searches-new",
        "Searches new in the top",
        NewTop,
        searches_new,
        "Finds searches in the top in the last 14 days that were lower, or not shown, in the 28 before.",
    )
    add(
        "imports",
        "Figures stopped coming in",
        Imports,
        imports,
        "Says when the Google sign-in ended, or no import has finished for a while.",
        every_look=True,
    )
