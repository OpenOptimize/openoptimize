"""People in a workspace, and each person's own login. See docs/decisions/0020 and 0051.

Owners and admins invite people, change roles, remove and restore people and make reset
links; only an owner gives or takes the owner role. Everyone can change their own name
and password, and leave. Invite and reset links are opened before anyone is signed in,
so those routes are limited like sign-in and say the same thing for a link that never
existed as for one that has run out.

Every decision about who may do what is asked of `access`. The membership rows read here
are the ones being changed, read again under lock.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, password_validation, update_session_auth_hash
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F
from django.dispatch import Signal
from django.http import HttpRequest
from django.utils import timezone
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from ninja.utils import check_csrf
from pydantic import Field, StrictInt

from . import access, mail, throttle
from .access import ADMIN, GUEST, MEMBER, OWNER, Action, Place
from .models import (
    DEFAULT_SCORE_SPLIT,
    ROLES,
    BriefAssignment,
    Invite,
    Membership,
    ResetLink,
    User,
    Workspace,
    WorkspaceAccess,
    hash_link_token,
    hold_workspace,
    new_link_token,
)

people = Router(auth=django_auth)
links = Router()

GONE = "This link has expired or has already been used. Ask an owner or admin for a new one."
ONLY_OWNER = "Only an owner can do that"
ONLY_MANAGER = "Only an owner or admin can do that"
NOT_YOUR_ROLE = "Your role in this workspace can't do that"
CHOOSE_ROLE = "Choose owner, admin, member, viewer or guest"
ELSEWHERE = (
    "This person also uses their login in another organisation, so only they can change its "
    "password. If they're locked out, whoever runs the server can make a reset link with the "
    "reset_link command."
)

# Sent inside the transaction that suspends a membership, after it is saved and the
# login is held: the public API turns off what the person made.
member_suspended = Signal()


# --- shapes -----------------------------------------------------------------


class PersonOut(Schema):
    id: UUID
    email: str
    name: str
    role: str
    joined: datetime


class RemovedOut(Schema):
    id: UUID
    email: str
    name: str
    role: str
    removed: datetime
    restore_until: datetime


class InviteOut(Schema):
    id: UUID
    email: str
    role: str
    created: datetime
    expires: datetime


class PeopleOut(Schema):
    can_manage: bool
    can_own: bool
    can_email: bool
    me: UUID
    my_role: str
    members: list[PersonOut]
    removed: list[RemovedOut]
    invites: list[InviteOut]


class InviteIn(Schema):
    email: str = Field(max_length=254)
    role: str = MEMBER


class MadeLinkOut(Schema):
    """A new link. The token is shown this once; only its hash is kept."""

    token: str
    expires: datetime


class MadeInviteOut(MadeLinkOut):
    invite: InviteOut


class EmailLinkIn(Schema):
    token: str = Field(max_length=200)


class EmailedOut(Schema):
    to: str


class RoleIn(Schema):
    role: str


class NameIn(Schema):
    name: str = Field(min_length=1, max_length=120)


class PasswordIn(Schema):
    current: str = Field(max_length=200)
    new: str = Field(min_length=1, max_length=200)


class UserOut(Schema):
    id: UUID
    email: str
    name: str


class WorkspaceOut(Schema):
    id: UUID
    name: str
    role: str


class SessionOut(Schema):
    setup_needed: bool
    user: UserOut | None = None
    workspace: WorkspaceOut | None = None


class InvitePreview(Schema):
    email: str
    workspace: str
    role: str
    # The email already has a login: the person signs in to it to accept.
    has_login: bool
    signed_in: bool


class ResetPreview(Schema):
    email: str


class JoinIn(Schema):
    # Only for a new login. Someone who already has one signs in and sends neither.
    name: str = Field(default="", max_length=120)
    password: str = Field(default="", max_length=200)


class NewPasswordIn(Schema):
    password: str = Field(min_length=1, max_length=200)


class ScoreSplit(Schema):
    coverage: StrictInt
    usage: StrictInt
    structure: StrictInt


class WorkspaceSettingsIn(Schema):
    score_split: ScoreSplit


class WorkspaceSettingsOut(Schema):
    can_manage: bool
    score_split: ScoreSplit
    default_score_split: ScoreSplit


# --- helpers ----------------------------------------------------------------


def place_of(request: HttpRequest) -> Place:
    """The workspace this request works in, or 403."""
    place = access.current(request)
    if place is None:
        raise HttpError(403, access.NO_WORKSPACE)
    return place


def allowed(request: HttpRequest, action: Action) -> Place:
    """The request's workspace, if the person's role there allows this action; else 403."""
    place = place_of(request)
    if not place.allows(action):
        raise HttpError(403, refusal(action))
    return place


def refusal(action: Action) -> str:
    if action is Action.OWN:
        return ONLY_OWNER
    if action is Action.MANAGE:
        return ONLY_MANAGER
    return NOT_YOUR_ROLE


def held(request: HttpRequest, action: Action) -> Workspace:
    """The request's workspace, with the person's membership locked until the transaction
    ends and their role checked again under that lock. Call inside a transaction."""
    place = allowed(request, action)
    role = access.held_role(request.user.pk, place.workspace)
    if not access.allows(role, action):
        raise HttpError(403, refusal(action))
    return place.workspace


def _lock_members(workspace: Workspace) -> list[Membership]:
    """Hold every membership of the workspace's organisation until the transaction ends,
    so two owners demoting each other at once cannot leave nobody in charge. Every
    workspace of the organisation is held first, in id order, as a delete takes a
    workspace before memberships: removing someone goes on to their webhooks in each."""
    siblings = Workspace.objects.filter(organisation_id=workspace.organisation_id).order_by("id")
    for workspace_id in siblings.values_list("id", flat=True):
        hold_workspace(workspace_id)
    return list(
        Membership.objects.select_for_update()
        .filter(organisation_id=workspace.organisation_id)
        .select_related("user")
        .order_by("id")
    )


def _live(m: Membership) -> bool:
    return m.suspended is None and m.user.is_active


def _manager(members: list[Membership], request: HttpRequest) -> Membership:
    """The requester's own membership among those locked, if it still makes them an owner
    or admin; else 403. A demotion or removal that came first is seen here."""
    mine = next((m for m in members if m.user_id == request.user.pk and _live(m)), None)
    if mine is None or mine.role not in (OWNER, ADMIN):
        raise HttpError(403, ONLY_MANAGER)
    return mine


def _workspace_roles(workspace: Workspace, members: list[Membership]) -> dict[int, str]:
    """Each membership's role in this workspace, for those that have one."""
    rows = dict(
        WorkspaceAccess.objects.filter(
            workspace_id=workspace.id, membership_id__in=[m.id for m in members]
        ).values_list("membership_id", "role")
    )
    found = {}
    for m in members:
        role = m.role if m.role in (OWNER, ADMIN) else rows.get(m.id)
        if role is not None:
            found[m.id] = role
    return found


