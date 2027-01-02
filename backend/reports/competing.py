"""Pages competing for one search: Google shows several of the site's pages for it and hasn't settled
on one. See docs/decisions/0152."""

from __future__ import annotations

from dataclasses import dataclass

from googledata import shared_searches
from googledata.shared_searches import Shared

from .registry import Answer, Ask, Card, Choice, Column, Number, Offer, Report, Row, Turns
from .rows import SEARCHES, narrowed, ordered, paged
from .words import counted

KEY = "competing-pages"
# Up here the site has more than one of the best places, which is good.
TOP = 3
# How much of the time, or of each country, is one page's before it counts as settled.
SETTLED = 80
# With fewer days than this for the others, changing over is chance.
TURNS_LEAST = 3
# In this much of the results the search was in, there were two of the pages at once.
TOGETHER = 50
# With more than this share of the days missing for one of the pages, who led can't be told.
MISSING_MOST = 0.25
OUT, IN = "out", "in"
VERDICTS = {
    "turns": "Taking turns",
    "top": "All at the top",
    "country": "One for each country",
    "settled": "Settled on one",
    "together": "Shown together",
    "few": "Too few days to tell",
}

SETTINGS = (
    Number(
        "share",
        "Minimum share per page (%)",
        20,
        5,
        50,
        help="Of the times the site's pages were shown for the search.",
    ),
    Number("impressions", "Minimum impressions", lambda limits: limits.close_impressions, 1, 1_000_000_000),
    Choice("harmless", "Show harmless and unclear", OUT, ((OUT, "Leave out"), (IN, "List"))),
)


@dataclass(frozen=True)
class Judged:
    shared: Shared
    verdict: str


def judge(one: Shared) -> str:
    """Why it is harmless, or `turns`, or `few` when it can't be told."""
    if all((p.figures["position"] or TOP + 1) <= TOP for p in one.pages):
        return "top"
    if _by_country(one):
        return "country"
    if _too_many_gone(one):
        return "few"
    if one.days and one.most * 100 >= one.days * SETTLED:
        return "settled"
    if one.days - one.most < TURNS_LEAST:
        return "few"
    if one.own is not None:
        # Counted once for the site and once for each page. A result with all of them adds one less than there
        # are, so at least this many had two.
        extra = sum(p.figures["impressions"] for p in one.pages) - one.own["impressions"]
        both = extra / (len(one.pages) - 1)
        if both * 100 >= one.own["impressions"] * TOGETHER:
            return "together"
    return "turns"


def _days_gone(one: Shared) -> str:
    return "1 day hasn't" if len(one.gone) == 1 else f"{len(one.gone):,} days haven't"


def _too_many_gone(one: Shared) -> bool:
    """A page that isn't in for much of the time would only seem to come and go."""
    return len(one.gone) > MISSING_MOST * (one.days + len(one.gone))


def _by_country(one: Shared) -> bool:
    """Each page is mostly seen in countries where it is the one seen most, as with a site in several
    languages."""
    own: dict[str, int] = {}
    for pages in one.countries.values():
        most = max(pages, key=lambda p: (pages[p], p))
        own[most] = own.get(most, 0) + pages[most]
    return all(own.get(p.page, 0) * 100 >= p.figures["impressions"] * SETTLED for p in one.pages)


@dataclass(frozen=True)
class Found:
    judged: list[Judged]
    only_by_page: bool

    def count(self, verdict: str) -> int:
        return sum(f.verdict == verdict for f in self.judged)

    @property
    def harmless(self) -> int:
        return len(self.judged) - self.count("turns") - self.count("few")


def _found(ask: Ask) -> Found:
    said = ask.settings
    found = shared_searches.find(
        ask.workspace, ask.site.id, ask.periods[0], said["impressions"], said["share"]
    )
    return Found([Judged(one, judge(one)) for one in found.shared], found.only_by_page)


def _figures(one: Shared) -> dict:
    """The search's own when the site has them."""
    return one.own or one.by_page


