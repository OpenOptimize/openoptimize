"""When someone who connected a site loses access, what they connected stops."""

from __future__ import annotations

from django.db import transaction

from accounts.models import Membership, hold_workspace

from .models import PublishConnection


@transaction.atomic
def on_member_lost(sender, instance: Membership, **kwargs) -> None:
    """Suspend what this person connected, in every workspace of the organisation, until someone
    reconnects it. Before their webhooks, which come later in the lock order (decision 0068)."""
    mine = PublishConnection.objects.filter(
        workspace__organisation_id=instance.organisation_id,
        connected_by_id=instance.user_id,
        removed__isnull=True,
        suspended=False,
    )
    # Found first, so every workspace is held, in id order, before any of its rows.
    found = sorted(set(mine.values_list("workspace_id", flat=True)))
    kept = [workspace_id for workspace_id in found if hold_workspace(workspace_id)]
    rows = PublishConnection.objects.filter(
        workspace_id__in=kept, connected_by_id=instance.user_id, removed__isnull=True
    )
    ids = list(rows.select_for_update().order_by("id").values_list("id", flat=True))
    PublishConnection.objects.filter(workspace_id__in=kept, id__in=ids).update(suspended=True)
