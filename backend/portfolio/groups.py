"""Groups of sites. See docs/decisions/0221.

A private group is its owner's alone: nobody else is told of it, owners and admins included. Anyone who
may change briefs can share one. Its owner, or an owner or admin, can change or delete a shared one.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower

from accounts.models import hold_workspace
from sites.models import Site

from .models import GroupedSite, SiteGroup


class Gone(Exception):
    """No such group, or not one this person sees."""


class NotAllowed(Exception):
    """They see it, and may not do this to it."""


def seen(workspace, user_id):
    """The groups this person sees, by name."""
    rows = SiteGroup.objects.in_workspace(workspace).filter(Q(shared=True) | Q(owner_id=user_id))
    return rows.order_by(Lower("name"), "created", "id")


def sites_of(workspace, groups: Iterable[SiteGroup]) -> dict[UUID, list[UUID]]:
    found: dict[UUID, list[UUID]] = {group.id: [] for group in groups}
    rows = GroupedSite.objects.in_workspace(workspace).filter(group__in=list(found)).order_by("site_id")
    for group_id, site_id in rows.values_list("group_id", "site_id"):
        found[group_id].append(site_id)
    return found


def may_change(group: SiteGroup, user_id, manages: bool) -> bool:
    return group.owner_id == user_id or (group.shared and manages)


def _hold(workspace, user_id, group_id, manages: bool) -> SiteGroup:
    """The workspace, its sites, then the group, as decision 0040 has it: a site being deleted takes
    its place in every group with it."""
    if not hold_workspace(workspace.id):
        raise Gone
    list(Site.objects.in_workspace(workspace).select_for_update(no_key=True).order_by("id").values_list("id"))
    if group_id is None:
        return SiteGroup(workspace=workspace, owner_id=user_id)
    rows = SiteGroup.objects.in_workspace(workspace).select_for_update(of=("self",))
    group = rows.filter(id=group_id).first()
    if group is None or not (group.shared or group.owner_id == user_id):
        raise Gone
    if not may_change(group, user_id, manages):
        raise NotAllowed
    return group


@transaction.atomic
def save(
    workspace, user_id, group_id, *, name: str, shared: bool, sites: list[UUID], manages: bool, shares: bool
) -> SiteGroup:
    """Make a group (`group_id` None) or change one. A site there is none of is left out: someone may
    have deleted it since the list being saved was loaded."""
    group = _hold(workspace, user_id, group_id, manages)
    if shared and not group.shared and not shares:
        raise NotAllowed
    if not shared and group.owner_id != user_id:
        # It would vanish for everyone, the person asking included.
        raise NotAllowed
    wanted = set(Site.objects.in_workspace(workspace).filter(id__in=sites).values_list("id", flat=True))
    group.name, group.shared = name, shared
    group.save()
    own = GroupedSite.objects.in_workspace(workspace).filter(group=group)
    held = dict(own.select_for_update(of=("self",)).order_by("id").values_list("site_id", "id"))
    own.filter(id__in=[id_ for site_id, id_ in held.items() if site_id not in wanted]).delete()
    GroupedSite.objects.bulk_create(
        GroupedSite(workspace=workspace, group=group, site_id=site_id)
        for site_id in sorted(wanted - set(held), key=str)
    )
    return group


@transaction.atomic
def delete(workspace, user_id, group_id, manages: bool) -> None:
    """The group, and none of its sites."""
    group = _hold(workspace, user_id, group_id, manages)
    GroupedSite.objects.in_workspace(workspace).filter(group=group).delete()
    SiteGroup.objects.in_workspace(workspace).filter(id=group.id).delete()
