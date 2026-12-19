"""People in a workspace, and each person's own account. See docs/decisions/0020.

Owners invite, change roles, remove people and make reset links. Everyone can change
their own name and password. Invite and reset links are opened before anyone is
signed in, so those routes are limited like sign-in and say the same thing for a
link that never existed as for one that has run out.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.conf import settings
from django.contrib.auth import authenticate, login, password_validation, update_session_auth_hash
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from ninja.utils import check_csrf
from pydantic import Field, StrictInt

from . import mail, throttle
from .models import (
    DEFAULT_SCORE_SPLIT,
    Invite,
    Membership,
    ResetLink,
    User,
    Workspace,
    hash_link_token,
    hold_workspace,
    new_link_token,
    workspace_for,
)

people = Router(auth=django_auth)
links = Router()

GONE = "This link has expired or has already been used. Ask an owner for a new one."


# --- shapes -----------------------------------------------------------------


class PersonOut(Schema):
    id: UUID
    email: str
    name: str
    role: str
    joined: datetime


class InviteOut(Schema):
    id: UUID
    email: str
    role: str
    created: datetime
    expires: datetime


class PeopleOut(Schema):
    can_manage: bool
    can_email: bool
    me: UUID
    members: list[PersonOut]
    invites: list[InviteOut]


class InviteIn(Schema):
    email: str = Field(max_length=254)
    role: str = Membership.Role.MEMBER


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


class SessionOut(Schema):
    setup_needed: bool
    user: UserOut | None = None
    workspace: WorkspaceOut | None = None


class InvitePreview(Schema):
    email: str
    workspace: str


class ResetPreview(Schema):
    email: str


class JoinIn(Schema):
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=200)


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


def _membership(request: HttpRequest, *, lock: bool = False) -> tuple[Workspace, Membership]:
    workspace = workspace_for(request.user)
    # Locking: the workspace row first, then the membership. A delete takes them in
    # that order too, so the two can never wait on each other.
    if workspace is not None and (not lock or hold_workspace(workspace.id)):
        memberships = Membership.objects.select_for_update() if lock else Membership.objects.all()
        membership = memberships.filter(user=request.user, organisation_id=workspace.organisation_id).first()
        if membership is not None:
            return workspace, membership
    raise HttpError(403, "This account has no workspace")


def _owner(request: HttpRequest, *, lock: bool = False) -> Workspace:
    workspace, membership = _membership(request, lock=lock)
    if membership.role != Membership.Role.OWNER:
        raise HttpError(403, "Only an owner can do that")
    return workspace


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
        .order_by("id")
    )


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


def _live_reset(token: str, lock: bool = False) -> ResetLink:
    rows = ResetLink.objects.select_related("user", "workspace")
    if lock:
        rows = rows.select_for_update(of=("self",))
    link = rows.filter(
        token_hash=hash_link_token(token), used__isnull=True, expires__gt=timezone.now()
    ).first()
    # A person removed since the link was made must not get back in through it.
    if (
        link is None
        or not link.user.is_active
        or not Membership.objects.filter(
            user=link.user, organisation_id=link.workspace.organisation_id
        ).exists()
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


class NoLongerOwner(Exception):
    """The person asking for a reset link stopped being an owner while it was made."""


def make_reset_link(
    user: User, workspace: Workspace, created_by: User | None
) -> tuple[str, ResetLink] | None:
    """A new reset link for this person. Any older unused one stops working. None when
    the workspace, the account or their membership of it has gone meanwhile; raises
    `NoLongerOwner` when `created_by` is no longer an owner of the workspace."""
    token, token_hash = new_link_token()
    now = timezone.now()
    people = sorted({user.id} | ({created_by.id} if created_by else set()))
    with transaction.atomic():
        # Decision 0040, rule 1: the workspace, then memberships, then accounts in id
        # order, then the links. The new link points at whoever made it, and Postgres
        # checks that account itself when the row goes in, so it is taken here, in its
        # place, not later and out of order.
        if not hold_workspace(workspace.id):
            return None
        held = {
            m.user_id: m
            for m in Membership.objects.select_for_update(no_key=True)
            .filter(organisation_id=workspace.organisation_id, user_id__in=people)
            .order_by("id")
        }
        accounts = {u.id: u for u in User.objects.select_for_update().filter(id__in=people).order_by("id")}
        if created_by is not None:
            # Checked again under lock: a demotion that came first is seen, and one that
            # comes later waits for this link to be made.
            mine = held.get(created_by.id)
            maker = accounts.get(created_by.id)
            if mine is None or mine.role != Membership.Role.OWNER or maker is None or not maker.is_active:
                raise NoLongerOwner
        target = accounts.get(user.id)
        if target is None or not target.is_active or user.id not in held:
            return None
        ResetLink.objects.filter(user=user, used__isnull=True).update(used=now)
        link = ResetLink.objects.create(
            workspace=workspace,
            user=user,
            token_hash=token_hash,
            created_by=created_by,
            expires=now + timedelta(hours=settings.RESET_LINK_HOURS),
        )
    return token, link


# --- people (owners manage, everyone can look) ------------------------------


@people.get("/people", response=PeopleOut)
def list_people(request: HttpRequest):
    workspace, mine = _membership(request)
    members = (
        Membership.objects.filter(organisation_id=workspace.organisation_id, user__is_active=True)
        .select_related("user")
        .order_by("created")
    )
    is_owner = mine.role == Membership.Role.OWNER
    invites = (
        Invite.objects.filter(
            workspace=workspace, accepted__isnull=True, revoked__isnull=True, expires__gt=timezone.now()
        )
        if is_owner
        else Invite.objects.none()
    )
    return {
        "can_manage": is_owner,
        "can_email": is_owner and settings.MAIL_CONFIGURED,
        "me": request.user.id,
        "members": [
            {"id": m.user.id, "email": m.user.email, "name": m.user.name, "role": m.role, "joined": m.created}
            for m in members
        ],
        "invites": [_invite_out(i) for i in invites],
    }


@people.post("/invites", response={201: MadeInviteOut})
def create_invite(request: HttpRequest, payload: InviteIn):
    workspace = _owner(request)
    email = payload.email.strip().lower()
    try:
        validate_email(email)
    except ValidationError as e:
        raise HttpError(400, "Enter a valid email address") from e
    if payload.role not in Membership.Role.values:
        raise HttpError(400, "Choose owner or member")
    if Membership.objects.filter(
        organisation_id=workspace.organisation_id, user__email=email, user__is_active=True
    ).exists():
        raise HttpError(409, "That person is already in this workspace")
    token, token_hash = new_link_token()
    now = timezone.now()
    with transaction.atomic():
        # The workspace before its invites (decision 0040, rule 1).
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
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
    workspace = _owner(request)
    changed = Invite.objects.filter(
        workspace=workspace, id=invite_id, accepted__isnull=True, revoked__isnull=True
    ).update(revoked=timezone.now())
    if not changed:
        raise HttpError(404, "Invite not found")
    return Status(204, None)


@people.post("/invites/{invite_id}/email", response=EmailedOut)
def email_invite(request: HttpRequest, invite_id: UUID, payload: EmailLinkIn):
    """Email a live invite's link to the invited address. The link is only ever in the
    owner's browser, so it comes back here and must match the invite."""
    workspace = _owner(request)
    invite = Invite.objects.filter(
        workspace=workspace,
        id=invite_id,
        token_hash=hash_link_token(payload.token),
        accepted__isnull=True,
        revoked__isnull=True,
        expires__gt=timezone.now(),
    ).first()
    if invite is None:
        raise HttpError(404, "This invite link has been replaced, used or cancelled")
    return _send_link(request, mail.invite_message, invite.email, f"/invite/{payload.token}", "invite")


