"""Removed people, once they can no longer be restored. See docs/decisions/0051.

Removing someone suspends their membership. After SUSPENDED_DAYS it is deleted with
their access rows and guest assignments, and so is their login, unless something else
still uses it: another organization, or a row that names them, such as a brief they
wrote. A login kept for its name stays switched off.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from accounts.models import BriefAssignment, Membership, Workspace, WorkspaceAccess, hold_workspace
from portfolio.models import GroupedSite, OverviewLayout, SiteChoice, SiteGroup

from .delete import _delete_accounts, still_needed


def purge_suspended() -> int:
    """Delete memberships suspended longer than SUSPENDED_DAYS. The worker's housekeeping."""
    cutoff = timezone.now() - timedelta(days=settings.SUSPENDED_DAYS)
    organisations = (
        Membership.objects.filter(suspended__lte=cutoff).values_list("organisation_id", flat=True).distinct()
    )
    purged = 0
    for organisation_id in list(organisations):
        purged += _purge(organisation_id, cutoff)
    return purged


@transaction.atomic
def _purge(organisation_id, cutoff) -> int:
    # Decision 0040, rule 1: the organization's workspaces in id order, its memberships,
    # the logins in id order, then the workspace rows.
    workspaces = list(
        Workspace.objects.filter(organisation_id=organisation_id).order_by("id").values_list("id", flat=True)
    )
    for workspace_id in workspaces:
        hold_workspace(workspace_id)
    gone = list(
        Membership.objects.select_for_update()
        .filter(organisation_id=organisation_id, suspended__lte=cutoff)
        .order_by("id")
    )
    if not gone:
        return 0
    people = sorted({m.user_id for m in gone})
    list(
        get_user_model()
        .objects.select_for_update()
        .filter(id__in=people)
        .order_by("id")
        .values_list("id", flat=True)
    )
    ids = [m.id for m in gone]
    for model in (BriefAssignment, WorkspaceAccess):
        # By the workspace ids already held, not through a join: a join would lock the
        # workspaces again, for update, after these rows.
        rows = model._base_manager.filter(workspace_id__in=workspaces, membership_id__in=ids).order_by("id")
        list(rows.select_for_update().values_list("id", flat=True))
        rows._raw_delete(rows.db)
    # Pins, hidden sites, private groups and how Overview is arranged are of no use to anyone else, so
    # they don't keep a login. A shared group stays, as nobody's.
    own = SiteGroup._base_manager.filter(workspace_id__in=workspaces, owner_id__in=people)
    list(own.select_for_update().order_by("id").values_list("id", flat=True))
    own.filter(shared=True).update(owner=None)
    private = list(own.values_list("id", flat=True))
    for model, which in (
        (SiteChoice, {"user_id__in": people}),
        (OverviewLayout, {"user_id__in": people}),
        (GroupedSite, {"group_id__in": private}),
        (SiteGroup, {"id__in": private}),
    ):
        rows = model._base_manager.filter(workspace_id__in=workspaces, **which)
        list(rows.select_for_update().order_by("id").values_list("id", flat=True))
        rows._raw_delete(rows.db)
    rows = Membership._base_manager.filter(id__in=ids)
    rows._raw_delete(rows.db)
    unused = set(people) - set(
        Membership.objects.filter(user_id__in=people).values_list("user_id", flat=True)
    )
    _delete_accounts(unused - still_needed(unused))
    return len(ids)