def _owners(members: list[Membership]) -> list[Membership]:
    return [m for m in members if m.role == OWNER and _live(m)]


def _check_password(password: str, user: User | None = None) -> None:
    try:
        password_validation.validate_password(password, user)
    except ValidationError as e:
        raise HttpError(400, " ".join(e.messages)) from e


def _require_csrf(request: HttpRequest) -> None:
    # These routes sign someone in, so there is no session for the usual check yet.
    if check_csrf(request, lambda: None):
        raise HttpError(403, "The page is out of date. Reload and try again.")


def _limited(request: HttpRequest, token: str) -> throttle.Attempt:
    """Count a try at a link against the same per-address limit as sign-in."""
    try:
        return throttle.begin(request, "link:" + token)
    except throttle.TooManyAttempts as e:
        unit = "minute" if e.minutes == 1 else "minutes"
        raise HttpError(429, f"Too many tries. Try again in {e.minutes} {unit}.") from e


def _invite_out(invite: Invite) -> dict:
    return {
        "id": invite.id,
        "email": invite.email,
        "role": invite.role,
        "created": invite.created,
        "expires": invite.expires,
    }


def _live_invite(token: str, lock: bool = False) -> Invite:
    rows = Invite.objects.select_related("workspace")
    if lock:
        rows = rows.select_for_update(of=("self",))
    invite = rows.filter(
        token_hash=hash_link_token(token),
        accepted__isnull=True,
        revoked__isnull=True,
        expires__gt=timezone.now(),
    ).first()
    if invite is None:
        raise HttpError(404, GONE)
    return invite


def only_here(user_id, organisation_id) -> bool:
    """Whether the login belongs to this organisation and no other, counting suspended
    memberships: one could be restored, and its password is the same login's."""
    orgs = set(Membership.objects.filter(user_id=user_id).values_list("organisation_id", flat=True))
    return orgs == {organisation_id}


def _live_reset(token: str, lock: bool = False) -> ResetLink:
    rows = ResetLink.objects.select_related("user", "workspace")
    if lock:
        rows = rows.select_for_update(of=("self",))
    link = rows.filter(
        token_hash=hash_link_token(token), used__isnull=True, expires__gt=timezone.now()
    ).first()
    # A person removed since the link was made must not get back in through it, and one
    # who has since joined another organisation is no longer this one's to reset.
    if (
        link is None
        or not link.user.is_active
        or not access.has_access(link.user_id, link.workspace)
        or (link.created_by_id is not None and not only_here(link.user_id, link.workspace.organisation_id))
    ):
        raise HttpError(404, GONE)
    return link


