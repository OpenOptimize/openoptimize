"""Alerts people set up themselves: a figure, some filters, and a change or a limit. See
docs/decisions/0213.

The same working out answers for today and for each of the last 90 days, so what someone is shown before
saving is what they would have got.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal, Self
from uuid import UUID

from django.utils import timezone
from ninja import Field, Schema
from pydantic import ValidationError, model_validator

from accounts.models import Workspace
from alerts import registry, runs
from alerts.changes import Gone
from alerts.models import OwnAlert
from alerts.registry import CannotSay, Figure, Found, Item, Look, What
from sites.addresses import page_key
from sites.models import PageUrl, Site

from . import checks, query, upkeep
from .countries import TWO_LETTERS, two_letters
from .properties import SOURCE
from .query import YEAR, Filter, Question
from .sitepages import Period, days_in

NAME = "search.own"
DAY = checks.DAY
DAYS_BACK = 90
ITEMS = 10

Metric = Literal["clicks", "impressions", "ctr", "position"]
TITLES = {"clicks": "Clicks", "impressions": "Impressions", "ctr": "CTR", "position": "Average position"}
UNITS = {"clicks": "", "impressions": "", "ctr": "%", "position": "position"}
BETTER = {"clicks": "more", "impressions": "more", "ctr": "more", "position": "less"}
DEVICES = ("desktop", "mobile", "tablet")
_WORDS = {
    "equals": "is",
    "not_equals": "isn’t",
    "contains": "contains",
    "not_contains": "doesn’t contain",
    "starts_with": "starts with",
}


class FilterIn(Schema):
    on: Literal["page", "query", "country", "device"]
    operator: Literal["equals", "not_equals", "contains", "not_contains", "starts_with"]
    # Postgres refuses a NUL in text.
    value: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]*$")

    @model_validator(mode="after")
    def _known(self) -> Self:
        self.value = self.value.strip()
        if not self.value:
            raise ValueError("Give each filter a value.")
        if self.on in ("country", "device"):
            self.value = self.value.lower()
            if self.operator not in ("equals", "not_equals"):
                raise ValueError("A country or device either is or isn’t the one you choose.")
            if self.value not in (TWO_LETTERS if self.on == "country" else DEVICES):
                raise ValueError(f"Choose a {self.on} from the list.")
        return self


class Rule(Schema):
    metric: Metric = "clicks"
    # All of them have to hold.
    filters: list[FilterIn] = []
    # Added up over so many days.
    days: Literal[1, 7, 14, 28, 91] = 7
    # For a position, `fell` is worse, which is a higher number.
    test: Literal["fell", "rose", "under", "over"] = "fell"
    amount: float = Field(default=25, gt=0, le=1e12, allow_inf_nan=False)
    # Of a change. CTR and positions have a unit of their own.
    unit: Literal["percent", "number"] = "percent"
    # What a change is from: the days just before, or the same ones a year ago.
    against: Literal["before", "last_year"] = "before"
    # Nothing is said about days with fewer impressions than this, before and after.
    least: int = Field(default=0, ge=0, le=10**12)

    @property
    def change(self) -> bool:
        return self.test in ("fell", "rose")

    @model_validator(mode="after")
    def _makes_sense(self) -> Self:
        if not self.change:
            self.unit, self.against = "number", "before"
        elif self.metric == "position" and self.unit == "percent":
            raise ValueError("A position moves by places, not by a percentage.")
        elif self.test == "fell" and self.unit == "percent" and self.amount > 100:
            raise ValueError("Nothing can fall by more than 100%.")
        return self


@dataclass(frozen=True)
class Day:
    """The figure for the days up to and including this one."""

    day: date
    # None when there is no such figure, as no position without impressions.
    now: float | None
    before: float | None
    # Whether the rule holds. None when some of the days it needs aren't known.
    holds: bool | None


@dataclass(frozen=True)
class Judged:
    # Oldest first, the newest day last.
    days: list[Day]
    # The figure of each day alone, None where it isn't known or there is none.
    alone: dict[date, float | None]
    impressions: int


# --- in words -----------------------------------------------------------------------------


def _number(value: float) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def sentence(rule: Rule) -> str:
    """What it says, such as “Clicks fell by at least 25% in 7 days”."""
    amount, place = _number(rule.amount), rule.metric == "position"
    if rule.change:
        verb = {"fell": "got worse", "rose": "got better"} if place else {"fell": "fell", "rose": "rose"}
        if rule.unit == "percent":
            by = f"{amount}%"
        elif place:
            by = f"{amount} place" if rule.amount == 1 else f"{amount} places"
        elif rule.metric == "ctr":
            by = f"{amount} point" if rule.amount == 1 else f"{amount} points"
        else:
            by = amount
        said = f"{TITLES[rule.metric]} {verb[rule.test]} by at least {by}"
    else:
        words = (
            {"under": "better than", "over": "worse than"} if place else {"under": "under", "over": "over"}
        )
        said = f"{TITLES[rule.metric]} {words[rule.test]} {amount}{'%' if rule.metric == 'ctr' else ''}"
    said += " in 1 day" if rule.days == 1 else f" in {rule.days} days"
    if rule.against == "last_year":
        said += ", against a year before"
    return "; ".join([said, *map(_filter_said, rule.filters)])


def _filter_said(f: FilterIn) -> str:
    name = {"page": "page", "query": "search", "country": "country", "device": "device"}[f.on]
    value = two_letters(f.value) if f.on == "country" else f.value
    return f"{name} {_WORDS[f.operator]} {value}"


# --- working it out -----------------------------------------------------------------------


def _before(rule: Rule) -> int:
    """How many days back the days it is compared with are."""
    if not rule.change:
        return 0
    if rule.against == "last_year":
        return YEAR.days
    # A day against the same weekday, or every Saturday would be a fall.
    return max(rule.days, checks.WEEK)


def _filters(rule: Rule) -> list[Filter]:
    return [Filter(f.on, f.operator, [f.value]) for f in rule.filters]


def judge(look: Look, rule: Rule) -> Judged:
    """How the rule stood on each of the last 90 days."""
    last = look.day
    first = last - (DAYS_BACK - 1 + rule.days - 1 + _before(rule)) * DAY
    # The chart of an open alert goes a day further back than the rule does.
    period = (min(first, last - (checks.CHART_DAYS - 1) * DAY), last)
    question = Question(start=period[0], end=last, by=["day"], filters=_filters(rule))
    rows = query.rows_of(look.workspace, look.site.id, question).filter(day__range=period)
    by_day = {row.pop("day"): row for row in query.summed(rows, [period], "day")}
    unknown = checks._unknown(look, period, ["day", *sorted({f.on for f in rule.filters})])

    def total(end: date, days: int) -> dict | None:
        """None when some of the days aren't known."""
        within = days_in([checks._span(end, days)])
        if within & unknown:
            return None
        there = [by_day[d] for d in within if d in by_day]
        summed = {
            name: sum(row[name] or 0 for row in there)
            for name in ("clicks_0", "impressions_0", "placed_0", "weighted_0")
        }
        return query.each(summed, [period])[0]

    def value(found: dict | None) -> float | None:
        if found is None or found[rule.metric] is None:
            return None
        return round(found[rule.metric] * 100, 2) if rule.metric == "ctr" else found[rule.metric]

    days = []
    for n in reversed(range(DAYS_BACK)):
        day = last - n * DAY
        now = total(day, rule.days)
        before = total(day - _before(rule) * DAY, rule.days) if rule.change else None
        if now is None or (rule.change and before is None):
            holds = None
        else:
            shown = max(f["impressions"] for f in (now, before) if f)
            holds = shown >= rule.least and _holds(rule, value(now), value(before))
        days.append(Day(day, value(now), value(before), holds))
    chart = sorted(days_in([checks._span(last, checks.CHART_DAYS)]))
    return Judged(
        days,
        {d: value(total(d, 1)) for d in chart},
        sum(row["impressions_0"] for row in by_day.values()),
    )


