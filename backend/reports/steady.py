"""Steady pages: pages that have neither risen nor fallen for months. See docs/decisions/0153."""

from __future__ import annotations

from dataclasses import dataclass, field

from googledata.history import DAYS, History
from sites import limits

from . import losing_clicks, monthly, rising
from .monthly import Pages
from .registry import Answer, Ask, Card, Column, Number, Report, Row
from .rows import narrowed, ordered, paged
from .words import counted

KEY = "steady-pages"
# How far back it looks, and the fewest whole months it can say anything by.
MONTHS, MONTHS_LEAST = 6, 3
# Even a page that never changes has months this many times the square root of its clicks apart.
SPREAD = 2

SETTINGS = (
    Number("percent", "Within %", 20, 1, 100, whole=False, help="How far any month can be from its average."),
    Number(
        "clicks",
        "Minimum clicks a month",
        10,
        1,
        1_000_000_000,
        help="Pages with very few clicks aren't useful here.",
    ),
)


@dataclass
class Steady:
    page: History
    # Clicks in each whole month, newest first.
    clicks: list[int]

    @property
    def average(self) -> float:
        return sum(self.clicks) / len(self.clicks)


@dataclass
class Found:
    pages: Pages
    listed: list[Steady] = field(default_factory=list)
    # Of the last month: those of the pages listed, and of every page judged.
    clicks: int = 0
    all_clicks: int = 0


def is_steady(clicks: list[int], percent: float) -> bool:
    average = sum(clicks) / len(clicks)
    most = max(average * percent / 100, SPREAD * average**0.5)
    return all(abs(n - average) <= most for n in clicks)


def _found(ask: Ask) -> Found:
    percent = limits.of(ask.site).losing_percent
    pages = monthly.read(ask, lambda whole: sum(whole) >= MONTHS_LEAST and whole[0], MONTHS)
    found = Found(pages)
    for page, known in pages.judged:
        found.all_clicks += page.clicks(0)
        one = Steady(page, [page.clicks(n) for n, whole in enumerate(known.whole) if whole])
        if one.average < ask.settings["clicks"] or not is_steady(one.clicks, ask.settings["percent"]):
            continue
        # A page can slide a long way with no month far from the average. By the other reports' own rules, so
        # that none of these months can put a page both here and there.
        moved = rising.risen(page, known.whole, pages.least, rising.PERCENT) or losing_clicks.fallen(
            page, known, pages.least, percent
        )
        if not moved:
            found.listed.append(one)
            found.clicks += page.clicks(0)
    return found


def _enough(pages: Pages) -> bool:
    return len(pages.months) >= MONTHS_LEAST


def _card(found: Found) -> Card:
    if not _enough(found.pages):
        return Card(None, "", f"Needs at least {DAYS * MONTHS_LEAST} days of data.")
    if found.pages.nothing:
        return Card(None, "", "Not enough days imported yet.")
    more = monthly.more_unknown(found.pages)
    if not found.listed:
        return Card(
            0,
            "pages",
            f"No pages with enough clicks stayed steady over the last "
            f"{len(found.pages.months)} months.{more}",
        )
    one = len(found.listed) == 1
    # Fewer for a page with gaps.
    counts = {len(s.clicks) for s in found.listed}
    months = f"{min(counts)} to {max(counts)}" if len(counts) > 1 else f"{max(counts)}"
    sentence = f"Level for {months} months. {'It gets' if one else 'They get'} {_share(found)}."
    return Card(len(found.listed), "steady page" if one else "steady pages", f"{sentence}{more}")


def _share(found: Found) -> str:
    if not found.clicks:
        return "no clicks now"
    share = found.clicks / found.all_clicks
    of = "the clicks of the pages judged" if found.pages.unknown else "the clicks"
    return f"{'under 1%' if share < 0.01 else f'{share:.0%}'} of {of}"


def _row(steady: Steady) -> Row:
    page = steady.page
    values = {
        "average": round(steady.average),
        "lowest": min(steady.clicks),
        "highest": max(steady.clicks),
        "impressions": page.figures[0]["impressions"],
        "position": page.figures[0]["position"],
    }
    why = f"It averaged {counted(round(steady.average), 'click')} in {DAYS} days over {len(steady.clicks)} "
    why += f"months, and was never below {min(steady.clicks):,} or above {max(steady.clicks):,}. "
    why += "A page like this can keep going as it is, or do better with an update."
    return Row(page.address, "page", values, page.address, why)


def card(ask: Ask) -> Card:
    return _card(_found(ask))


def work(ask: Ask) -> Answer:
    found, listing = _found(ask), ask.listing
    match = narrowed([_row(s) for s in found.listed], listing)
    sort = listing.sort or "average"
    down = listing.descending if listing.sort else None
    down = down if down is not None else sort not in ("name", "position")
    return Answer(
        card=_card(found),
        columns=[
            Column("average", "Clicks a month", help=f"On average, in {DAYS} days"),
            Column("lowest", "Lowest", help="Clicks in its lowest month"),
            Column("highest", "Highest", help="Clicks in its highest month"),
            Column("impressions", "Impressions", help=f"In the last {DAYS} days"),
            Column("position", "Position", "position", f"In the last {DAYS} days"),
        ],
        rows=paged(ordered(match, sort, down, ties="impressions"), listing),
        total=len(match),
        sort=sort,
        descending=down,
        on="page",
        how=_how(ask, found.pages) if _enough(found.pages) else [],
        left_out=monthly.gaps_said(found.pages) if _enough(found.pages) else [],
        empty=_empty(found.pages),
    )


def _empty(pages: Pages) -> str:
    if not _enough(pages):
        return f"Needs at least {DAYS * MONTHS_LEAST} days of data"
    return "Not enough data yet" if pages.nothing else "No page has stayed level"


def _how(ask: Ask, pages: Pages) -> list[str]:
    said = ask.settings
    return [
        f"The last {len(pages.months)} months of {DAYS} days each are looked at. A page is steady when none "
        f"of them is more than {said['percent']:g}% from its average, or {SPREAD} × the square root of it "
        "when that is more: counts vary by about that when nothing has changed.",
        "One that is well up on the three months before, or well down on its best of these, isn't steady. "
        "The rules are those of Rising pages and Pages losing clicks.",
        f"Pages that average fewer than {counted(said['clicks'], 'click')} a month are left out.",
        f"A month with a day missing is passed over, and a page needs {MONTHS_LEAST} that are whole.",
    ]


REPORT = Report(
    key=KEY,
    filters=("address", "impressions", "position"),
    title="Steady pages",
    about="Pages with stable clicks from month to month",
    order=600,
    work=work,
    card=card,
    settings=SETTINGS,
    dates=False,
)
