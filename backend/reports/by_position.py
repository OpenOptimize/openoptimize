"""Searches by position: how many the site appears for, and how far up. See docs/decisions/0154."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from googledata import appearances, history
from googledata.history import DAYS
from googledata.performance import BANDS
from googledata.sitepages import Period

from .models import SearchCount
from .registry import Answer, Ask, Card, Choice, Column, Number, Report, Row, Stack, Step
from .rows import SEARCHES, add_addresses, narrowed, ordered, paged
from .words import counted, tenth

KEY = "searches-by-position"
# With more than this share of its days missing, a column would look like a fall.
MISSING_MOST = 0.25
MONTH, WEEK = "28", "7"
LEAST = 1
ALL, UP, DOWN = "all", "up", "down"
NAMES = dict(zip(BANDS, ("1 to 3", "4 to 10", "11 to 20", "21 and lower"), strict=True))
ORDER = list(BANDS)

SETTINGS = (
    Choice("step", "Each column", MONTH, ((MONTH, "28 days"), (WEEK, "A week, from Monday"))),
    Choice("band", "Position", ALL, ((ALL, "Any"), *NAMES.items())),
    Choice(
        "moved",
        "Moved",
        ALL,
        ((ALL, "Any"), (UP, "Up a group"), (DOWN, "Down a group")),
        help="Since the 28 days before.",
    ),
    Number("impressions", "Fewest impressions", LEAST, 1, 1_000_000_000, help="To be counted in a column."),
)


BY_PAGE = (
    "The site's own figures for searches aren't here for every day stored, so a search is counted once for "
    "each page shown. Beside the table it can have fewer impressions and another position."
)


@dataclass(frozen=True)
class Found:
    rows: list[Row]
    # How many are in each group in the last 28 days, and in those before. None when too much is missing.
    now: Counter | None
    before: Counter | None
    # How many groups down each search has gone, or up when it is less than 0. Only for those in both.
    moved: dict[str, int]


def _whole(ask: Ask, periods: list) -> list[bool]:
    """Whether enough of each one's days have come in."""
    missing = history.missing(ask.workspace, ask.site.id, periods)
    return [n <= MISSING_MOST * ((b - a).days + 1) for n, (a, b) in zip(missing, periods, strict=True)]


def _found(ask: Ask) -> Found:
    now, before = ask.periods[0], _before(ask)
    least = ask.settings["impressions"]
    held = ask.first is not None and before[0] >= ask.first
    whole = _whole(ask, [now, before]) if held else [*_whole(ask, [now]), False]
    moved: dict[str, int] = {}
    rows, counts = [], (Counter(), Counter())
    held_all = (ask.first, ask.last)
    for text, said in appearances.searches(ask.workspace, ask.site.id, now, before, over=held_all).items():
        was = said["previous"]
        bands = [
            appearances.band_of(figures["average"], BANDS)
            if figures["impressions"] >= least and figures["average"] is not None
            else None
            for figures in (said, was)
        ]
        for count, band in zip(counts, bands, strict=True):
            if band:
                count[band] += 1
        if bands[0]:
            values = {
                "band": NAMES[bands[0]],
                "position": said["position"],
                "before": was["position"] if whole[1] and bands[1] else None,
                "clicks": said["clicks"],
                "impressions": said["impressions"],
            }
            if whole[1] and bands[1]:
                moved[text] = ORDER.index(bands[0]) - ORDER.index(bands[1])
            rows.append(Row(text, "query", values, why=_why(ask, said, was if bands[1] else None, whole[1])))
    return Found(rows, counts[0] if whole[0] else None, counts[1] if whole[1] else None, moved)


def _before(ask: Ask):
    start = ask.periods[0][0]
    return start - timedelta(days=DAYS), start - timedelta(days=1)


def _why(ask: Ask, said: dict, was: dict | None, known: bool) -> str:
    why = (
        f"It was shown {counted(said['impressions'], 'time')} in the last {DAYS} days, at position "
        f"{tenth(said['position'])} on average."
    )
    if not known:
        return why
    if was is None:
        fewest = ask.settings["impressions"]
        few = "wasn't shown" if fewest == 1 else f"was shown fewer than {counted(fewest, 'time')}"
        return f"{why} It {few} in the {DAYS} days before."
    return f"{why} In the {DAYS} days before, it was {tenth(was['position'])}."


def _card(found: Found) -> Card:
    if found.now is None:
        return Card(None, "", "Too many days haven't come in yet to tell.")
    total = found.now.total()
    first = found.now[ORDER[0]] + found.now[ORDER[1]]
    sentence = f"{first:,} {'is' if first == 1 else 'are'} on the first page, at position 10 or higher."
    if found.before is not None:
        more = total - found.before.total()
        change = "As many as" if not more else f"{abs(more):,} {'more' if more > 0 else 'fewer'} than"
        sentence += f" {change} the {DAYS} days before."
    return Card(total, f"{'search' if total == 1 else 'searches'} in {DAYS} days", sentence)