MAIL_FAILED = (
    "The email could not be sent. Copy the link and send it yourself, "
    "or check the mail settings and try again."
)


def _send_link(request: HttpRequest, message_for, to: str, path: str, what: str) -> dict:
    if not settings.MAIL_CONFIGURED:
        raise HttpError(409, "Email is not set up on this install. Copy the link instead.")
    address = mail.install_address(request)
    message = message_for(to, f"{address}{path}", request.user, address)
    try:
        mail.send(message, what)
    except mail.MailFailed as e:
        raise HttpError(502, MAIL_FAILED) from e
    return {"to": to}


class NotAllowed(Exception):
    """The person asking for a reset link may not make one for this login now."""


class Elsewhere(NotAllowed):
    """The login also belongs to another organisation."""


def make_reset_link(
    user: User, workspace: Workspace, created_by: User | None
) -> tuple[str, ResetLink] | None:
    """A new reset link for this person. This organisation's older unused ones stop
    working. None when the workspace, the login or their access to it has gone meanwhile.

    With `created_by` (an owner or admin in the app), raises `NotAllowed` unless they
    still manage the organisation and, for an owner's login, are an owner; and `Elsewhere`
    when the login also belongs to another organisation. The server command passes None:
    whoever runs it already holds the database.
    """
    token, token_hash = new_link_token()
    now = timezone.now()
    people_ids = sorted({user.id} | ({created_by.id} if created_by else set()))
    with transaction.atomic():
        # Decision 0040, rule 1: the workspace, then memberships, then accounts in id
        # order, then the links. The new link points at whoever made it, and Postgres
        # checks that account itself when the row goes in, so it is taken here, in its
        # place, not later and out of order.
        if not hold_workspace(workspace.id):
            return None
        memberships = {
            m.user_id: m
            for m in Membership.objects.select_for_update(no_key=True)
            .filter(organisation_id=workspace.organisation_id, user_id__in=people_ids)
            .order_by("id")
        }
        accounts = {
            u.id: u for u in User.objects.select_for_update().filter(id__in=people_ids).order_by("id")
        }
        target = accounts.get(user.id)
        theirs = memberships.get(user.id)
        if (
            target is None
            or not target.is_active
            or theirs is None
            or theirs.suspended is not None
            or not access.has_access(user.id, workspace)
        ):
            return None
        if created_by is not None:
            # Checked again under lock: a demotion that came first is seen, and one that
            # comes later waits for this link to be made.
            mine = memberships.get(created_by.id)
            maker = accounts.get(created_by.id)
            if (
                mine is None
                or mine.suspended is not None
                or mine.role not in (OWNER, ADMIN)
                or maker is None
                or not maker.is_active
                or (theirs.role == OWNER and mine.role != OWNER)
            ):
                raise NotAllowed
            # Read with the login held: an invite accepted elsewhere takes it first.
            if not only_here(user.id, workspace.organisation_id):
                raise Elsewhere
        ResetLink.objects.filter(
            user=user, used__isnull=True, workspace__organisation_id=workspace.organisation_id
        ).update(used=now)
        link = ResetLink.objects.create(
            workspace=workspace,
            user=user,
            token_hash=token_hash,
            created_by=created_by,
            expires=now + timedelta(hours=settings.RESET_LINK_HOURS),
        )
    return token, link


def suspend(membership: Membership, user: User, now: datetime) -> bool:
    """Suspend this membership: the person loses every workspace of the organisation and
    keeps their name on their work. Call with the organisation's workspaces and
    memberships held, then the login. Returns whether the login was switched off, which
    it is when no other live membership is left; their sessions then end."""
    membership.suspended = now
    membership.save(update_fields=["suspended"])
    ResetLink.objects.filter(
        user=user, used__isnull=True, workspace__organisation_id=membership.organisation_id
    ).update(used=now)
    member_suspended.send(sender=Membership, instance=membership)
    if Membership.objects.filter(user=user, suspended__isnull=True).exists():
        return False
    # A switched-off login can't sign in, and the raised epoch ends every session it has
    # now, so restoring it later does not bring an old session back.
    User.objects.filter(id=user.id).update(is_active=False, session_epoch=F("session_epoch") + 1)
    return True


# --- people (owners and admins manage; members can look) --------------------


