"""Locking and clearing publishing rows when what they hang from is deleted.

The order is decision 0066's: a connection comes after the site's rows and before the brief;
publications, attempts and sent images come after the uploads and before webhooks. Nothing
here talks to WordPress: deleting something in OpenOptimize never changes a post.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from django.utils import timezone

from accounts.models import Workspace

from .models import Publication, PublishAttempt, PublishConnection, PublishedMedia

# What a brief's delete cascades to, and how each row names the brief.
BY_BRIEF = (
    (Publication, "brief_id__in"),
    (PublishAttempt, "publication__brief_id__in"),
    (PublishedMedia, "upload__brief_id__in"),
)


def hold_for_briefs(workspace: Workspace, brief_ids: Iterable[UUID], upload_ids: Iterable[UUID]) -> None:
    """Lock what a delete of these briefs cascades to, in order. Call it holding the briefs and
    their uploads: then no row can be added while this looks.

    Each lock names the ids the cascade will delete by, so it takes nothing the cascade doesn't."""

    def lock(rows) -> list[UUID]:
        return list(rows.select_for_update().order_by("id").values_list("id", flat=True))

    of_briefs = Publication.objects.in_workspace(workspace).filter(brief_id__in=list(brief_ids))
    found = list(of_briefs.values_list("id", flat=True))
    if found:
        publications = lock(Publication.objects.in_workspace(workspace).filter(id__in=found))
        lock(PublishAttempt.objects.in_workspace(workspace).filter(publication_id__in=publications))
    if upload_ids := list(upload_ids):
        lock(PublishedMedia.objects.in_workspace(workspace).filter(upload_id__in=upload_ids))


def held_elsewhere(workspace: Workspace, brief_ids: Iterable[UUID]) -> bool:
    """Whether a delete of these briefs would cascade to another workspace's rows here."""
    return any(
        model._base_manager.filter(**{column: list(brief_ids)}).exclude(workspace_id=workspace.id).exists()
        for model, column in BY_BRIEF
    )


def remove_for_site(workspace: Workspace, site_id: UUID) -> None:
    """Disconnect the connections of a site being deleted. Call it holding the site and before
    any brief. Their history stays, and so do the posts."""
    rows = PublishConnection.objects.in_workspace(workspace)
    held = list(rows.select_for_update().filter(site_id=site_id).order_by("id"))
    now = timezone.now()
    for row in held:
        row.site, row.password_sealed, row.removed = None, "", row.removed or now
        row.save(update_fields=["site", "password_sealed", "removed"])
