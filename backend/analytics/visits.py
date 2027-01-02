"""What the Analytics screen shows: a site's visits over time, and split one way at a time. See
docs/decisions/0143.

The totals and the chart are always the visits that began on the site's own pages. Google's splits
are never crossed with each other, so a screen narrowed to one channel can show its pages and its
days, and nothing else.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from django.db.models import Case, Count, F, Q, QuerySet, Sum, TextField, Value, When
from django.db.models.functions import Concat
from django.utils import timezone

from googledata import sitepages
from googledata.sitepages import Period
from sites.models import Page, PageUrl, SitePage

from . import ai_tools, figures, kinds, upkeep
from .importing import UNCOUNTED, counted, zone_of
from .models import AnalyticsGap, AnalyticsPart, AnalyticsProperty, AnalyticsSource, Kind
from .properties import BUSY, of_site

MEASURES = ("sessions", "new_people", "engagement", "key_events", "revenue")
SUMS = ("sessions", "engaged", "seconds", "new_people", "key_events", "revenue")
SOURCE = "said_source"
TOOL = "ai_tool"


@dataclass(frozen=True)
class Split:
    kind: Kind
    # The column it is split by.
    by: str


LISTS = {
    "channels": Split(Kind.CHANNEL, "channel"),
    "sources": Split(Kind.SOURCE, SOURCE),
    "ai": Split(Kind.SOURCE, TOOL),
    "pages": Split(Kind.LANDING, "place__key"),
    "countries": Split(Kind.COUNTRY, "country"),
    "devices": Split(Kind.DEVICE, "device"),
    "events": Split(Kind.EVENT, "event"),
    "dates": Split(Kind.LANDING, "day"),
}
# What the whole screen can be narrowed to, one at a time, and the list it is a row of.
CUTS = {
    "channel": "channels",
    "source": "sources",
    # With no value, every AI tool at once.
    "ai": "ai",
    "country": "countries",
    "device": "devices",
    "event": "events",
}


@dataclass(frozen=True)
class Asked:
    periods: list[Period]
    # One of `CUTS` and which, or both empty.
    cut: str = ""
    value: str = ""
    # One page, by the keys of its addresses.
    pages: tuple[str, ...] = ()

    def split(self, by: str) -> Split:
        """The figures a list reads: the cut's own when there is one."""
        own = LISTS[by]
        return Split(LISTS[CUTS[self.cut]].kind, own.by) if self.cut else own


def lists(cut: str, value: str = "") -> list[str]:
    if cut == "ai" and not value:
        return ["ai", "pages", "dates"]
    return ["pages", "dates"] if cut else list(LISTS)


def measures(cut: str, pay: Money) -> list[str]:
    if cut == "event":
        return ["key_events"]
    return [m for m in MEASURES if m != "revenue" or pay.any]


# --- how the site stands ------------------------------------------------------------------


@dataclass(frozen=True)
class Standing:
    """As `sitepages.Standing`, for Google Analytics."""

    state: str
    importing: bool = False
    updating: bool = False
    days_done: int = 0
    days_total: int = 0
    problem: str = ""
    first: date | None = None
    # The newest day Google has finished with.
    last: date | None = None
    empty: list[date] = field(default_factory=list)
    # Held already, and Google may still change them.
    changing: list[date] = field(default_factory=list)


def standing(workspace, site_id) -> Standing:
    found = of_site(workspace, site_id)
    if not found:
        return Standing("connect")
    busy = [p for p in found if p.status in BUSY]
    held = sorted(set(figures.days_held(workspace, found).values_list("day", flat=True)))
    said = upkeep.warnings(workspace, found)
    now = timezone.now()
    settled = min(_today(p, now) for p in found) - timedelta(days=UNCOUNTED + 1)
    # A property imported for the first time today can have nothing older.
    last = next((d for d in reversed(held) if d <= settled), held[-1] if held else None)
    known = set(held)
    return Standing(
        # Once an import has found nothing, a look for new days is no reason to wait.
        "ready" if held else "importing" if any(p.imported_at is None for p in busy) else "waiting",
        # A look at the newest days takes a moment, and nothing on the screen waits for it.
        importing=any(p.imported_at is None for p in busy),
        updating=bool(busy),
        days_done=sum(p.days_done for p in busy),
        days_total=sum(p.days_total for p in busy),
        problem=next((text for text, stops in said.values() if stops), ""),
        first=held[0] if held else None,
        last=last,
        empty=sorted(sitepages.days_in([(held[0], last)]) - known) if held and last else [],
        changing=[d for d in held if last and d > last],
    )


