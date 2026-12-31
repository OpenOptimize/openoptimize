"""Rising pages: pages well up on the months before. See docs/decisions/0153."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from googledata.history import DAYS, YEAR, History
from googledata.sitepages import Period

from . import monthly
from .monthly import CHANCE, Pages
from .registry import Answer, Ask, Card, Column, Number, Report, Row
from .rows import narrowed, ordered, paged
from .words import counted, spelled, tenth

KEY = "rising-pages"
PERCENT = 20
# How many months before make what is usual. One alone can be a bad one, which any month is up on.
BEFORE = 3

SETTINGS = (
    Number(
        "percent", "Up by at least %", PERCENT, 1, 1000, whole=False, help="From its average 28 days before."
    ),
)


@dataclass
class Risen:
    page: History
    days: int
    # Average clicks of the months before, and which of them that is of.
    usual: float
    months: list[int]
    # Whether it rose at this time last year too. None when that isn't known.
    last_year: bool | None
    # Whether one of those months has a day missing, so that what was usual can be more.
    partly: bool = False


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


def risen(
    page: History, whole: list[bool], least: float, percent: float, at: int = 0
) -> tuple[float, list[int]] | None:
    """What was usual in the months just before month `at`, and which those are. None when it isn't well up
    on that."""
    near = [n for n in range(at + 1, at + 1 + BEFORE) if n < len(whole)]
    used = [n for n in near if whole[n]]
    if not used:
        return None
    usual = sum(page.clicks(n) for n in used) / len(used)
    # A month with a day missing had at least what is held. When that is more than usual, it counts.
    used = [n for n in near if whole[n] or page.clicks(n) > usual]
    usual = sum(page.clicks(n) for n in used) / len(used)
    return (usual, used) if has_risen(page.clicks(at), usual, len(used), least, percent) else None


def _found(ask: Ask) -> Found:
    pages = monthly.read(ask, lambda whole: any(whole[1 : 1 + BEFORE]), YEAR + 1 + BEFORE)
    found, percent = Found(pages), ask.settings["percent"]
    for page, known in pages.judged:
        whole = known.whole
        if not (now := risen(page, whole, pages.least, percent)):
            continue
        last_year = None
        if len(whole) > YEAR and whole[YEAR] and any(whole[YEAR + 1 : YEAR + 1 + BEFORE]):
            last_year = risen(page, whole, 0, percent, YEAR) is not None
        found.listed.append(Risen(page, known.days, *now, last_year, not all(whole[n] for n in now[1])))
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
    which = "1 page is" if one else f"{len(found.listed):,} pages are"
    return Card(gained, "more clicks than usual", f"{which} well up on the months before.{more}")


def _gained(risen: Risen) -> int:
    return round(risen.page.clicks(0) - risen.usual)


def _before(used: list[int], months: list[Period]) -> str:
    """Which months those are, when some were passed over."""
    if len(used) == 1:
        start, end = months[used[0]]
        return f"in the {DAYS} days before" if used == [1] else f"from {spelled(start)} to {spelled(end)}"
    if used == list(range(1, len(used) + 1)):
        return f"in the {len(used)} months before"
    return f"in {len(used)} of the {BEFORE} months before"


def _row(risen: Risen, months: list[Period]) -> Row:
    page = risen.page
    now = page.clicks(0)
    values = {
        "gained": _gained(risen),
        "clicks": now,
        "usual": round(risen.usual),
        "impressions": page.figures[0]["impressions"],
        "position": page.figures[0]["position"],
    }
    before = _before(risen.months, months)
    why = f"It got {counted(now, 'click')} in {monthly.lately(risen.days)}. "
    if risen.usual:
        least = "at least " if risen.partly else ""
        why += f"It {'averaged' if len(risen.months) > 1 else 'got'} {least}{risen.usual:,.0f} {before}."
    else:
        why += f"It had none {before}."
    was, is_ = page.figures[1]["position"], values["position"]
    if 1 in risen.months and was is not None and is_ is not None:
        why += f" Its average position was {tenth(was)} the month before, and is {tenth(is_)} now."
    if risen.last_year:
        why += " It rose at this time last year too, so this could be seasonal."
    return Row(page.address, "page", values, page.address, why)


def card(ask: Ask) -> Card:
    return _card(_found(ask))


def work(ask: Ask) -> Answer:
    found, listing = _found(ask), ask.listing
    match = narrowed([_row(r, found.pages.months) for r in found.listed], listing)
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
        "An earlier month with a day missing is passed over, unless it had more than the others even so.",
    ]


REPORT = Report(
    key=KEY,
    filters=("address", "clicks", "impressions", "position"),
    title="Rising pages",
    about="Pages well up on the months before",
    order=500,
    work=work,
    card=card,
    settings=SETTINGS,
    dates=False,
)
