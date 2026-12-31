"""New and lost: what Google shows the site for now and didn't before, and the other way round. See
docs/decisions/0153."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Literal

from googledata import appearances, history

from .registry import Answer, Ask, Card, Choice, Column, Number, Report, Row
from .rows import add_addresses, matching, ordered, paged
from .words import counted, spelled

BOTH, NEW, LOST = "both", "new", "lost"
# With more than this share of the days missing, what is only not in yet would pass for lost.
MISSING_MOST = 0.25

SETTINGS = (
    Choice("show", "Show", BOTH, ((BOTH, "New and lost"), (NEW, "New"), (LOST, "Lost"))),
    # Shown about ten times and then not at all is more than chance.
    Number("impressions", "Fewest impressions", 10, 1, 1_000_000_000, help="In the dates it was shown."),
)


@dataclass
class Found:
    # Why nothing can be said.
    unknown: str = ""
    new: list[Row] = field(default_factory=list)
    lost: list[Row] = field(default_factory=list)
    # Pages that too much is missing for.
    unjudged: int = 0


def _unknown(ask: Ask) -> str:
    return "" if len(ask.periods) > 1 else "There are no figures for the dates before these to compare with."


def _too_many(missing: int, ask: Ask) -> bool:
    return missing > MISSING_MOST * ask.days


NOT_IN = "Too many days haven't come in yet to tell."


def _values(what: str, figures: dict) -> dict[str, Any]:
    return {"what": what, **{m: figures[m] for m in ("clicks", "impressions", "position")}}


def _searches(ask: Ask) -> Found:
    if why := _unknown(ask):
        return Found(why)
    now, before = ask.periods
    # They are next to each other, so this is both.
    gaps = history.gaps(ask.workspace, ask.site.id, [now, before])
    if any(_too_many(appearances.missing(ask.workspace, ask.site.id, gaps, p), ask) for p in (now, before)):
        return Found(NOT_IN)
    new, lost = appearances.changed(ask.workspace, ask.site.id, now, before, ask.settings["impressions"])
    return Found(
        new=[Row(text, "query", _values("New", figures)) for text, figures in new.items()],
        lost=[Row(text, "query", _values("Lost", figures)) for text, figures in lost.items()],
    )


def _pages(ask: Ask) -> Found:
    if why := _unknown(ask):
        return Found(why)
    gaps = history.gaps(ask.workspace, ask.site.id, ask.periods)
    found, judged = Found(), 0
    for page in history.by_page(ask.workspace, ask.site.id, ask.periods):
        now, was = page.figures
        gone = gaps.of(page.addresses)
        if any(_too_many(sum(a <= day <= b for day in gone), ask) for a, b in ask.periods):
            found.unjudged += 1
            continue
        judged += 1
        shown = max(now["impressions"], was["impressions"])
        if (now["impressions"] and was["impressions"]) or shown < ask.settings["impressions"]:
            continue
        kind, figures, to = ("New", now, found.new) if now["impressions"] else ("Lost", was, found.lost)
        to.append(Row(page.address, "page", _values(kind, figures), page.address))
    return Found(NOT_IN) if found.unjudged and not judged else found


def _card(ask: Ask, found: Found, one: str, many: str) -> Card:
    if found.unknown:
        return Card(None, "", found.unknown)
    show, days = ask.settings["show"], f"the {counted(ask.days, 'day')} before"
    new, lost = len(found.new), len(found.lost)
    more = f" {counted(found.unjudged, one, many)} can't be judged yet." if found.unjudged else ""
    if show == LOST:
        return Card(lost, f"lost {one if lost == 1 else many}", f"Shown in {days}, and not since.{more}")
    sentence = f"Not shown in {days}." if show == NEW else f"{lost:,} {'was' if lost == 1 else 'were'} lost."
    return Card(new, f"new {one if new == 1 else many}", f"{sentence}{more}")


def _why(ask: Ask, row: Row, last: tuple) -> str:
    was, latest = last
    (start, end), (_start, _end) = ask.periods
    shown = counted(row.values["impressions"], "time")
    lately = f"in the {counted(ask.days, 'day')} from {spelled(start)} to {spelled(end)}"
    if row.values["what"] == "New":
        why = f"Shown {shown} {lately}, and never in the {counted(ask.days, 'day')} before."
        if was:
            return f"{why} It isn't the first time: it was last shown on {spelled(was)}."
        since = f", which go back to {spelled(ask.first)}" if ask.first else ""
        return f"{why} It isn't in any figures from before then{since}."
    why = f"Shown {shown} in the {counted(ask.days, 'day')} before, and never {lately}."
    return f"{why} The last day was {spelled(latest)}." if latest and latest < start else why


def _answer(ask: Ask, found: Found, on: Literal["query", "page"], one: str, many: str) -> Answer:
    listing, show = ask.listing, ask.settings["show"]
    rows = [*(found.new if show != LOST else []), *(found.lost if show != NEW else [])]
    match = matching(rows, listing.search)
    sort = listing.sort or "impressions"
    down = listing.descending if listing.sort else None
    down = down if down is not None else sort not in ("name", "what", "position")
    shown = [replace(row) for row in paged(ordered(match, sort, down, ties="impressions"), listing)]
    if shown and ask.first and ask.last:
        held, names = (ask.first, ask.last), [row.name for row in shown]
        look = appearances.seen if on == "query" else appearances.pages_seen
        last = look(ask.workspace, ask.site.id, held, ask.periods[1][0], names)
        for row in shown:
            row.why = _why(ask, row, last.get(row.name, (None, None)))
    if on == "query":
        for period, what in zip(ask.periods, ("New", "Lost"), strict=False):
            add_addresses(replace(ask, periods=[period]), [r for r in shown if r.values["what"] == what])
    return Answer(
        card=_card(ask, found, one, many),
        columns=[
            Column("what", "New or lost", "text"),
            Column("clicks", "Clicks", help="In the dates it was shown"),
            Column("impressions", "Impressions", help="In the dates it was shown"),
            Column("position", "Position", "position", "In the dates it was shown"),
        ],
        rows=shown,
        total=len(match),
        sort=sort,
        descending=down,
        on=on,
        how=[] if found.unknown else _how(ask, one),
        left_out=[] if found.unknown else _left_out(found, on, one, many),
        empty=found.unknown.rstrip(".") or f"No {many} are new or lost on these dates",
    )


def _how(ask: Ask, one: str) -> list[str]:
    start, end = ask.periods[1]
    least = counted(ask.settings["impressions"], "time")
    return [
        f"These dates are set beside the {counted(ask.days, 'day')} before them, {spelled(start)} to "
        f"{spelled(end)}.",
        f"A {one} is new when it was shown at least {least} on these dates and never on the ones before. It "
        "is lost when it is the other way round.",
    ]


def _left_out(found: Found, on: str, one: str, many: str) -> list[str]:
    out = []
    if on == "query":
        out.append(
            "Google leaves out rare searches. One that got rarer can look lost, and one that got less rare "
            "can look new."
        )
    if found.unjudged:
        pages = counted(found.unjudged, f"{one} isn't", f"{many} aren't")
        out.append(f"{pages} judged, as too many of these days or the ones before haven't come in.")
    return out


SEARCHES = Report(
    key="new-and-lost-searches",
    title="New and lost searches",
    about="Searches your site has started or stopped appearing for",
    order=700,
    work=lambda ask: _answer(ask, _searches(ask), "query", "search", "searches"),
    card=lambda ask: _card(ask, _searches(ask), "search", "searches"),
    settings=SETTINGS,
    compare="previous",
)
PAGES = Report(
    key="new-and-lost-pages",
    title="New and lost pages",
    about="Pages that have started or stopped appearing in Google",
    order=800,
    work=lambda ask: _answer(ask, _pages(ask), "page", "page", "pages"),
    card=lambda ask: _card(ask, _pages(ask), "page", "pages"),
    settings=SETTINGS,
    compare="previous",
)