def _today(p: AnalyticsProperty, now: datetime) -> date:
    return now.astimezone(zone_of(p)).date()


def coverage(workspace, site_id, kind: Kind, periods: list[Period]) -> dict:
    """The days of these held of one kind, and what is known to be wrong with them."""
    found = of_site(workspace, site_id)
    within = Q()
    for first, last in periods:
        within |= Q(day__gte=first, day__lte=last)
    parts = figures.days_held(workspace, found, kind).filter(within)
    by_day: dict[date, set] = defaultdict(set)
    flags: dict[str, set[date]] = {"sampled": set(), "held_back": set(), "rolled_up": set()}
    for row in parts.values("property_id", "day", *flags):
        by_day[row["day"]].add(row["property_id"])
        for flag, days in flags.items():
            if row[flag]:
                days.add(row["day"])
    # A property has nothing to give for the days before it was set up, or at all if an import found
    # nothing in it.
    since = {p.id: p.since for p in found if p.since or p.imported_at is None}
    starts = [start for start in since.values() if start]
    begins = min(starts) if len(starts) == len(since) and starts else date.min
    gaps = sorted(sitepages.days_in(periods) - set(by_day))
    short = {
        day
        for day, have in by_day.items()
        if any(id_ not in have and (start is None or start <= day) for id_, start in since.items())
    }
    return {
        "held": set(by_day),
        # All the days without figures, and those an import could still bring.
        "gaps": gaps,
        "missing": [day for day in gaps if day >= begins],
        # One property is in and another isn't.
        "short": len(short),
        "partly": short,
        **{flag: len(days) for flag, days in flags.items()},
    }


# --- figures ------------------------------------------------------------------------------


def _rows(workspace, site_id, kind: Kind, period: Period, asked: Asked, by: str = "") -> QuerySet:
    rows = figures.site_days(kinds.SPECS[kind].model, workspace, site_id, period)
    if kind == Kind.SOURCE:
        # As Google Analytics writes them together.
        rows = rows.annotate(
            **{
                SOURCE: Concat(
                    F("source__source"), Value(" / "), F("source__medium"), output_field=TextField()
                )
            }
        )
    if by == TOOL or asked.cut == "ai":
        rows = _by_tool(workspace, site_id, rows)
    if asked.cut and (asked.cut != "ai" or asked.value):
        rows = rows.filter(**{LISTS[CUTS[asked.cut]].by: asked.value})
    if asked.pages:
        rows = rows.filter(place__key__in=asked.pages)
    return rows


def _by_tool(workspace, site_id, rows: QuerySet) -> QuerySet:
    """Only the visits that came from an AI tool, each with its name."""
    sources = AnalyticsSource.objects.in_workspace(workspace).filter(property__in=of_site(workspace, site_id))
    ids: dict[str, list[int]] = defaultdict(list)
    for id_, source, medium in sources.filter(ai_tools.maybe()).values_list("id", "source", "medium"):
        if tool := ai_tools.tool_of(source, medium):
            ids[tool].append(id_)
    if not ids:
        return rows.none().annotate(**{TOOL: Value("", output_field=TextField())})
    named = [When(source_id__in=own, then=Value(tool)) for tool, own in ids.items()]
    return rows.filter(source_id__in=[id_ for own in ids.values() for id_ in own]).annotate(
        **{TOOL: Case(*named, output_field=TextField())}
    )


def from_ai(workspace, site_id, period: Period) -> dict[str, int]:
    """Visits from AI tools to each address, and nothing else of them: what another list needs to put them
    beside its own pages."""
    rows = _rows(workspace, site_id, Kind.SOURCE, period, Asked([period], cut="ai"))
    summed = rows.order_by().values_list("place__key").annotate(n=Sum("sessions"))
    return dict(summed)


def unfinished(workspace, site_id, kind: Kind, period: Period) -> int:
    """How many of these days are held as they were before Google had finished counting them."""
    found = {p.id: p for p in of_site(workspace, site_id)}
    parts = figures.days_held(workspace, list(found.values()), kind).filter(day__range=period)
    return len(
        {
            day
            for property_id, day, asked in parts.values_list("property_id", "day", "asked")
            if not counted(day, _today(found[property_id], asked))
        }
    )


