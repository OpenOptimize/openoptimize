"""Deleting SEO tests. Apart from `seotests.py`, which knows of sends, as sites are deleted by code that
sends are built on."""

from __future__ import annotations

from collections.abc import Collection
from uuid import UUID

from accounts.models import Workspace

from .models import SeoTest, SeoTestPage


def remove(workspace: Workspace, tests: Collection[UUID]) -> None:
    """Row by row, the pages first, in a transaction that holds the site."""
    held = SeoTest.objects.in_workspace(workspace).filter(id__in=tests)
    ids = list(held.select_for_update().order_by("id").values_list("id", flat=True))
    about = SeoTestPage.objects.in_workspace(workspace).filter(test_id__in=ids)
    pages = list(about.select_for_update().order_by("id").values_list("id", flat=True))
    for model, gone in ((SeoTestPage, pages), (SeoTest, ids)):
        rows = model._base_manager.filter(workspace=workspace, id__in=gone)
        rows._raw_delete(rows.db)


def remove_for_site(workspace: Workspace, site_id: UUID) -> None:
    """For a site being deleted, in its transaction."""
    own = SeoTest.objects.in_workspace(workspace).filter(site_id=site_id)
    remove(workspace, list(own.values_list("id", flat=True)))