@people.patch("/people/{user_id}", response=PersonOut)
def change_role(request: HttpRequest, user_id: UUID, payload: RoleIn):
    workspace = _owner(request)
    if payload.role not in Membership.Role.values:
        raise HttpError(400, "Choose owner or member")
    with transaction.atomic():
        members = _lock_members(workspace)
        target = next((m for m in members if m.user_id == user_id and m.user.is_active), None)
        if target is None:
            raise HttpError(404, "Person not found")
        owners = [m for m in members if m.role == Membership.Role.OWNER and m.user.is_active]
        if payload.role == Membership.Role.MEMBER and owners == [target]:
            raise HttpError(409, "A workspace needs at least one owner. Make someone else an owner first.")
        target.role = payload.role
        target.save(update_fields=["role"])
    return {
        "id": target.user.id,
        "email": target.user.email,
        "name": target.user.name,
        "role": target.role,
        "joined": target.created,
    }


@people.delete("/people/{user_id}", response={204: None})
def remove_person(request: HttpRequest, user_id: UUID):
    """Take someone out of the workspace. Their sessions end at once."""
    workspace = _owner(request)
    if user_id == request.user.id:
        raise HttpError(409, "You cannot remove yourself. Ask another owner to do it.")
    with transaction.atomic():
        members = _lock_members(workspace)
        target = next((m for m in members if m.user_id == user_id and m.user.is_active), None)
        if target is None:
            raise HttpError(404, "Person not found")
        owners = [m for m in members if m.role == Membership.Role.OWNER and m.user.is_active]
        if owners == [target]:
            raise HttpError(409, "A workspace needs at least one owner")
        # The account before anything else of theirs is changed (decision 0040, rule 1).
        user = User.objects.select_for_update().get(id=target.user_id)
        target.delete()
        ResetLink.objects.filter(user=user, used__isnull=True).update(used=timezone.now())
        if not user.memberships.exists():
            # A signed-in session belongs to an active account, so this ends every
            # session they have. The row stays so their briefs keep an author.
            user.is_active = False
            user.set_unusable_password()
            user.save(update_fields=["is_active", "password"])
    return Status(204, None)