def _sums(kind: Kind) -> dict[str, Any]:
    if kind == Kind.EVENT:
        return {"key_events": Sum("key_events")}
    return {"unknown": Count("id", filter=Q(revenue=None)), **{name: Sum(name) for name in SUMS}}


def answer(sums: dict, kind: Kind, *, revenue: bool = True) -> dict:
    """What visits come to. Revenue is None, never 0, when any of it is unknown, and so is all that
    Google can't say of one key event."""
    if kind == Kind.EVENT:
        rest = dict.fromkeys(("sessions", "new_people", "engagement", "time", "revenue"))
        return {**rest, "key_events": round(sums.get("key_events") or 0, 2)}
    sessions = sums.get("sessions") or 0
    known = revenue and not sums.get("unknown")
    return {
        "sessions": sessions,
        "new_people": sums.get("new_people") or 0,
        "engagement": round((sums.get("engaged") or 0) / sessions, 4) if sessions else None,
        # Seconds the site was in front of someone, for each visit.
        "time": round((sums.get("seconds") or 0) / sessions, 1) if sessions else None,
        "key_events": round(sums.get("key_events") or 0, 2),
        "revenue": round(sums.get("revenue") or 0, 2) if known else None,
    }


def _by_day(workspace, site_id, kind: Kind, period: Period, asked: Asked) -> dict[date, dict]:
    found = _rows(workspace, site_id, kind, period, asked).order_by().values("day").annotate(**_sums(kind))
    return {row.pop("day"): row for row in found}


@dataclass(frozen=True)
class Money:
    """Whether revenue can be shown for each period, and in what."""

    # For each period: False when it can't be one sum.
    adds: list[bool]
    currency: str
    # Whether there was any, or any that is unknown. A site that sells nothing has no use for it.
    any: bool
    # Why some is left out: `hidden`, `currencies` or empty.
    why: str


def money(workspace, site_id, periods: list[Period]) -> Money:
    """Revenue in two currencies is never added up or compared. What each day's is in goes by its
    property (`AnalyticsPart.currency`), so this asks the whole site, whatever the screen is narrowed
    to."""
    seen: list[set[str]] = []
    hidden = any_ = False
    for period in periods:
        rows = _rows(workspace, site_id, Kind.LANDING, period, Asked(periods)).order_by()
        rows = rows.exclude(revenue=0).values_list("property_id", "day").distinct()
        parts = AnalyticsPart.objects.in_workspace(workspace).filter(
            kind=Kind.LANDING, day__gte=period[0], day__lte=period[1]
        )
        about = {
            (id_, day): (currency, blind)
            for id_, day, currency, blind in parts.filter(
                property__in=of_site(workspace, site_id)
            ).values_list("property_id", "day", "currency", "revenue_hidden")
        }
        said = [about.get(key, ("", False)) for key in rows]
        hidden = hidden or any(blind for _currency, blind in said)
        any_ = any_ or bool(said)
        seen.append({currency for currency, blind in said if currency and not blind})
    now = seen[0]
    # The newer dates decide what it is in, or the older when only they have any.
    currency = next(iter(sorted(now or set().union(*seen))), "")
    adds = [len(now | one) <= 1 for one in seen]
    mixed = not all(adds)
    return Money(adds, currency, any_, "currencies" if mixed else "hidden" if hidden else "")


def _total(by_day: dict[date, dict], kind: Kind, *, revenue: bool) -> dict:
    sums: dict[str, float] = defaultdict(int)
    for row in by_day.values():
        for name, value in row.items():
            sums[name] += value or 0
    return answer(sums, kind, revenue=revenue)


