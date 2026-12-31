"""Close to the top: searches the site is shown for a little way down. See docs/decisions/0150."""

from __future__ import annotations

from typing import Any

from googledata import clickrate, keywords, opportunities, performance, query
from googledata.clickrate import GOAL
from googledata.models import Source

from .registry import Answer, Ask, Card, Column, Number, Offer, Report, Row
from .rows import matching, ordered, paged

KEY = "close-to-the-top"
# Fewer impressions than this and an average position says little about where a search comes.
FEWEST = 10
# Positions are given to two places, so one just outside can be shown as the limit itself.
_ROUNDED = 0.005

SETTINGS = (
    Number("first", "From position", lambda limits: limits.close_from, 1, 100, whole=False),
    Number("last", "To position", lambda limits: limits.close_to, 1, 100, whole=False),
    Number("impressions", "Fewest impressions", lambda limits: limits.close_impressions, 1, 1_000_000_000),
    Number(
        "goal",
        "Position to reach",
        GOAL,
        1,
        10,
        help="Extra clicks are estimated from how often people click on your site at this position.",
    ),
)


def _check(said: dict[str, Any]) -> str:
    if said["first"] > said["last"]:
        return "The first position can't be below the last"
    if said["goal"] >= said["first"]:
        return "The position to reach has to be above the first position"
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


def _extra(row: dict, rate: float | None) -> int | None:
    return None if rate is None else clickrate.more_clicks(row["clicks"], row["impressions"], rate)


def _searches(count: int) -> str:
    return "1 search" if count == 1 else f"{count:,} searches"


def _card(ask: Ask, found: list[dict], rate: float | None) -> Card:
    goal = ask.settings["goal"]
    if not found:
        return Card(0, "searches", "None was shown often enough at these positions.")
    if rate is None:
        few = "There is too little data to estimate the clicks they could bring."
        return Card(len(found), "search" if len(found) == 1 else "searches", few)
    extra = sum(_extra(row, rate) or 0 for row in found)
    start, end = ask.periods[0]
    label = f"more {'click' if extra == 1 else 'clicks'} in {(end - start).days + 1} days"
    which = "If this 1 search" if len(found) == 1 else f"If all {len(found):,} searches"
    return Card(extra, label, f"{which} reached position {goal}. An estimate.")


def card(ask: Ask) -> Card:
    found = _found(ask, ask.settings["impressions"])
    return _card(ask, found, _rate(ask) if found else None)


def work(ask: Ask) -> Answer:
    least, goal, listing = ask.settings["impressions"], ask.settings["goal"], ask.listing
    rate = _rate(ask)
    found = _found(ask, least)
    rows = [
        Row(
            row["query"],
            "query",
            {**{m: row[m] for m in query.METRICS}, "extra": _extra(row, rate)},
        )
        for row in found
    ]
    match = matching(rows, listing.search)
    sort = listing.sort or ("extra" if rate is not None else "impressions")
    down = listing.descending if listing.descending is not None else sort not in ("name", "position")
    shown = paged(ordered(match, sort, down, ties="impressions"), listing)
    asked = performance.Asked(Source.WEB, ask.periods[:1])
    best = performance.page_for(ask.workspace, ask.site.id, asked, [row.name for row in shown])
    for row in shown:
        row.address = best.get(row.name, "")
        row.why = _why(row.values, rate, goal)
    offer = None
    if not found and least > FEWEST and (more := len(_found(ask, FEWEST))):
        label = f"Show the {_searches(more)} with at least {FEWEST} impressions"
        offer = Offer(label, {**ask.settings, "impressions": FEWEST})
    extra = [Column("extra", "Extra clicks", help=f"An estimate, if it reached position {goal}")]
    return Answer(
        card=_card(ask, found, rate),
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
        empty=f"No searches at these positions with at least {least:,} impressions",
        offer=offer,
    )


def _why(values: dict[str, Any], rate: float | None, goal: int) -> str:
    shown, clicks = values["impressions"], values["clicks"]
    at = f"Position {values['position']:.1f}, with {shown:,} impression{'' if shown == 1 else 's'}."
    if rate is None:
        return f"{at} There is too little data to estimate the clicks it could bring."
    then = round(shown * rate)
    return (
        f"{at} At position {goal}, {shown:,} × {rate:.1%} is about {then:,} clicks. It gets {clicks:,} now."
    )


def _how(ask: Ask, rate: float | None) -> list[str]:
    said, goal = ask.settings, ask.settings["goal"]
    how = [
        f"Searches with an average position from {said['first']:g} to {said['last']:g}, shown at least "
        f"{said['impressions']:,} times.",
    ]
    if rate is None:
        return [
            *how,
            f"Extra clicks need at least {clickrate.SHOWN_LEAST:,} impressions and {clickrate.CLICKED_LEAST} "
            f"clicks at position {goal}, to know how often people click on your site there. There are fewer, "
            "so none are estimated.",
        ]
    return [
        *how,
        f"Extra clicks are each search's impressions × {rate:.1%}, less the clicks it gets now. That is your "
        f"site's own CTR at position {goal} on these dates.",
        "It is an estimate. What else Google shows for a search changes how many people click.",
    ]


def _left_out(ask: Ask) -> list[str]:
    """How much of the site's traffic Google gives no search for, which nothing here can show."""
    said = query.ask(ask.workspace, ask.site.id, _question(ask, limit=0))
    all_, named = said["whole"]["clicks"], said["matched"]["clicks"]
    out = ["Searches with an operator such as site: are left out."]
    if all_ > named:
        clicks = "click" if all_ == 1 else "clicks"
        out.insert(
            0,
            f"Google doesn't say what was searched for {all_ - named:,} of {all_:,} {clicks} on these dates.",
        )
    return out


REPORT = Report(
    key=KEY,
    title="Close to the top",
    about="Searches that a push could move up to where people click",
    order=100,
    work=work,
    card=card,
    settings=SETTINGS,
    check=_check,
)
