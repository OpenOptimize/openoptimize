"""What Bing says about crawling a site and about links to it (docs/decisions/0182). Read from
what is stored; nothing here asks Bing."""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Count, F, Max, Sum

from .models import Answer, BingSite, CrawlDay, CrawlIssue, InboundLink, LinkedPage, Sitemap

PAGE_SIZE = 50
# The sources shown for one page.
SOURCES = 100
# What a day's crawling adds up, as against how things stood.
ADDED = (
    "crawled",
    "errors",
    "code_2xx",
    "code_301",
    "code_302",
    "code_4xx",
    "code_5xx",
    "other_codes",
    "blocked_by_robots",
    "dns_failures",
    "timeouts",
)
# Microsoft's `CrawlIssues` flags.
ISSUES = (
    (1, "Redirect (301)"),
    (2, "Redirect (302)"),
    (4, "Client error (4xx)"),
    (8, "Server error (5xx)"),
    (16, "Blocked by robots.txt"),
    (32, "Malware"),
    (64, "Important page blocked by robots.txt"),
    (128, "DNS error"),
    (256, "Timed out"),
)


def issue_names(flags: int) -> list[str]:
    return [name for bit, name in ISSUES if flags & bit]


def crawl(workspace, row: BingSite, days: int) -> dict:
    """The last `days` days of those held, or all with 0."""
    found = CrawlDay.objects.in_workspace(workspace).filter(bing_site=row)
    last = found.aggregate(last=Max("day"))["last"]
    if days and last:
        found = found.filter(day__gt=last - timedelta(days=days))
    held = list(found.order_by("day").values("day", "in_index", "in_links", *ADDED))
    # A figure Bing never gave stays unknown.
    totals = found.aggregate(**{name: Sum(name) for name in ADDED})
    # How many of the days each total is made of: Bing can leave a figure out of some.
    given = found.aggregate(**{name: Count(name) for name in ADDED})
    latest = next((d for d in reversed(held) if d["in_index"] is not None), None)
    sitemaps = Sitemap.objects.in_workspace(workspace).filter(bing_site=row).order_by("parent", "url")
    return {
        "days": held,
        "totals": totals,
        "given": given,
        "latest": latest,
        "sitemaps": list(sitemaps.values("url", "parent", "status", "url_count", "last_crawled")),
    }


def unknown(workspace, row: BingSite, method: str) -> str:
    """Why an empty list can't be taken as Bing having nothing, or empty when it can."""
    answer = Answer.objects.in_workspace(workspace).filter(bing_site=row, method=method).first()
    if answer is None:
        return "This hasn’t been imported from Bing yet."
    return answer.error


def issues(workspace, row: BingSite):
    """The addresses Bing's latest list names, most linked first."""
    found = CrawlIssue.objects.in_workspace(workspace).filter(bing_site=row, open=True)
    return found.order_by(F("in_links").desc(nulls_last=True), "address")


def linked(workspace, row: BingSite):
    """The pages Bing counts links to. A page keeps its last count when Bing stops listing it."""
    return LinkedPage.objects.in_workspace(workspace).filter(bing_site=row).order_by("-count", "address")


def sources(workspace, row: BingSite, address: str) -> tuple[list[dict], int] | None:
    page = LinkedPage.objects.in_workspace(workspace).filter(bing_site=row, address=address).first()
    if page is None:
        return None
    found = InboundLink.objects.in_workspace(workspace).filter(bing_site=row, page=page)
    rows = found.order_by("-last_seen", "source", "anchor").values(
        "source", "anchor", "first_seen", "last_seen"
    )
    return list(rows[:SOURCES]), found.count()
