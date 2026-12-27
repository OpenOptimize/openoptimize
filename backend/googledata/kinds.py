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
from datetime import date, timedelta

from . import console
from .console import Feed
from .models import (
    AppearanceDay,
    AppearanceQueryDay,
    AppearanceSplitDay,
    AppearanceTotal,
    BrandDay,
    BrandPageDay,
    BrandQueryDay,
    HourPage,
    HourTotal,
    Kind,
    OwnQueryDay,
    OwnQueryDeviceDay,
    OwnQuerySplitDay,
    PageDeviceDay,
    PropertyDay,
    QueryDeviceDay,
    QuerySplitDay,
    Source,
    SourceFigures,
    SourcePageDay,
    SourceQueryDay,
)

# Google's generative AI figures start on this day.
AI_SINCE = date(2026, 5, 18)
# So do those that tell branded searches apart.
BRAND_SINCE = date(2026, 2, 21)
# Google gives hours for up to ten days. The last of those may be going already, and part of a day
# must not pass for all of it.
HOURS_FOR = timedelta(days=8)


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
SPLITS = (Kind.OWN_QUERY_SPLIT, Kind.QUERY_SPLIT)
SHOWN = (Kind.APPEARANCE_TOTAL, Kind.APPEARANCE, Kind.APPEARANCE_SPLIT)
HOURS = (Kind.HOUR, Kind.HOUR_PAGE)
BRAND = (Kind.BRAND, Kind.BRAND_PAGE, Kind.BRAND_QUERY)
ALL = (*OWN, *PAGES, Kind.QUERY, Kind.QUERY_DEVICE, *SPLITS, *SHOWN, Kind.APPEARANCE_QUERY, *HOURS)
AI = (*OWN, *PAGES, Kind.QUERY, *SPLITS)
WITHOUT_QUERIES = (Kind.PROPERTY, *PAGES, *SHOWN, *HOURS)


def _ai(type_: str) -> Feed:
    return Feed(type_, ai=True, position=False, by_property=False)


# The kinds are those Search Console's own reports have. Google's API pages don't say which it
# refuses. Its report leaves searches out of generative AI, but nothing says the API does, so
# they are asked for: a refusal costs three requests a month for each kind.
SOURCES: dict[Source, Spec] = {
    # Pages are in `PageDay` and searches by country in `QueryDay`.
    Source.WEB: Spec(
        console.WEB,
        (
            *OWN,
            Kind.PAGE,
            Kind.QUERY_DEVICE,
            *SPLITS,
            *SHOWN,
            Kind.APPEARANCE_QUERY,
            *HOURS,
            *BRAND,
        ),
    ),
    Source.WEB_AI: Spec(_ai("web"), AI, since=AI_SINCE),
    Source.MULTIMODAL: Spec(Feed("webMultimodal"), ALL),
    Source.MULTIMODAL_AI: Spec(_ai("webMultimodal"), AI, since=AI_SINCE),
    Source.IMAGE: Spec(Feed("image"), (*ALL, *BRAND)),
    Source.VIDEO: Spec(Feed("video"), (*ALL, *BRAND)),
    Source.NEWS: Spec(Feed("news"), (*ALL, *BRAND)),
    Source.DISCOVER: Spec(
        Feed("discover", position=False, by_property=False), WITHOUT_QUERIES, devices=False
    ),
    Source.DISCOVER_AI: Spec(_ai("discover"), (Kind.PROPERTY, *PAGES), devices=False, since=AI_SINCE),
    Source.GOOGLE_NEWS: Spec(Feed("googleNews", position=False, by_property=False), WITHOUT_QUERIES),
}

# Where each kind is kept, and what it is split by. `appearance` comes last and is
# never asked for beside another: Google won't give it, so each one is asked for by itself.
TABLES: dict[Kind, tuple[type[SourceFigures], tuple[str, ...]]] = {
    Kind.PROPERTY: (PropertyDay, ("country", "device")),
    Kind.OWN_QUERY: (OwnQueryDay, ("query", "country")),
    Kind.OWN_QUERY_DEVICE: (OwnQueryDeviceDay, ("query", "device")),
    Kind.PAGE_TOTAL: (SourcePageDay, ("page",)),
    Kind.PAGE: (PageDeviceDay, ("page", "country", "device")),
    Kind.QUERY: (SourceQueryDay, ("page", "query", "country")),
    Kind.QUERY_DEVICE: (QueryDeviceDay, ("page", "query", "device")),
    Kind.OWN_QUERY_SPLIT: (OwnQuerySplitDay, ("query", "country", "device")),
    Kind.QUERY_SPLIT: (QuerySplitDay, ("page", "query", "country", "device")),
    Kind.APPEARANCE_TOTAL: (AppearanceTotal, ("appearance",)),
    Kind.APPEARANCE: (AppearanceDay, ("page", "appearance")),
    Kind.APPEARANCE_SPLIT: (AppearanceSplitDay, ("page", "country", "device", "appearance")),
    Kind.APPEARANCE_QUERY: (AppearanceQueryDay, ("page", "query", "country", "device", "appearance")),
    Kind.BRAND: (BrandDay, ("brandedClassification", "country", "device")),
    Kind.BRAND_PAGE: (BrandPageDay, ("page", "brandedClassification", "country", "device")),
    Kind.BRAND_QUERY: (BrandQueryDay, ("query", "brandedClassification")),
    Kind.HOUR: (HourTotal, ("hour",)),
    Kind.HOUR_PAGE: (HourPage, ("page", "hour")),
}


def first_day(kind: Kind, today: date) -> date:
    """The earliest day Google has figures of this kind for, whatever the source's own first is."""
    if kind in BRAND:
        return BRAND_SINCE
    return today - HOURS_FOR if kind in HOURS else date.min


def split(source: Source, kind: Kind) -> list[str]:
    """What a source's figures of a kind are split by. One that is only had by device isn't
    imported where Google has none (`SOURCES`), and the others go without it there."""
    return [d for d in TABLES[kind][1] if d != "device" or SOURCES[source].devices]


def by_appearance(kind: Kind) -> bool:
    return TABLES[kind][1][-1] == "appearance"
