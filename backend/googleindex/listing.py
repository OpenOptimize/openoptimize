"""How a site's pages stand in Google's index: over time, by reason, page by page, and one page's
history. See docs/decisions/0196.

What Google last said of each page is joined to its clicks when asked for, as the Pages screen
does (docs/decisions/0110). A page nobody has an answer for is unknown, and never "not indexed".
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, get_args
from uuid import UUID

from django.db.models import QuerySet
from django.utils import timezone

from accounts.models import Workspace
from googledata import pages as search_pages
from googledata.properties import google_today
from sites import addresses
from sites.models import Page, SitePage

from . import checking, reasons
from .models import IndexChange, IndexDay, PageIndex

Status = Literal["indexed", "not-indexed", "unknown"]
Need = Literal["dropped", "new-out", "sitemap-out", "other-address", "clicks-no-sitemap", "stale"]
NEEDS: tuple[Need, ...] = get_args(Need)
# Google goes back to most pages within weeks, so by then something is keeping it away.
STALE = timedelta(days=90)
# How long a new page is given, and for how long after that it is still a new one.
NEW_GIVEN, NEW_UNTIL = timedelta(days=14), timedelta(days=90)
Sort = Literal["title", "address", "clicks", "reason", "crawled", "checked", "changed"]
# As long as Search Console's own figures go back.
DAYS_SHOWN = 487
# These read best from the lowest.
FIRST_UP = ("title", "address", "reason", "crawled", "checked")
WORDS = ("title", "address")


@dataclass
class Row:
    id: UUID
    address: str
    title: str
    first_seen: datetime
    # None without Search Console figures.
    clicks: int | None = None
    known: PageIndex | None = None
    # Whether the site's sitemaps have it. None when that isn't known.
    in_sitemap: bool | None = None
    # When it was first seen out of the index after being in it.
    dropped: datetime | None = None
    # Found after the site's first pages were, so it may be new and not only new to us.
    joined: bool = False
    # What about the page wants looking at.
    needs: list[Need] = field(default_factory=list)

    @property
    def status(self) -> Status:
        indexed = self.known.indexed if self.known else None
        return "unknown" if indexed is None else "indexed" if indexed else "not-indexed"

    @property
    def reason(self) -> str:
        return self.known.coverage if self.known else ""

    @property
    def google_address(self) -> str:
        """The address Google shows instead of this one. Empty when it is this one, or unknown."""
        return other(self.known.google_canonical, self.address) if self.known else ""

    @property
    def own_address(self) -> str:
        """The address the page itself names as the main one. Empty when it is this one, or none."""
        return other(self.known.user_canonical, self.address) if self.known else ""

    def wants(self, now: datetime) -> list[Need]:
        out = self.status == "not-indexed"
        age = now - self.first_seen
        known = self.known
        found: dict[Need, bool] = {
            "dropped": out and self.dropped is not None,
            "new-out": out and self.joined and self.dropped is None and NEW_GIVEN <= age < NEW_UNTIL,
            "sitemap-out": out and self.in_sitemap is True,
            # A page that names the address Google shows meant that, and so did one that redirects.
            "other-address": bool(self.google_address)
            and not reasons.redirects(self.reason)
            and bool(other(known.google_canonical, known.user_canonical or self.address)),
            "clicks-no-sitemap": bool(self.clicks) and self.in_sitemap is False,
            # As of when Google was asked: it may have been back since.
            "stale": known is not None
            and known.crawled is not None
            and known.checked is not None
            and known.checked - known.crawled > STALE,
        }
        return [need for need in NEEDS if found[need]]

    def value(self, name: str) -> Any:
        if name == "title":
            return (self.title or self.address).casefold()
        if name == "address":
            return self.address.casefold()
        if name == "clicks":
            return self.clicks
        if name == "reason":
            return self.reason.casefold()
        return getattr(self.known, name) if self.known else None


def other(named: str, address: str) -> str:
    """`named`, unless it is the same page as `address`."""
    if not named or named == address:
        return ""
    try:
        same = addresses.page_key(named) == addresses.page_key(address)
    except ValueError:
        same = False
    return "" if same else named


def everything(workspace: Workspace, site_id: UUID) -> list[Row]:
    """Every page of the site. Google's whole answers are left out: they are big, and only the
    pages shown need them."""
    own = checking.listed(workspace, site_id)
    rows = {
        id_: Row(id_, address, " ".join((title or h1).split()), seen)
        for id_, address, title, h1, seen in own.values_list("id", "address", "title", "h1", "first_seen")
    }
    for known in PageIndex.objects.in_workspace(workspace).filter(page_id__in=own).defer("answer"):
        # What Google said of an address the page no longer has says nothing of this one.
        if known.page_id in rows and known.address == rows[known.page_id].address:
            rows[known.page_id].known = known
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site_id)
    since: dict[UUID, datetime | None] = {}
    for page_id, mapped, when in listed.values_list("page_id", "in_sitemap", "listed"):
        if page_id in rows:
            rows[page_id].in_sitemap = mapped
            since[page_id] = when
    for page_id, seen in _dropped(workspace, own, rows):
        rows[page_id].dropped = seen
    # Empty for a page listed before this was kept: then all that have a date came later.
    earlier = None in since.values()
    began = min((when for when in since.values() if when), default=None)
    for page_id, when in since.items():
        # One that left the list and came back is as old as it was, and so is one another site had.
        back = when is not None and when - rows[page_id].first_seen > timedelta(days=1)
        later = when is not None and (earlier or when - began > timedelta(days=1))
        rows[page_id].joined = later and not back
    if search_pages._last_day(workspace, site_id) is not None:
        clicks = checking.clicks_of(workspace, site_id)
        for row in rows.values():
            row.clicks = clicks.get(row.id, 0)
    now = timezone.now()
    for row in rows.values():
        row.needs = row.wants(now)
    return list(rows.values())


def _dropped(workspace: Workspace, own: QuerySet, rows: dict[UUID, Row]) -> list[tuple[UUID, datetime]]:
    """The pages not in the index that were before, and when they were first seen out of it. Only
    at the address they have now: Google dropped nothing when a page moved."""
    out = PageIndex.objects.in_workspace(workspace).filter(page_id__in=own, indexed=False)
    changes = IndexChange.objects.in_workspace(workspace).filter(page_id__in=out.values("page_id"))
    found: dict[UUID, datetime | None] = {}
    was: set[UUID] = set()
    changes = changes.order_by("seen", "id").values_list("page_id", "address", "indexed", "seen")
    for page_id, address, indexed, seen in changes:
        if page_id not in rows or rows[page_id].address != address:
            continue
        if indexed:
            was.add(page_id)
            found[page_id] = None
        elif indexed is False and page_id in was and found.get(page_id) is None:
            found[page_id] = seen
    return [(page, seen) for page, seen in found.items() if seen and rows[page].status == "not-indexed"]


def needing(rows: list[Row]) -> list[dict]:
    """How many pages want looking at, by what for. None when none is known to and some can't be
    told, and `least` when there may be more than are counted."""
    counts = Counter(need for row in rows for need in row.needs)
    unmapped = [row for row in rows if row.in_sitemap is None]
    figures = {"clicks-no-sitemap": bool(rows) and all(row.clicks is None for row in rows)}
    unknown = {
        "sitemap-out": any(row.status == "not-indexed" for row in unmapped),
        "clicks-no-sitemap": figures["clicks-no-sitemap"] or any(row.clicks for row in unmapped),
    }
    return [
        {
            "need": n,
            "pages": counts[n] or (None if unknown.get(n) else 0),
            "least": bool(counts[n] and unknown.get(n)),
            "figures": figures.get(n, False),
        }
        for n in NEEDS
    ]


def by_reason(rows: list[Row]) -> list[dict]:
    """How many pages Google gives each reason for, those not indexed first, then the most."""
    counts = Counter((row.reason, row.status) for row in rows if row.status != "unknown")
    found = [
        {"reason": reason, "indexed": status == "indexed", "pages": n, "meaning": reasons.meaning(reason)}
        for (reason, status), n in counts.items()
    ]
    return sorted(found, key=lambda r: (r["indexed"], -r["pages"], r["reason"]))


def narrowed(
    rows: list[Row],
    search: str,
    status: str,
    reason: str,
    need: str = "",
    among: set[UUID] | None = None,
) -> list[Row]:
    words = search.casefold().split()
    return [
        row
        for row in rows
        if all(any(w in row.value(text) for text in WORDS) for w in words)
        and (not status or row.status == status)
        and (not reason or row.reason == reason)
        and (among is None or row.id in among)
        and (not need or need in row.needs)
    ]


def ordered(rows: list[Row], sort: str, descending: bool) -> list[Row]:
    """Those with nothing to sort by come last either way, and ties always fall the same way."""
    rows = sorted(rows, key=lambda row: (-(row.clicks or 0), row.address))
    have = [row for row in rows if row.value(sort) not in (None, "")]
    have.sort(key=lambda row: row.value(sort), reverse=descending)
    return have + [row for row in rows if row.value(sort) in (None, "")]


def rich_of(answer: dict) -> list[dict]:
    """The rich results Google found on a page, and what is wrong with each."""
    found = answer.get("richResultsResult")
    items = found.get("detectedItems") if isinstance(found, dict) else None
    out = []
    for kind in _dicts(items):
        issues = {
            (str(i.get("issueMessage") or ""), i.get("severity") == "ERROR")
            for item in _dicts(kind.get("items"))
            for i in _dicts(item.get("issues"))
        }
        out.append(
            {
                "type": str(kind.get("richResultType") or ""),
                "items": len(_dicts(kind.get("items"))),
                "issues": [
                    {"message": m, "error": e} for m, e in sorted(issues, key=lambda i: (not i[1], i[0]))
                ],
            }
        )
    return out


def _dicts(found: object) -> list[dict]:
    return [f for f in found if isinstance(f, dict)] if isinstance(found, list) else []


def _texts(found: object) -> list[str]:
    return [f for f in found if isinstance(f, str)] if isinstance(found, list) else []


def answers(workspace: Workspace, page_ids: list[UUID]) -> dict[UUID, dict]:
    rows = PageIndex.objects.in_workspace(workspace).filter(page_id__in=page_ids)
    return dict(rows.values_list("page_id", "answer"))


def over_time(workspace: Workspace, site_id: UUID) -> list[dict]:
    """How the site stood on each day any page was checked. A day without checks isn't there."""
    rows = IndexDay.objects.in_workspace(workspace).filter(
        site_id=site_id, day__gt=google_today() - timedelta(days=DAYS_SHOWN)
    )
    return list(rows.order_by("day").values("day", "pages", "checked", "indexed"))