def chart(workspace, site_id, asked: Asked, changing: Iterable[date] = (), pay: Money | None = None) -> dict:
    kind = asked.split("dates").kind
    pay = pay or money(workspace, site_id, asked.periods)
    days = [_by_day(workspace, site_id, kind, period, asked) for period in asked.periods]
    for by_day, adds in zip(days, pay.adds, strict=True):
        if not adds:
            for row in by_day.values():
                row["unknown"] = 1
    cover = coverage(workspace, site_id, kind, asked.periods)
    totals = [
        _total(by_day, kind, revenue=adds)
        if cover["held"] & sitepages.days_in([period])
        else dict.fromkeys(answer({}, kind))
        for period, by_day, adds in zip(asked.periods, days, pay.adds, strict=True)
    ]
    every = {day: row for by_day in reversed(days) for day, row in by_day.items()}
    newest = _held_of(workspace, site_id, kind, changing)
    after, adds = {}, False
    if newest:
        span = (newest[0], newest[-1])
        after = _by_day(workspace, site_id, kind, span, asked)
        # A property's currency can have changed since.
        adds = money(workspace, site_id, [asked.periods[0], span]).adds[1]
    return {
        "now": totals[0],
        "before": totals[1] if len(totals) > 1 else None,
        "points": sitepages.from_days(
            every, lambda sums, _p: answer(sums, kind), asked.periods, cover["held"]
        ),
        "changing": [
            # One that isn't in keeps its place, so the days beside it are never joined across it.
            {"day": d, "missing": d not in newest, **said}
            for d in sorted(sitepages.days_in([(asked.periods[0][1] + timedelta(days=1), newest[-1])]))
            for said in [
                answer(after.get(d, {}), kind, revenue=adds)
                if d in newest
                else dict.fromkeys(answer({}, kind))
            ]
        ]
        if newest
        else [],
        "absent": not cover["held"],
        "cover": cover,
    }


def _held_of(workspace, site_id, kind: Kind, days: Iterable[date]) -> list[date]:
    """Those of the days held of this kind. A split can come in after the totals do."""
    held = figures.days_held(workspace, of_site(workspace, site_id), kind)
    return sorted(set(held.filter(day__in=list(days)).values_list("day", flat=True)))


@dataclass(frozen=True)
class Listed:
    by: str
    search: str = ""
    # `growing` or `declining`, by sessions.
    show: str = ""
    sort: str = ""
    descending: bool | None = None


def table(
    workspace,
    site_id,
    asked: Asked,
    listed: Listed,
    limit: int | None,
    offset: int,
    pay: Money | None = None,
) -> dict:
    """What the chart is made up of, split one way. Everything is added up before it is put in order, as
    a row can have visits in only one of the two periods."""
    split = asked.split(listed.by)
    pay = pay or money(workspace, site_id, asked.periods)
    found: dict[Any, list[dict]] = {}
    for n, period in enumerate(asked.periods):
        rows = _rows(workspace, site_id, split.kind, period, asked, split.by).order_by()
        for row in rows.values(split.by).annotate(**_sums(split.kind)).iterator():
            name = row.pop(split.by)
            # A day is compared with the one as far into its own dates.
            name = name + (asked.periods[0][0] - period[0]) if listed.by == "dates" and n else name
            found.setdefault(name, [{} for _ in asked.periods])[n] = row
    cover = coverage(workspace, site_id, split.kind, asked.periods[:1])
    if listed.by == "dates":
        first, last = asked.periods[0]
        # A day held with no visits is a day all the same.
        for day in cover["held"]:
            found.setdefault(day, [{} for _ in asked.periods])
        found = {day: sums for day, sums in found.items() if day in cover["held"] and first <= day <= last}
    if not cover["held"]:
        # What these dates came to isn't known, so no row can say.
        found = {}
    # With no day of it held, what a row had before isn't known.
    older = asked.periods[1:]
    had = coverage(workspace, site_id, split.kind, older)["held"] if older else set()
    back = asked.periods[0][0] - older[0][0] if older else timedelta()

    def known(name) -> bool:
        return name - back in had if listed.by == "dates" else bool(had)

    rows = [
        {
            "name": str(name),
            "now": answer(sums[0], split.kind, revenue=pay.adds[0]),
            "before": answer(sums[1], split.kind, revenue=pay.adds[1]) if known(name) else None,
        }
        for name, sums in found.items()
    ]
    counts = "key_events" if split.kind == Kind.EVENT else "sessions"
    whole = sum(row["now"][counts] for row in rows)
    rows = _narrowed(rows, listed, counts, even=sitepages.even(asked.periods))
    rows = _ordered(rows, listed, counts)
    return {
        "rows": rows[offset:] if limit is None else rows[offset : offset + limit],
        "total": len(rows),
        # Of every row, before any search.
        "whole": round(whole, 2),
        "absent": not cover["held"],
        "refused": _refused(workspace, site_id, split.kind) if not cover["held"] else False,
        "missing": sum(_lacking(workspace, site_id, split.kind, period) for period in asked.periods),
        "held_back": cover["held_back"],
        "rolled_up": cover["rolled_up"],
    }


