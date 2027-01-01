"""The public API's read of a site's Bing figures (docs/decisions/0184). Read only, from what is
stored, and like the Search Console ones only for a token whose maker is an owner or an admin."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from bing import crawl, linking, screen, state
from bing.models import BingSite, CrawlDay, TotalDay

from .searchdata import Day, _site

router = Router()

MOST = 1000
# The import list each answer is read from.
METHODS = {
    "totals": "GetRankAndTrafficStats",
    "queries": "GetQueryStats",
    "pages": "GetPageStats",
    "crawl": "GetCrawlStats",
    "issues": "GetCrawlIssues",
    "links": "GetLinkCounts",
}


class BingRow(Schema):
    name: str = Field(description="A day, a query or an address, as `what` says.")
    clicks: int | None = None
    impressions: int | None = None
    ctr: float | None = None
    position: float | None = Field(None, description="Queries and pages only. Totals have none.")
    crawled: int | None = None
    errors: int | None = None
    in_index: int | None = None
    links: int | None = Field(None, description="Links to the address, as Bing counts them.")
    http_code: int | None = None
    issues: list[str] = []


class BingOut(Schema):
    url: str = Field(description="The Bing site the figures are of.")
    imported_at: datetime | None
    start: date | None = Field(description="The dates answered for, for figures by date.")
    end: date | None
    total_rows: int
    notes: list[str] = Field(description="What the figures leave out. Read them before using the figures.")
    rows: list[BingRow]


def _notes(workspace, row: BingSite, what: str, covers_more: bool) -> list[str]:
    notes = []
    if why := crawl.unknown(workspace, row, METHODS[what]):
        notes.append(f"An empty answer doesn't mean Bing has nothing. {why}")
    if covers_more:
        notes.append(f"For all of {row.url}, which takes in more than this site.")
    if what in ("queries", "pages"):
        held = state.searches(workspace, row.id)
        notes.append(
            "Web results only, so these don't add up to the totals. Bing doesn't say the list is complete."
        )
        if held and held["grain"] == "week":
            notes.append("Bing dates this list by week. A week counts in the dates its own date falls in.")
    if what == "totals" and (held := state.totals(workspace, row.id)) and held["missing"]:
        notes.append("Some days have no total. They are unknown, not nought.")
    if warning := state.warning(workspace, row):
        notes.append(warning)
    return notes


@router.get("/sites/{site_id}/bing", response=BingOut, summary="Read a site's Bing figures")
def bing(
    request: HttpRequest,
    site_id: UUID,
    what: Literal["totals", "queries", "pages", "crawl", "issues", "links"] = "totals",
    start: Day | None = None,
    end: Day | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """What was imported from Bing Webmaster Tools. It only reads what is stored, so it never
    calls Bing. With no dates, the last 28 days Bing gave figures for."""
    workspace, site = _site(request, site_id)
    row = linking.linked(workspace, site.id)
    if row is None:
        raise HttpError(404, "This site has no Bing site. One is chosen in the app, under Settings, Sites.")
    covers = linking.covers_more(row.url, list(site.scopes.filter(workspace=workspace)))
    limit, offset = max(1, min(limit, MOST)), max(0, offset)
    rows: list[dict] = []
    total = 0
    if what in ("totals", "queries", "pages"):
        chosen = screen.dates(workspace, row, "", "none")
        if chosen is None:
            start = end = None
        else:
            end = end or chosen.last
            start = start or end - timedelta(days=27)
            if start > end:
                raise HttpError(400, "`start` is after `end`.")
    elif what == "crawl":
        last = CrawlDay.objects.in_workspace(workspace).filter(bing_site=row).order_by("-day")
        newest = last.values_list("day", flat=True).first()
        end = end or newest
        start = start or (end - timedelta(days=27) if end else None)
        if start and end and start > end:
            raise HttpError(400, "`start` is after `end`.")
    else:
        start = end = None
    if what == "totals" and start:
        found = TotalDay.objects.in_workspace(workspace).filter(bing_site=row, day__gte=start, day__lte=end)
        total = found.count()
        for day, clicks, shown in found.order_by("day").values_list("day", "clicks", "impressions")[
            offset : offset + limit
        ]:
            rows.append({"name": day.isoformat(), **screen.numbers(clicks, shown)})
    elif what in ("queries", "pages") and start:
        listed = screen.arranged(screen.listed(workspace, row, what, [(start, end)]), "", "", None)
        total = len(listed)
        rows = [{"name": r["name"], **r["now"]} for r in listed[offset : offset + limit]]
    elif what == "crawl":
        held = [d for d in crawl.crawl(workspace, row, 0)["days"] if start and start <= d["day"] <= end]
        total = len(held)
        rows = [
            {"name": d["day"].isoformat(), **{k: d[k] for k in ("crawled", "errors", "in_index")}}
            for d in held[offset : offset + limit]
        ]
    elif what == "issues":
        found = crawl.issues(workspace, row)
        total = found.count()
        rows = [
            {
                "name": r.address,
                "http_code": r.http_code,
                "links": r.in_links,
                "issues": crawl.issue_names(r.issues),
            }
            for r in found[offset : offset + limit]
        ]
    elif what == "links":
        found = crawl.linked(workspace, row)
        total = found.count()
        rows = [{"name": r.address, "links": r.count} for r in found[offset : offset + limit]]
    return {
        "url": row.url,
        "imported_at": row.imported_at,
        "start": start,
        "end": end,
        "total_rows": total,
        "notes": _notes(workspace, row, what, covers),
        "rows": rows,
    }
