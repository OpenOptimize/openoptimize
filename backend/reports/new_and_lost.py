"""New and lost: what Google shows the site for now and didn't before, and the other way round. See
docs/decisions/0153."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Literal

from googledata import appearances, history
from googledata.appearances import Shown

from .registry import Answer, Ask, Card, Choice, Column, Number, Report, Row
from .rows import SEARCHES as BY_QUERY
from .rows import add_addresses, narrowed, ordered, paged
from .words import counted, spelled

BOTH, NEW, LOST = "both", "new", "lost"
# With more than this share of the days missing, what is only not in yet would pass for lost.
MISSING_MOST = 0.25

SETTINGS = (
    Choice("show", "Show", BOTH, ((BOTH, "New and lost"), (NEW, "New"), (LOST, "Lost"))),
    # Shown about ten times and then not at all is more than chance.
    Number("impressions", "Minimum impressions", 10, 1, 1_000_000_000, help="In the dates it was shown."),
)


@dataclass(frozen=True)
class About:
    # How many of these days, and of the ones before, haven't come in for it.
    missing: tuple[int, int] = (0, 0)
    # None for a search.
    page: history.History | None = None


@dataclass
class Found:
    # Why nothing can be said.
    unknown: str = ""
    new: list[Row] = field(default_factory=list)
    lost: list[Row] = field(default_factory=list)
    # Those that too much is missing for.
    unjudged: int = 0
    # Those that would be new, or lost, but for what is missing.
    hidden_new: int = 0
    hidden_lost: int = 0
    # The most days missing for any that was judged.
    missing: tuple[int, int] = (0, 0)
    about: dict[str, About] = field(default_factory=dict)

    def hide(self, is_new: bool) -> None:
        if is_new:
            self.hidden_new += 1
        else:
            self.hidden_lost += 1

    def unknown_of(self, show: str) -> int:
        """How many can't be judged, of what is asked for."""
        return (
            self.unjudged
            + (self.hidden_new if show != LOST else 0)
            + (self.hidden_lost if show != NEW else 0)
        )


def _unknown(ask: Ask) -> str:
    # A year before is what is given when only that is held, and isn't what these are about.
    beside = len(ask.periods) > 1 and ask.periods[1][1] == ask.periods[0][0] - timedelta(days=1)
    return "" if beside else "There aren't enough days before these to compare with."


def _could_hide(gone: frozenset[date], ask: Ask, shown: Shown, is_new: bool) -> bool:
    """Whether it may have begun, or gone on, on a day that is missing from the other dates. Something shown
    every third day isn't known to be new until it has gone longer than that without being shown."""
    (start, _end), (_first, last) = ask.periods
    if is_new:
        near = max((day for day in gone if day <= last), default=None)
        between = (near, shown.first)
    else:
        near = min((day for day in gone if day >= start), default=None)
        between = (shown.last, near)
    if near is None:
        return False
    days = (between[0] + timedelta(days=n) for n in range(1, (between[1] - between[0]).days))
    return sum(day not in gone for day in days) < shown.wait(gone)


def _too_many(missing: int, ask: Ask) -> bool:
    return missing > MISSING_MOST * ask.days


NOT_IN = "Not enough days imported yet."


def _values(what: str, figures: dict) -> dict[str, Any]:
    return {"what": what, **{m: figures[m] for m in ("clicks", "impressions", "position")}}


def _searches(ask: Ask) -> Found:
    if why := _unknown(ask):
        return Found(why)
    now, before = ask.periods
    # Whose pages a search was for isn't always known, so any part of the site can hide one.
    parts = history.lacking(ask.workspace, ask.site.id, ask.periods)
    gone_now, gone_before = history.most_of(parts, ask.periods)
    if _too_many(max(gone_now, gone_before), ask):
        return Found(NOT_IN)
    new, lost = appearances.changed(ask.workspace, ask.site.id, now, before, ask.settings["impressions"])
    found, all_gone = Found(missing=(gone_now, gone_before)), frozenset().union(*parts)
    for is_new, those, to in ((True, new, found.new), (False, lost, found.lost)):
        period = now if is_new else before
        shown = appearances.shown_in(ask.workspace, ask.site.id, period, those) if all_gone and those else {}
        for text, figures in those.items():
            if text in shown and _could_hide(all_gone, ask, shown[text], is_new):
                found.hide(is_new)
                continue
            to.append(Row(text, "query", _values("New" if is_new else "Lost", figures)))
            found.about[text] = About(found.missing)
    return found


