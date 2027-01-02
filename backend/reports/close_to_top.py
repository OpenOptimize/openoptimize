"""Close to the top: searches the site is shown for a little way down. See docs/decisions/0150."""

from __future__ import annotations

from typing import Any

from googledata import clickrate, keywords, opportunities, performance, query
from googledata.clickrate import GOAL
from googledata.models import Source

from .registry import Answer, Ask, Card, Column, Number, Offer, Report, Row
from .rows import SEARCHES, add_addresses, narrowed, ordered, paged
from .words import counted, percent, tenth

KEY = "close-to-the-top"
# Fewer impressions than this and an average position says little about where a search comes.
FEWEST = 10
# Positions are given to two places, so one just outside can be shown as the limit itself.
_ROUNDED = 0.005

NOT_IN = Card(None, "", "The searches on these dates haven't been imported yet.")

SETTINGS = (
    Number("first", "From position", lambda limits: limits.close_from, 1, 100, whole=False),
    Number("last", "To position", lambda limits: limits.close_to, 1, 100, whole=False),
    Number("impressions", "Minimum impressions", lambda limits: limits.close_impressions, 1, 1_000_000_000),
    Number(
        "goal",
        "Target position",
        GOAL,
        1,
        10,
        help="Extra clicks are estimated from how often people click on your site at this position.",
    ),
)


def _check(said: dict[str, Any]) -> str:
    if said["first"] > said["last"]:
        return "“From” must be a better position than “To”"
    return ""


def _question(ask: Ask, **more: Any) -> query.Question:
    start, end = ask.periods[0]
    return query.Question(source=Source.WEB, start=start, end=end, by=["query"], **more)


def _found(ask: Ask, least: int) -> list[dict]:
    """The searches in reach. An operator is someone looking at the site, not for it."""
    first, last = ask.settings["first"], ask.settings["last"]
    question = _question(
        ask,
        limits=[
            query.Limit("position", at_least=first - _ROUNDED, at_most=last + _ROUNDED),
            query.Limit("impressions", at_least=least),
        ],
        sort="impressions",
        limit=performance.EVERY,
    )
    return [
        row
        for row in query.ask(ask.workspace, ask.site.id, question)["rows"]
        if opportunities.is_close(row["position"], row["impressions"], first, last, least)
        and not keywords.has_operators(row["query"])
    ]


def _rate(ask: Ask) -> float | None:
    return clickrate.clicked_at(ask.workspace, ask.site.id, ask.periods[0], ask.settings["goal"])


def _extra(row: dict, rate: float | None, goal: int) -> int | None:
    """None for one that is there already, as nothing is known of what more it could get."""
    if rate is None or row["position"] <= goal:
        return None
    return clickrate.more_clicks(row["clicks"], row["impressions"], rate)


def _card(ask: Ask, found: list[dict], rate: float | None) -> Card:
    goal = ask.settings["goal"]
    if not found:
        return Card(0, "searches", "No searches at these positions have enough impressions.")
    if rate is None:
        few = "There is too little data to estimate the clicks they could bring."
        return Card(len(found), "search" if len(found) == 1 else "searches", few)
    below = [extra for row in found if (extra := _extra(row, rate, goal)) is not None]
    if not below:
        there = f"{'It is' if len(found) == 1 else 'All are'} at position {goal} or higher already."
        return Card(len(found), "search" if len(found) == 1 else "searches", there)
    if len(below) < len(found):
        which = f"If the {counted(len(below), 'search', 'searches')} below it"
    else:
        which = "If this 1 search" if len(below) == 1 else f"If all {len(below):,} searches"
    label = f"more {'click' if sum(below) == 1 else 'clicks'} in {counted(ask.days, 'day')}"
    return Card(sum(below), label, f"{which} reached position {goal}. An estimate.")


def _unknown(ask: Ask) -> bool:
    """Whether what was searched on these dates isn't in, which isn't that nothing was."""
    return performance.absent(query.ask(ask.workspace, ask.site.id, _question(ask, limit=0)))


def card(ask: Ask) -> Card:
    found = _found(ask, ask.settings["impressions"])
    if not found and _unknown(ask):
        return NOT_IN
    return _card(ask, found, _rate(ask) if found else None)