@people.post("/people/{user_id}/reset-link", response={201: MadeLinkOut})
def create_reset_link(request: HttpRequest, user_id: UUID):
    workspace = _owner(request)
    if user_id == request.user.id:
        raise HttpError(409, "Change your own password from your account")
    target = (
        Membership.objects.filter(
            organisation_id=workspace.organisation_id, user_id=user_id, user__is_active=True
        )
        .select_related("user")
        .first()
    )
    if target is None:
        raise HttpError(404, "Person not found")
    try:
        made = make_reset_link(target.user, workspace, request.user)
    except NoLongerOwner as e:
        raise HttpError(403, "Only an owner can do that") from e
    if made is None:
        raise HttpError(404, "Person not found")
    token, link = made
    return Status(201, {"token": token, "expires": link.expires})


@people.post("/people/{user_id}/reset-link/email", response=EmailedOut)
def email_reset_link(request: HttpRequest, user_id: UUID, payload: EmailLinkIn):
    """Email a live reset link to the person it is for."""
    workspace = _owner(request)
    link = (
        ResetLink.objects.filter(
            workspace=workspace,
            user_id=user_id,
            user__is_active=True,
            user__memberships__organisation_id=workspace.organisation_id,
            token_hash=hash_link_token(payload.token),
            used__isnull=True,
            expires__gt=timezone.now(),
        )
        .select_related("user")
        .first()
    )
    if link is None:
        raise HttpError(404, "This reset link has been replaced or used")
    return _send_link(request, mail.reset_message, link.user.email, f"/reset/{payload.token}", "reset")


# --- your own account -------------------------------------------------------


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
    """The signed-in account, locked until the transaction ends. A workspace delete can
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


# --- workspace settings (owners change, members can look) -------------------


def _settings_out(workspace: Workspace, *, can_manage: bool) -> dict:
    return {
        "can_manage": can_manage,
        "score_split": workspace.score_split(),
        "default_score_split": DEFAULT_SCORE_SPLIT,
    }


@people.get("/settings", response=WorkspaceSettingsOut)
def get_settings(request: HttpRequest):
    workspace, membership = _membership(request)
    return _settings_out(workspace, can_manage=membership.role == Membership.Role.OWNER)


@people.put("/settings", response=WorkspaceSettingsOut)
def update_settings(request: HttpRequest, payload: WorkspaceSettingsIn):
    workspace = _owner(request)
    split = payload.score_split
    values = (split.coverage, split.usage, split.structure)
    if any(v < 0 or v > 100 for v in values):
        raise HttpError(400, "Each part must be between 0 and 100")
    if sum(values) != 100:
        raise HttpError(400, "Coverage, usage and structure must add up to 100")
    Workspace.objects.filter(id=workspace.id).update(
        score_coverage=split.coverage,
        score_usage=split.usage,
        score_structure=split.structure,
    )
    workspace.score_coverage = split.coverage
    workspace.score_usage = split.usage
    workspace.score_structure = split.structure
    return _settings_out(workspace, can_manage=True)


# --- links opened before signing in -----------------------------------------


@links.get("/invite/{token}", response=InvitePreview)
def preview_invite(request: HttpRequest, token: str):
    attempt = _limited(request, token)
    invite = _live_invite(token)
    attempt.succeeded()
    return {"email": invite.email, "workspace": invite.workspace.name}


@links.post("/invite/{token}", response=SessionOut)
def accept_invite(request: HttpRequest, token: str, payload: JoinIn):
    _require_csrf(request)
    attempt = _limited(request, token)
    invite = _live_invite(token)
    attempt.succeeded()
    name = payload.name.strip()
    if not name:
        raise HttpError(400, "Enter your name")
    _check_password(payload.password, User(email=invite.email, name=name))
    with transaction.atomic():
        # Locks in the order of decision 0040, rule 1: the workspace, then the account,
        # then the invite. A delete takes the workspace first, so an invite accepted
        # while its workspace is being deleted waits, then finds it gone.
        if not hold_workspace(invite.workspace_id):
            raise HttpError(404, GONE)
        # A delete of another workspace this person was in decides whether to keep
        # their account while holding it, so it sees this membership or none.
        user = User.objects.select_for_update().filter(email=invite.email).first()
        # Again, locked: two tabs accepting at once must not both get in.
        invite = _live_invite(token, lock=True)
        if user is not None and user.is_active:
            raise HttpError(
                409, "This email already has an account. Ask the owner to invite a different email."
            )
        if user is None:
            user = User(email=invite.email)
        user.name = name
        user.set_password(payload.password)
        user.is_active = True
        user.save()
        Membership.objects.create(
            user=user, organisation_id=invite.workspace.organisation_id, role=invite.role
        )
        invite.accepted = timezone.now()
        invite.accepted_by = user
        invite.save(update_fields=["accepted", "accepted_by"])
        # The session carries the account's session epoch as read here, under its lock.
        # A delete that ends this account's sessions waits for this to commit, then
        # raises the epoch: the session, stored now or after, no longer counts.
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return {"setup_needed": False, "user": user, "workspace": workspace_for(user)}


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
        # Locks in the order of decision 0040, rule 1: the workspace, the account, then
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
        # As for an invite: the session carries the epoch read under the account's lock.
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return {"setup_needed": False, "user": user, "workspace": workspace_for(user)}
