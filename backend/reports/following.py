"""Which searches a site follows: its pages' target keywords, and any that someone chose. See
docs/decisions/0157."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date
from typing import Any, Literal
from uuid import UUID

from googledata import sitepages, tracked
from googledata.tracked import Tracked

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
    for search, page, on in own.values_list("search", "page_id", "followed"):
        one = Tracked(search, page)
        if on:
            found.setdefault(one, "added")
        else:
            found.pop(one, None)
    return found


def follows(workspace, site_id, search: str) -> bool:
    """Whether a search is followed for the whole site."""
    own = FollowedSearch.objects.in_workspace(workspace)
    return own.filter(site_id=site_id, page=None, search=search, followed=True).exists()


def decide(workspace, site_id, searches: Collection[str], page: UUID | None, on: bool) -> None:
    """Follow some searches, or stop. Called in a transaction that holds the workspace, the site and the
    page."""
    own = FollowedSearch.objects.in_workspace(workspace)
    if page is None and not on:
        # None of these is followed unless someone asked for it.
        rows = own.filter(site_id=site_id, page=None, search__in=searches)
        held = list(rows.select_for_update().order_by("id").values_list("id", flat=True))
        own.filter(id__in=held).delete()
        return
    made: dict[str, Any] = {"workspace": workspace, "site_id": site_id, "page_id": page, "followed": on}
    FollowedSearch.objects.bulk_create(
        # In one order, so that two at once wait for each other.
        [FollowedSearch(**made, search=search) for search in sorted(set(searches))],
        update_conflicts=True,
        unique_fields=["site", "search", "page"],
        update_fields=["followed", "decided"],
    )