def _narrowed(rows: list[dict], listed: Listed, counts: str, *, even: bool) -> list[dict]:
    words = listed.search.casefold().split()
    rows = [row for row in rows if all(w in row["name"].casefold() for w in words)]
    if listed.show and even:
        way = 1 if listed.show == "growing" else -1
        rows = [
            row for row in rows if row["before"] and (row["now"][counts] - row["before"][counts]) * way > 0
        ]
    return rows


def _ordered(rows: list[dict], listed: Listed, counts: str) -> list[dict]:
    """The most visits first unless asked otherwise. Unknown comes last either way, and ties are
    settled the same way each time, so no row is on two pages of the list."""
    sort = listed.sort
    rows = sorted(rows, key=lambda row: (-row["now"][counts], row["name"]))
    if not sort and listed.show and all(row["before"] for row in rows):
        return sorted(rows, key=lambda row: -abs(row["now"][counts] - row["before"][counts]))
    if not sort:
        sort = "name" if listed.by == "dates" else counts
    down = listed.descending if listed.descending is not None else sort != "name" or listed.by == "dates"
    if sort == "name":
        return sorted(rows, key=lambda row: row["name"].casefold(), reverse=down)
    known = [row for row in rows if row["now"][sort] is not None]
    known.sort(key=lambda row: row["now"][sort], reverse=down)
    return known + [row for row in rows if row["now"][sort] is None]


def _lacking(workspace, site_id, kind: Kind, period: Period) -> int:
    """Days the totals have and this split doesn't, for any of the site's properties. Days neither has
    are said once, of the whole screen."""
    found = of_site(workspace, site_id)
    total, own = (
        set(
            figures.days_held(workspace, found, k).filter(day__range=period).values_list("property_id", "day")
        )
        for k in (Kind.LANDING, kind)
    )
    return len({day for _id, day in total - own})


def _refused(workspace, site_id, kind: Kind) -> bool:
    gaps = AnalyticsGap.objects.in_workspace(workspace).filter(kind=kind, until__gt=timezone.now())
    return gaps.filter(property__in=of_site(workspace, site_id)).exists()


def nowhere(workspace, site_id, period: Period) -> int:
    """Visits on the site's hosts for which Google names no page, so that nothing here counts them."""
    rows = figures.nowhere(kinds.SPECS[Kind.LANDING].model, workspace, site_id, period)
    return rows.aggregate(n=Sum("sessions"))["n"] or 0


# --- pages --------------------------------------------------------------------------------


def pages_at(workspace, site_id, keys: Iterable[str]) -> dict[str, sitepages.Row]:
    """The site's own page at each key, without figures."""
    urls = PageUrl.objects.in_workspace(workspace).filter(key__in=list(keys))
    page_of = dict(urls.values_list("key", "page_id"))
    if not page_of:
        return {}
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page__in=page_of.values())
    known = Page.objects.in_workspace(workspace).filter(id__in=listed.values("page_id"), excluded=False)
    own = set(known.values_list("id", flat=True))
    # Keywords are suggested from Search Console's newest day, when there is one.
    last = sitepages.standing(workspace, site_id).last
    rows = {row.id: row for row in sitepages.everything(workspace, site_id, None, last) if row.id in own}
    return {key: rows[id_] for key, id_ in page_of.items() if id_ in rows}


def one(workspace, site_id, asked: Asked, pay: Money, changing: Iterable[date] = ()) -> dict:
    """One page's visits over time, and what they are made up of."""
    said = chart(workspace, site_id, asked, changing, pay)
    found = {
        by: table(workspace, site_id, asked, Listed(by), None, 0, pay)
        for by in ("channels", "sources", "events")
    }
    # Only of the newer dates, as these lists aren't compared with the older.
    missing = {by: _lacking(workspace, site_id, asked.split(by).kind, asked.periods[0]) for by in found}
    lacks = [
        {"by": by, "absent": rows["absent"], "missing": missing[by]}
        for by, rows in found.items()
        if rows["absent"] or missing[by]
    ]
    return {**said, "lacks": lacks, **{by: rows["rows"] for by, rows in found.items()}}


# --- beside search ------------------------------------------------------------------------