def _steps(ask: Ask, days: int) -> list[Period]:
    """The last is the last 28 days, so that it is what the table has. A week is from Monday to Sunday, so
    that one that is over stays as it is."""
    last = ask.last if days == DAYS else ask.last - timedelta(days=ask.last.isoweekday() % 7)
    count = ((last - ask.first).days + 1) // days
    ends = [last - timedelta(days=days * n) for n in reversed(range(count))]
    return [(end - timedelta(days=days - 1), end) for end in ends]


def _chart(ask: Ask) -> Stack | None:
    if ask.first is None or ask.last is None:
        return None
    days, least = int(ask.settings["step"]), ask.settings["impressions"]
    periods = _steps(ask, days)
    if len(periods) < 2:
        return None
    own = SearchCount.objects.in_workspace(ask.workspace).filter(site=ask.site)
    kept = dict(own.values_list("mark", "counts"))
    held, bands = (ask.first, ask.last), list(BANDS.values())
    found = appearances.in_bands(ask.workspace, ask.site.id, periods, bands, least, held, kept)
    # Any other fewest is one person's question for now.
    if least == LEAST and any(b.fresh for b in found):
        ask.keep.append(lambda: _keep(ask, days, found))
    missing = history.missing(ask.workspace, ask.site.id, periods)
    steps = [
        Step(b.period[0].isoformat(), b.period[1].isoformat(), b.counts if can else None, gone > 0)
        for b, gone in zip(found, missing, strict=True)
        for can in [gone <= MISSING_MOST * days]
    ]
    return Stack("Searches", [f"Position {name}" for name in NAMES.values()], steps)


def _keep(ask: Ask, days: int, found: list[appearances.Bands]) -> None:
    rows = SearchCount.objects.in_workspace(ask.workspace).filter(site=ask.site)
    # The 28 days move along each day, and those of the day before are never asked for again.
    now = {b.period for b in found}
    own = [(id_, (a, b)) for id_, a, b in rows.values_list("id", "start", "end") if (b - a).days + 1 == days]
    rows.filter(id__in=[id_ for id_, period in own if period not in now]).delete()
    SearchCount.objects.bulk_create(
        [
            SearchCount(
                workspace=ask.workspace,
                site=ask.site,
                start=b.period[0],
                end=b.period[1],
                mark=b.mark,
                counts=b.counts,
            )
            for b in found
            if b.fresh
        ],
        update_conflicts=True,
        unique_fields=["site", "start", "end"],
        update_fields=["mark", "counts"],
    )


def _is_listed(row: Row, found: Found, settings: dict[str, Any]) -> bool:
    if settings["band"] != ALL and row.values["band"] != NAMES[settings["band"]]:
        return False
    if settings["moved"] == ALL:
        return True
    moved = found.moved.get(row.name, 0)
    return moved < 0 if settings["moved"] == UP else moved > 0


def work(ask: Ask) -> Answer:
    found, listing = _found(ask), ask.listing
    match = narrowed([r for r in found.rows if _is_listed(r, found, ask.settings)], listing)
    # Its names don't go in order of the alphabet.
    sort = "position" if listing.sort == "band" else listing.sort or "impressions"
    down = listing.descending if listing.sort else None
    down = down if down is not None else sort not in ("name", "position", "before")
    shown = paged(ordered(match, sort, down, ties="impressions"), listing)
    add_addresses(ask, shown)
    least = counted(ask.settings["impressions"], "time")
    return Answer(
        card=_card(found),
        columns=[
            Column("position", "Position", "position", "On average, in the last 28 days"),
            Column("before", "Before", "position", "In the 28 days before those"),
            Column("clicks", "Clicks"),
            Column("impressions", "Impressions"),
        ],
        rows=shown,
        total=len(match),
        sort=sort,
        descending=down,
        how=[
            f"Each search shown at least {least} in a column is counted once in it, at its average position "
            "over those days. Every time it was shown counts equally.",
            "Position 3 means up to 3.4, which rounds to 3, and so on for 10 and 20.",
            "The more days in a column, the more searches turn up in it, so only columns of the same length "
            "can be compared.",
        ],
        left_out=[
            *(
                [BY_PAGE]
                if appearances.only_by_page(ask.workspace, ask.site.id, (ask.first, ask.last))
                else []
            ),
            "Google leaves out rare searches, so the site appears for more than these.",
            "Searches with an operator, such as site:, are left out.",
        ],
        empty="No searches fit these settings" if found.rows else "The site wasn't shown for any searches",
    )


REPORT = Report(
    key=KEY,
    filters=(*SEARCHES, "clicks", "impressions", "position"),
    title="Searches by position",
    about="How many searches you appear for, and how far up",
    order=900,
    work=work,
    card=lambda ask: _card(_found(ask)),
    chart=_chart,
    settings=SETTINGS,
    dates=False,
)