def _holds(rule: Rule, now: float | None, before: float | None) -> bool:
    """A figure there isn't, such as a position without impressions, meets no rule."""
    if now is None:
        return False
    if rule.test == "under":
        return now < rule.amount
    if rule.test == "over":
        return now > rule.amount
    if before is None:
        return False
    moved = round(before - now if rule.test == "fell" else now - before, 6)
    if rule.metric == "position":
        moved = -moved
    if rule.unit == "percent":
        # Rounded, or 89 from 250 isn't quite the 64.4% it is.
        return before > 0 and round(moved * 100 - before * rule.amount, 6) >= 0
    return moved >= rule.amount


@dataclass(frozen=True)
class Time:
    """One alert there would have been: its first day and the last it held on."""

    first: date
    last: date


def times(days: list[Day]) -> list[Time]:
    """The alerts there would have been. As a run does it, one that comes back within 7 days is the same
    one, and a day nothing can be said about changes nothing."""
    found: list[Time] = []
    over: date | None = None
    for day in days:
        if day.holds:
            if found and (over is None or day.day - over < runs.SAME):
                found[-1] = Time(found[-1].first, day.day)
            else:
                found.append(Time(day.day, day.day))
            over = None
        elif day.holds is False and over is None:
            over = day.day
    return found


def look_at(workspace: Workspace, site: Site) -> Look:
    """What a run would be given now, to try a rule before it is saved."""
    day = upkeep.newest_day(workspace, site.id)
    if day is None:
        raise CannotSay("There are no figures from Search Console yet.")
    return Look(workspace, site, day, Nothing())