@dataclass(frozen=True)
class ByPage:
    """What Google Analytics has for each of a site's pages, on another screen's dates."""

    pages: dict[UUID, dict]
    # What a page nobody began a visit on has: nothing, or None when no day is held.
    none: dict
    # Those Google can't tell from another page: it leaves out what follows a "?" in an address.
    apart: frozenset[UUID]
    # Whether every day of both periods is held, so that they can be compared.
    compared: bool
    # Days with no figures, and with only some of the site's properties.
    missing: int
    short: int
    pay: Money

    def at(self, page_id: UUID) -> dict:
        if page_id in self.apart:
            return {"now": None, "before": None}
        return self.pages.get(page_id, self.none)


def whole(cover: list[dict]) -> bool:
    """Whether periods can be compared. With days missing from either, one would look like a gain."""
    return len(cover) > 1 and not any(each["gaps"] or each["short"] for each in cover)


def by_page(workspace, site_id, periods: list[Period]) -> ByPage | None:
    """None without a property. A page known by several addresses has the visits of all of them, as it
    has in Search Console's figures."""
    if not of_site(workspace, site_id):
        return None
    pay = money(workspace, site_id, periods)
    cover = [coverage(workspace, site_id, Kind.LANDING, [period]) for period in periods]
    urls = list(PageUrl.objects.in_workspace(workspace).values_list("key", "page_id"))
    page_of = {key: page_id for key, page_id in urls if "?" not in key}
    sums: dict[UUID, list[dict]] = {}
    for n, period in enumerate(periods):
        rows = _rows(workspace, site_id, Kind.LANDING, period, Asked(periods)).order_by()
        for row in rows.values("place__key").annotate(**_sums(Kind.LANDING)).iterator():
            page_id = page_of.get(row.pop("place__key"))
            if page_id is None:
                continue
            have = sums.setdefault(page_id, [{} for _ in periods])[n]
            for name, value in row.items():
                have[name] = have.get(name, 0) + (value or 0)
    compared = whole(cover)

    def said(each: list[dict]) -> dict:
        now, *rest = (
            answer(one, Kind.LANDING, revenue=adds) for one, adds in zip(each, pay.adds, strict=True)
        )
        return {
            "now": now if cover[0]["held"] else None,
            "before": rest[0] if compared else None,
        }

    return ByPage(
        {page_id: said(each) for page_id, each in sums.items()},
        said([{} for _ in periods]),
        frozenset({page_id for _key, page_id in urls} - set(page_of.values())),
        compared,
        len(cover[0]["gaps"]),
        cover[0]["short"],
        pay,
    )


def keys_of(workspace, site_id, page_id: UUID) -> tuple[str, ...]:
    """Every address of one of the site's pages. None of them when it isn't one."""
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page_id=page_id)
    known = Page.objects.in_workspace(workspace).filter(id__in=listed.values("page_id"), excluded=False)
    urls = PageUrl.objects.in_workspace(workspace).filter(page__in=known)
    return tuple(urls.order_by("key").values_list("key", flat=True))


def beside(
    workspace, site_id, periods: list[Period], after: Period | None, keys: tuple[str, ...] | None
) -> dict | None:
    """Visits on exactly these dates. None without a property. `after` starts on the last day of the
    period, and ends on the last that Search Console may still change."""
    if not of_site(workspace, site_id):
        return None
    pay = money(workspace, site_id, periods)
    cover = [coverage(workspace, site_id, Kind.LANDING, [period]) for period in periods]
    if len(periods) > 1 and not whole(cover):
        periods, pay = periods[:1], money(workspace, site_id, periods[:1])
    asked = Asked(periods, pages=keys or ())
    newest = sorted(sitepages.days_in([after]) - {after[0]}) if after else []
    said = (
        one(workspace, site_id, asked, pay, newest) if keys else chart(workspace, site_id, asked, newest, pay)
    )
    # A day that isn't in yet keeps its place, so that both charts have the same points.
    came = {day["day"]: day for day in said["changing"]}
    unknown = dict.fromkeys(answer({}, Kind.LANDING))
    said["changing"] = [came.get(day, {"day": day, "missing": True, **unknown}) for day in newest]
    absent = not cover[0]["held"]
    return {
        **said,
        "now": None if absent else said["now"],
        "measures": measures("", pay),
        "currency": pay.currency,
        "revenue_unknown": pay.why,
        "missing": len(cover[0]["gaps"]),
        "short": cover[0]["short"],
        "absent": absent,
    }
