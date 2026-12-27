"""What is imported besides web pages and searches by country: which sources Google has, and
which kinds of figures it gives for each. See docs/decisions/0081.

Google leaves rare searches out as soon as a query, a country or a device is asked for beside
the page. So a total is only ever `Kind.TOTAL`, or `Kind.PAGE_TOTAL` added up, and the rest are
splits that fall short of it. `Kind.PROPERTY` names no page and is whole. See docs/decisions/0088.

Adding a kind or a source here is all an import needs to fill it in for every day Google still
has: days are held by kind (`SearchPart`), so nothing already imported is read again.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from . import console
from .console import Feed
from .models import (
    AppearanceDay,
    Kind,
    OwnQueryDay,
    OwnQueryDeviceDay,
    PageDeviceDay,
    PropertyDay,
    QueryDeviceDay,
    Source,
    SourceFigures,
    SourcePageDay,
    SourceQueryDay,
)

# Google's generative AI figures start on this day.
AI_SINCE = date(2026, 5, 18)


@dataclass(frozen=True)
class Spec:
    feed: Feed
    # Besides the daily totals, which every source has.
    kinds: tuple[Kind, ...]
    # Whether Google splits totals and pages by device.
    devices: bool = True
    since: date = date.min


OWN = (Kind.PROPERTY, Kind.OWN_QUERY, Kind.OWN_QUERY_DEVICE)
PAGES = (Kind.PAGE_TOTAL, Kind.PAGE)
ALL = (*OWN, *PAGES, Kind.QUERY, Kind.QUERY_DEVICE, Kind.APPEARANCE)
AI = (*OWN, *PAGES, Kind.QUERY)
WITHOUT_QUERIES = (Kind.PROPERTY, *PAGES, Kind.APPEARANCE)


def _ai(type_: str) -> Feed:
    return Feed(type_, ai=True, position=False, by_property=False)


# The kinds are those Search Console's own reports have. Google's API pages don't say which it
# refuses. Its report leaves searches out of generative AI, but nothing says the API does, so
# they are asked for: a refusal costs three requests a month for each kind.
SOURCES: dict[Source, Spec] = {
    # Pages are in `PageDay` and searches by country in `QueryDay`.
    Source.WEB: Spec(console.WEB, (*OWN, Kind.PAGE, Kind.QUERY_DEVICE, Kind.APPEARANCE)),
    Source.WEB_AI: Spec(_ai("web"), AI, since=AI_SINCE),
    Source.MULTIMODAL: Spec(Feed("webMultimodal"), ALL),
    Source.MULTIMODAL_AI: Spec(_ai("webMultimodal"), AI, since=AI_SINCE),
    Source.IMAGE: Spec(Feed("image"), ALL),
    Source.VIDEO: Spec(Feed("video"), ALL),
    Source.NEWS: Spec(Feed("news"), ALL),
    Source.DISCOVER: Spec(
        Feed("discover", position=False, by_property=False), WITHOUT_QUERIES, devices=False
    ),
    Source.DISCOVER_AI: Spec(_ai("discover"), (Kind.PROPERTY, *PAGES), devices=False, since=AI_SINCE),
    Source.GOOGLE_NEWS: Spec(Feed("googleNews", position=False, by_property=False), WITHOUT_QUERIES),
}

# Where each kind is kept, and what it is split by. `appearance` is never asked for as a
# dimension: Google won't give it beside another.
TABLES: dict[Kind, tuple[type[SourceFigures], tuple[str, ...]]] = {
    Kind.PROPERTY: (PropertyDay, ("country", "device")),
    Kind.OWN_QUERY: (OwnQueryDay, ("query", "country")),
    Kind.OWN_QUERY_DEVICE: (OwnQueryDeviceDay, ("query", "device")),
    Kind.PAGE_TOTAL: (SourcePageDay, ("page",)),
    Kind.PAGE: (PageDeviceDay, ("page", "country", "device")),
    Kind.QUERY: (SourceQueryDay, ("page", "query", "country")),
    Kind.QUERY_DEVICE: (QueryDeviceDay, ("page", "query", "device")),
    Kind.APPEARANCE: (AppearanceDay, ("page", "appearance")),
}


def dimensions(source: Source, kind: Kind) -> list[str]:
    split = TABLES[kind][1]
    # A kind that is only had by device isn't asked for where Google has none.
    if not SOURCES[source].devices and kind in (Kind.PROPERTY, Kind.PAGE):
        return [d for d in split if d != "device"]
    return list(split)
