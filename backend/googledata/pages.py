"""Joining Search Console figures to a site's pages. See docs/decisions/0072.

A figure's address and a page's addresses are written in one spelling (`page_key`), so they
join on it. Every address a page has been known by counts, so figures for an old address
belong to the page that has it now.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db.models import Count, DecimalField, Exists, F, Max, OuterRef, Q, QuerySet, Sum
from django.db.models.functions import Cast

from engine.profile import MIN_SEARCH_IMPRESSIONS, Search, top_searches
from sites import addresses
from sites.models import Page, PageUrl, SitePage

from . import figures
from .models import PageDay, QueryDay, SearchAddress, SearchDay
from .properties import in_use, of_site

if TYPE_CHECKING:
    from sites.finding import Rules

# What a site shows, and what a page is ranked and named by. Both count back from the newest
# day held, not from today, so an import some weeks old still says something.
SHOWN_DAYS = 28
RANKED_DAYS = 90
BATCH = 1000

# As exact numbers, so a total never depends on the order the rows were added up in.
_WEIGHED = Sum(
    Cast("position", DecimalField(max_digits=30, decimal_places=12)) * F("impressions"),
    output_field=DecimalField(max_digits=50, decimal_places=12),
)
_TOTALS = {"c": Sum("clicks"), "i": Sum("impressions"), "w": _WEIGHED}


def _average(weighed: Decimal | None, impressions: int | None) -> Decimal:
    return (weighed or Decimal(0)) / impressions if impressions else Decimal(0)


def _newest(workspace, property_ids) -> dict:
    rows = SearchDay.objects.in_workspace(workspace).filter(property_id__in=property_ids)
    return dict(rows.values_list("property_id").annotate(last=Max("day")).order_by())


def _window(rows: QuerySet, last: date, days: int) -> QuerySet:
    return rows.filter(day__gt=last - timedelta(days=days), day__lte=last)


def _last_day(workspace, site_id) -> date | None:
    return max(_newest(workspace, [p.id for p in of_site(workspace, site_id)]).values(), default=None)


# --- a site ------------------------------------------------------------------------------


def summary(workspace, site_id) -> dict | None:
    """The site's clicks and impressions over the newest days held. None with no days."""
    last = _last_day(workspace, site_id)
    if last is None:
        return None
    total = _window(figures.page_days(workspace, site_id), last, SHOWN_DAYS).aggregate(
        c=Sum("clicks"), i=Sum("impressions")
    )
    return {
        "first": last - timedelta(days=SHOWN_DAYS - 1),
        "last": last,
        "clicks": total["c"] or 0,
        "impressions": total["i"] or 0,
    }


def clicked(workspace, site_id) -> list[str]:
    """The site's addresses with clicks over the ranked days, as Google gave them."""
    last = _last_day(workspace, site_id)
    if last is None:
        return []
    rows = _window(figures.page_days(workspace, site_id), last, RANKED_DAYS).filter(clicks__gt=0)
    # Made distinct by the database: a big site has millions of rows for its few addresses.
    return sorted(rows.order_by().values_list("address__address", flat=True).distinct())


def allowed(workspace, found: list[str], rules: Rules) -> list[str]:
    """Those the site's own rules let in. An old address counts as the page it leads to, so
    one that leads out of the site is not the site's."""
    by_key: dict[str, list[str]] = defaultdict(list)
    for raw in found:
        try:
            address = addresses.page_address(raw)
        except addresses.Refused:
            continue
        key, host, path = addresses.page_key(address)
        if rules.keeps(address, host, path):
            by_key[key].append(raw)
    leads = _pages_of(workspace, by_key)
    return sorted(raw for key, raws in by_key.items() if _inside(leads.get(key), rules) for raw in raws)


def _inside(page_address: str | None, rules: Rules) -> bool:
    if page_address is None:
        return True
    try:
        address = addresses.page_address(page_address)
    except addresses.Refused:
        return False
    _key, host, path = addresses.page_key(address)
    return rules.keeps(address, host, path)


def _pages_of(workspace, keys) -> dict[str, str]:
    """The address of the page that has each key now, for the keys that have one."""
    keys = sorted(keys)
    found: dict[str, str] = {}
    for n in range(0, len(keys), BATCH):
        urls = PageUrl.objects.in_workspace(workspace).filter(
            key__in=keys[n : n + BATCH], page__workspace=workspace
        )
        found.update(urls.values_list("key", "page__address"))
    return found


def unmatched(workspace, site_id, rules: Rules, offset: int, limit: int) -> dict:
    """The addresses Google shows for the site that match none of its pages, over the ranked
    days, the most clicked first, each with why. Addresses in its properties but outside its
    scopes are only counted: they are another site's, or nobody's yet."""
    last = _last_day(workspace, site_id)
    if last is None:
        return {"total": 0, "outside": 0, "rows": []}
    everything = _window(figures.property_days(workspace, site_id), last, RANKED_DAYS)
    scopes = figures.scopes_of(workspace, site_id)
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id)
    known = PageUrl.objects.in_workspace(workspace).filter(page_id__in=listed.values("page_id"))
    # One no site could hold, such as an app's, is in nobody's scopes, so it is listed here.
    rows = (everything.filter(scopes) | everything.filter(address__key="")).exclude(
        address__key__in=known.values("key")
    )
    found = list(
        rows.values("address__address", "address__key")
        .annotate(**_TOTALS)
        .order_by("-c", "-i", "address__address")[offset : offset + limit]
    )
    leads = _pages_of(workspace, {r["address__key"] for r in found} - {""})
    return {
        "total": rows.aggregate(n=Count("address__address", distinct=True))["n"],
        "outside": everything.exclude(scopes)
        .exclude(address__key="")
        .aggregate(n=Count("address__address", distinct=True))["n"],
        "rows": [
            {
                "address": r["address__address"],
                "clicks": r["c"],
                "impressions": r["i"],
                "position": float(round(_average(r["w"], r["i"]), 1)),
                "why": _why(r, leads, rules),
            }
            for r in found
        ],
    }


