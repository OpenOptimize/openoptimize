"""Pages competing for one search: Google shows several of the site's pages for it and hasn't settled
on one. See docs/decisions/0152."""

from __future__ import annotations

from dataclasses import dataclass

from googledata import shared_searches
from googledata.shared_searches import Shared

from .registry import Answer, Ask, Card, Choice, Column, Number, Offer, Report, Row, Turns
from .rows import matching, ordered, paged
from .words import counted

KEY = "competing-pages"
# Up here the site has more than one of the best places, which is good.
TOP = 3
# How much of the time, or of each country, is one page's before it counts as settled.
SETTLED = 80
# With fewer days than this for the others, changing over is chance.
TURNS_LEAST = 3
OUT, IN = "out", "in"
VERDICTS = {
    "turns": "Taking turns",
    "top": "All at the top",
    "country": "One for each country",
    "settled": "Settled on one",
    "together": "Shown together",
}

SETTINGS = (
    Number(
        "share",
        "Smallest share for each page (%)",
        20,
        5,
        50,
        help="Of the times the site's pages were shown for the search.",
    ),
    Number("impressions", "Fewest impressions", lambda limits: limits.close_impressions, 10, 1_000_000_000),
    Choice("harmless", "Harmless ones", OUT, ((OUT, "Leave out"), (IN, "List"))),
)


@dataclass(frozen=True)
class Judged:
    shared: Shared
    verdict: str


def judge(one: Shared) -> str:
    """Why it is harmless, or `turns`."""
    first, others = one.pages[0], one.pages[1:]
    if all((p.figures["position"] or TOP + 1) <= TOP for p in one.pages):
        return "top"
    if _by_country(one):
        return "country"
    elsewhere = one.days - first.led
    if elsewhere < TURNS_LEAST or first.led * 100 >= one.days * SETTLED:
        return "settled"
    if one.own is not None:
        # Counted once for the site and once for each page, so the difference is how often there were two.
        both = one.shown - one.own["impressions"]
        if both * 100 >= sum(p.figures["impressions"] for p in others) * SETTLED:
            return "together"
    return "turns"


def _by_country(one: Shared) -> bool:
    """Each country has a page of its own, as with a site in several languages."""
    most = {country: max(pages, key=lambda p: (pages[p], p)) for country, pages in one.countries.items()}
    whole = sum(sum(pages.values()) for pages in one.countries.values())
    own = sum(one.countries[country][page] for country, page in most.items())
    # A second country with hardly anyone in it settles nothing.
    of_each: dict[str, int] = {}
    for country, page in most.items():
        of_each[page] = of_each.get(page, 0) + one.countries[country][page]
    real = [page for page, shown in of_each.items() if shown * 100 >= whole * (100 - SETTLED)]
    return len(real) > 1 and own * 100 >= whole * SETTLED


def _found(ask: Ask) -> list[Judged]:
    said = ask.settings
    found = shared_searches.find(
        ask.workspace, ask.site.id, ask.periods[0], said["impressions"], said["share"]
    )
    return [Judged(one, judge(one)) for one in found]


def _figures(one: Shared) -> dict:
    """The search's own when the site has them. By page, a click is only ever counted once."""
    if one.own is not None:
        return one.own
    clicks = sum(p.figures["clicks"] for p in one.pages)
    return {"clicks": clicks, "impressions": one.shown, "position": one.pages[0].figures["position"]}


def _card(ask: Ask, found: list[Judged]) -> Card:
    turns = [f for f in found if f.verdict == "turns"]
    harmless = len(found) - len(turns)
    more = f" {counted(harmless, 'more is', 'more are')} harmless." if harmless else ""
    if not turns:
        only = f"{counted(harmless, 'search has', 'searches have')} more than one page, and that is harmless."
        return Card(0, "searches", only if harmless else "None has more than one page with a real share.")
    clicks = sum(_figures(f.shared)["clicks"] for f in turns)
    return Card(
        clicks,
        f"{'click' if clicks == 1 else 'clicks'} at stake in {counted(ask.days, 'day')}",
        f"Pages take turns for {counted(len(turns), 'search', 'searches')}.{more}",
    )


def _row(judged: Judged) -> Row:
    one, figures = judged.shared, _figures(judged.shared)
    values = {
        "verdict": VERDICTS[judged.verdict],
        "clicks": figures["clicks"],
        "impressions": figures["impressions"],
        "pages": len(one.pages),
        "first": one.pages[0].led / one.days if one.days else None,
        "position": figures["position"],
    }
    return Row(one.query, "query", values, one.pages[0].address, _why(judged))


