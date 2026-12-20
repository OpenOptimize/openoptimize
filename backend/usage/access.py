"""Who may see what the workspace spends, set its budget and go over it.

Each question has one function, so per-workspace roles (#195) change the answer here
and nowhere else: seeing usage is meant for owners and admins, and an admin role does
not exist yet. Setting the budget and going over it stay with owners.
"""

from __future__ import annotations

import uuid

from accounts.models import Membership, Workspace


def role(user_id: uuid.UUID | str | None, workspace: Workspace) -> str | None:
    """The person's role in the workspace, or None. A plain read: it takes no lock."""
    if user_id is None:
        return None
    return (
        Membership.objects.filter(
            user_id=user_id, user__is_active=True, organisation_id=workspace.organisation_id
        )
        .values_list("role", flat=True)
        .first()
    )


def can_see_usage(role: str | None) -> bool:
    """The Usage screen and each brief's cost. #195 adds admins here."""
    return role == Membership.Role.OWNER


def can_manage_budget(role: str | None) -> bool:
    """Setting, raising or turning off the monthly budget."""
    return role == Membership.Role.OWNER


def can_go_over_budget(role: str | None) -> bool:
    """Starting a build or import the budget says would take the month over it."""
    return role == Membership.Role.OWNER
