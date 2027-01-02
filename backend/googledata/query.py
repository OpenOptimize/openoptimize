"""Questions about a site's Search Console figures, asked freely: for the public API, and through
it for AI agents. See docs/decisions/0094.

`figures.py` still decides what counts, so nothing is counted twice and the app says the same. This
picks which of the stored splits can answer, and says with every answer what it leaves out.
"""

from __future__ import annotations

import time
from collections.abc import Iterator, Sequence, Set
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.db import DataError, OperationalError, connection, transaction
from django.db.models import (
    BigIntegerField,
    BooleanField,
    Case,
    Count,
    F,
    FloatField,
    Func,
    IntegerField,
    Max,
    Q,
    QuerySet,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Cast, Coalesce, NullIf, TruncMonth, TruncWeek
from psycopg.pq import TransactionStatus

from . import figures, kinds
from .figures import Counted, SiteFigures
from .models import Kind, Source
from .properties import GOOGLE_ZONE, of_site

SHOWN_DAYS = 28
# The same days of the week a year before.
YEAR = timedelta(days=364)
SECONDS = 25
TOO_LONG = "That took too long. Ask for fewer days, fewer splits, or a filter on page or query."

TIMES = ("day", "week", "month", "hour")
METRICS = ("clicks", "impressions", "ctr", "position")
CHANGES = ("clicks_change", "impressions_change", "position_change")
# What each can be grouped by, as the rows have it.
_FIELDS: dict[str, Any] = {
    "day": F("day"),
    "week": TruncWeek("day"),
    "month": TruncMonth("day"),
    "hour": F("hour"),
    "page": F("address__address"),
    "query": F("query__query"),
    "country": F("country"),
    "device": F("device"),
    "appearance": F("appearance"),
    "brand": F("brand"),
}
FILTERED = {
    "page": "address__address",
    "query": "query__query",
    "country": "country",
    "device": "device",
    "appearance": "appearance",
    "brand": "brand",
}
_LOOKUPS = {"equals": "exact", "contains": "icontains", "starts_with": "istartswith", "matches": "iregex"}
# Coarsest first: Google gives the most of those, so the first that can answer is the best.
_OWN = (
    Kind.TOTAL,
    Kind.PROPERTY,
    Kind.OWN_QUERY,
    Kind.OWN_QUERY_DEVICE,
    Kind.OWN_QUERY_SPLIT,
    Kind.APPEARANCE_TOTAL,
    Kind.BRAND,
    Kind.BRAND_QUERY,
    Kind.HOUR,
)
_PAGED = (
    Kind.PAGE_TOTAL,
    Kind.PAGE,
    Kind.QUERY,
    Kind.QUERY_DEVICE,
    Kind.QUERY_SPLIT,
    Kind.APPEARANCE,
    Kind.APPEARANCE_SPLIT,
    Kind.APPEARANCE_QUERY,
    Kind.BRAND_PAGE,
    Kind.HOUR_PAGE,
)
# A split by one of these is only for a question that names it. Appearances can't be added up, and
# the others leave out what Google couldn't put on either side.
_ONLY_IF_NAMED = {"appearance", "brand", "hour"}


class Refused(Exception):
    """The question can't be answered. The message says why, and what can be asked."""


class NotWhole(Refused):
    """Only a whole property has it, and no property of the site has every one of these days."""


class NotGiven(Refused):
    """There is such a split, and Google wouldn't give it when asked."""


@dataclass(frozen=True)
class Filter:
    dimension: str
    operator: str
    # Any one of them. For an operator that starts with `not_`, none of them.
    values: list[str]
    # Addresses it is also true of, where the text alone can't tell. With these it can have no text.
    also: Sequence[int] | None = None
    # And those it isn't true of, whatever their text.
    never: Sequence[int] = ()


@dataclass(frozen=True)
class Limit:
    metric: str
    at_least: float | None = None
    at_most: float | None = None
    # Up to and not including it.
    below: float | None = None


@dataclass(frozen=True)
class Narrow:
    """Conditions joined by and or or, worked out elsewhere (docs/decisions/0160), beside the plain
    `filters` and `limits`."""

    # What the rows have to be split by to be judged, and which of them are counted.
    needs: frozenset[str] = frozenset()
    rows: Q = field(default_factory=Q)
    # Which rows of the answer are given, by `at_` figures and what they are grouped by.
    shown: Q = field(default_factory=Q)
    metrics: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Reach:
    """What there is anything to say of. What isn't known is never 0, nor a change."""

    # The dates, then those they are compared with.
    known: list[bool]
    # The same by property, when some of the site's properties are known and others aren't. A row
    # that only the others have isn't known either.
    known_by: list[set[UUID]] | None = None

    @property
    def fair(self) -> bool:
        return all(self.known[1:])


@dataclass(frozen=True)
class Question:
    source: Source = Source.WEB
    start: date | None = None
    end: date | None = None
    # `previous`, `last_year`, or two days.
    compare: str | tuple[date, date] | None = None
    by: list[str] = field(default_factory=list)
    filters: list[Filter] = field(default_factory=list)
    limits: list[Limit] = field(default_factory=list)
    narrow: Narrow = field(default_factory=Narrow)
    sort: str = ""
    # Left out, most first, or oldest first by day.
    descending: bool | None = None
    limit: int = 100
    offset: int = 0
    # One of the site's properties, whole, instead of the site.
    property_id: UUID | None = None
    # The days Google hasn't finished with, instead of the final ones.
    newest: bool = False


def _dimensions(kind: Kind) -> set[str]:
    if kind == Kind.TOTAL:
        return set()
    return {"brand" if d == "brandedClassification" else d for d in kinds.TABLES[kind][1]}


def given(source: Source, kind: Kind) -> bool:
    """Whether it is imported for the source. Web's pages and searches have tables of their own."""
    if kind == Kind.TOTAL or (source == Source.WEB and kind in (Kind.PAGE_TOTAL, Kind.QUERY)):
        return True
    return kind in kinds.SOURCES[source].kinds


def split(source: Source, kind: Kind) -> set[str]:
    return {d for d in _dimensions(kind) if d != "device" or kinds.SOURCES[source].devices}


def by_page(kind: Kind) -> bool:
    return kind in _PAGED


def _pick(
    source: Source, needed: set[str], choices: tuple[Kind, ...], refused: Set[Kind] = frozenset()
) -> Kind | None:
    for kind in choices:
        has = split(source, kind) if given(source, kind) and kind not in refused else None
        if has is not None and needed <= has and has & _ONLY_IF_NAMED <= needed:
            return kind
    return None


def ask(workspace, site_id, q: Question) -> dict:
    """The answer, from one moment's figures even while an import is writing."""
    with answering():
        return _newest(workspace, site_id, q) if q.newest else _final(workspace, site_id, q)


@contextmanager
def answering(too_long: str = TOO_LONG, seconds: float | None = None) -> Iterator[None]:
    """One moment's view for all an answer needs, and no more than so many seconds to give it in,
    `SECONDS` unless told."""
    try:
        with _limited(too_long, SECONDS if seconds is None else seconds):
            yield
    except OperationalError as e:
        if getattr(e.__cause__, "sqlstate", "") != "57014":
            raise
        raise Refused(too_long) from None
    except DataError as e:
        raise _unreadable(e) from None


def _unreadable(e: DataError) -> Exception:
    if getattr(e.__cause__, "sqlstate", "") != "2201B":
        return e
    return Refused("That pattern isn't a regular expression Postgres can read.")


@contextmanager
def one_of_many() -> Iterator[None]:
    """Inside `answering`, for one of many answers that a pattern can spoil without spoiling the rest."""
    try:
        with transaction.atomic():
            yield
    except DataError as e:
        raise _unreadable(e) from None


@contextmanager
def _limited(too_long: str, seconds: float) -> Iterator[None]:
    outer = connection.in_atomic_block
    with transaction.atomic():
        with connection.cursor() as cursor:
            if not outer:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        until = time.monotonic() + seconds

        def within(execute, sql, params, many, context):
            # After one fails, Postgres takes nothing but the way back out, and that must get through.
            if context["connection"].connection.info.transaction_status == TransactionStatus.INERROR:
                return execute(sql, params, many, context)
            # Postgres counts each statement anew, and an answer takes many.
            left = int((until - time.monotonic()) * 1000)
            if left <= 0:
                raise Refused(too_long)
            with context["connection"].connection.cursor() as cursor:
                cursor.execute(f"SET LOCAL statement_timeout = {left}")
            return execute(sql, params, many, context)

        with connection.execute_wrapper(within):
            yield
        if outer:
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL statement_timeout = DEFAULT")


# --- what is asked ------------------------------------------------------------------------


def _checked(q: Question) -> set[str]:
    """What the figures have to be split by to answer."""
    if len(set(q.by)) != len(q.by):
        raise Refused("Name each dimension once.")
    if len([d for d in q.by if d in TIMES]) > 1:
        raise Refused("Group by one of day, week, month and hour.")
    needed = {d for d in q.by if d not in ("day", "week", "month")} | {f.dimension for f in q.filters}
    needed |= q.narrow.needs
    for f in q.filters:
        if (not f.values and f.also is None) or not all(_clean(v) for v in f.values):
            raise Refused(f"The filter on {f.dimension} has no value.")
    if "appearance" in needed and "appearance" not in q.by:
        one = [f for f in q.filters if f.dimension == "appearance" and f.operator == "equals"]
        if not any(len(f.values) == 1 for f in one):
            raise Refused(
                "One result can have several appearances, so they can't be added up. Group by appearance, "
                "or filter to exactly one."
            )
    if not q.by and (q.limits or q.narrow.shown):
        raise Refused("Limits are for rows, so name a dimension to group by.")
    if q.sort in CHANGES and not q.compare:
        raise Refused(f"Compare with another period to sort by {q.sort}.")
    if any(m in CHANGES for m in _limited_by(q)) and not q.compare:
        raise Refused("Compare with another period to limit rows by a change.")
    if q.sort and q.sort not in (*METRICS, *CHANGES, *q.by):
        raise Refused(f"Sort by a metric, or by something grouped by. {q.sort} is neither.")
    if q.compare and any(d in TIMES for d in q.by):
        raise Refused("Leave out day, week, month and hour to compare two periods, or ask for each apart.")
    return needed


def _limited_by(q: Question) -> set[str]:
    return {limit.metric for limit in q.limits} | q.narrow.metrics


def _periods(q: Question, days: set[date]) -> list[tuple[date, date]]:
    end = q.end or max(max(days), q.start or date.min)
    start = q.start or end - timedelta(days=SHOWN_DAYS - 1)
    if start > end:
        raise Refused("The first day is after the last.")
    if not q.compare:
        return [(start, end)]
    if q.compare == "previous":
        length = end - start + timedelta(days=1)
        return [(start, end), (start - length, end - length)]
    if q.compare == "last_year":
        return [(start, end), (start - YEAR, end - YEAR)]
    if isinstance(q.compare, str) or q.compare[0] > q.compare[1]:
        raise Refused("The first day compared with is after the last.")
    return [(start, end), q.compare]


def _clean(value: str) -> str:
    """As an import stores it: Postgres can't hold the rest."""
    return value.replace("\x00", "").encode("utf-8", "replace").decode()


class _AnyOf(Func):
    """In a list sent as one value, as it can be too long to write out."""

    template = "(%(expressions)s))"
    arg_joiner = " = ANY("
    output_field = BooleanField()


def _one_of(addresses: Sequence[int]) -> Q:
    return Q(_AnyOf(F("address_id"), Value(list(addresses), ArrayField(BigIntegerField()))))


def _where(q: Question) -> Q:
    """The filters, all of which a row has to pass."""
    all_ = q.narrow.rows
    for f in q.filters:
        at, negative = FILTERED[f.dimension], f.operator.startswith("not_")
        lookup = _LOOKUPS[f.operator.removeprefix("not_")]
        # As they are stored. Appearances are Google's own names, in capitals.
        plain = f.dimension in ("country", "device", "brand") and lookup == "exact"
        any_ = Q()
        for value in f.values:
            value = _clean(value)
            any_ |= Q((f"{at}__{lookup}", value.lower() if plain else value))
        # With no text there is nothing for them to be taken from.
        if f.never and f.values:
            any_ &= ~_one_of(f.never)
        if f.also or not f.values:
            any_ |= _one_of(f.also or ())
        all_ &= ~any_ if negative else any_
    return all_


# --- final figures ------------------------------------------------------------------------


@dataclass(frozen=True)
class _Known:
    """What an answer adds up, and what is known of its days."""

    needed: set[str]
    properties: list
    used: list
    periods: list[tuple[date, date]]
    found: SiteFigures
    kind: Kind
    days: dict[UUID, set[date]]
    listed: set[date]
    held: set[date]
    missing: set[date]
    unknown: set[date]
    unasked: set[date]
    cut: set[date]
    absent: list
    lacking: bool

    @property
    def gone(self) -> set[date]:
        return {day for a in self.absent for day in a.gone}


def unknown_days(workspace, site_id, q: Question) -> tuple[set[date], Counted]:
    """The days of an answer that aren't held whole, without adding anything up, and what it counts by. A
    day Google was asked about and listed nothing for was a quiet one, and isn't among them."""
    known = _known(workspace, site_id, q)
    return known.missing | known.unknown | known.gone | known.unasked, known.found.counted


def _known(workspace, site_id, q: Question) -> _Known:
    needed = _checked(q)
    properties = of_site(workspace, site_id)
    if not properties:
        raise Refused("This site has no Search Console property. Choose one in Settings, Sites.")
    if q.property_id is not None:
        properties = [p for p in properties if p.id == q.property_id]
        if not properties:
            raise Refused("The site doesn't use that property.")
    days = figures.days_of(workspace, properties, q.source)
    listed = set().union(*days.values())
    if not listed:
        raise Refused(f"There is no data for {q.source.label} yet.")
    periods = _periods(q, listed)
    found, kind = _rows(workspace, site_id, q, needed, periods)
    used = [p for p in properties if found.property_id in (None, p.id)]
    asked = {day for day in listed if any(first <= day <= last for first, last in periods)}
    cover = figures.coverage(workspace, used, q.source, kind, periods)
    missing, cut = set(cover.missing), set(cover.cut)
    absent = figures.absent(workspace, site_id, properties, q.source, days, periods)
    lacking = any(a.gone for a in absent)
    if found.property_id is not None:
        own = days[found.property_id]
        totals = figures.coverage(workspace, used, q.source, Kind.TOTAL, periods)
        lacking = lacking or bool(totals.missing)
        if kind in (*kinds.HOURS, *kinds.BRAND):
            # Only the days it could have were looked at to choose it. For the other kinds, the site had
            # nothing on a day it hasn't.
            others = figures.days_with_any(workspace, site_id, properties, q.source, asked - own)
            missing |= others
            lacking = lacking or bool(others)
    # Never imported, so nothing says they were quiet. The total lacks them as much as the rows do.
    unasked = figures.never_asked(workspace, site_id, properties, q.source, days, periods)
    lacking = lacking or bool(unasked)
    unknown = figures.unknown(workspace, used, q.source, kind, cover.held) if kind in kinds.BRAND else set()
    return _Known(
        needed,
        properties,
        used,
        periods,
        found,
        kind,
        days,
        listed,
        cover.held,
        missing,
        unknown,
        unasked,
        cut,
        absent,
        lacking,
    )


def _final(workspace, site_id, q: Question) -> dict:
    known = _known(workspace, site_id, q)
    needed, used, periods, found, kind = known.needed, known.used, known.periods, known.found, known.kind
    listed, missing, cut, lacking = known.listed, known.missing, known.cut, known.lacking
    unknown, unasked, absent, gone = known.unknown, known.unasked, known.absent, known.gone
    rows = found.rows.filter(_where(q))
    total = found
    if needed:
        total = _total(workspace, site_id, q, found, periods)
        if total.counted == Counted.PAGE and kind != Kind.PAGE_TOTAL:
            cut |= figures.coverage(workspace, used, q.source, Kind.PAGE_TOTAL, periods).cut
    short = total.partial or lacking
    # One of the site's properties can lack a day that another has, and then something is known of it.
    held = (known.held - unknown) | _days_of(found.rows, unknown)
    lost = missing | gone | unasked | unknown
    late = figures.unfinished(known.days, periods) - held
    come = [figures.knows(held, lost - held - late, late, period) for period in periods]
    reach = Reach(come)
    if q.by and len(used) > 1 and any(come):
        by = figures.known_by(workspace, used, q.source, kind, known.days, periods)
        if any(len(each) < len(used) for each in by):
            reach = Reach(come, by)
    whole = None
    if not come[0]:
        answer = {"matched": None, "total_rows": 0, "rows": []}
    else:
        answer = _grouped(rows, q, periods, reach)
        if needed:
            whole = {
                "counted": total.counted.value,
                "partial": short,
                **_answers(_sum(total.rows, periods), periods, reach.fair),
            }
    return {
        "source": q.source.value,
        "start": periods[0][0],
        "end": periods[0][1],
        "compared_with": {"start": periods[1][0], "end": periods[1][1]} if len(periods) > 1 else None,
        "final": True,
        "counted": found.counted.value,
        "partial": found.partial or lacking or bool(missing or unknown),
        "days": {
            "held": len(known.held),
            "missing": sorted(missing | unknown | gone),
            "never_imported": sorted(unasked),
            "cut_short": sorted(cut),
            "last_final": max(listed),
            "still_changing": [],
            # Those a property may only have been quiet on, or not be up to yet.
            "unsure": sorted({day for a in absent for day in a.unsure}),
            # Those there is nothing to say of. Another property can have a day one is missing.
            "blank": sorted((lost | late) - held),
            # Whether anything came in for the dates, and for those they are compared with.
            "reach": reach,
            # How many of the days with anything to say of are missing, for each.
            "gaps": [_gap(period, lost, held) for period in periods],
        },
        # The days any of the properties has it for, though another can lack them.
        "known": held,
        "whole": whole,
        **answer,
        "notes": [
            *([] if come[0] else ["Nothing was imported for these dates, so the data is unknown, not 0."]),
            *(
                []
                if reach.fair
                else ["Nothing was imported for the dates compared with, so no change is given."]
            ),
            *_notes(q, found, kind, periods, listed),
            *_short(short, needed, periods, missing, cut, unknown, absent, unasked),
        ],
    }


def _gap(period: tuple[date, date], lost: set[date], held: set[date]) -> float:
    first, last = period
    gone, have = ({day for day in days if first <= day <= last} for days in (lost, held))
    return len(gone) / len(gone | have) if gone else 0.0


def rows_of(workspace, site_id, q: Question) -> QuerySet:
    """The rows an answer to the question adds up, for one that has to be split another way and still
    come to the same."""
    return figures_of(workspace, site_id, q).rows


def figures_of(workspace, site_id, q: Question) -> SiteFigures:
    """Those rows, with how they were counted."""
    needed = _checked(q)
    listed = figures.listed_days(workspace, of_site(workspace, site_id), q.source)
    if not listed:
        raise Refused(f"There is no data for {q.source.label} yet.")
    found, _kind = _rows(workspace, site_id, q, needed, _periods(q, listed))
    return replace(found, rows=found.rows.filter(_where(q)))


def spread(
    workspace, site_id, q: Question, metric: str, edges: list[tuple[float, float]], reach: Reach
) -> list[int]:
    """How many of the answer's rows have a figure from each lower edge up to, and not including, the
    upper one. `reach` is as the answer gives it."""
    with answering():
        rows = rows_of(workspace, site_id, q)
        periods = _periods(q, figures.listed_days(workspace, of_site(workspace, site_id), q.source))
        sorts = _sortable(periods, reach)
        groups = _groups(rows, q, periods, reach).annotate(spread=Cast(sorts[metric], FloatField()))
        counts = {
            f"n_{n}": Count("spread", filter=Q(spread__gte=low, spread__lt=high))
            for n, (low, high) in enumerate(edges)
        }
        found = groups.aggregate(**counts)
    return [found[name] for name in counts]


def _rows(workspace, site_id, q: Question, needed: set[str], periods) -> tuple[SiteFigures, Kind]:
    asked = [p for p in of_site(workspace, site_id) if q.property_id in (None, p.id)]
    refused = figures.refused(workspace, asked, q.source)
    own = None if "page" in needed else _pick(q.source, needed, _OWN, refused)
    if q.property_id is not None:
        if own is None:
            if "page" in needed:
                raise Refused("A property's own data has no pages. Leave the property out to split by page.")
            raise _cant(q.source, needed, refused, _OWN)
        return figures.own_figures(workspace, q.property_id, q.source, own, periods), own
    paged = _pick(q.source, needed, _PAGED, refused)
    if own is None and paged is None:
        raise _cant(q.source, needed, refused, (*_OWN, *_PAGED))
    found = figures.kind_figures(workspace, site_id, q.source, own, paged, periods)
    if found is None:
        raise NotWhole(
            "Google only gives that for a whole property, and none of the site's covers exactly what the "
            "site does. Name one of its properties to ask for that property's own data."
        )
    return found, (own if found.counted == Counted.PROPERTY else paged) or Kind.TOTAL


def _days_of(rows: QuerySet, days: set[date]) -> set[date]:
    return set(rows.filter(day__in=days).values_list("day", flat=True).distinct()) if days else set()


def _cant(source: Source, needed: set[str], refused: set[Kind], choices: tuple[Kind, ...]) -> Refused:
    wanted = ", ".join(sorted(needed))
    why = f"There is no split of {source.label} by {wanted}."
    exists = _pick(source, needed, choices) is not None
    if exists:
        why = f"Google doesn't give {source.label} by {wanted}: it refused when asked. That isn't 0."
    said = (
        f"{why} Its splits are: "
        + "; ".join(
            sorted(
                {
                    ", ".join(sorted(split(source, k)))
                    for k in (*_OWN, *_PAGED)
                    if given(source, k) and k not in refused
                }
                - {""}
            )
        )
        + "."
    )
    return NotGiven(said) if exists else Refused(said)


def _total(workspace, site_id, q: Question, rows: SiteFigures, periods) -> SiteFigures:
    """The total the rows are part of, counted as they are, or the two couldn't be compared."""
    if rows.property_id is not None:
        return figures.own_figures(workspace, rows.property_id, q.source, Kind.TOTAL, periods)
    found = figures.kind_figures(workspace, site_id, q.source, None, Kind.PAGE_TOTAL, periods)
    assert found is not None
    return found


# --- adding up ----------------------------------------------------------------------------


def _measures(periods: list[tuple[date, date]], positions: bool = True) -> dict[str, Any]:
    """The sums for each period. A position is weighted by impressions, as Google does it, and rows
    without one say nothing of it."""
    found: dict[str, Any] = {}
    for n, (first, last) in enumerate(periods):
        within = Q(day__gte=first, day__lte=last)
        placed = within & Q(position__isnull=False)
        found[f"clicks_{n}"] = Coalesce(Sum("clicks", filter=within), 0)
        found[f"impressions_{n}"] = Coalesce(Sum("impressions", filter=within), 0)
        if not positions:
            continue
        found[f"placed_{n}"] = Sum("impressions", filter=placed)
        found[f"weighted_{n}"] = Sum(
            F("position") * F("impressions"), filter=placed, output_field=FloatField()
        )
    return found


def summed(rows: QuerySet, periods, *by: str, positions: bool = True) -> QuerySet:
    """The sums for each period, a row for each of `by`. Rows of the same page can be added up,
    then read with `answers`."""
    return rows.order_by().values(*by).annotate(**_measures(periods, positions))


def answers(row: dict, periods) -> dict:
    return _answers(row, periods)


def each(row: dict, periods) -> list[dict]:
    """The figures of every period, in their order."""
    return [_figures(row, n) for n in range(len(periods))]


def _sum(rows: QuerySet, periods) -> dict:
    return rows.aggregate(**_measures(periods))


def _figures(row: dict, n: int) -> dict:
    clicks, impressions = row[f"clicks_{n}"] or 0, row[f"impressions_{n}"] or 0
    placed = row.get(f"placed_{n}")
    return {
        "clicks": clicks,
        "impressions": impressions,
        "ctr": round(clicks / impressions, 4) if impressions else None,
        "position": round(row[f"weighted_{n}"] / placed, 2) if placed else None,
    }


def _answers(row: dict, periods, fair: bool = True) -> dict:
    """With nothing to compare with when none of those dates ever came in: that isn't 0."""
    now = _figures(row, 0)
    if len(periods) == 1 or not fair:
        return {**now, "previous": None, "change": None}
    before = _figures(row, 1)
    both = now["position"] is not None and before["position"] is not None
    return {
        **now,
        "previous": before,
        "change": {
            "clicks": now["clicks"] - before["clicks"],
            "impressions": now["impressions"] - before["impressions"],
            # Up is worse: a position counts from the top.
            "position": round(now["position"] - before["position"], 2) if both else None,
        },
    }


def _sortable(periods, reach: Reach) -> dict[str, Any]:
    def real(name: str) -> Cast:
        return Cast(F(name), FloatField())

    found = {
        "clicks": F("clicks_0"),
        "impressions": F("impressions_0"),
        "ctr": real("clicks_0") / NullIf(real("impressions_0"), 0.0),
        "position": F("weighted_0") / NullIf(real("placed_0"), 0.0),
    }
    if len(periods) > 1:
        found["clicks_change"] = F("clicks_0") - F("clicks_1")
        found["impressions_change"] = F("impressions_0") - F("impressions_1")
        found["position_change"] = found["position"] - F("weighted_1") / NullIf(real("placed_1"), 0.0)
        # A change from what isn't known is within no limit.
        if not reach.fair:
            found.update(dict.fromkeys(CHANGES, Value(None, output_field=FloatField())))
        elif reach.known_by:
            for name in CHANGES:
                found[name] = Case(When(fair=1, then=Cast(found[name], FloatField())), default=None)
    return found


def _groups(rows: QuerySet, q: Question, periods, reach: Reach) -> QuerySet:
    """A row for each of what is asked for, that is within the limits."""
    names = {f"by_{d}": _FIELDS[d] for d in q.by}
    groups = rows.order_by().values(**names).annotate(**_measures(periods))
    if reach.known_by:
        now, *then = (_any_of(ids) for ids in reach.known_by)
        groups = groups.annotate(now_known=now).filter(now_known=1)
        if then:
            groups = groups.annotate(fair=then[0])
    sorts = _sortable(periods, reach)
    limited = _limited_by(q)
    # As they are, or half a click would be rounded to none.
    groups = groups.annotate(**{f"at_{m}": Cast(sorts[m], FloatField()) for m in limited})
    for limit in q.limits:
        if limit.at_least is not None:
            groups = groups.filter(**{f"at_{limit.metric}__gte": limit.at_least})
        if limit.at_most is not None:
            groups = groups.filter(**{f"at_{limit.metric}__lte": limit.at_most})
        if limit.below is not None:
            groups = groups.filter(**{f"at_{limit.metric}__lt": limit.below})
    return groups.filter(q.narrow.shown)


def _any_of(properties: set[UUID]) -> Max:
    """1 where any of a row's figures come from one of them."""
    return Max(Case(When(property_id__in=properties, then=1), default=0, output_field=IntegerField()))


def _grouped(rows: QuerySet, q: Question, periods, reach: Reach) -> dict:
    if not q.by:
        return {"matched": _answers(_sum(rows, periods), periods, reach.fair), "total_rows": 0, "rows": []}
    names = {f"by_{d}": _FIELDS[d] for d in q.by}
    groups, sorts = _groups(rows, q, periods, reach), _sortable(periods, reach)
    sums = {name: Sum(name) for name in _measures(periods)}
    all_ = groups.aggregate(**{f"all_{k}": v for k, v in sums.items()}, count=Count("*"))
    time_ = next((d for d in q.by if d in TIMES), None)
    if q.sort and (reach.fair or q.sort not in CHANGES):
        key = F(f"by_{q.sort}") if q.sort in q.by else sorts[q.sort]
        # Time runs forward unless asked otherwise.
        down = q.descending is True if q.sort in TIMES else q.descending is not False
        order = [_ordered(key, down)]
    elif time_:
        order = [_ordered(F(f"by_{time_}"), q.descending is True), sorts["clicks"].desc()]
    else:
        down = q.descending is not False or bool(q.sort)
        order = [_ordered(sorts["clicks"], down), _ordered(sorts["impressions"], down)]
    # The rest settle ties, or a row could be on two pages of the answer and another on none.
    page = groups.order_by(*order, *names)[q.offset : q.offset + q.limit]
    whole = {k: all_[f"all_{k}"] for k in sums}
    return {
        # Appearances overlap, so all of them together is nothing.
        "matched": None if "appearance" in q.by else _answers(whole, periods, reach.fair),
        "total_rows": all_["count"],
        "rows": [
            {
                **{d: _said(row[f"by_{d}"], d) for d in q.by},
                **_answers(row, periods, reach.fair and row.get("fair", 1) == 1),
            }
            for row in page
        ],
    }


def _ordered(key, down: bool):
    return key.desc(nulls_last=True) if down else key.asc(nulls_last=True)


def _said(value, dimension: str) -> str:
    if dimension == "hour":
        # As Google says it, so it falls in the day it is counted in.
        return value.astimezone(GOOGLE_ZONE).isoformat()
    return value.isoformat() if isinstance(value, date) else value


# --- days still changing ------------------------------------------------------------------


def _newest(workspace, site_id, q: Question) -> dict:
    needed = _checked(q)
    if needed - {"page"} or "week" in q.by or "month" in q.by or q.compare:
        raise Refused(
            "The newest days are only kept by day and by page, and can't be compared: Google is still "
            "counting them."
        )
    properties = of_site(workspace, site_id)
    if q.property_id is not None:
        if q.property_id not in {p.id for p in properties}:
            raise Refused("The site doesn't use that property.")
        if needed:
            raise Refused("A property's own data has no pages. Leave the property out to split by page.")
        found = figures.provisional_totals(workspace, q.property_id, q.source)
    else:
        found = figures.provisional_figures(workspace, site_id, q.source, pages=bool(needed))
    days = [d for d in found.days if (q.start is None or d >= q.start) and (q.end is None or d <= q.end)]
    if not days:
        raise Refused("There are no newer days than the final ones right now.")
    periods = [(days[0], days[-1])]
    listed = figures.listed_days(workspace, properties, q.source)
    answer = _grouped(found.rows.filter(_where(q), day__in=days), q, periods, Reach([True]))
    return {
        "source": q.source.value,
        "start": days[0],
        "end": days[-1],
        "compared_with": None,
        "final": False,
        "counted": found.counted.value,
        "partial": True,
        "days": {
            "held": len(days),
            "missing": [],
            "cut_short": [d for d in found.capped if d in days],
            "last_final": max(listed, default=None),
            "still_changing": [d for d in found.changing if d in days],
        },
        "whole": None,
        **answer,
        "notes": [
            "Google hasn't finished counting these days, so they are usually too low. Never compare them "
            "with final ones.",
            _COUNTED[found.counted],
        ],
    }


# --- what the answer leaves out ---------------------------------------------------------------

_COUNTED = {
    Counted.PROPERTY: "Counted by property, as Search Console's own chart does it.",
    Counted.PAGE: "Counted by page: two of the site's pages in one result are two impressions, so there are "
    "more than in Search Console's own chart.",
}


def _notes(q: Question, found: SiteFigures, kind: Kind, periods, listed: set[date]) -> list[str]:
    """What the figures are."""
    said = [_COUNTED[found.counted]]
    named = _dimensions(kind)
    if found.partial and kind not in (*figures.WHOLE, Kind.PAGE_TOTAL):
        said.append(
            "Google leaves rare searches out of a split like this, so it adds up to less than the total. "
            "`whole` is the total."
        )
    if "appearance" in named:
        said.append("One result can have several appearances. Never add them up.")
    if q.source.value.endswith("-ai"):
        said.append(
            "These numbers are already included in the total for that kind "
            "of search. Don’t add them together."
        )
    if "hour" in q.by:
        said.append("Hours are Google's, in Pacific time, and only kept from the first import on.")
    first, last = periods[0]
    ends = last + timedelta(days=1)
    if ("week" in q.by and (first.weekday() or ends.weekday())) or (
        "month" in q.by and (first.day != 1 or ends.day != 1)
    ):
        said.append("The first or last week or month here is only part of one, so it is lower.")
    if last > max(listed):
        said.append(f"The newest final day is {max(listed)}, so the days after it are not included.")
    if min(start for start, _end in periods) < min(listed):
        said.append(f"The first day held is {min(listed)}, so the days before it are not included.")
    if len(periods) > 1:
        # A day in between with no figures was a quiet one, and is as good as any.
        now, before = (
            max((min(end, max(listed)) - max(start, min(listed))).days + 1, 0) for start, end in periods
        )
        if now != before:
            said.append(
                f"The first period covers {_days(now)} and the one compared with {_days(before)}, "
                "so part of a change can be only that."
            )
    return said


def _short(total_partial: bool, needed, periods, missing, cut, unknown, absent, unasked) -> list[str]:
    """What isn't in them that should be."""
    said = []
    for a in absent:
        which = "" if len(periods) == 1 else f" of {a.period[0]} to {a.period[1]}"
        for some, so in (
            (a.gone, "so its pages are missing or too low there. A change there can be only that."),
            (a.unsure, "which can be because it had none, or because they haven't been imported yet."),
        ):
            if some:
                said.append(
                    f"{a.property.site_url} has no data for {_days(len(some))}{which}, from {some[0]} to "
                    f"{some[-1]}, {so}"
                )
    if unasked:
        were = "was" if len(unasked) == 1 else "were"
        said.append(
            f"{_days(len(unasked))} between {min(unasked)} and {max(unasked)} {were} never imported, so "
            "what the site had then is unknown, not 0."
        )
    if unknown:
        said.append(
            f"Google didn't tell branded searches apart on {_days(len(unknown))}. They are unknown there, "
            "not 0."
        )
    if missing:
        said.append(f"Some or all of this split is missing on {_days(len(missing))}, so it can be too low.")
    if cut:
        said.append(f"Google cut this short, or left some out, on {_days(len(cut))}.")
    if total_partial:
        said.append(
            "The total can be short too: some of its days are missing, or lack some of their pages."
            if needed
            else "Some of the days are missing or lack some of their pages, so this can be too low."
        )
    return said


def _days(count: int) -> str:
    return "1 day" if count == 1 else f"{count} days"