def _pages(ask: Ask) -> Found:
    if why := _unknown(ask):
        return Found(why)
    gaps = history.gaps(ask.workspace, ask.site.id, ask.periods)
    found, judged, most = Found(), 0, [0, 0]
    changed: list[tuple[history.History, bool, frozenset[date], list[int]]] = []
    for page in history.by_page(ask.workspace, ask.site.id, ask.periods):
        now, was = page.figures
        gone = gaps.of(page.addresses)
        missing = history.most_of([gone], ask.periods)
        if _too_many(max(missing), ask):
            found.unjudged += 1
            continue
        judged += 1
        most = [max(pair) for pair in zip(most, missing, strict=True)]
        shown = max(now["impressions"], was["impressions"])
        if (now["impressions"] and was["impressions"]) or shown < ask.settings["impressions"]:
            continue
        changed.append((page, bool(now["impressions"]), gone, missing))
    # When each address of the new ones was shown, and of the lost ones. A site can have far more pages than
    # these, so it is only asked of them.
    shown_in: dict[bool, dict[str, Shown]] = {}
    for is_new, period in zip((True, False), ask.periods, strict=True):
        doubted = {
            a for page, new, gone, _missing in changed if new == is_new and gone for a in page.addresses
        }
        if doubted:
            shown_in[is_new] = appearances.pages_shown_in(ask.workspace, ask.site.id, period, doubted)
    for page, is_new, gone, missing in changed:
        now, was = page.figures
        kind, figures, to = ("New", now, found.new) if is_new else ("Lost", was, found.lost)
        if gone:
            days = [shown_in[is_new][address] for address in page.addresses if address in shown_in[is_new]]
            if days and _could_hide(gone, ask, Shown(frozenset().union(*(d.days for d in days))), is_new):
                found.hide(is_new)
                continue
        found.about[page.address] = About((missing[0], missing[1]), page)
        to.append(Row(page.address, "page", _values(kind, figures), page.address))
    found.missing = (most[0], most[1])
    return Found(NOT_IN) if found.unjudged and not judged else found


def _card(ask: Ask, found: Found, one: str, many: str) -> Card:
    if found.unknown:
        return Card(None, "", found.unknown)
    show, days = ask.settings["show"], f"the {counted(ask.days, 'day')} before"
    new, lost = len(found.new), len(found.lost)
    unknown = found.unknown_of(show)
    more = f" {counted(unknown, one, many)} can't be judged yet." if unknown else ""
    if show == LOST:
        return Card(
            lost, f"lost {one if lost == 1 else many}", f"Shown in {days}, and not on these dates.{more}"
        )
    gone = f"{lost:,} {'was' if lost == 1 else 'were'}" if lost else "None was"
    sentence = f"Not shown in {days}." if show == NEW else f"{gone} lost."
    return Card(new, f"new {one if new == 1 else many}", f"{sentence}{more}")


def _gone(count: int) -> str:
    return f" {count:,} of those days {'has' if count == 1 else 'have'}n't been imported." if count else ""


