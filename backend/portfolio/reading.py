"""All sites, from the days counted ahead (`counting.py`). See docs/decisions/0220."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from uuid import UUID

from django.db.models import Count, DateField, F, Func, IntegerField, Q, Sum, Value

from googledata import query, sitepages, upkeep
from googledata.figures import SETTLED
from googledata.models import Property, SiteProperty
from googledata.properties import BUSY, GOOGLE_ZONE, narrowness
from googledata.sitepages import Period

from . import counting
from .models import CountedDay, SiteCount

SUMS = counting.SUMS


@dataclass
class Row:
    """How a site did, and what is known of it."""

    id: UUID
    # As `sitepages.Standing` says it, or `counting` while its days are still to be added up.
    state: str
    importing: bool = False
    days_done: int = 0
    days_total: int = 0
    problem: str = ""
    first: date | None = None
    last: date | None = None
    # The last day known of: with figures, or asked for once Google had made it final and found quiet.
    reach: date | None = None
    # As `query.answers` gives them. No `before` when the two can't be compared fairly, and why.
    now: dict | None = None
    before: dict | None = None
    unfair: str = ""
    # Whether it can be too low.
    partial: bool = False
    # The property whose own figures these are, or None when they are added up from pages.
    counted: UUID | None = None
    # What `now` and `before` were worked out from, to be added to other sites'.
    sums: dict = field(default_factory=dict)
    points: list[Point] = field(default_factory=list)


@dataclass
class Point:
    """A day, or a week, by its place in each period. The sums as `query.answers` reads them, or None
    when none of it is known."""

    now: dict | None
    before: dict | None
    # How many of its days are known.
    days: int = 0


@dataclass
class Answer:
    dates: sitepages.Dates | None
    # How many days each point is.
    step: int
    rows: list[Row]
    # Whether some sites' days are still being added up.
    counting: bool


def ends(lasts: list[date]) -> date:
    """The day the screen ends on: the newest that at least half of the sites reach, leaving out those
    long behind. Google is a day or two later with some properties than with others, and one that is
    early shouldn't make the rest look short."""
    newest = max(lasts)
    near = sorted((day for day in lasts if newest - day <= upkeep.LATE), reverse=True)
    return near[(len(near) - 1) // 2]


def answer(workspace, span: str, compare: str, only: set[UUID] | None = None) -> Answer:
    """How each site did, or each of `only`, whose own days then decide the dates."""
    rows, waits = _standing(workspace, only)
    ready = [row for row in rows.values() if row.last and row.state == "ready"]
    if not ready:
        return Answer(None, 1, list(rows.values()), waits)
    first, last = min(row.first for row in ready if row.first), ends([row.last for row in ready if row.last])
    dates = sitepages.dates(min(first, last), last, span, compare)
    step = _step(dates.periods[0])
    _fill(workspace, {row.id: row for row in ready}, dates.periods, step)
    return Answer(dates, step, list(rows.values()), waits)


def _standing(workspace, only: set[UUID] | None) -> tuple[dict[UUID, Row], bool]:
    """Every site with a property, before its figures, and whether any is still to be counted."""
    links = list(SiteProperty.objects.in_workspace(workspace).values_list("site_id", "property_id"))
    links = [link for link in links if only is None or link[0] in only]
    own = {p.id: p for p in Property.objects.in_workspace(workspace).filter(id__in={p for _s, p in links})}
    said = upkeep.warnings(workspace, list(own.values()))
    shapes = counting.shapes(workspace)
    counts = {c.site_id: c for c in SiteCount.objects.in_workspace(workspace)}
    of: dict[UUID, list[Property]] = defaultdict(list)
    for site_id, property_id in links:
        of[site_id].append(own[property_id])
    rows, late = {}, set(counting.waiting(workspace))
    for site_id, held in of.items():
        held.sort(key=lambda p: narrowness(p.site_url), reverse=True)
        busy = [p for p in held if p.status in BUSY]
        count = counts.get(site_id)
        current = count is not None and count.shape == shapes[site_id]
        done = current and count is not None and count.last is not None
        # Days that are in and not added up yet are neither missing nor zero.
        unread = (not current or (not done and site_id in late)) and any(
            p.imported_at or p.stage for p in held
        )
        # One never imported leaves nothing known past the last day with figures.
        asked = [p.imported_at.astimezone(GOOGLE_ZONE).date() for p in held if p.imported_at]
        last = count.last if done and count else None
        reach = min(asked) - timedelta(days=SETTLED) if len(asked) == len(held) else None
        rows[site_id] = Row(
            site_id,
            "ready" if done else "counting" if unread else "importing" if busy else "waiting",
            importing=any(p.stage != "rest" for p in busy),
            days_done=sum(p.days_done for p in busy),
            days_total=sum(p.days_total for p in busy),
            problem=next((said[p.id] for p in held if p.id in said), ""),
            first=count.first if done and count else None,
            last=last,
            reach=max(last, reach) if last and reach else last,
        )
    return rows, bool(late & set(of))


# --- the figures --------------------------------------------------------------------------


def _step(period: Period) -> int:
    """Drawn by the week when there are too many days, as on a site's own screens."""
    return 1 if (period[1] - period[0]).days < sitepages.POINTS_MAX else 7


def _in(period: Period) -> Q:
    return Q(day__gte=period[0], day__lte=period[1])


def standing(workspace, only: set[UUID] | None = None) -> list[Row]:
    """Every site with a property, or each of `only`, without its figures."""
    return list(_standing(workspace, only)[0].values())


def over(workspace, rows: list[Row], periods: list[Period]) -> dict[UUID, Row]:
    """Those sites over these dates, with nothing to draw. The rows given are left as they are."""
    found = {row.id: replace(row) for row in rows}
    _sum(workspace, found, periods)
    return found


def drawn(workspace, rows: list[Row], period: Period) -> tuple[dict[UUID, list[Point]], int]:
    """The points of each over one stretch of days, and how many days each is. None for a site with
    nothing known then."""
    found, step = {row.id: replace(row, points=[]) for row in rows}, _step(period)
    _fill(workspace, found, [period], step)
    return {site_id: row.points for site_id, row in found.items()}, step


def _fill(workspace, rows: dict[UUID, Row], periods: list[Period], step: int) -> None:
    _sum(workspace, rows, periods)
    _draw(
        CountedDay.objects.in_workspace(workspace).filter(site__in=list(rows)).order_by(), rows, periods, step
    )


def _sum(workspace, rows: dict[UUID, Row], periods: list[Period]) -> None:
    days = CountedDay.objects.in_workspace(workspace).filter(site__in=list(rows)).order_by()
    within = Q()
    for period in periods:
        within |= _in(period)
    sums = {f"{name}_{n}": Sum(name, filter=_in(period)) for n, period in enumerate(periods) for name in SUMS}
    told = {
        f"unknown_{n}": Count("id", filter=_in(period) & Q(known=False)) for n, period in enumerate(periods)
    }
    found: dict[UUID, dict[UUID | None, dict]] = defaultdict(dict)
    for row in (
        days.filter(within)
        .values("site_id", "property_id")
        .annotate(
            **sums,
            **told,
            of=Count("id", filter=Q(held=True)),
            unfit=Count("id", filter=Q(fits=False)),
            some=Count("id", filter=_in(periods[0]) & Q(known=True)),
            short=Count("id", filter=_in(periods[0]) & (Q(known=False) | Q(whole=False))),
        )
    ):
        found[row["site_id"]][row["property_id"]] = row
    names = dict(
        Property.objects.in_workspace(workspace)
        .filter(id__in={p for each in found.values() for p in each if p})
        .values_list("id", "site_url")
    )
    for site_id, row in rows.items():
        if site_id not in found:
            row.unfair = "none"
            continue
        # A property's own figures when they are the site's on every one of these days, as
        # `figures.kind_figures` has it, or else added up from pages.
        own = sorted((p for p in found[site_id] if p), key=lambda p: narrowness(names[p]), reverse=True)
        fit = (p for p in own if found[site_id][p]["of"] and not found[site_id][p]["unfit"])
        row.counted = next(fit, None)
        said = found[site_id][row.counted]
        _judge(row, said, periods)


def _judge(row: Row, said: dict, periods: list[Period]) -> None:
    """Its totals, and whether the change between them means anything: only with every day of both
    known. Half a month beside a whole one would lead the list for nothing."""
    assert row.first and row.last and row.reach
    all_ = query.answers(said, periods)
    before = all_.pop("previous")
    start, end = periods[0]
    row.partial = bool(said["short"]) or row.first > start or row.reach < end
    # Days after its last are quiet ones, up to the last asked for.
    quiet = row.last < end and row.reach >= max(start, row.last + timedelta(days=1))
    if row.first > end or not (said["some"] or quiet):
        row.unfair = "none"
        return
    row.now = {m: all_[m] for m in query.METRICS}
    row.sums = said
    if before is None:
        return
    if row.reach < max(last for _first, last in periods):
        row.unfair = "stopped"
    elif row.first > min(period[0] for period in periods):
        row.unfair = "started"
    elif any(said[f"unknown_{n}"] for n in range(len(periods))):
        row.unfair = "gaps"
    else:
        row.before = before


class _Place(Func):
    """How many points back from the end of a period a day is."""

    template = "((%(expressions)s) / %(step)s)"
    arg_joiner = " - "
    output_field = IntegerField()


def _draw(days, rows: dict[UUID, Row], periods: list[Period], step: int) -> None:
    count = ((periods[0][1] - periods[0][0]).days + step) // step
    kept: list[dict[tuple[UUID, int], dict]] = []
    for first, last in periods:
        # The end of the first period and of what it is compared with needn't be as far from the start.
        end = last if not kept else first + (periods[0][1] - periods[0][0])
        place = _Place(Value(end, DateField()), F("day"), step=step)
        found = (
            days.filter(day__gte=first, day__lte=min(last, end))
            .annotate(place=place)
            .values("site_id", "property_id", "place")
            .annotate(**{f"{name}_0": Sum(name) for name in SUMS}, some=Count("id", filter=Q(known=True)))
        )
        kept.append(
            {
                (row["site_id"], row["place"]): row
                for row in found
                if row["property_id"] == rows[row["site_id"]].counted and row["some"]
            }
        )

    for site_id, row in rows.items():
        if row.now is None:
            continue
        for n in reversed(range(count)):
            sums = [each.get((site_id, n)) for each in kept]
            known = sums[0]["some"] if sums[0] else 0
            if row.last and row.reach:
                # Google lists no day with nothing on it, so those it was asked about since were quiet.
                end = periods[0][1] - timedelta(days=n * step)
                start = max(periods[0][0], end - timedelta(days=step - 1), row.last + timedelta(days=1))
                quiet = max(0, (min(end, row.reach) - start).days + 1)
                known += quiet
                sums[0] = sums[0] or ({} if quiet else None)
            row.points.append(Point(sums[0], sums[1] if len(sums) > 1 else None, known))