def _removed_rows(workspace: Workspace) -> list[dict]:
    since = timezone.now() - timedelta(days=settings.SUSPENDED_DAYS)
    rows = (
        Membership.objects.filter(organisation_id=workspace.organisation_id, suspended__gt=since)
        .select_related("user")
        .order_by("-suspended")
    )
    rows = list(rows)
    roles = dict(
        WorkspaceAccess.objects.filter(
            workspace_id=workspace.id, membership_id__in=[m.id for m in rows]
        ).values_list("membership_id", "role")
    )
    return [
        {
            "id": m.user.id,
            "email": m.user.email,
            "name": m.user.name,
            "role": m.role if m.role in (OWNER, ADMIN) else roles.get(m.id, MEMBER),
            "removed": m.suspended,
            "restore_until": m.suspended + timedelta(days=settings.SUSPENDED_DAYS),
        }
        for m in rows
    ]


@people.get("/people", response=PeopleOut)
def list_people(request: HttpRequest):
    place = allowed(request, Action.CHANGE)
    workspace = place.workspace
    members = list(
        Membership.objects.filter(
            organisation_id=workspace.organisation_id, user__is_active=True, suspended__isnull=True
        )
        .select_related("user")
        .order_by("created", "id")
    )
    roles = _workspace_roles(workspace, members)
    can_manage = place.allows(Action.MANAGE)
    invites = (
        Invite.objects.filter(
            workspace=workspace, accepted__isnull=True, revoked__isnull=True, expires__gt=timezone.now()
        )
        if can_manage
        else Invite.objects.none()
    )
    return {
        "can_manage": can_manage,
        "can_own": place.allows(Action.OWN),
        "can_email": can_manage and settings.MAIL_CONFIGURED,
        "me": request.user.id,
        "my_role": place.role,
        "members": [
            {
                "id": m.user.id,
                "email": m.user.email,
                "name": m.user.name,
                "role": roles[m.id],
                "joined": m.created,
            }
            for m in members
            if m.id in roles
        ],
        "removed": _removed_rows(workspace) if can_manage else [],
        "invites": [_invite_out(i) for i in invites],
    }


@people.post("/invites", response={201: MadeInviteOut})
def create_invite(request: HttpRequest, payload: InviteIn):
    place = allowed(request, Action.MANAGE)
    workspace = place.workspace
    email = payload.email.strip().lower()
    try:
        validate_email(email)
    except ValidationError as e:
        raise HttpError(400, "Enter a valid email address") from e
    if payload.role not in ROLES:
        raise HttpError(400, CHOOSE_ROLE)
    if payload.role == OWNER and not place.allows(Action.OWN):
        raise HttpError(403, ONLY_OWNER)
    existing = (
        Membership.objects.filter(organisation_id=workspace.organisation_id, user__email=email)
        .select_related("user")
        .first()
    )
    if existing is not None and existing.suspended is not None:
        raise HttpError(409, "That person was removed. Restore them from the list of people instead.")
    if existing is not None and access.has_access(existing.user_id, workspace):
        raise HttpError(409, "That person is already in this workspace")
    token, token_hash = new_link_token()
    now = timezone.now()
    with transaction.atomic():
        # The workspace, then the requester's membership, before its invites (decision
        # 0040, rule 1). A demotion that came first is seen; one after waits.
        workspace = held(request, Action.OWN if payload.role == OWNER else Action.MANAGE)
        # One live link per email: asking again replaces the old one.
        Invite.objects.filter(
            workspace=workspace, email=email, accepted__isnull=True, revoked__isnull=True
        ).update(revoked=now)
        invite = Invite.objects.create(
            workspace=workspace,
            email=email,
            role=payload.role,
            token_hash=token_hash,
            created_by=request.user,
            expires=now + timedelta(days=settings.INVITE_DAYS),
        )
    return Status(201, {"token": token, "expires": invite.expires, "invite": _invite_out(invite)})


@people.delete("/invites/{invite_id}", response={204: None})
def revoke_invite(request: HttpRequest, invite_id: UUID):
    place = allowed(request, Action.MANAGE)
    rows = Invite.objects.filter(
        workspace=place.workspace, id=invite_id, accepted__isnull=True, revoked__isnull=True
    )
    if not place.allows(Action.OWN):
        # An admin can't cancel what only an owner could have made.
        rows = rows.exclude(role=OWNER)
    if not rows.update(revoked=timezone.now()):
        raise HttpError(404, "Invite not found")
    return Status(204, None)


