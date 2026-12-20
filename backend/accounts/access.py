"""Who may do what, in one place. See docs/decisions/0051.

Every route, job, export, webhook and API path asks here whether a login may act in a
workspace or on a brief, instead of reading memberships itself. A test fails if a route
module reads memberships or access rows directly.

A person's role in a workspace is the first that applies:

- **owner** or **admin**: their organisation role. They reach every workspace in it.
- **member**, **viewer** or **guest**: the role their `WorkspaceAccess` row gives them in
  that workspace. With no row, they have no access to it.

Nobody has a role while their login is switched off or their membership is suspended.

What each role may do is `ALLOWED`. A guest reads and writes only the briefs assigned to
them. Every function here is a plain read, except `held_role` and `held_can`, which a
write calls first in its transaction to hold the workspace and the login's membership.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum

from django.db import connection
from django.db.models import QuerySet
from django.http import HttpRequest

from .models import ROLES, BriefAssignment, Membership, User, Workspace, WorkspaceAccess, hold_workspace

OWNER, ADMIN, MEMBER, VIEWER, GUEST = ROLES
SESSION_KEY = "workspace"
NO_WORKSPACE = "This login has no workspace"


class Action(StrEnum):
    SEE = "see"  # open the workspace at all
    SEE_ALL = "see_all"  # every brief in it, not only assigned ones
    READ = "read"  # read one brief
    WRITE = "write"  # write one brief's draft, writer's brief and images
    CHANGE = "change"  # make briefs, change or delete them, share them, assign guests, see people
    MANAGE = "manage"  # people, workspace settings, automation and exports
    OWN = "own"  # give or take the owner role, delete the workspace


ALLOWED: dict[str, frozenset[Action]] = {
    OWNER: frozenset(Action),
    ADMIN: frozenset(Action) - {Action.OWN},
    MEMBER: frozenset({Action.SEE, Action.SEE_ALL, Action.READ, Action.WRITE, Action.CHANGE}),
    VIEWER: frozenset({Action.SEE, Action.SEE_ALL, Action.READ}),
    GUEST: frozenset({Action.SEE, Action.READ, Action.WRITE}),
}
# What a guest may do only on a brief assigned to them.
ASSIGNED_ONLY = frozenset({Action.READ, Action.WRITE})

UserId = uuid.UUID | str | None


def _membership(user_id: UserId, workspace: Workspace) -> tuple[int, str] | None:
    """The live membership's id and organisation role, if the login has one there."""
    if user_id is None:
        return None
    return (
        Membership.objects.filter(
            user_id=user_id,
            user__is_active=True,
            suspended__isnull=True,
            organisation_id=workspace.organisation_id,
        )
        .values_list("id", "role")
        .first()
    )


def _role(membership: tuple[int, str] | None, workspace: Workspace) -> str | None:
    if membership is None:
        return None
    membership_id, org_role = membership
    if org_role in (OWNER, ADMIN):
        return org_role
    return (
        WorkspaceAccess.objects.filter(workspace_id=workspace.id, membership_id=membership_id)
        .values_list("role", flat=True)
        .first()
    )


def role_in(user_id: UserId, workspace: Workspace) -> str | None:
    """The login's role in this workspace, or None when it has no access."""
    return _role(_membership(user_id, workspace), workspace)


def role_of(membership: Membership | None, workspace: Workspace) -> str | None:
    """The role a membership already read, perhaps under lock, gives in this workspace."""
    if membership is None or membership.suspended is not None or not membership.user.is_active:
        return None
    return _role((membership.id, membership.role), workspace)


def allows(role: str | None, action: Action) -> bool:
    """Whether a role may ever take this action. A guest's READ and WRITE also need the
    brief to be assigned to them; `can` checks that."""
    return role is not None and action in ALLOWED[role]


def _assigned(membership_id: int, workspace: Workspace, brief_id) -> bool:
    return BriefAssignment.objects.filter(
        workspace_id=workspace.id, brief_id=brief_id, membership_id=membership_id
    ).exists()


def can(user_id: UserId, action: Action, workspace: Workspace, brief_id=None) -> bool:
    """Whether this login may take this action in this workspace, on this brief if one is
    named. READ and WRITE need a brief for a guest."""
    membership = _membership(user_id, workspace)
    role = _role(membership, workspace)
    if not allows(role, action):
        return False
    if role == GUEST and action in ASSIGNED_ONLY:
        return brief_id is not None and _assigned(membership[0], workspace, brief_id)
    return True


def held_can(user_id: UserId, action: Action, workspace: Workspace, brief_id=None) -> bool:
    """`can`, asked again inside a write's transaction, with the workspace held and the
    login's membership locked FOR SHARE until the transaction ends (decision 0040, steps 1
    and 2: call it before taking any tenant row). A role change, a removal, or a guest
    being given or taken off a brief locks that membership for update, so it either came
    first and is seen here, or waits for this write to finish. Two writes by the same
    person don't wait on each other."""
    if user_id is None or not hold_workspace(workspace.id):
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            # Written as Django writes its own, quoted and unaliased, so the lock-order checks
            # in the tests read it like any other.
            'SELECT "accounts_membership"."id", "accounts_membership"."role" FROM "accounts_membership" '
            'INNER JOIN "accounts_user" ON ("accounts_membership"."user_id" = "accounts_user"."id") '
            'WHERE ("accounts_membership"."user_id" = %s AND "accounts_membership"."organisation_id" = %s '
            'AND "accounts_membership"."suspended" IS NULL AND "accounts_user"."is_active") '
            'FOR SHARE OF "accounts_membership"',
            [user_id, workspace.organisation_id],
        )
        row = cursor.fetchone()
    membership = (row[0], row[1]) if row else None
    role = _role(membership, workspace)
    if not allows(role, action):
        return False
    if role == GUEST and action in ASSIGNED_ONLY:
        return brief_id is not None and _assigned(membership[0], workspace, brief_id)
    return True


