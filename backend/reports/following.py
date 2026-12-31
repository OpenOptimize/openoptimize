"""Which searches a site follows: its pages' target keywords, and any that someone chose. See
docs/decisions/0157."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date
from typing import Any, Literal
from uuid import UUID

from googledata import sitepages, tracked
from googledata.tracked import Tracked
from sites import addresses
from sites.models import Page, PageUrl

from .models import FollowedSearch

# `added` is one someone chose to follow. The others are where a page's target keyword is from.
Why = Literal["added", "chosen", "brief", "suggested"]


def targets(workspace, site_id, suggested_by: date | None) -> dict[Tracked, Why]:
    """Each page's target keyword. Those suggested are left out without a newest day to suggest them by."""
    found: dict[Tracked, Why] = {}
    for row in sitepages.everything(workspace, site_id, None, suggested_by):
        if search := tracked.asked(row.target.keyword):
            found[Tracked(search, row.id)] = row.target.source
    return found


def followed(workspace, site_id, suggested_by: date | None) -> dict[Tracked, Why]:
    found = targets(workspace, site_id, suggested_by)
    own = FollowedSearch.objects.in_workspace(workspace).filter(site_id=site_id)
    rows = list(own.values_list("search", "page_id", "followed", "only_suggested"))
    now = _now(workspace, {page for _, page, _, _ in rows if page})
    # Stops first, so one followed for a page that is now part of another is followed there.
    for search, page, on, only_suggested in sorted(rows, key=lambda row: row[2]):
        if on:
            found.setdefault(Tracked(search, now.get(page, page)), "added")
        elif page not in now and (not only_suggested or found.get(Tracked(search, page)) == "suggested"):
            found.pop(Tracked(search, page), None)
    return found


def _now(workspace, pages: Collection[UUID]) -> dict[UUID, UUID]:
    """The page that each merged page is part of now. One that leads to another gives it all its addresses."""
    whole = PageUrl.objects.in_workspace(workspace).filter(page_id__in=pages).values("page_id")
    merged = Page.objects.in_workspace(workspace).filter(id__in=pages).exclude(id__in=whole)
    keys = {id_: addresses.page_key(address)[0] for id_, address in merged.values_list("id", "address")}
    urls = PageUrl.objects.in_workspace(workspace).filter(key__in=keys.values())
    holds = dict(urls.values_list("key", "page_id"))
    return {id_: holds[key] for id_, key in keys.items() if key in holds}


def follows(workspace, site_id, search: str) -> bool:
    """Whether a search is followed for the whole site."""
    own = FollowedSearch.objects.in_workspace(workspace)
    return own.filter(site_id=site_id, page=None, search=search, followed=True).exists()


def targeted(workspace, site_id, searches: Collection[str], page: UUID, stop: bool) -> dict[str, bool]:
    """Which of these are the page's target keyword, and whether it is only suggested.
    Asked before `decide`, as it can take a few seconds. One
    that is only suggested counts to stop it, but not to follow it, as those come and go."""
    wanted = {Tracked(search, page) for search in searches}
    found = {one.search: False for one in wanted & targets(workspace, site_id, None).keys()}
    if stop and len(found) < len(wanted):
        last = sitepages.standing(workspace, site_id).last
        found = {one.search: True for one in wanted & targets(workspace, site_id, last).keys()} | found
    return found


def decide(
    workspace, site_id, searches: Collection[str], page: UUID | None, on: bool, target: Mapping[str, bool]
) -> None:
    """Follow some searches, or stop. `target` is those that are followed without anyone deciding to, and only
    a decision against those is kept. Called in a transaction that holds the
    workspace, the site and the page."""
    own = FollowedSearch.objects.in_workspace(workspace).filter(site_id=site_id, search__in=searches)
    # In one order, so that two at once wait for each other.
    rows = list(own.filter(page__isnull=page is None).select_for_update().order_by("id"))
    now = _now(workspace, {row.page_id for row in rows if row.page_id})
    rows = [row for row in rows if now.get(row.page_id, row.page_id) == page]
    stopped = {row.search for row in rows if not row.followed and row.page_id == page}
    # Following a target keyword again is only to undo that it was stopped.
    kept = set(searches) - (stopped & set(target)) if on else set(searches) & set(target)
    gone = [row.id for row in rows if row.search not in kept or row.page_id != page]
    FollowedSearch.objects.in_workspace(workspace).filter(id__in=gone).delete()
    made: dict[str, Any] = {"workspace": workspace, "site_id": site_id, "page_id": page, "followed": on}
    FollowedSearch.objects.bulk_create(
        [
            FollowedSearch(**made, search=search, only_suggested=not on and target[search])
            for search in sorted(kept)
        ],
        update_conflicts=True,
        unique_fields=["site", "search", "page"],
        update_fields=["followed", "only_suggested", "decided"],
    )