@people.post("/invites/{invite_id}/email", response=EmailedOut)
def email_invite(request: HttpRequest, invite_id: UUID, payload: EmailLinkIn):
    """Email a live invite's link to the invited address. The link is only ever in the
    owner's or admin's browser, so it comes back here and must match the invite."""
    place = allowed(request, Action.MANAGE)
    invite = Invite.objects.filter(
        workspace=place.workspace,
        id=invite_id,
        token_hash=hash_link_token(payload.token),
        accepted__isnull=True,
        revoked__isnull=True,
        expires__gt=timezone.now(),
    ).first()
    if invite is None:
        raise HttpError(404, "This invite link has been replaced, used or cancelled")
    return _send_link(request, mail.invite_message, invite.email, f"/invite/{payload.token}", "invite")


def _set_role(workspace: Workspace, target: Membership, role: str) -> None:
    """Give the membership this role in this workspace. Owner and admin are organisation
    roles; member, viewer and guest are this workspace's."""
    if role in (OWNER, ADMIN):
        target.role = role
        target.save(update_fields=["role"])
        return
    if target.role != MEMBER:
        target.role = MEMBER
        target.save(update_fields=["role"])
    row = WorkspaceAccess.objects.select_for_update().filter(workspace=workspace, membership=target).first()
    if row is None:
        WorkspaceAccess.objects.create(workspace=workspace, membership=target, role=role)
    elif row.role != role:
        row.role = role
        row.save(update_fields=["role"])


@people.patch("/people/{user_id}", response=PersonOut)
def change_role(request: HttpRequest, user_id: UUID, payload: RoleIn):
    place = allowed(request, Action.MANAGE)
    workspace = place.workspace
    if payload.role not in ROLES:
        raise HttpError(400, CHOOSE_ROLE)
    with transaction.atomic():
        members = _lock_members(workspace)
        mine = _manager(members, request)
        target = next((m for m in members if m.user_id == user_id and _live(m)), None)
        if target is None or target.id not in _workspace_roles(workspace, [target]):
            raise HttpError(404, "Person not found")
        if (payload.role == OWNER or target.role == OWNER) and mine.role != OWNER:
            raise HttpError(403, ONLY_OWNER)
        if payload.role != OWNER and _owners(members) == [target]:
            raise HttpError(
                409, "An organisation needs at least one owner. Make someone else an owner first."
            )
        _set_role(workspace, target, payload.role)
    return {
        "id": target.user.id,
        "email": target.user.email,
        "name": target.user.name,
        "role": payload.role,
        "joined": target.created,
    }


@people.delete("/people/{user_id}", response={204: None})
def remove_person(request: HttpRequest, user_id: UUID):
    """Take someone out of the organisation. Their membership is suspended, so their name
    stays on their work and they can be restored; they lose access at once."""
    place = allowed(request, Action.MANAGE)
    if user_id == request.user.id:
        raise HttpError(409, "You can't remove yourself. Use Leave instead.")
    with transaction.atomic():
        members = _lock_members(place.workspace)
        mine = _manager(members, request)
        target = next((m for m in members if m.user_id == user_id and _live(m)), None)
        if target is None or target.id not in _workspace_roles(place.workspace, [target]):
            raise HttpError(404, "Person not found")
        if target.role == OWNER and mine.role != OWNER:
            raise HttpError(403, ONLY_OWNER)
        if _owners(members) == [target]:
            raise HttpError(409, "An organisation needs at least one owner")
        # The login before anything else of theirs is changed (decision 0040, rule 1).
        user = User.objects.select_for_update().get(id=target.user_id)
        suspend(target, user, timezone.now())
    return Status(204, None)


@people.post("/people/{user_id}/restore", response=PersonOut)
def restore_person(request: HttpRequest, user_id: UUID):
    """Undo a removal, within SUSPENDED_DAYS. They come back with the role they had."""
    place = allowed(request, Action.MANAGE)
    since = timezone.now() - timedelta(days=settings.SUSPENDED_DAYS)
    with transaction.atomic():
        members = _lock_members(place.workspace)
        mine = _manager(members, request)
        target = next(
            (m for m in members if m.user_id == user_id and m.suspended is not None and m.suspended > since),
            None,
        )
        if target is None:
            raise HttpError(404, "Person not found")
        if target.role == OWNER and mine.role != OWNER:
            raise HttpError(403, ONLY_OWNER)
        user = User.objects.select_for_update().get(id=target.user_id)
        target.suspended = None
        target.save(update_fields=["suspended"])
        if not user.is_active:
            user.is_active = True
            user.save(update_fields=["is_active"])
        role = _workspace_roles(place.workspace, [target]).get(target.id)
    if role is None:
        # Restored to the organisation, with no way into this workspace: say so plainly.
        raise HttpError(409, "Restored, but they have no access to this workspace. Invite them to it.")
    return {"id": user.id, "email": user.email, "name": user.name, "role": role, "joined": target.created}