def one(workspace: Workspace, site_id: UUID, page_id: UUID) -> dict | None:
    """All that is known of a page, and how it changed, the newest first. None when it isn't one
    of the site's."""
    page = checking.listed(workspace, site_id).filter(id=page_id).first()
    if page is None:
        return None
    known = PageIndex.objects.in_workspace(workspace).filter(page_id=page_id, address=page.address).first()
    answer = known.answer if known else {}
    status = answer.get("indexStatusResult")
    status = status if isinstance(status, dict) else {}
    changes = IndexChange.objects.in_workspace(workspace).filter(page_id=page_id).order_by("-seen", "-id")
    return {
        "meaning": reasons.meaning(known.coverage) if known else "",
        "robots": known.robots if known else "",
        "indexing": known.indexing if known else "",
        "fetch": known.fetch if known else "",
        "crawled_as": known.crawled_as if known else "",
        "google_canonical": known.google_canonical if known else "",
        "user_canonical": known.user_canonical if known else "",
        "first_checked": known.first_checked if known else None,
        "error": known.error if known else "",
        "sitemaps": _texts(status.get("sitemap")),
        "linked_from": _texts(status.get("referringUrls")),
        "link": _search_console(answer),
        "rich": rich_of(answer),
        "history": [_change(c, page) for c in changes],
    }


def _change(c: IndexChange, page: Page) -> dict:
    return {
        "seen": c.seen,
        "address": other(c.address, page.address),
        "status": "unknown" if c.indexed is None else "indexed" if c.indexed else "not-indexed",
        "reason": c.coverage,
        "google_address": other(c.google_canonical, page.address),
        "own_address": other(c.user_canonical, page.address),
        "robots": c.robots,
        "indexing": c.indexing,
        "fetch": c.fetch,
        "rich": c.rich,
    }


def _search_console(answer: dict) -> str:
    """Google's own link to its answer, where someone can ask for the page to be indexed."""
    link = answer.get("inspectionResultLink")
    return link if isinstance(link, str) and link.startswith("https://search.google.com/") else ""