def _why(ask: Ask, row: Row, about: About, last: tuple[date | None, date | None]) -> str:
    was, latest = last
    (start, end), (_start, _end) = ask.periods
    shown = counted(row.values["impressions"], "time")
    lately = f"in the {counted(ask.days, 'day')} from {spelled(start)} to {spelled(end)}"
    if row.values["what"] == "New":
        why = f"Shown {shown} {lately}, and never in the {counted(ask.days, 'day')} before."
        why += _gone(about.missing[1])
        if was:
            return f"{why} It isn't the first time: it was last shown on {spelled(was)}."
        since = f", which go back to {spelled(ask.first)}" if ask.first else ""
        return f"{why} It isn't in any data from before then{since}."
    why = f"Shown {shown} in the {counted(ask.days, 'day')} before, and never {lately}."
    why += _gone(about.missing[0])
    return f"{why} The last day was {spelled(latest)}." if latest and latest < start else why


def _answer(ask: Ask, found: Found, on: Literal["query", "page"], one: str, many: str) -> Answer:
    listing, show = ask.listing, ask.settings["show"]
    rows = [*(found.new if show != LOST else []), *(found.lost if show != NEW else [])]
    match = narrowed(rows, listing)
    sort = listing.sort or "impressions"
    down = listing.descending if listing.sort else None
    down = down if down is not None else sort not in ("name", "what", "position")
    shown = [replace(row) for row in paged(ordered(match, sort, down, ties="impressions"), listing)]
    if shown and ask.first and ask.last:
        about, held = [found.about[row.name] for row in shown], (ask.first, ask.last)
        asked = (ask.workspace, ask.site.id, held, ask.periods[1][0])
        if on == "query":
            last = appearances.seen(*asked, [row.name for row in shown])
        else:
            last = appearances.pages_seen(*asked, [a.page for a in about if a.page])
        for row, its in zip(shown, about, strict=True):
            row.why = _why(ask, row, its, last.get(row.name, (None, None)))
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
        left_out=[] if found.unknown else _left_out(found, show, on, one, many),
        empty=found.unknown.rstrip(".") or f"No {many} are new or lost on these dates",
    )


def _how(ask: Ask, one: str) -> list[str]:
    start, end = ask.periods[1]
    least = counted(ask.settings["impressions"], "time")
    return [
        f"These dates are set beside the {counted(ask.days, 'day')} before them, {spelled(start)} to "
        f"{spelled(end)}.",
        f"A {one} is new when it was shown at least {least} on these dates and never on the ones before. It "
        "is lost if it was shown that often before but never on these dates.",
    ]


def _left_out(found: Found, show: str, on: str, one: str, many: str) -> list[str]:
    out = []
    if on == "query":
        out.append(
            "Google leaves out rare searches. One that got rarer can look lost, and one that got less rare "
            "can look new."
        )
        out.append("Searches with an operator, such as site:, are left out.")
    if any(found.missing):
        now, before = found.missing
        out.append(
            f"Up to {now:,} of these days and {before:,} of the ones before "
            f"haven't been imported. Anything shown "
            "only on those days is missing."
        )
    if unknown := found.unknown_of(show):
        pages = counted(unknown, f"{one} isn't", f"{many} aren't")
        out.append(
            f"{pages} judged. Too many days haven't been imported, or the ones missing are right where "
            f"{'it' if unknown == 1 else 'they'} would have started or stopped."
        )
    return out


SEARCHES = Report(
    key="new-and-lost-searches",
    filters=(*BY_QUERY, "clicks", "impressions", "position"),
    title="New and lost searches",
    about="Searches you started or stopped ranking for",
    order=700,
    work=lambda ask: _answer(ask, _searches(ask), "query", "search", "searches"),
    card=lambda ask: _card(ask, _searches(ask), "search", "searches"),
    settings=SETTINGS,
    compare="previous",
)
PAGES = Report(
    key="new-and-lost-pages",
    filters=("address", "clicks", "impressions", "position"),
    title="New and lost pages",
    about="Pages that have started or stopped appearing in Google",
    order=800,
    work=lambda ask: _answer(ask, _pages(ask), "page", "page", "pages"),
    card=lambda ask: _card(ask, _pages(ask), "page", "pages"),
    settings=SETTINGS,
    compare="previous",
)
