"""Who may see what the workspace spends, set its budget and go over it.

Each question has one function, and each asks `accounts.access` (decision 0051): seeing
usage, setting the budget and going over it are for owners and admins, the people who
manage the workspace. Members, viewers and guests do none of them.
"""

from __future__ import annotations

import uuid

from accounts import access
from accounts.access import Action
from accounts.models import Workspace


def role(user_id: uuid.UUID | str | None, workspace: Workspace) -> str | None:
    """The person's role in the workspace, or None. A plain read: it takes no lock."""
    if user_id is None:
        return None
    return access.role_in(user_id, workspace)


def held_role(user_id: uuid.UUID | str | None, workspace: Workspace) -> str | None:
    """The person's role, with the workspace and their membership held until the transaction
    ends (decision 0040's order), so a change of role that lands meanwhile waits or is seen."""
    return access.held_role(user_id, workspace)


def can_see_usage(role: str | None) -> bool:
    """The Usage screen and each brief's cost."""
    return access.allows(role, Action.MANAGE)


def can_manage_budget(role: str | None) -> bool:
    """Setting, raising or turning off the monthly budget."""
    return access.allows(role, Action.MANAGE)


def can_go_over_budget(role: str | None) -> bool:
    """Starting a build or import the budget says would take the month over it. The same
    people as set the budget: they could raise it instead."""
    return access.allows(role, Action.MANAGE)