@people.post("/leave", response={204: None})
def leave(request: HttpRequest):
    """Leave the organisation this workspace belongs to. A sole owner can't while anyone
    else is in it."""
    place = place_of(request)
    with transaction.atomic():
        members = _lock_members(place.workspace)
        mine = next((m for m in members if m.user_id == request.user.pk and _live(m)), None)
        if mine is None:
            raise HttpError(403, access.NO_WORKSPACE)
        if _owners(members) == [mine]:
            if any(_live(m) and m is not mine for m in members):
                raise HttpError(409, "You're the only owner. Make someone else an owner before you leave.")
            raise HttpError(409, "You're the only person here. Delete the workspace instead of leaving.")
        user = User.objects.select_for_update().get(id=request.user.pk)
        switched_off = suspend(mine, user, timezone.now())
    if switched_off:
        logout(request)
    return Status(204, None)


@people.post("/people/{user_id}/reset-link", response={201: MadeLinkOut})
def create_reset_link(request: HttpRequest, user_id: UUID):
    place = allowed(request, Action.MANAGE)
    workspace = place.workspace
    if user_id == request.user.id:
        raise HttpError(409, "Change your own password from your login settings")
    target = User.objects.filter(id=user_id, is_active=True).first()
    if target is None or not access.has_access(user_id, workspace):
        raise HttpError(404, "Person not found")
    try:
        made = make_reset_link(target, workspace, request.user)
    except Elsewhere as e:
        raise HttpError(409, ELSEWHERE) from e
    except NotAllowed as e:
        raise HttpError(403, "You can't make a reset link for this person") from e
    if made is None:
        raise HttpError(404, "Person not found")
    token, link = made
    return Status(201, {"token": token, "expires": link.expires})


@people.post("/people/{user_id}/reset-link/email", response=EmailedOut)
def email_reset_link(request: HttpRequest, user_id: UUID, payload: EmailLinkIn):
    """Email a live reset link to the person it is for."""
    place = allowed(request, Action.MANAGE)
    link = (
        ResetLink.objects.filter(
            workspace=place.workspace,
            user_id=user_id,
            user__is_active=True,
            token_hash=hash_link_token(payload.token),
            used__isnull=True,
            expires__gt=timezone.now(),
        )
        .select_related("user")
        .first()
    )
    if link is None or not access.has_access(user_id, place.workspace):
        raise HttpError(404, "This reset link has been replaced or used")
    return _send_link(request, mail.reset_message, link.user.email, f"/reset/{payload.token}", "reset")


# --- guests on a brief ------------------------------------------------------


def guests_of(workspace: Workspace, brief_id) -> list[dict]:
    """Every guest of the workspace, and whether this brief is assigned to them."""
    guests = (
        WorkspaceAccess.objects.filter(
            workspace_id=workspace.id,
            role=GUEST,
            membership__suspended__isnull=True,
            membership__user__is_active=True,
            membership__organisation_id=workspace.organisation_id,
            membership__role=MEMBER,
        )
        .select_related("membership__user")
        .order_by("membership__user__name", "membership__user__email")
    )
    assigned = set(
        BriefAssignment.objects.filter(workspace_id=workspace.id, brief_id=brief_id).values_list(
            "membership_id", flat=True
        )
    )
    return [
        {
            "id": g.membership.user.id,
            "name": g.membership.user.name,
            "email": g.membership.user.email,
            "assigned": g.membership_id in assigned,
        }
        for g in guests
    ]


def guest_membership(workspace: Workspace, user_id) -> Membership | None:
    """The membership of a live guest of this workspace, locked until the transaction ends
    (step 2 of decision 0040's order). Call with the workspace held."""
    membership = (
        Membership.objects.select_for_update(no_key=True, of=("self",))
        .filter(
            user_id=user_id,
            user__is_active=True,
            suspended__isnull=True,
            organisation_id=workspace.organisation_id,
            role=MEMBER,
        )
        .first()
    )
    if membership is None or access.role_in(user_id, workspace) != GUEST:
        return None
    return membership


def assign_guest(workspace: Workspace, user_id, lock_brief) -> bool:
    """Assign a guest of this workspace to a brief. `lock_brief` locks the brief and
    returns it, or raises if it is gone. False if they are not a live guest here."""
    with transaction.atomic():
        # Decision 0040, rule 1: the workspace, the guest's membership, then the brief.
        # The new row points at all three, so each is held before it goes in.
        if not hold_workspace(workspace.id):
            return False
        membership = guest_membership(workspace, user_id)
        if membership is None:
            return False
        brief = lock_brief()
        if not BriefAssignment.objects.filter(
            workspace=workspace, brief=brief, membership=membership
        ).exists():
            BriefAssignment.objects.create(workspace=workspace, brief=brief, membership=membership)
    return True