# --- the check ----------------------------------------------------------------------------


class Nothing(Schema):
    """Each has its own rule, so the check itself has nothing to set."""


def subject(own: OwnAlert) -> str:
    """Another rule is another problem, so changing it starts afresh, whatever was done with the old one."""
    return f"{own.id}.{own.version}"


def run(look: Look) -> list[Found]:
    found, why = [], []
    rows = OwnAlert.objects.in_workspace(look.workspace).filter(site=look.site, on=True)
    each = list(rows.order_by("created", "id"))
    for own in each:
        look.alive()
        try:
            rule = Rule(**own.rule)
            # Each has its own time, so a slow one can't take the others' away.
            with query.answering(checks.TOO_MUCH, checks.SECONDS):
                if (said := _found(look, own, rule)) is not None:
                    found.append(said)
        except (query.Refused, CannotSay) as e:
            why.append(str(e))
            look.unsure.add(subject(own))
        except ValidationError:
            why.append(runs.BAD_LIMITS)
            look.unsure.add(subject(own))
    if why and len(look.unsure) == len(each) and look.unsure >= set(look.going):
        # Nothing at all can be said, so say why.
        raise CannotSay(why[0])
    return found


NOT_IN = "Some of the days it needs aren’t in yet, or never came in."


def _found(look: Look, own: OwnAlert, rule: Rule) -> Found | None:
    judged = judge(look, rule)
    today = judged.days[-1]
    if today.holds is None:
        raise CannotSay(NOT_IN)
    if not today.holds:
        return None
    began = None
    for day in reversed(judged.days):
        if not day.holds:
            break
        began = day.day
    if began == judged.days[0].day:
        # It may have begun before that.
        began = None
    now = checks._span(look.day, rule.days)
    before = checks._span(look.day, rule.days, _before(rule)) if rule.change else None
    said = sentence(rule)
    what = f"{TITLES[rule.metric]} in the {_days(rule.days)} to {checks._said(now[1])}"
    if before is not None:
        what += f", against the {_days(rule.days)} to {checks._said(before[1])}"
    unit = UNITS[rule.metric]
    return Found(
        subject=subject(own),
        title=own.name or said,
        severity=registry.Severity(own.severity),
        what=f"{what}.",
        figures=[Figure(TITLES[rule.metric], today.now, today.before, unit, BETTER[rule.metric])],
        items=_behind(look, rule, now, before),
        series=[registry.Point(d, v) for d, v in sorted(judged.alone.items())],
        series_name=TITLES[rule.metric],
        series_unit=unit,
        notes=[f"The rule: {said}.", *notes(rule)],
        began=began,
    )


def _days(number: int) -> str:
    return "day" if number == 1 else f"{number} days"


def notes(rule: Rule) -> list[str]:
    """What the figures leave out."""
    said = []
    if any(f.on == "query" for f in rule.filters):
        said.append("Google leaves out rare searches, so figures for searches are lower than the site’s own.")
    if rule.metric in ("ctr", "position"):
        said.append(f"Days without impressions have no {'CTR' if rule.metric == 'ctr' else 'position'}.")
    return said


