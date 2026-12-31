"""Pages losing clicks: pages well down on their own best month. See docs/decisions/0151."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from googledata import history, opportunities
from googledata.history import DAYS, YEAR, History
from sites import limits

from .registry import Answer, Ask, Card, Choice, Column, Number, Report, Row
from .rows import matching, ordered, paged
from .words import counted, spelled

KEY = "losing-clicks"
# A fall within three times this is the ups and downs any count of clicks has: the best of many months
# is always above the rest.
CHANCE = 3
# With fewer of the last 28 days than this in, there is too little to judge by.
DAYS_LEAST = 21
OUT, IN = "out", "in"

SETTINGS = (
    Number(
        "percent",
        "Down by at least %",
        lambda limits: limits.losing_percent,
        1,
        100,
        whole=False,
        help="From the page's own best 28 days.",
    ),
    Choice(
        "seasonal",
        "Seasonal dips",
        OUT,
        ((OUT, "Leave out"), (IN, "Show")),
        help="Pages no lower now than at this time last year.",
    ),
)


@dataclass
class Fallen:
    page: History
    # Days of each month its figures are for: all but those that haven't come in for the last one.
    days: int
    # Which of the months was its best.
    best: int
    # Clicks in the same 28 days a year back. None when they aren't held.
    last_year: int | None
    seasonal: bool


@dataclass(frozen=True)
class Read:
    """How much of a page's figures have come in."""

    # Of the last month.
    days: int
    # From every month, so that they compare.
    left_out: frozenset[date]
    # Whether each month has all its other days.
    whole: list[bool]


@dataclass
class Found:
    listed: list[Fallen]
    seasonal: int
    months: list[tuple[date, date]]
    least: float
    # The least days of the last month any page judged has, and how many pages have too little to judge.
    days: int = DAYS
    unknown: int = 0
    judged: int = 0


def is_beyond_chance(before: int, now: int) -> bool:
    """Counts vary by about their square root, so two of them differ by about that of their sum."""
    return before > now and (before - now) ** 2 >= CHANCE**2 * (before + now)


def is_seasonal(now: int, last_year: int | None, percent: float) -> bool:
    """No lower than this time last year. A page that had few clicks then had only begun, which says
    nothing of the season."""
    if not last_year or last_year * 2 < now:
        return False
    return now * 100 > last_year * (100 - percent)


def _found(ask: Ask) -> Found:
    held, last = ask.first, ask.last
    months = history.months(held, last) if held and last else []
    percent = ask.settings["percent"]
    if len(months) < 2:
        return Found([], 0, months, 0)
    gaps = history.gaps(ask.workspace, ask.site.id, months)
    read: dict[frozenset[date], Read] = {}

    def of(addresses: frozenset[str]) -> Read:
        gone = gaps.of(addresses)
        if gone not in read:
            read[gone] = _read(gone, months)
        return read[gone]

    pages = history.by_page(ask.workspace, ask.site.id, months, lambda addresses: of(addresses).left_out)
    least = opportunities.least_lost(sum(p.clicks(1) for p in pages), limits.of(ask.site))
    found = Found([], 0, months, least)
    for page in pages:
        known = of(page.addresses)
        if known.days < DAYS_LEAST or not any(known.whole[1:]):
            found.unknown += 1
            continue
        found.days, found.judged = min(found.days, known.days), found.judged + 1
        if fallen := _fallen(page, known, least, percent):
            found.listed.append(fallen)
    found.seasonal = sum(f.seasonal for f in found.listed)
    if ask.settings["seasonal"] == OUT:
        found.listed = [f for f in found.listed if not f.seasonal]
    return found


def _read(gone: frozenset[date], months: list[tuple[date, date]]) -> Read:
    """A day missing now would look like a fall, so the same day is left out of every month. One missing
    from an earlier month isn't: that month is passed over instead."""
    start, last = months[0]
    back = [last - day for day in gone if start <= day <= last]
    # One that isn't judged is only counted.
    enough = DAYS - len(back) >= DAYS_LEAST
    left_out = frozenset(end - ago for _start, end in months for ago in back) if enough else frozenset()
    lacking = gone - left_out
    whole = [not any(start <= day <= end for day in lacking) for start, end in months]
    return Read(DAYS - len(back), left_out, whole)


def _fallen(page: History, known: Read, least: float, percent: float) -> Fallen | None:
    now, whole = page.clicks(0), known.whole

    def down(before: int) -> bool:
        return opportunities.has_fallen(before, now, least, percent) and is_beyond_chance(before, now)

    # The latest of equals, among months with every day in.
    could = [n for n in range(1, len(whole)) if whole[n]]
    best = max(could, key=lambda n: (page.clicks(n), -n))
    if not down(page.clicks(best)):
        return None
    before = page.clicks(YEAR) if len(whole) > YEAR and whole[YEAR] else None
    # A season comes and goes. A page that has been this low all year fell before it, and hasn't come back.
    rose = any(down(page.clicks(n)) for n in could if n < YEAR)
    return Fallen(page, known.days, best, before, rose and is_seasonal(now, before, percent))


