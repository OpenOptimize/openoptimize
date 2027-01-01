"""Days and weekdays: a calendar of every day held, and which day of the week each page does best on. See
docs/decisions/0155."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from googledata import history, performance
from googledata.history import History
from googledata.models import Source
from googledata.sitepages import Period

from .registry import Answer, Ask, Card, Choice, Column, Days, Report, Row
from .rows import narrowed, ordered, paged

KEY = "days-and-weekdays"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
KEYS = tuple(day[:3].lower() for day in WEEKDAYS)
# With fewer weeks than this, one odd day makes a weekday.
WEEKS_LEAST = 4
# How many times what chance alone would make. Higher than for 2 months, as the most and the fewest of 7 days
# are further apart by chance than any two of them: about 1 page in 1,000 without a pattern gets past this.
CHANCE = 4
CLICKS, IMPRESSIONS = "clicks", "impressions"

SETTINGS = (
    Choice("measure", "Show", CLICKS, ((CLICKS, "Clicks"), (IMPRESSIONS, "Impressions"))),
    Choice(
        "weeks",
        "Weekdays over",
        "13",
        (("13", "The last 13 weeks"), ("26", "The last 26 weeks"), ("52", "The last 52 weeks")),
        help="As many of these as are stored.",
    ),
)


@dataclass(frozen=True)
class Week:
    """What was got in all on each day of the week, from Monday, and on how many of them."""

    totals: list[int]
    days: list[int]

    @property
    def known(self) -> bool:
        return min(self.days) >= WEEKS_LEAST

    @property
    def average(self) -> float:
        return sum(self.totals) / sum(self.days)

    def of(self, n: int) -> float | None:
        return self.totals[n] / self.days[n] if self.days[n] else None

    @property
    def busiest(self) -> int:
        return max(range(7), key=lambda n: (self.of(n), -n))

    @property
    def quietest(self) -> int:
        return min(range(7), key=lambda n: (self.of(n), n))

    @property
    def differs(self) -> bool:
        """Whether the busiest is above the quietest by more than chance."""
        if not self.known:
            return False
        high, low = self.busiest, self.quietest
        chance = sum(self.totals[n] / self.days[n] ** 2 for n in (high, low))
        more = self.of(high) - self.of(low)
        return more > 0 and more**2 >= CHANCE**2 * chance


@dataclass
class Found:
    # None when fewer than the least are held.
    span: Period | None
    site: Week | None = None
    pages: list[tuple[History, Week]] = field(default_factory=list)
    unknown: int = 0
    # How many of the days haven't come in for some page.
    lacking: int = 0

    @property
    def weeks(self) -> int:
        return ((self.span[1] - self.span[0]).days + 1) // 7 if self.span else 0


def _span(ask: Ask) -> Period | None:
    if ask.first is None or ask.last is None:
        return None
    weeks = min(int(ask.settings["weeks"]), ((ask.last - ask.first).days + 1) // 7)
    return (ask.last - timedelta(days=weeks * 7 - 1), ask.last) if weeks >= WEEKS_LEAST else None


def _site(ask: Ask, span: Period) -> Week:
    totals, days = [0] * 7, [0] * 7
    for point in performance.daily(ask.workspace, ask.site.id, Source.WEB, *span):
        if point.now is not None:
            totals[point.start.weekday()] += point.now[ask.settings["measure"]]
            days[point.start.weekday()] += 1
    return Week(totals, days)


def _found(ask: Ask, *, pages: bool = True) -> Found:
    span = _span(ask)
    if span is None:
        return Found(None)
    found = Found(span, _site(ask, span))
    if not pages:
        return found
    gaps, measure = history.gaps(ask.workspace, ask.site.id, [span]), ask.settings["measure"]
    held: dict[frozenset[date], list[int]] = {}
    every = [span[0] + timedelta(days=n) for n in range(found.weeks * 7)]
    for page in history.by_weekday(ask.workspace, ask.site.id, span, gaps.of):
        gone = gaps.of(page.addresses)
        if gone not in held:
            held[gone] = [sum(d.weekday() == n and d not in gone for d in every) for n in range(7)]
        week = Week([said[measure] for said in page.figures], held[gone])
        if not week.known:
            found.unknown += 1
        elif sum(week.totals):
            found.pages.append((page, week))
            found.lacking = max(found.lacking, len(every) - sum(week.days))
    return found


def _said(value: float) -> str:
    """As the table has it, which has three decimals to go by and rounds a half up."""
    exact = Decimal(round(value, 3))
    if 0 < value < 0.05:
        return "fewer than 0.1"
    if value < 9.95:
        return f"{exact.quantize(Decimal('0.1'), ROUND_HALF_UP)}"
    return f"{exact.quantize(Decimal(1), ROUND_HALF_UP):,}"


def _card(ask: Ask, found: Found) -> Card:
    if found.site is None:
        return Card(None, "", f"This needs at least {WEEKS_LEAST * 7} days of figures.")
    if not found.site.known:
        return Card(None, "", "Too many days haven't come in yet to tell.")
    week, measure = found.site, ask.settings["measure"]
    over = f"over the last {found.weeks} weeks"
    if not week.differs:
        sentence = f"No day of the week stands out {over}."
        return Card(round(week.average, 3), f"{measure} a day", sentence, "average")
    high, low = week.busiest, week.quietest
    return Card(
        round(week.of(high), 3),
        f"{measure} on an average {WEEKDAYS[high]}",
        f"The busiest day of the week {over}. {WEEKDAYS[low]} is the quietest, with {_said(week.of(low))}.",
        "average",
    )


def _row(page: History, week: Week, measure: str) -> Row:
    values = {key: round(week.of(n), 3) for n, key in enumerate(KEYS)}
    high, low = week.busiest, week.quietest
    if not week.differs:
        why = f"It gets {_said(week.average)} {measure} a day. No day of the week stands out."
        return Row(page.address, "page", {"all": round(week.average, 3), **values}, page.address, why)
    why = (
        f"It gets the most on a {WEEKDAYS[high]}, with {_said(week.of(high))} {measure} on average, and the "
    )
    why += f"fewest on a {WEEKDAYS[low]}, with {_said(week.of(low))}."
    shades = {key: round(week.of(n) / week.of(high), 3) for n, key in enumerate(KEYS)}
    return Row(
        page.address, "page", {"all": round(week.average, 3), **values}, page.address, why, shades=shades
    )


def _chart(ask: Ask) -> Days | None:
    if ask.first is None or ask.last is None:
        return None
    measure = ask.settings["measure"]
    points = performance.daily(ask.workspace, ask.site.id, Source.WEB, ask.first, ask.last)
    return Days(
        dict(SETTINGS[0].options)[measure],
        points[0].start.isoformat(),
        [None if p.now is None else p.now[measure] for p in points],
    )


def work(ask: Ask) -> Answer:
    found, listing, measure = _found(ask), ask.listing, ask.settings["measure"]
    match = narrowed([_row(page, week, measure) for page, week in found.pages], listing)
    sort = listing.sort or "all"
    down = listing.descending if listing.sort else None
    down = down if down is not None else sort != "name"
    left_out = []
    if found.lacking:
        n = found.lacking
        some = "1 of these days hasn't" if n == 1 else f"Up to {n} of these days haven't"
        left_out.append(f"{some} come in for some pages, and averages are of the days that have.")
    if found.unknown:
        pages = "1 page isn't" if found.unknown == 1 else f"{found.unknown:,} pages aren't"
        left_out.append(f"{pages} listed, as too many of its days haven't come in yet.")
    return Answer(
        card=_card(ask, found),
        columns=[
            Column("all", "A day", "average", f"{measure.capitalize()} on an average day"),
            *(
                Column(key, name[:3], "average", f"{measure.capitalize()} on an average {name}", shaded=True)
                for key, name in zip(KEYS, WEEKDAYS, strict=True)
            ),
        ],
        rows=paged(ordered(match, sort, down, ties="all"), listing),
        total=len(match),
        sort=sort,
        descending=down,
        over=f"Last {found.weeks} weeks" if found.weeks else "",
        on="page",
        how=[
            "The calendar has every day stored. The busier the day, the stronger its shade. 1 day in 20 has "
            "the strongest, so that one odd day doesn't make the rest pale.",
            f"Averages are over whole weeks, up to the newest day. They need at least {WEEKS_LEAST} of each "
            "day of the week.",
            "A row is shaded against its own busiest day, and only when that is above its quietest by more "
            f"than chance: at least {CHANCE} × the ups and downs any count has.",
        ],
        left_out=left_out,
        empty=_empty(found),
    )


def _empty(found: Found) -> str:
    if found.span is None:
        return f"This needs at least {WEEKS_LEAST * 7} days of figures"
    return "Too little has come in to tell" if found.unknown else "No page has any on these days"


REPORT = Report(
    key=KEY,
    filters=("address",),
    title="Days and weekdays",
    about="Every day on a calendar, and the days of the week each page does best on",
    order=1000,
    work=work,
    card=lambda ask: _card(ask, _found(ask, pages=False)),
    chart=_chart,
    settings=SETTINGS,
    dates=False,
)
