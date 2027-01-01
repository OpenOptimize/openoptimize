"""Low CTR for its position: searches clicked far less than the site's others at the same position.
See docs/decisions/0151."""

from __future__ import annotations

from typing import Any

from googledata import clickrate, keywords, performance, query
from googledata.models import Source

from .registry import Answer, Ask, Card, Column, Number, Report, Row
from .rows import SEARCHES, add_addresses, narrowed, ordered, paged
from .words import counted, percent, tenth

KEY = "low-ctr"
# The clicks a search should have had. Below this, getting half of them can be chance.
EXPECTED_LEAST = 10
# Lower down than this hardly anyone clicks, whatever the title says.
DEEPEST = 20

SETTINGS = (
    Number(
        "share",
        "At most this % of the usual CTR",
        50,
        1,
        90,
        help="The usual CTR is what most of your site's searches get at the same position.",
    ),
    Number("impressions", "Fewest impressions", lambda limits: limits.close_impressions, 10, 1_000_000_000),
    Number("last", "Down to position", 10, 1, DEEPEST, whole=False),
)


def _searches(ask: Ask) -> list[dict]:
    start, end = ask.periods[0]
    question = query.Question(
        source=Source.WEB,
        start=start,
        end=end,
        by=["query"],
        limits=[
            query.Limit("position", below=DEEPEST + 0.5),
            query.Limit("impressions", at_least=ask.settings["impressions"]),
        ],
        sort="impressions",
        limit=performance.EVERY,
    )
    rows = query.ask(ask.workspace, ask.site.id, question)["rows"]
    return [r for r in rows if r["position"] is not None and not keywords.has_operators(r["query"])]


def _found(ask: Ask) -> tuple[list[Row], dict[int, float], bool]:
    """Those listed, the usual CTR at each position, and whether any search could be judged by it."""
    searches = _searches(ask)
    curve = clickrate.usual((r["position"], r["clicks"], r["impressions"]) for r in searches)
    rows, judged = [], False
    for r in searches:
        usual = clickrate.usual_at(curve, r["position"])
        if usual is None or r["position"] > ask.settings["last"]:
            continue
        expected = r["impressions"] * usual
        if expected < EXPECTED_LEAST:
            continue
        judged = True
        if r["clicks"] * 100 > expected * ask.settings["share"]:
            continue
        values = {m: r[m] for m in query.METRICS}
        rows.append(
            Row(r["query"], "query", {**values, "usual": usual, "missed": round(expected) - r["clicks"]})
        )
    return rows, curve, judged


def _card(ask: Ask, found: list[Row], judged: bool) -> Card:
    if not judged:
        return Card(None, "", "Too few searches were shown often enough to tell a low CTR from chance.")
    if not found:
        return Card(0, "searches", "None is clicked far less than your others at its position.")
    missed = sum(r.values["missed"] for r in found)
    which = (
        "1 search is" if len(found) == 1 else f"{len(found):,} searches are"
    ) + " clicked far less than your others at the same position."
    label = f"{'click' if missed == 1 else 'clicks'} below usual in {counted(ask.days, 'day')}"
    return Card(missed, label, which)


def card(ask: Ask) -> Card:
    found, _curve, judged = _found(ask)
    return _card(ask, found, judged)


def work(ask: Ask) -> Answer:
    found, curve, judged = _found(ask)
    listing = ask.listing
    match = narrowed(found, listing)
    sort = listing.sort or "missed"
    down = listing.descending if listing.descending is not None else sort not in ("name", "position")
    shown = paged(ordered(match, sort, down, ties="impressions"), listing)
    add_addresses(ask, shown)
    for row in shown:
        row.why = _why(row.values)
    least = ask.settings["impressions"]
    return Answer(
        card=_card(ask, found, judged),
        columns=[
            Column("missed", "Below usual", help="The clicks it would have had at your site's usual CTR"),
            Column("ctr", "CTR", "percent"),
            Column("usual", "Usual CTR", "percent", "What most of your site's searches get at this position"),
            Column("clicks", "Clicks"),
            Column("impressions", "Impressions"),
            Column("position", "Position", "position"),
        ],
        rows=shown,
        total=len(match),
        sort=sort,
        descending=down,
        how=_how(ask, curve),
        left_out=[
            "Search Console doesn't say what else was on the results page. An AI Overview, ads or a map can "
            "take clicks from a page that has nothing wrong with it.",
            f"Searches shown fewer than {counted(least, 'time')} are left out, and so are those with an "
            "operator such as site:.",
        ],
        empty="No searches are clicked far less than usual"
        if judged
        else "Too little data to tell a low CTR from chance",
    )


def _why(values: dict[str, Any]) -> str:
    usual, shown = values["usual"], values["impressions"]
    return (
        f"At position {tenth(values['position'])}, your site's usual CTR is {percent(usual)}. This search "
        f"has {percent(values['clicks'] / shown)}: {counted(values['clicks'], 'click')} from "
        f"{counted(shown, 'impression')}, where about {round(shown * usual):,} would be usual. The title or "
        "description may not say what people want. Or Google shows something else first, such as an AI "
        "Overview or ads, which Search Console doesn't report."
    )


def _how(ask: Ask, curve: dict[int, float]) -> list[str]:
    said = ask.settings
    needs = f"at least {clickrate.SEARCHES_LEAST} searches shown {said['impressions']:,} times or more"
    if not curve:
        return [f"A usual CTR needs {needs} at about the same position. There is no position with as many."]
    known = ", ".join(
        f"{at} ({percent(rate)})" for at, rate in sorted(curve.items()) if at <= said["last"] + 0.5
    )
    return [
        "The usual CTR at a position comes from your site's own searches there. The quarter with the highest "
        "CTR and the quarter with the lowest are set aside, and the rest are added up, so a few searches for "
        f"your own name don't raise it. It needs {needs}.",
        f"It is known at these positions: {known}." if known else "It isn't known at any of these positions.",
        f"A search is listed when it gets {said['share']}% of the usual clicks or fewer, and at least "
        f"{EXPECTED_LEAST} would be usual. With fewer, it can be chance.",
    ]


REPORT = Report(
    key=KEY,
    filters=(*SEARCHES, "clicks", "impressions", "ctr", "position"),
    title="Low CTR for its position",
    about="Searches clicked far less than your others at the same position",
    order=200,
    work=work,
    card=card,
    settings=SETTINGS,
)