def has_access(user_id: UserId, workspace: Workspace) -> bool:
    """Whether the login may still open this workspace at all.

    API tokens, webhook deliveries and jobs ask this, or `can`, each time they are used,
    so access that ended without a signal (a suspension, a switched-off login, a deleted
    access row) still stops them.
    """
    return role_in(user_id, workspace) is not None


def visible_briefs(user_id: UserId, workspace: Workspace, briefs: QuerySet) -> QuerySet:
    """`briefs` (already held to this workspace) cut down to those the login may read."""
    membership = _membership(user_id, workspace)
    role = _role(membership, workspace)
    if not allows(role, Action.READ):
        return briefs.none()
    if role != GUEST:
        return briefs
    return given_to(user_id, workspace, briefs)


def given_to(user_id: UserId, workspace: Workspace, briefs: QuerySet) -> QuerySet:
    """`briefs` cut down to those given to this login as a guest, for a caller that already
    found its role is guest: the role is not read again, so it can't change part way."""
    assigned = BriefAssignment.objects.filter(
        workspace_id=workspace.id,
        membership__user_id=user_id,
        membership__suspended__isnull=True,
        membership__organisation_id=workspace.organisation_id,
    ).values("brief_id")
    return briefs.filter(id__in=assigned)


def workspaces_of(user_id: UserId) -> list[tuple[Workspace, str]]:
    """Every workspace the login can open, with its role there, in the order they joined."""
    if user_id is None:
        return []
    found: list[tuple[Workspace, str]] = []
    memberships = Membership.objects.filter(
        user_id=user_id, user__is_active=True, suspended__isnull=True
    ).order_by("created", "id")
    for membership in memberships:
        if membership.role in (OWNER, ADMIN):
            for workspace in Workspace.objects.filter(organisation_id=membership.organisation_id).order_by(
                "created", "id"
            ):
                found.append((workspace, membership.role))
            continue
        rows = (
            WorkspaceAccess.objects.filter(
                membership=membership, workspace__organisation_id=membership.organisation_id
            )
            .select_related("workspace")
            .order_by("workspace__created", "workspace_id")
        )
        found.extend((row.workspace, row.role) for row in rows)
    return found


# --- the signed-in person's current workspace ----------------------------------------


@dataclass(frozen=True)
class Place:
    """The workspace a request works in, who is asking and their role there."""

    workspace: Workspace
    user: User
    role: str

    def allows(self, action: Action) -> bool:
        return allows(self.role, action)

    def can(self, action: Action, brief_id=None) -> bool:
        return can(self.user.pk, action, self.workspace, brief_id)

    def visible(self, briefs: QuerySet) -> QuerySet:
        """`briefs` cut down to those this person may read, from the role already found:
        only a guest's list needs another query, for the briefs given to them."""
        if self.role == GUEST:
            return given_to(self.user.pk, self.workspace, briefs)
        return briefs if self.allows(Action.READ) else briefs.none()


def current(request: HttpRequest) -> Place | None:
    """The workspace this browser works in: the one its session names while the login can
    still open it, otherwise the first one it can, which the session then remembers."""
    user = request.user
    if not user.is_authenticated:
        return None
    wanted = request.session.get(SESSION_KEY)
    if wanted:
        workspace = Workspace.objects.filter(id=wanted).first()
        role = role_in(user.pk, workspace) if workspace is not None else None
        if role is not None:
            return Place(workspace, user, role)
    options = workspaces_of(user.pk)
    if not options:
        return None
    workspace, role = options[0]
    choose(request, workspace)
    return Place(workspace, user, role)


def choose(request: HttpRequest, workspace: Workspace) -> None:
    """Make this the workspace the browser works in. The caller has checked access."""
    if request.session.get(SESSION_KEY) != str(workspace.id):
        request.session[SESSION_KEY] = str(workspace.id)


def held_role(user_id: UserId, workspace: Workspace) -> str | None:
    """The login's role, read with its membership locked until the transaction ends, so a
    change of role or a removal either came first or waits. Holds the workspace first, as
    decision 0040's order needs; None if the workspace has gone."""
    if user_id is None or not hold_workspace(workspace.id):
        return None
    membership = (
        Membership.objects.select_for_update(of=("self",))
        .filter(
            user_id=user_id,
            user__is_active=True,
            suspended__isnull=True,
            organisation_id=workspace.organisation_id,
        )
        .values_list("id", "role")
        .first()
    )
    return _role(membership, workspace)


def assigned_elsewhere(workspace: Workspace, brief_ids) -> bool:
    """Whether a guest assignment of another workspace points at any of these briefs (only a
    bad import makes one). A brief delete would cascade into it."""
    return BriefAssignment.objects.filter(brief_id__in=brief_ids).exclude(workspace_id=workspace.id).exists()


def hold_assignments(workspace: Workspace, brief_ids) -> None:
    """Lock these briefs' guest assignments, in id order, before a delete cascades into them
    (decision 0040: delete locks every row it removes first, never several in one unordered
    statement)."""
    list(
        BriefAssignment.objects.filter(workspace_id=workspace.id, brief_id__in=brief_ids)
        .select_for_update()
        .order_by("id")
        .values_list("id", flat=True)
    )