def work(ask: Ask) -> Answer:
    least, goal, listing = ask.settings["impressions"], ask.settings["goal"], ask.listing
    rate = _rate(ask)
    found = _found(ask, least)
    unknown = not found and _unknown(ask)
    rows = [
        Row(
            row["query"],
            "query",
            {**{m: row[m] for m in query.METRICS}, "extra": _extra(row, rate, goal)},
        )
        for row in found
    ]
    match = narrowed(rows, listing)
    # Its own order when there is nothing to sort that column by on these dates.
    known = listing.sort and (listing.sort != "extra" or rate is not None)
    sort = listing.sort if known else ("extra" if rate is not None else "impressions")
    down = listing.descending if known else None
    down = down if down is not None else sort not in ("name", "position")
    shown = paged(ordered(match, sort, down, ties="impressions"), listing)
    add_addresses(ask, shown)
    for row in shown:
        row.why = _why(row.values, rate, goal)
    offer = None
    if not found and least > FEWEST and (more := len(_found(ask, FEWEST))):
        label = f"Show the {counted(more, 'search', 'searches')} with at least {FEWEST} impressions"
        offer = Offer(label, {**ask.settings, "impressions": FEWEST})
    extra = [Column("extra", "Extra clicks", help=f"An estimate, if it reached position {goal}")]
    return Answer(
        card=NOT_IN if unknown else _card(ask, found, rate),
        columns=[
            *(extra if rate is not None else []),
            Column("clicks", "Clicks"),
            Column("impressions", "Impressions"),
            Column("ctr", "CTR", "percent"),
            Column("position", "Position", "position"),
        ],
        rows=shown,
        total=len(match),
        sort=sort,
        descending=down,
        how=_how(ask, rate),
        left_out=_left_out(ask),
        empty="The searches on these dates haven't been imported yet"
        if unknown
        else f"No searches at these positions with at least {counted(least, 'impression')}",
        offer=offer,
    )


def _why(values: dict[str, Any], rate: float | None, goal: int) -> str:
    shown, clicks = values["impressions"], values["clicks"]
    at = f"Position {tenth(values['position'])}, with {counted(shown, 'impression')}."
    if rate is None:
        return f"{at} There is too little data to estimate the clicks it could bring."
    if values["extra"] is None:
        return f"{at} It is at position {goal} or higher already, so there is no estimate."
    then = counted(round(shown * rate), "click")
    return f"{at} At position {goal}, {shown:,} × {percent(rate)} is about {then}. It gets {clicks:,} now."


def _how(ask: Ask, rate: float | None) -> list[str]:
    said, goal = ask.settings, ask.settings["goal"]
    how = [
        f"Searches with an average position from {said['first']:g} to {said['last']:g}, shown at least "
        f"{counted(said['impressions'], 'time')}.",
    ]
    if rate is None:
        return [
            *how,
            f"Extra clicks need at least {clickrate.SHOWN_LEAST:,} impressions and {clickrate.CLICKED_LEAST} "
            f"clicks at position {goal}, to know how often people click on your site "
            f"there. You don't have enough data yet, "
            "so there's no estimate.",
        ]
    return [
        *how,
        f"Extra clicks are each search's impressions × {percent(rate)}, less the clicks it gets now. That is "
        f"your site's own CTR at position {goal} on these dates.",
        "It is an estimate. What else Google shows for a search changes how many people click.",
    ]


def _left_out(ask: Ask) -> list[str]:
    """How much of the site's traffic Google gives no search for, which nothing here can show."""
    said = query.ask(ask.workspace, ask.site.id, _question(ask, limit=0))
    out = ["Searches with an operator such as site: are left out."]
    if not said["whole"] or not said["matched"]:
        return out
    all_, named = said["whole"]["clicks"], said["matched"]["clicks"]
    if all_ > named:
        of = f"{all_ - named:,} of {counted(all_, 'click')}"
        out.insert(0, f"Google doesn't say what was searched for {of} on these dates.")
    return out


REPORT = Report(
    key=KEY,
    filters=(*SEARCHES, "clicks", "impressions", "ctr", "position"),
    title="Close to the top",
    about="Searches just below the top results, where a small gain could bring more clicks",
    order=100,
    work=work,
    card=card,
    settings=SETTINGS,
    check=_check,
)