def _card(ask: Ask, found: Found) -> Card:
    if len(found.months) < 2:
        return Card(None, "", f"This needs at least {DAYS * 2} days of figures.")
    if found.unknown and not found.judged:
        return Card(None, "", "Too many days haven't come in yet to tell.")
    out = ask.settings["seasonal"] == OUT and found.seasonal
    more = f" {counted(found.unknown, 'page', 'pages')} can't be judged yet." if found.unknown else ""
    if not found.listed:
        seasonal = f" {counted(found.seasonal, 'looks', 'look')} seasonal." if out else ""
        return Card(0, "pages", f"None is well down on its best {DAYS} days.{seasonal}{more}")
    seasonal = f" {counted(found.seasonal, 'more looks', 'more look')} seasonal." if out else ""
    lost = sum(f.page.clicks(f.best) - f.page.clicks(0) for f in found.listed)
    which = "1 page is" if len(found.listed) == 1 else f"{len(found.listed):,} pages are"
    return Card(
        lost,
        "clicks below their best",
        f"{which} well down on {'its' if len(found.listed) == 1 else 'their'} best 28 days.{seasonal}{more}",
    )


def _row(fallen: Fallen, months: list[tuple[date, date]]) -> Row:
    page, start = fallen.page, months[fallen.best][0]
    now, most = page.clicks(0), page.clicks(fallen.best)
    values = {
        "lost": most - now,
        "clicks": now,
        "best": most,
        "when": start.isoformat(),
        "last_year": fallen.last_year,
        "position": page.figures[0]["position"],
    }
    end = months[fallen.best][1]
    held = "" if fallen.days == DAYS else f"the {fallen.days} days that are in of "
    why = f"It got {counted(now, 'click')} in {held}the last {DAYS} days. Its best was {most:,}, from "
    why += f"{spelled(start)} to {spelled(end)}."
    was, is_ = page.figures[fallen.best]["position"], values["position"]
    if was is not None and is_ is not None:
        why += f" Its average position was {was:.1f} then, and is {is_:.1f} now."
    if fallen.last_year is None:
        why += " This time last year isn't known in full, so this could be seasonal."
    elif fallen.seasonal:
        why += f" It got {fallen.last_year:,} at this time last year, so this looks seasonal."
    else:
        why += f" It got {fallen.last_year:,} at this time last year."
    return Row(page.address, "page", values, page.address, why)


def card(ask: Ask) -> Card:
    return _card(ask, _found(ask))


def work(ask: Ask) -> Answer:
    found, listing = _found(ask), ask.listing
    match = matching([_row(f, found.months) for f in found.listed], listing.search)
    year = len(found.months) > YEAR
    known = listing.sort and (listing.sort != "last_year" or year)
    sort = listing.sort if known else "lost"
    down = listing.descending if known else None
    down = down if down is not None else sort not in ("name", "position")
    return Answer(
        card=_card(ask, found),
        columns=[
            Column("lost", "Below its best"),
            Column("clicks", "Clicks", help=f"In the last {DAYS} days"),
            Column("best", "Best", help=f"The most clicks it has had in {DAYS} days"),
            Column("when", "Best from", "date", f"The first of those {DAYS} days"),
            *(
                [Column("last_year", "Last year", help=f"Clicks in the same {DAYS} days last year")]
                if year
                else []
            ),
            Column("position", "Position", "position"),
        ],
        rows=paged(ordered(match, sort, down, ties="clicks"), listing),
        total=len(match),
        sort=sort,
        descending=down,
        on="page",
        how=_how(ask, found),
        left_out=_left_out(ask, found),
        empty=_empty(found),
    )


def _empty(found: Found) -> str:
    if len(found.months) < 2:
        return f"This needs at least {DAYS * 2} days of figures"
    if found.unknown and not found.judged:
        return "Too little has come in to tell"
    return "No page is well down on its best"


def _how(ask: Ask, found: Found) -> list[str]:
    if len(found.months) < 2:
        return []
    back = counted(len(found.months) - 1, "month")
    return [
        f"Each page's last {DAYS} days are set beside its best {DAYS} days in the {back} of {DAYS} days "
        "before.",
        f"It is listed when it is down by at least {ask.settings['percent']:g}% and "
        f"{counted(math.ceil(found.least), 'click')}, and by more than chance: at least {CHANCE} × the "
        "square root of both months' clicks added together.",
        "An earlier month with a day missing is passed over.",
    ]


def _left_out(ask: Ask, found: Found) -> list[str]:
    months = len(found.months)
    if months < 2:
        return []
    out = []
    if months <= YEAR:
        out.append(
            f"There aren't yet {DAYS * (YEAR + 1)} days of figures to compare with this time last year, so "
            "seasonal dips are listed too."
        )
    elif found.seasonal and ask.settings["seasonal"] == OUT:
        pages = counted(found.seasonal, "page is", "pages are")
        out.append(
            f"{pages} left out as seasonal: down from the best, but no lower than at this time last year."
        )
    if found.days < DAYS:
        lacking = DAYS - found.days
        days = (
            f"Up to {lacking} of the last {DAYS} days haven't"
            if lacking > 1
            else f"1 of the last {DAYS} days hasn't"
        )
        out.append(
            f"{days} come in for some pages. The same days are left out of their earlier months, so that "
            "they compare."
        )
    if found.unknown:
        pages, them = (
            counted(found.unknown, "page isn't", "pages aren't"),
            "it" if found.unknown == 1 else "them",
        )
        out.append(
            f"{pages} judged, as too many days haven't come in for {them}: of the last {DAYS}, or of every "
            "month before."
        )
    return out


REPORT = Report(
    key=KEY,
    title="Pages losing clicks",
    about="Pages well down on their own best month",
    order=300,
    work=work,
    card=card,
    settings=SETTINGS,
    dates=False,
)