def _why(judged: Judged) -> str:
    one = judged.shared
    first = one.pages[0]
    said = f"{len(one.pages)} pages have a real share of this search. "
    lead = f"The one shown most led {first.led:,} of {counted(one.days, 'day')}"
    return (
        said
        + {
            "turns": f"{lead}, so Google hasn't settled on it. If they answer the same question, choose one "
            "as the main page and link or redirect the others to it. If they don't, make each one's subject "
            "clearer.",
            "top": f"All of them average position {TOP} or higher, so the site has more than one of the "
            "best places. That is harmless.",
            "country": "Each is shown mostly in its own countries, as it should be. That is harmless.",
            "settled": f"{lead}, so Google has settled on it. That is harmless, unless it is the wrong page.",
            "together": f"{lead}, but they are mostly shown in the same results, so neither takes the "
            "other's place. That is harmless.",
        }[judged.verdict]
    )


def card(ask: Ask) -> Card:
    return _card(ask, _found(ask))


def work(ask: Ask) -> Answer:
    found, listing = _found(ask), ask.listing
    all_ = ask.settings["harmless"] == IN
    listed = [f for f in found if all_ or f.verdict == "turns"]
    match = matching([_row(f) for f in listed], listing.search)
    sort = listing.sort if listing.sort and (all_ or listing.sort != "verdict") else "clicks"
    known = sort == listing.sort
    down = listing.descending if known else None
    down = down if down is not None else sort not in ("name", "position", "verdict")
    shown = paged(ordered(match, sort, down, ties="impressions"), listing)
    by_query = {f.shared.query: f.shared for f in listed}
    shares = [by_query[row.name] for row in shown]
    days = shared_searches.turns(ask.workspace, ask.site.id, ask.periods[0], shares)
    for row, one in zip(shown, shares, strict=True):
        led = days[one.query].led
        row.turns = Turns(ask.periods[0][0].isoformat(), [p.address for p in one.pages], led)
    harmless = len(found) - len(listed)
    return Answer(
        card=_card(ask, found),
        columns=[
            *([Column("verdict", "What it means", "text")] if all_ else []),
            Column("clicks", "Clicks", help="All the site got from this search"),
            Column("impressions", "Impressions"),
            Column("pages", "Pages", help="Those with a real share"),
            Column("first", "Days led", "percent", "How often the leading page was first"),
            Column("position", "Position", "position"),
        ],
        rows=shown,
        total=len(match),
        sort=sort,
        descending=down,
        how=_how(ask),
        left_out=_left_out(ask, harmless, bool(found) and found[0].shared.own is None),
        empty="No pages are competing for a search",
        offer=Offer(f"Show {counted(harmless, 'harmless one')}", {**ask.settings, "harmless": IN})
        if harmless and not listed
        else None,
    )


def _how(ask: Ask) -> list[str]:
    said = ask.settings
    return [
        f"A search is here when it was shown at least {counted(said['impressions'], 'time')}, and two or "
        f"more pages each had {said['share']}% or more of that. Several addresses of one page count as one.",
        "The page that leads a day is the one shown most that day. When they are level, it is the one "
        "placed higher.",
        f"Pages take turns when the leading one led fewer than {SETTLED}% of days, and the others led at "
        f"least {TURNS_LEAST}.",
        f"It is harmless when every page averages position {TOP} or higher, when each country has its own "
        "page, or when the pages are mostly shown together.",
        "The clicks at stake are all those from these searches. It isn't an estimate of what settling on "
        "one page would add.",
    ]


def _left_out(ask: Ask, harmless: int, by_page: bool) -> list[str]:
    out = ["Google leaves out rare searches, so some that are split between pages can't be seen."]
    if by_page:
        out.append(
            "Google only gives this site's searches by page, so an impression is counted once for each "
            "page, and pages shown together can't be told apart from pages taking turns."
        )
    if harmless:
        out.insert(0, f"{counted(harmless, 'search is', 'searches are')} left out as harmless.")
    return out


REPORT = Report(
    key=KEY,
    title="Pages competing for one search",
    about="Searches where Google can't settle on one of your pages",
    order=400,
    work=work,
    card=card,
    settings=SETTINGS,
)
