"""Rank tracking: where the site comes for the searches it follows, from Search Console's own figures. See
docs/decisions/0157."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from googledata import appearances, history, tracked
from googledata.sitepages import Period
from googledata.tracked import Daily, Tracked
from sites.models import Page

from . import following
from .by_position import BY_PAGE
from .following import Why
from .registry import Answer, Ask, Card, Choice, Column, Follows, Offer, Report, Row
from .rows import SEARCHES, add_addresses, narrowed, ordered, paged
from .words import counted, spelled, tenth

KEY = "rank-tracking"
# With more than this share of the days missing, two sets of dates can't be compared.
MISSING_MOST = 0.25
# Less than a place is within what an average moves by itself.
PLACE = 1
FIRST_PAGE = 10.5
OUT, IN = "out", "in"
ALL, UP, DOWN, UNSEEN = "all", "up", "down", "unseen"
NOT_LIVE = "This is the average where you appeared, not a live check."

SETTINGS = (
    Choice(
        "suggested",
        "Suggested target keywords",
        OUT,
        ((OUT, "Leave out"), (IN, "Follow")),
        help="Searches you chose and searches from briefs are always followed.",
    ),
    Choice(
        "moved",
        "Show",
        ALL,
        ((ALL, "All"), (UP, "Moved up"), (DOWN, "Moved down"), (UNSEEN, "Not seen")),
        help="By at least one place since the dates before.",
    ),
)

SOURCES: dict[Why, str] = {
    "added": "Someone chose to follow this",
    "chosen": "This is the target keyword chosen for the page",
    "brief": "Keyword from this page’s brief",
    "suggested": "This is the target keyword suggested for the page",
}


@dataclass(frozen=True)
class Found:
    rows: list[Row]
    # Whether the dates before can be compared with.
    compared: bool
    # Those without a position because too few of the days have come in to tell.
    unknown: frozenset[str] = frozenset()
    # Whether some days haven't come in for one that wasn't seen on the others.
    partly: bool = False


def _compared(ask: Ask) -> bool:
    """Whether enough of the days have come in, both now and before."""
    if len(ask.periods) < 2 or ask.first is None or ask.periods[1][0] < ask.first:
        return False
    if ask.periods[1][1] >= ask.periods[0][0]:
        return False
    missing = history.missing(ask.workspace, ask.site.id, ask.periods)
    return all(n <= MISSING_MOST * ((b - a).days + 1) for n, (a, b) in zip(missing, ask.periods, strict=True))


def _found(ask: Ask) -> Found:
    suggested_by = ask.last if ask.settings["suggested"] == IN else None
    wanted = following.followed(ask.workspace, ask.site.id, suggested_by)
    compared = _compared(ask)
    if not wanted or ask.first is None or ask.last is None:
        return Found([], compared)
    now, before = ask.periods[0], ask.periods[1] if compared else None
    over = (min(now[0], before[0]) if before else now[0], now[1])
    found = tracked.daily(ask.workspace, ask.site.id, (ask.first, ask.last), over, wanted)
    pages = Page.objects.in_workspace(ask.workspace).filter(id__in={one.page for one in wanted if one.page})
    address = dict(pages.values_list("id", "address"))
    gone = tracked.missing(ask.workspace, ask.site.id, now, wanted)
    most = MISSING_MOST * ((now[1] - now[0]).days + 1)
    rows, unknown, partly = [], set(), False
    for one, why in wanted.items():
        lacks = len(gone[one]) > most
        none = len(gone[one]) == (now[1] - now[0]).days + 1
        rows.append(
            _row(one, why, found[one], now, before, address.get(one.page, ""), len(gone[one]), lacks, none)
        )
        if rows[-1].values["position"] is None:
            if lacks:
                unknown.add(rows[-1].id)
            elif gone[one]:
                partly = True
    return Found(rows, compared, frozenset(unknown), partly)


def _row(
    one: Tracked,
    why: Why,
    daily: Daily,
    now: Period,
    before: Period | None,
    address: str,
    gone: int,
    lacks: bool,
    none: bool,
) -> Row:
    said, days = daily.over(now), daily.placed(now)
    was = daily.over(before)["position"] if before else None
    position = said["position"]
    # The newest of several as good, or as bad.
    best = min(days, key=lambda d: (days[d], -d.toordinal()), default=None)
    worst = max(days, key=lambda d: (days[d], d.toordinal()), default=None)
    seen = position is not None
    values: dict[str, Any] = {
        "of": "This page" if one.page else "Whole site",
        "position": position,
        "change": round(was - position, 1) if seen and was is not None else None,
        "best": round(days[best], 2) if best else None,
        "worst": round(days[worst], 2) if worst else None,
        # Google leaves rare searches out, so none at all isn't known to be 0.
        "days": len(days) if seen else None,
        "clicks": said["clicks"] if seen else None,
        "impressions": said["impressions"] if seen else None,
    }
    return Row(
        one.search,
        "query",
        values,
        address,
        _why(one, why, daily, days, best, worst, was, gone, lacks, none),
        id=f"{one.page or 'site'} {one.search}",
        follows=Follows(one.page),
    )


def _why(
    one: Tracked,
    why: Why,
    daily: Daily,
    days: dict[date, float],
    best: date | None,
    worst: date | None,
    was: float | None,
    gone: int,
    lacks: bool,
    none: bool,
) -> str:
    place = "The page" if one.page else "The site"
    if best is None and none:
        return (
            f"{SOURCES[why]}. There is no data for {place.lower()} on these dates, so whether it was "
            "seen isn't known. Check in settings that a Search Console property covers it."
        )
    if (best is None or worst is None) and lacks:
        return (
            f"{SOURCES[why]}. Too few of these days have been imported to say "
            f"whether {place.lower()} was seen."
        )
    if best is None or worst is None:
        when = "the imported days" if gone else "these dates"
        return (
            f"{SOURCES[why]}. {place} wasn't seen for it on {when}. Google leaves out rare searches, so "
            "it may have been shown a few times."
        )

    def on(day: date) -> str:
        times = counted(int(daily.days[day]["impressions"]), "time")
        return f"{tenth(days[day])} on {spelled(day)}, shown {times}"

    said = f"{SOURCES[why]}. {place} was seen for it on {counted(len(days), 'day')}. "
    if len(days) > 1:
        said += f"Its best day was {on(best)}. Its worst was {on(worst)}. "
    else:
        said += f"It was {on(best)}. "
    if was is not None:
        said += f"In the days before these, it averaged {tenth(was)}. "
    return said + NOT_LIVE


def _moved(row: Row, unknown: frozenset[str]) -> str:
    if row.id in unknown:
        return ""
    if row.values["position"] is None:
        return UNSEEN
    change = row.values["change"]
    if change is None or abs(change) < PLACE:
        return ""
    return UP if change > 0 else DOWN


def _card(found: Found) -> Card:
    total = len(found.rows)
    if not total:
        return Card(
            0, "searches followed", "Choose searches to follow, or set target keywords on your pages."
        )
    said = [_moved(row, found.unknown) for row in found.rows]
    up, down, unseen = said.count(UP), said.count(DOWN), said.count(UNSEEN)
    when = " on the imported days" if found.partly else ""
    lost = f" {unseen:,} {'wasn’t' if unseen == 1 else 'weren’t'} seen{when}." if unseen else ""
    if found.unknown:
        lost += f" Too few days have been imported for {len(found.unknown):,}."
    of = f"of {counted(total, 'search', 'searches')}"
    if not found.compared:
        first = sum(1 for r in found.rows if (r.values["position"] or FIRST_PAGE) < FIRST_PAGE)
        return Card(first, f"{of} at position 10 or higher", f"{NOT_LIVE}{lost}")
    return Card(up, f"{of} moved up a place or more", f"{down:,} moved down.{lost} {NOT_LIVE}")


def _suggested(ask: Ask) -> int:
    """How many more there are with the suggested ones."""
    return len(following.followed(ask.workspace, ask.site.id, ask.last))


def work(ask: Ask) -> Answer:
    found, listing = _found(ask), ask.listing
    show = ask.settings["moved"]
    rows = [r for r in found.rows if show == ALL or _moved(r, found.unknown) == show]
    match = narrowed(rows, listing)
    both = len({r.values["of"] for r in found.rows}) > 1
    offered = {"name", "position", "best", "worst", "days", "clicks", "impressions"}
    offered |= ({"change"} if found.compared else set()) | ({"of"} if both else set())
    sort = listing.sort if not listing.sort or listing.sort in offered or not _is_column(listing.sort) else ""
    down = listing.descending if sort else None
    sort = sort or "impressions"
    down = down if down is not None else sort not in ("name", "of", "position", "best", "worst")
    shown = paged(ordered(match, sort, down, ties="impressions"), listing)
    add_addresses(ask, [r for r in shown if not r.address])
    more = _suggested(ask) if not found.rows and ask.settings["suggested"] == OUT else 0
    return Answer(
        card=_card(found),
        columns=[
            *([Column("of", "Counts", "text", "One page, or all the site’s pages together")] if both else []),
            Column("position", "Position", "position", "The average where it appeared, on these dates"),
            *(
                [Column("change", "Change", "change", "Places up since the dates before. Below 0 is down.")]
                if found.compared
                else []
            ),
            Column("best", "Best day", "position", "The best average on one day"),
            Column("worst", "Worst day", "position", "The worst average on one day"),
            Column("days", "Days seen", help="How many of the days it was shown on"),
            Column("clicks", "Clicks"),
            Column("impressions", "Impressions"),
        ],
        rows=shown,
        total=len(match),
        sort=sort,
        descending=down,
        how=[
            "Positions are Google's own, from Search Console: the average of where the site appeared, each "
            "time it was shown, in every country and on every device. These aren't live checks, so today's "
            "ranking may differ.",
            "It goes back over everything stored, whenever a search was added. Choose longer dates for more.",
            "A page's target keyword is followed for that page. A search can be for the whole site too.",
            "Every time it was shown counts equally, so a day with one impression says little.",
        ],
        left_out=_left_out(ask, found),
        empty="No searches fit these settings" if found.rows else "No searches are followed yet",
        offer=Offer(f"Follow {counted(more, 'suggested keyword')}", {**ask.settings, "suggested": IN})
        if more
        else None,
    )


def _is_column(name: str) -> bool:
    """One it can have, even if not on these dates."""
    return name in ("of", "change")


def _left_out(ask: Ask, found: Found) -> list[str]:
    out = [
        "Google leaves out rare searches. One not seen may have been shown a few times, or not at all.",
        "The newest two or three days aren't here until Google has finished counting them.",
    ]
    whole = any(row.follows and row.follows.page is None for row in found.rows)
    if whole and appearances.only_by_page(ask.workspace, ask.site.id, (ask.first, ask.last)):
        out.append(BY_PAGE)
    if found.rows and not found.compared:
        out.insert(0, "There is too little data from before these dates to say what changed.")
    return out


REPORT = Report(
    key=KEY,
    filters=(*SEARCHES, "clicks", "impressions", "position"),
    title="Rank tracking",
    about="Average position for the searches you follow",
    order=1200,
    work=work,
    card=lambda ask: _card(_found(ask)),
    settings=SETTINGS,
    compare="previous",
)