def unassign_guest(workspace: Workspace, brief_id, user_id) -> None:
    BriefAssignment.objects.filter(
        workspace=workspace,
        brief_id=brief_id,
        membership__user_id=user_id,
        membership__organisation_id=workspace.organisation_id,
    ).delete()


# --- your own login ---------------------------------------------------------


@people.patch("/account", response=UserOut)
def change_name(request: HttpRequest, payload: NameIn):
    name = payload.name.strip()
    if not name:
        raise HttpError(400, "Enter your name")
    with transaction.atomic():
        user = _held_account(request)
        user.name = name
        user.save(update_fields=["name"])
    return user


def _held_account(request: HttpRequest) -> User:
    """The signed-in login, locked until the transaction ends. A workspace delete can
    remove it after the request signed in: then the request is answered as signed out,
    not with an error."""
    user = User.objects.select_for_update().filter(id=request.user.id, is_active=True).first()
    if user is None:
        raise HttpError(401, "Unauthorized")
    return user


@people.post("/account/password", response={204: None})
def change_password(request: HttpRequest, payload: PasswordIn):
    """Needs the current password. Every other session of this person ends."""
    user = request.user
    try:
        attempt = throttle.begin(request, user.email)
    except throttle.TooManyAttempts as e:
        raise HttpError(429, e.message) from e
    if authenticate(request, username=user.email, password=payload.current) is None:
        raise HttpError(400, "Your current password is not right")
    attempt.succeeded()
    _check_password(payload.new, user)
    with transaction.atomic():
        user = _held_account(request)
        user.set_password(payload.new)
        user.save(update_fields=["password"])
        # Sessions are tied to the password hash; this one is moved to the new hash.
        update_session_auth_hash(request, user)
    return Status(204, None)


# --- workspace settings (owners and admins change, others can look) ---------


def _settings_out(workspace: Workspace, *, can_manage: bool) -> dict:
    return {
        "can_manage": can_manage,
        "score_split": workspace.score_split(),
        "default_score_split": DEFAULT_SCORE_SPLIT,
    }


@people.get("/settings", response=WorkspaceSettingsOut)
def get_settings(request: HttpRequest):
    place = allowed(request, Action.SEE_ALL)
    return _settings_out(place.workspace, can_manage=place.allows(Action.MANAGE))


@people.put("/settings", response=WorkspaceSettingsOut)
def update_settings(request: HttpRequest, payload: WorkspaceSettingsIn):
    workspace = allowed(request, Action.MANAGE).workspace
    split = payload.score_split
    values = (split.coverage, split.usage, split.structure)
    if any(v < 0 or v > 100 for v in values):
        raise HttpError(400, "Each part must be between 0 and 100")
    if sum(values) != 100:
        raise HttpError(400, "Coverage, usage and structure must add up to 100")
    with transaction.atomic():
        # Checked again with the requester's membership held, then the workspace row is
        # changed, which the hold already has.
        workspace = held(request, Action.MANAGE)
        Workspace.objects.filter(id=workspace.id).update(
            score_coverage=split.coverage,
            score_usage=split.usage,
            score_structure=split.structure,
        )
    workspace.score_coverage = split.coverage
    workspace.score_usage = split.usage
    workspace.score_structure = split.structure
    return _settings_out(workspace, can_manage=True)


# --- the session's workspace ------------------------------------------------


def session_out(request: HttpRequest, user: User | None = None) -> dict:
    place = access.current(request)
    return {
        "setup_needed": False,
        "user": user or request.user,
        "workspace": None
        if place is None
        else {"id": place.workspace.id, "name": place.workspace.name, "role": place.role},
    }


# --- links opened before signing in -----------------------------------------


def _login_of(email: str) -> User | None:
    return User.objects.filter(email=email, is_active=True).first()


@links.get("/invite/{token}", response=InvitePreview)
def preview_invite(request: HttpRequest, token: str):
    attempt = _limited(request, token)
    invite = _live_invite(token)
    attempt.succeeded()
    return {
        "email": invite.email,
        "workspace": invite.workspace.name,
        "role": invite.role,
        "has_login": _login_of(invite.email) is not None,
        "signed_in": request.user.is_authenticated and request.user.email == invite.email,
    }


