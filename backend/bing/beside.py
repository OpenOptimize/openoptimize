"""Bing beside Google (docs/decisions/0183). The two are only ever set side by side: their
positions and counts are never added together."""

from __future__ import annotations

import re
from datetime import date, timedelta

from django.db.models import Max

from googledata import query
from googledata.models import Source
from sites.models import PageUrl, SitePage

from . import screen
from .models import BingPage, BingSite, PageQueryStat, PageStat, QueryStat

# The last position that counts as ranking well: Google's and Bing's first page is about ten.
WELL = 10
# Each way round.
ROWS = 50
# A page's searches beside it.
SEARCHES = 10
# More searches than either gives.
EVERY = 10**6
# A sentence that names a field of the API.
API_ONLY = re.compile(r"\s*[^.]*`[^.]*\.")


def on_page(workspace, row: BingSite, site_id, page_id, given: tuple[date, date] | None) -> dict | None:
    """What Bing showed of one of the site's pages, on the dates given or its last 28 days."""
    if not SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page_id=page_id).exists():
        return None
    keys = PageUrl.objects.in_workspace(workspace).filter(page_id=page_id).values_list("key", flat=True)
    pages = BingPage.objects.in_workspace(workspace).filter(bing_site=row, key__in=list(keys))
    stats = PageStat.objects.in_workspace(workspace).filter(bing_site=row, page__in=pages)
    if given is None:
        last = PageStat.objects.in_workspace(workspace).filter(bing_site=row).aggregate(d=Max("day"))["d"]
        if last is None:
            return None
        given = (last - timedelta(days=27), last)
    inside = {"day__gte": given[0], "day__lte": given[1]}
    # With no list of pages on these dates, nothing is known of this one.
    if not PageStat.objects.in_workspace(workspace).filter(bing_site=row, **inside).exists():
        return None
    totals = screen._summed(stats.filter(**inside), "bing_site_id")
    pairs = PageQueryStat.objects.in_workspace(workspace).filter(bing_site=row, page__in=pages, **inside)
    searches = [{"query": q, "now": v} for q, v in screen._summed(pairs, "query__query").items()]
    searches.sort(key=lambda s: (-s["now"]["clicks"], -s["now"]["impressions"], s["query"]))
    return {
        "start": given[0],
        "end": given[1],
        "now": totals.get(row.id),
        "searches": searches[:SEARCHES],
    }


def _google(workspace, site_id, start: date, end: date) -> tuple[dict[str, dict], str, list[str]]:
    """Google's web searches on the same dates, why there are none, and what it says of them."""
    question = query.Question(source=Source.WEB, start=start, end=end, by=["query"], limit=EVERY)
    try:
        said = query.ask(workspace, site_id, question)
    except query.Refused as e:
        return {}, str(e), []
    rows = {r["query"].strip().lower(): r for r in said["rows"]}
    # A sentence about a field of the API means nothing on a screen.
    notes = [kept for note in said.get("notes", []) if (kept := API_ONLY.sub("", note))]
    if missing := len(said.get("days", {}).get("missing", [])):
        notes.append(f"Google has no figures for {missing} of these days, so its counts cover fewer.")
    return rows, "" if rows else "Google has no queries for these dates.", notes


def report(workspace, row: BingSite, site_id, period: tuple[date, date]) -> dict:
    """Searches one of them ranks the site on its first page for, and the other lower down.

    Only searches both list with a position: one that either leaves out could be anywhere, or
    hidden, so nothing is said of it."""
    stats = QueryStat.objects.in_workspace(workspace).filter(
        bing_site=row, day__gte=period[0], day__lte=period[1]
    )
    bing = screen._summed(stats, "query__query")
    google, why, notes = _google(workspace, site_id, *period)
    out: dict = {"google": bool(google), "note": why, "notes": notes, "compared": 0, "bing_only": 0}
    out |= {"bing": [], "other": []}
    if not google:
        return out
    for name, ours in bing.items():
        theirs = google.get(name.strip().lower())
        if theirs is None:
            out["bing_only"] += 1
            continue
        a, b = ours["position"], theirs["position"]
        if a is None or b is None:
            continue
        out["compared"] += 1
        said = {
            "query": name,
            "bing": ours,
            "google": {k: theirs[k] for k in ("clicks", "impressions", "ctr", "position")},
        }
        if a <= WELL < b:
            out["bing"].append(said)
        elif b <= WELL < a:
            out["other"].append(said)
    for key, side in (("bing", "bing"), ("other", "google")):
        out[key].sort(key=lambda r: (-r[side]["impressions"], r["query"]))
        out[f"{key}_total"] = len(out[key])
        out[key] = out[key][:ROWS]
    return out
