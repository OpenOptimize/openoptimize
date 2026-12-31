"""Rising pages: pages well up on the months before. See docs/decisions/0153."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from googledata.history import DAYS, YEAR, History

from . import monthly
from .monthly import CHANCE, Pages
from .registry import Answer, Ask, Card, Column, Number, Report, Row
from .rows import matching, ordered, paged
from .words import counted

KEY = "rising-pages"
# How many months before make what is usual. One alone can be a bad one, which any month is up on.
BEFORE = 3

SETTINGS = (
    Number("percent", "Up by at least %", 20, 1, 1000, whole=False, help="From its average 28 days before."),
)


@dataclass
class Risen:
    page: History
    days: int
    # Average clicks of the months before, and how many of them there were to go by.
    usual: float
    months: int
    # Whether it rose at this time last year too. None when that isn't known.
    last_year: bool | None


@dataclass
class Found:
    pages: Pages
    listed: list[Risen] = field(default_factory=list)


def has_risen(now: int, usual: float, months: int, least: float, percent: float) -> bool:
    """By enough to matter, and by more than chance. An average of several months varies less than one."""
    more = now - usual
    if more <= 0 or more < least or now * 100 < usual * (100 + percent):
        return False
    return more**2 >= CHANCE**2 * (now + usual / months)


def _usual(page: History, whole: list[bool], at: int) -> tuple[float, int]:
    """The average of the whole months just before month `at`."""
    before = [n for n in range(at + 1, at + 1 + BEFORE) if n < len(whole) and whole[n]]
    return (sum(page.clicks(n) for n in before) / len(before) if before else 0), len(before)


def _found(ask: Ask) -> Found:
    pages = monthly.read(ask, lambda whole: any(whole[1 : 1 + BEFORE]), YEAR + 1 + BEFORE)
    found, percent = Found(pages), ask.settings["percent"]
    for page, known in pages.judged:
        usual, months = _usual(page, known.whole, 0)
        if not has_risen(page.clicks(0), usual, months, pages.least, percent):
            continue
        last_year = None
        if len(known.whole) > YEAR and known.whole[YEAR]:
            then, held = _usual(page, known.whole, YEAR)
            if held:
                last_year = has_risen(page.clicks(YEAR), then, held, 0, percent)
        found.listed.append(Risen(page, known.days, usual, months, last_year))
    return found


def _card(found: Found) -> Card:
    if len(found.pages.months) < 2:
        return Card(None, "", f"This needs at least {DAYS * 2} days of figures.")
    if found.pages.nothing:
        return Card(None, "", "Too many days haven't come in yet to tell.")
    more = monthly.more_unknown(found.pages)
    if not found.listed:
        return Card(0, "pages", f"None is well up on the months before.{more}")
    gained = sum(_gained(r) for r in found.listed)
    one = len(found.listed) == 1
    which = "1 page is well up on its" if one else f"{len(found.listed):,} pages are well up on their"
    return Card(gained, "more clicks than usual", f"{which} months before.{more}")


def _gained(risen: Risen) -> int:
    return round(risen.page.clicks(0) - risen.usual)


def _row(risen: Risen) -> Row:
    page = risen.page
    now = page.clicks(0)
    values = {
        "gained": _gained(risen),
        "clicks": now,
        "usual": round(risen.usual),
        "impressions": page.figures[0]["impressions"],
        "position": page.figures[0]["position"],
    }
    before = f"{risen.months} months" if risen.months > 1 else f"{DAYS} days"
    why = f"It got {counted(now, 'click')} in {monthly.lately(risen.days)}. "
    if risen.usual:
        each = f", in {DAYS} days" if risen.months > 1 else ""
        why += f"In the {before} before it averaged {risen.usual:,.0f}{each}." if each else ""
        why += "" if each else f"It got {risen.usual:,.0f} in the {before} before."
    else:
        why += f"It had none in the {before} before."
    was, is_ = page.figures[1]["position"], values["position"]
    if was is not None and is_ is not None:
        why += f" Its average position was {was:.1f} the month before, and is {is_:.1f} now."
    if risen.last_year:
        why += " It rose at this time last year too, so this could be seasonal."
    return Row(page.address, "page", values, page.address, why)


def card(ask: Ask) -> Card:
    return _card(_found(ask))


def work(ask: Ask) -> Answer:
    found, listing = _found(ask), ask.listing
    match = matching([_row(r) for r in found.listed], listing.search)
    sort = listing.sort or "gained"
    down = listing.descending if listing.sort else None
    down = down if down is not None else sort not in ("name", "position")
    enough = len(found.pages.months) > 1
    return Answer(
        card=_card(found),
        columns=[
            Column("gained", "Above usual"),
            Column("clicks", "Clicks", help=f"In the last {DAYS} days"),
            Column("usual", "Usual", help=f"Its average {DAYS} days in the {BEFORE} months before"),
            Column("impressions", "Impressions", help=f"In the last {DAYS} days"),
            Column("position", "Position", "position"),
        ],
        rows=paged(ordered(match, sort, down, ties="clicks"), listing),
        total=len(match),
        sort=sort,
        descending=down,
        on="page",
        how=_how(ask, found.pages) if enough else [],
        left_out=monthly.gaps_said(found.pages),
        empty=_empty(found.pages),
    )


def _empty(pages: Pages) -> str:
    if len(pages.months) < 2:
        return f"This needs at least {DAYS * 2} days of figures"
    return "Too little has come in to tell" if pages.nothing else "No page is well up on the months before"


def _how(ask: Ask, pages: Pages) -> list[str]:
    return [
        f"Each page's last {DAYS} days are set beside its average in the {BEFORE} months before, of {DAYS} "
        "days each. With fewer held, it is those there are.",
        f"It is listed when it is up by at least {ask.settings['percent']:g}% and "
        f"{counted(math.ceil(pages.least), 'click')}, and by more than chance: at least {CHANCE} × the "
        "square root of what both counts can vary by.",
        "An earlier month with a day missing is passed over.",
    ]


REPORT = Report(
    key=KEY,
    title="Rising pages",
    about="Pages well up on the months before",
    order=500,
    work=work,
    card=card,
    settings=SETTINGS,
    dates=False,
)
