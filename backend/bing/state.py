"""How an import stands: what is held, what is missing, and what is keeping new figures from
coming in. Worked out from what is stored; nothing here asks Bing."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.db.models import Count, Max, Min
from django.utils import timezone

from briefs.models import Schedule

from . import keys
from .importing import BUSY, IMPORT_JOB, Status
from .models import Answer, BingSite, CrawlDay, LinkedPage, PageStat, QueryStat, Skipped, TotalDay

# How long without a finished import before it is said.
QUIET = timedelta(days=3)
NO_KEY = "No Bing API key works, so no new data is imported. Add one in Settings → Integrations, then import."
STUCK = "No import has finished for {days} days. Press Import."


def grain(dates: list[date]) -> str:
    """Whether Bing's lists of searches and pages are by day or by week. Its reference doesn't say,
    so it is read off the dates it gave: never closer than five days apart means by week."""
    ordered = sorted(set(dates))
    if len(ordered) < 2:
        return ""
    apart = min((b - a).days for a, b in zip(ordered, ordered[1:], strict=False))
    return "week" if apart >= 5 else "day"


def totals(workspace, bing_site_id) -> dict | None:
    """The daily totals held, and how many days between the first and last have none."""
    found = TotalDay.objects.in_workspace(workspace).filter(bing_site_id=bing_site_id)
    span = found.aggregate(days=Count("id"), first=Min("day"), last=Max("day"))
    if not span["days"]:
        return None
    return {**span, "missing": (span["last"] - span["first"]).days + 1 - span["days"]}


def searches(workspace, bing_site_id) -> dict | None:
    """The dates of the lists of searches and pages."""
    dates: set[date] = set()
    for model in (QueryStat, PageStat):
        found = model.objects.in_workspace(workspace).filter(bing_site_id=bing_site_id)
        dates.update(found.values_list("day", flat=True).distinct())
    if not dates:
        return None
    return {"dates": len(dates), "first": min(dates), "last": max(dates), "grain": grain(list(dates))}


def of(workspace, row: BingSite) -> dict:
    """Everything the site's settings show about one Bing site."""
    answers = Answer.objects.in_workspace(workspace).filter(bing_site=row).order_by("method")
    crawl = CrawlDay.objects.in_workspace(workspace).filter(bing_site=row)
    linked = LinkedPage.objects.in_workspace(workspace).filter(bing_site=row)
    return {
        "totals": totals(workspace, row.id),
        "searches": searches(workspace, row.id),
        "crawl_days": crawl.count(),
        "linked_pages": linked.count(),
        "lists": [{"method": a.method, "rows": a.rows, "error": a.error, "asked": a.asked} for a in answers],
        "skipped": Skipped.objects.in_workspace(workspace).filter(bing_site=row).count(),
    }


def switch(workspace, bing_site_id) -> Schedule | None:
    return Schedule.objects.in_workspace(workspace).filter(kind=IMPORT_JOB, subject=bing_site_id).first()


def warning(workspace, row: BingSite, now: datetime | None = None) -> str:
    """What is keeping figures from coming in, or empty."""
    if row.first_asked_at is None:
        return ""
    turned = switch(workspace, row.id)
    on = turned is not None and turned.on
    if on and not keys.working(workspace):
        return NO_KEY
    if row.status == Status.FAILED:
        return row.error
    quiet = (now or timezone.now()) - (row.imported_at or row.first_asked_at)
    if on and quiet > QUIET and row.status not in BUSY:
        return row.error or STUCK.format(days=quiet.days)
    return ""
