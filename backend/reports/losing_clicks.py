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
    # Which of the months was its best.
    best: int
    # Clicks in the same 28 days a year back. None when they aren't held.
    last_year: int | None
    seasonal: bool


@dataclass
class Found:
    listed: list[Fallen]
    seasonal: int
    months: list[tuple[date, date]]
    least: float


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
    # A day missing now would look like a fall, so the same day is left out of every month.
    gone = [last - day for day in history.missing(ask.workspace, ask.site.id, months[:1])]
    without = {end - back for _start, end in months for back in gone}
    pages = history.by_page(ask.workspace, ask.site.id, months, without)
    least = opportunities.least_lost(sum(p.clicks(1) for p in pages), limits.of(ask.site))
    fallen = []
    for page in pages:
        now = page.clicks(0)
        # The latest of equals.
        best = max(range(1, len(months)), key=lambda n: (page.clicks(n), -n))
        most = page.clicks(best)
        if not opportunities.has_fallen(most, now, least, percent) or not is_beyond_chance(most, now):
            continue
        before = page.clicks(YEAR) if len(months) > YEAR else None
        fallen.append(Fallen(page, best, before, is_seasonal(now, before, percent)))
    seasonal = sum(f.seasonal for f in fallen)
    if ask.settings["seasonal"] == OUT:
        fallen = [f for f in fallen if not f.seasonal]
    return Found(fallen, seasonal, months, least)


def _card(ask: Ask, found: Found) -> Card:
    if len(found.months) < 2:
        return Card(None, "", f"This needs at least {DAYS * 2} days of figures.")
    out = ask.settings["seasonal"] == OUT and found.seasonal
    seasonal = f" {counted(found.seasonal, 'more looks', 'more look')} seasonal." if out else ""
    if not found.listed:
        return Card(0, "pages", f"None is well down on its best 28 days.{seasonal}")
    lost = sum(f.page.clicks(f.best) - f.page.clicks(0) for f in found.listed)
    which = "1 page is" if len(found.listed) == 1 else f"{len(found.listed):,} pages are"
    return Card(
        lost,
        "clicks below their best",
        f"{which} well down on {'its' if len(found.listed) == 1 else 'their'} best 28 days.{seasonal}",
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
    why = f"It got {counted(now, 'click')} in the last {DAYS} days. Its best was {most:,}, from "
    why += f"{spelled(start)} to {spelled(end)}."
    was, is_ = page.figures[fallen.best]["position"], values["position"]
    if was is not None and is_ is not None:
        why += f" Its average position was {was:.1f} then, and is {is_:.1f} now."
    if fallen.last_year is None:
        why += " There are no figures for this time last year, so this could be seasonal."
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
        empty="No page is well down on its best"
        if len(found.months) > 1
        else f"This needs at least {DAYS * 2} days of figures",
    )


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
    ]


def _left_out(ask: Ask, found: Found) -> list[str]:
    if len(found.months) <= YEAR:
        return [
            f"There aren't yet {DAYS * (YEAR + 1)} days of figures to compare with this time last year, so "
            "seasonal dips are listed too."
        ]
    if not found.seasonal or ask.settings["seasonal"] == IN:
        return []
    pages = "1 page is" if found.seasonal == 1 else f"{found.seasonal:,} pages are"
    return [f"{pages} left out as seasonal: down from the best, but no lower than at this time last year."]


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