def _card(ask: Ask, found: Found) -> Card:
    turns, few, harmless = found.count("turns"), found.count("few"), found.harmless
    untold = f" {few:,} can't be told yet." if few else ""
    if turns:
        clicks = sum(_figures(f.shared)["clicks"] for f in found.judged if f.verdict == "turns")
        more = f" {counted(harmless, 'more is', 'more are')} harmless." if harmless else ""
        return Card(
            clicks,
            f"{'click' if clicks == 1 else 'clicks'} at stake in {counted(ask.days, 'day')}",
            f"Pages take turns for {counted(turns, 'search', 'searches')}.{more}{untold}",
        )
    if harmless:
        searches = counted(harmless, "search has", "searches have")
        return Card(0, "searches", f"{searches} more than one page, and that is harmless.{untold}")
    if few:
        searches = counted(few, "search has", "searches have")
        return Card(None, "", f"{searches} more than one page, with too few days to tell more.")
    least = counted(ask.settings["impressions"], "time")
    return Card(
        0, "searches", f"No searches shown at least {least} have more than one page with a real share."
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
    lead = f"Of these, the one that led most was first on {first.led:,} of {counted(one.days, 'day')}"
    return (
        said
        + {
            "turns": f"{lead}, so Google hasn't settled on it. If they answer the same question, choose one "
            "as the main page and link or redirect the others to it. If they don't, make each one's subject "
            "clearer.",
            "top": f"All of them average position {TOP} or higher, so the site has more than one of the "
            "best places. That is harmless.",
            "country": "Each is shown mostly in its own countries, as it should be. That is harmless.",
            "few": f"{_days_gone(one)} been imported for one of them, so who leads can't be told."
            if _too_many_gone(one)
            else f"{lead}. That is too few days to tell whether they take turns.",
            "settled": f"{lead}, so Google has settled on it. That is harmless, unless it is the wrong page."
            if first.led == one.most
            else f"But another page was first on {one.most:,} of {counted(one.days, 'day')}, so Google has "
            "settled on that one. That is harmless, unless it is the wrong page.",
            "together": f"{lead}, but two of them are together in at least half of the results, so "
            "neither takes the other's place. That is harmless.",
        }[judged.verdict]
    )


def card(ask: Ask) -> Card:
    return _card(ask, _found(ask))


def work(ask: Ask) -> Answer:
    found, listing = _found(ask), ask.listing
    all_ = ask.settings["harmless"] == IN
    listed = [f for f in found.judged if all_ or f.verdict == "turns"]
    match = narrowed([_row(f) for f in listed], listing)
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
    harmless = 0 if all_ else found.harmless
    few = 0 if all_ else found.count("few")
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
        left_out=_left_out(harmless, few, found.only_by_page),
        empty="There are too few days to tell whether pages are competing"
        if few and not harmless and not listed
        else "No pages are competing for a search",
        offer=Offer(
            f"Show {counted(harmless + few, 'other search', 'other searches')}",
            {**ask.settings, "harmless": IN},
        )
        if harmless + few and not listed
        else None,
    )


def _how(ask: Ask) -> list[str]:
    said = ask.settings
    return [
        f"A search is here when it was shown at least {counted(said['impressions'], 'time')}, and two or "
        f"more pages each had {said['share']}% or more of that. Several URLs of one page count as one.",
        "The page that leads a day is the one shown most that day. When they are level, it is the one "
        "placed higher.",
        f"Pages take turns when the leading one led fewer than {SETTLED}% of days, and the others led at "
        f"least {TURNS_LEAST}.",
        f"It is harmless when every page averages position {TOP} or higher, when each country has its own "
        "page, or when two of the pages are together in at least half of the results.",
        "A day that hasn't been imported for one of the pages isn't counted as led by another.",
        "The clicks at stake are all those from these searches. It isn't an estimate of what settling on "
        "one page would add.",
    ]


def _left_out(harmless: int, few: int, by_page: bool) -> list[str]:
    out = ["Google leaves out rare searches, so some that are split between pages can't be seen."]
    if by_page:
        out.append(
            "Google only gives this site's searches by page, so an impression is counted once for each "
            "page, and pages shown together can't be told apart from pages taking turns."
        )
    if few:
        out.insert(0, f"{counted(few, 'search is', 'searches are')} left out with too few days to tell.")
    if harmless:
        out.insert(0, f"{counted(harmless, 'search is', 'searches are')} left out as harmless.")
    return out


REPORT = Report(
    key=KEY,
    filters=(*SEARCHES, "clicks", "impressions", "position"),
    title="Pages competing for one search",
    about="Searches where your pages keep swapping places in Google",
    order=400,
    work=work,
    card=card,
    settings=SETTINGS,
)