def _join(invite: Invite, user: User) -> None:
    """Give the login what the invite says, in the invite's organisation and workspace.
    Call with the workspace, the login's membership there (if any) and the login held."""
    # Already held: the caller locked it, by email, before the login.
    membership = Membership.objects.filter(
        user=user, organisation_id=invite.workspace.organisation_id
    ).first()
    if membership is None:
        membership = Membership.objects.create(
            user=user,
            organisation_id=invite.workspace.organisation_id,
            role=invite.role if invite.role in (OWNER, ADMIN) else MEMBER,
        )
    elif membership.suspended is not None:
        # Removed after this invite was made. Only a restore brings them back.
        raise HttpError(409, "You were removed from this organisation. Ask an owner or admin to restore you.")
    if invite.role in (OWNER, ADMIN):
        # Never lowers an organisation role someone already has.
        if membership.role == MEMBER or (membership.role == ADMIN and invite.role == OWNER):
            membership.role = invite.role
            membership.save(update_fields=["role"])
    elif membership.role == MEMBER:
        _set_role(invite.workspace, membership, invite.role)


@links.post("/invite/{token}", response=SessionOut)
def accept_invite(request: HttpRequest, token: str, payload: JoinIn):
    _require_csrf(request)
    attempt = _limited(request, token)
    invite = _live_invite(token)
    attempt.succeeded()
    existing = _login_of(invite.email)
    if existing is not None:
        # Never take over a login: its owner signs in first, then accepts.
        if not request.user.is_authenticated or request.user.pk != existing.pk:
            raise HttpError(409, f"This email already has a login. Sign in as {invite.email} to accept.")
    else:
        name = payload.name.strip()
        if not name:
            raise HttpError(400, "Enter your name")
        _check_password(payload.password, User(email=invite.email, name=name))
    with transaction.atomic():
        # Locks in the order of decision 0040, rule 1: the workspace, the login's
        # membership there, the login, then the invite. A delete takes the workspace
        # first, so an invite accepted while its workspace is being deleted waits, then
        # finds it gone.
        if not hold_workspace(invite.workspace_id):
            raise HttpError(404, GONE)
        list(
            Membership.objects.select_for_update(of=("self",))
            .filter(user__email=invite.email, organisation_id=invite.workspace.organisation_id)
            .values_list("id", flat=True)
        )
        # A delete of another workspace this person was in decides whether to keep
        # their login while holding it, so it sees this membership or none.
        user = User.objects.select_for_update().filter(email=invite.email).first()
        # Again, locked: two tabs accepting at once must not both get in.
        invite = _live_invite(token, lock=True)
        if existing is not None:
            if user is None or not user.is_active or user.pk != request.user.pk:
                raise HttpError(409, f"This email already has a login. Sign in as {invite.email} to accept.")
        else:
            if user is not None and user.is_active:
                raise HttpError(409, f"This email already has a login. Sign in as {invite.email} to accept.")
            if user is None:
                user = User(email=invite.email)
            user.name = payload.name.strip()
            user.set_password(payload.password)
            user.is_active = True
            user.save()
        _join(invite, user)
        invite.accepted = timezone.now()
        invite.accepted_by = user
        invite.save(update_fields=["accepted", "accepted_by"])
        if existing is None:
            # The session carries the login's session epoch as read here, under its lock.
            # A delete that ends this login's sessions waits for this to commit, then
            # raises the epoch: the session, stored now or after, no longer counts.
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        access.choose(request, invite.workspace)
    return session_out(request, user)


@links.get("/reset/{token}", response=ResetPreview)
def preview_reset(request: HttpRequest, token: str):
    attempt = _limited(request, token)
    link = _live_reset(token)
    attempt.succeeded()
    return {"email": link.user.email}


@links.post("/reset/{token}", response=SessionOut)
def use_reset_link(request: HttpRequest, token: str, payload: NewPasswordIn):
    """Set a new password. Every session the person had ends; this one starts fresh."""
    _require_csrf(request)
    attempt = _limited(request, token)
    link = _live_reset(token)
    attempt.succeeded()
    _check_password(payload.password, link.user)
    with transaction.atomic():
        # Locks in the order of decision 0040, rule 1: the workspace, the login, then
        # the link. A delete holds them in that order too, so neither waits on the other.
        if not hold_workspace(link.workspace_id):
            raise HttpError(404, GONE)
        User.objects.select_for_update().filter(id=link.user_id).values_list("id", flat=True).first()
        link = _live_reset(token, lock=True)
        user = link.user
        user.set_password(payload.password)
        user.save(update_fields=["password"])
        link.used = timezone.now()
        link.save(update_fields=["used"])
        # As for an invite: the session carries the epoch read under the login's lock.
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        access.choose(request, link.workspace)
    return session_out(request, user)