def _behind(look: Look, rule: Rule, now: Period, before: Period | None) -> list[Item]:
    """The pages that moved the most, or for a limit those shown the most. None when Google doesn't split
    these figures by page, or not for all of the days."""
    dimensions = ["page", *sorted({f.on for f in rule.filters} - {"page"})]
    if any(checks._unknown(look, p, dimensions) for p in (now, before) if p):
        return []
    adds = rule.metric in ("clicks", "impressions")
    sort = f"{rule.metric}_change" if rule.change and adds else "impressions"
    question = Question(
        start=now[0],
        end=now[1],
        compare=before,
        by=["page"],
        filters=_filters(rule),
        sort=sort,
        descending=not (rule.test == "fell" and adds),
        limit=ITEMS,
    )
    try:
        rows = query._final(look.workspace, look.site.id, question)["rows"]
    except query.Refused as e:
        if str(e) == checks.TOO_MUCH:
            raise
        return []
    ids = _ids(look, [row["page"] for row in rows])
    items = []
    for row in rows:
        change = (row["change"] or {}).get(rule.metric)
        if rule.change and adds and (not change or (change > 0) != (rule.test == "rose")):
            continue
        a, b = (_shown(rule, found) for found in (row, row["previous"]))
        figure = Figure(TITLES[rule.metric], a, b, UNITS[rule.metric], BETTER[rule.metric])
        items.append(Item(What.PAGE, row["page"], [figure], page=ids.get(row["page"])))
    return items


def _shown(rule: Rule, found: dict | None) -> float | None:
    if not found or found[rule.metric] is None:
        return None
    return round(found[rule.metric] * 100, 2) if rule.metric == "ctr" else found[rule.metric]


def _ids(look: Look, addresses: Iterable[str]) -> dict[str, UUID]:
    keys = {}
    for address in addresses:
        try:
            keys[address] = page_key(address)[0]
        except ValueError:
            continue
    own = checks._pages(look)
    urls = PageUrl.objects.in_workspace(look.workspace).filter(key__in=set(keys.values()))
    pages = {key: page for key, page in urls.values_list("key", "page_id") if page in own}
    return {address: pages[key] for address, key in keys.items() if key in pages}


# --- keeping them -------------------------------------------------------------------------


def save(
    workspace: Workspace, site_id: UUID, own_id: UUID | None, name: str, severity: str, on: bool, rule: Rule
) -> OwnAlert:
    """Add one, or change it. Call it in a transaction that holds the workspace. Locks: the site, then it,
    then the check's row."""
    if not runs.hold_site(workspace.id, site_id):
        raise Gone
    kept = rule.model_dump(mode="json")
    if own_id is None:
        own = OwnAlert(workspace=workspace, site_id=site_id, rule=kept)
    else:
        own = _held(workspace, site_id, own_id)
        if own.rule != kept:
            own.rule, own.version = kept, own.version + 1
    own.name, own.severity, own.on = name.strip(), severity, on
    own.save()
    runs.anew(workspace, site_id, NAME)
    _end(workspace, site_id, own.id, but=subject(own) if on else "")
    return own


def remove(workspace: Workspace, site_id: UUID, own_id: UUID) -> None:
    if not runs.hold_site(workspace.id, site_id):
        raise Gone
    _held(workspace, site_id, own_id).delete()
    runs.anew(workspace, site_id, NAME)
    _end(workspace, site_id, own_id)


def _end(workspace: Workspace, site_id: UUID, own_id: UUID, but: str = "") -> None:
    """End its alerts for a rule that is no more. Not left to the next run, which may have
    nothing to say, or would tell people the problem is over. The caller holds the check's row."""
    here = runs.live(workspace, site_id, NAME).filter(subject__startswith=f"{own_id}.").exclude(subject=but)
    for alert in here.select_for_update().order_by("id"):
        runs.end(alert, timezone.now())
        alert.save()


def _held(workspace: Workspace, site_id: UUID, own_id: UUID) -> OwnAlert:
    rows = OwnAlert.objects.in_workspace(workspace).filter(site_id=site_id, id=own_id)
    own = rows.select_for_update().first()
    if own is None:
        raise Gone
    return own


def register() -> None:
    registry.register(
        NAME,
        "Your own alerts",
        Nothing,
        run,
        source=SOURCE,
        about="Someone set this alert up for the site.",
        listed=False,
    )