def _why(row: dict, leads: dict[str, str], rules: Rules) -> str:
    if not row["address__key"]:
        return "not-a-page"
    if not _inside(row["address__address"], rules):
        return "left-out"
    if not _inside(leads.get(row["address__key"]), rules):
        return "leads-elsewhere"
    return "not-yet" if row["c"] else "no-clicks"


# --- pages -------------------------------------------------------------------------------


@dataclass
class Found:
    """A page's figures over the ranked days."""

    first: date
    last: date
    clicks: int = 0
    impressions: int = 0
    weighed: Decimal = Decimal(0)
    searches: list[Search] = field(default_factory=list)

    def shown(self) -> dict:
        return {
            "first": self.first.isoformat(),
            "last": self.last.isoformat(),
            "clicks": self.clicks,
            "impressions": self.impressions,
            "position": float(round(_average(self.weighed, self.impressions), 1)),
        }


def of_pages(workspace, page_ids: list) -> dict:
    """Each page's figures, for the pages Google has shown. From every property the
    workspace's sites use: a page has one profile however many sites list it. The days count
    back from the newest one held by a property that has the page."""
    newest = _newest(workspace, [p.id for p in in_use(workspace)])
    if not newest or not page_ids:
        return {}
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id__in=page_ids)
    page_of = dict(urls.values_list("key", "page_id"))
    ids: dict = defaultdict(list)
    last: dict = {}
    # An address can be here only for images or Discover, which say nothing about web search.
    in_web = PageDay.objects.in_workspace(workspace).filter(address_id=OuterRef("id"))
    in_searches = QueryDay.objects.in_workspace(workspace).filter(address_id=OuterRef("id"))
    seen = SearchAddress.objects.in_workspace(workspace).filter(
        Exists(in_web) | Exists(in_searches), key__in=list(page_of), property_id__in=newest
    )
    for address_id, key, property_id in seen.values_list("id", "key", "property_id"):
        page = page_of[key]
        ids[page].append(address_id)
        last[page] = max(last.get(page, newest[property_id]), newest[property_id])
    found: dict = {}
    for day in sorted(set(last.values())):
        those = [page for page in ids if last[page] == day]
        # Read once, so a page's totals and its searches are of the same days while an import runs.
        held = _held(workspace, list(newest), day)
        found.update(_figures(workspace, page_of, {page: ids[page] for page in those}, day, held))
    return found


def _held(workspace, property_ids: list, last: date) -> dict:
    """The days each property has, of those that count back from `last`."""
    days: dict = defaultdict(list)
    rows = SearchDay.objects.in_workspace(workspace).filter(property_id__in=property_ids)
    for property_id, day in (
        _window(rows, last, RANKED_DAYS).order_by("day").values_list("property_id", "day")
    ):
        days[property_id].append(day)
    return days


def _figures(workspace, page_of: dict, ids: dict, last: date, held: dict) -> dict:
    first = last - timedelta(days=RANKED_DAYS - 1)

    # Worked out once: it reads the days of every property.
    counted = {model: figures.workspace_days(model, workspace, held) for model in (PageDay, QueryDay)}

    def rows(model, address_ids: list, by: str) -> QuerySet:
        days = counted[model].filter(address_id__in=address_ids)
        return days.values(by).annotate(**_TOTALS).order_by()

    found: dict = {}
    for row in rows(PageDay, [a for those in ids.values() for a in those], "address__key"):
        page = found.setdefault(page_of[row["address__key"]], Found(first, last))
        page.clicks += row["c"]
        page.impressions += row["i"]
        page.weighed += row["w"]
    # A page at a time, without the rare searches: a busy one has a great many, nearly all rare.
    for page_id, address_ids in ids.items():
        asked = rows(QueryDay, address_ids, "query__query").filter(
            Q(c__gt=0) | Q(i__gte=MIN_SEARCH_IMPRESSIONS)
        )
        searches = [
            Search(r["query__query"], r["c"], r["i"], _average(r["w"], r["i"])) for r in asked.iterator()
        ]
        if searches:
            # Google names no search without counting it for the page, but a day cut short may.
            found.setdefault(page_id, Found(first, last)).searches = top_searches(searches)
    return found


def listed(workspace, site_id) -> list:
    rows = SitePage.objects.in_workspace(workspace).filter(site_id=site_id)
    return sorted(rows.values_list("page_id", flat=True), key=str)


def profiled(workspace) -> list:
    rows = Page.objects.in_workspace(workspace).filter(profile_version__isnull=False)
    return list(rows.order_by("id").values_list("id", flat=True))
