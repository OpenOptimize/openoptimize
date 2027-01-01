"""People and the places their work lives.

An organization holds workspaces; a workspace holds briefs and drafts. The first
release makes exactly one of each at setup, but every row is addressed through
them from the start (see docs/decisions/0003).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import connection, models
from django.utils.crypto import salted_hmac


class UserManager(BaseUserManager):
    def create_user(self, email: str, password: str | None = None, **extra) -> User:
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra) -> User:
        return self.create_user(email, password, is_staff=True, is_superuser=True, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=120, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
    # Raised to end every session the account has, including one a sign-in in flight
    # stores after the raise: each session carries the value it was made with.
    session_epoch = models.PositiveIntegerField(default=0)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    def __str__(self) -> str:
        return self.email

    def _get_session_auth_hash(self, secret=None):
        # Django's own hash at epoch 0, so sessions made before this field still work.
        value = self.password if not self.session_epoch else f"{self.password}\x00{self.session_epoch}"
        return salted_hmac(
            "django.contrib.auth.models.AbstractBaseUser.get_session_auth_hash",
            value,
            secret=secret,
            algorithm="sha256",
        ).hexdigest()


class Organisation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.name


DEFAULT_SCORE_SPLIT = {"coverage": 65, "usage": 10, "structure": 25}
# The AI search score's own split (decision 0074). The scorer holds the same default.
DEFAULT_AI_SPLIT = {"coverage": 70, "opening": 20, "quotable": 10}


class Workspace(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="workspaces")
    name = models.CharField(max_length=120)
    # Split for new and rebuilt briefs. Existing briefs keep what they were built with.
    score_coverage = models.PositiveSmallIntegerField(default=DEFAULT_SCORE_SPLIT["coverage"])
    score_usage = models.PositiveSmallIntegerField(default=DEFAULT_SCORE_SPLIT["usage"])
    score_structure = models.PositiveSmallIntegerField(default=DEFAULT_SCORE_SPLIT["structure"])
    # The AI search score's split. It is worked out when shown, so a change applies to every draft at once.
    ai_coverage = models.PositiveSmallIntegerField(default=DEFAULT_AI_SPLIT["coverage"])
    ai_opening = models.PositiveSmallIntegerField(default=DEFAULT_AI_SPLIT["opening"])
    ai_quotable = models.PositiveSmallIntegerField(default=DEFAULT_AI_SPLIT["quotable"])
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(ai_coverage__gte=0, ai_coverage__lte=100)
                    & models.Q(ai_opening__gte=0, ai_opening__lte=100)
                    & models.Q(ai_quotable__gte=0, ai_quotable__lte=100)
                    & models.Q(ai_coverage=100 - models.F("ai_opening") - models.F("ai_quotable"))
                ),
                name="workspace_ai_split_totals_100",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(score_coverage__gte=0, score_coverage__lte=100)
                    & models.Q(score_usage__gte=0, score_usage__lte=100)
                    & models.Q(score_structure__gte=0, score_structure__lte=100)
                    & models.Q(score_coverage=100 - models.F("score_usage") - models.F("score_structure"))
                ),
                name="workspace_score_split_totals_100",
            ),
        ]

    def score_split(self) -> dict[str, int]:
        return {
            "coverage": self.score_coverage,
            "usage": self.score_usage,
            "structure": self.score_structure,
        }

    def ai_split(self) -> dict[str, int]:
        return {"coverage": self.ai_coverage, "opening": self.ai_opening, "quotable": self.ai_quotable}

    def score_weights(self) -> dict[str, float]:
        """The workspace's split as fractions for the brief builder and scorer."""
        return {
            "coverage": round(self.score_coverage / 100, 2),
            "usage": round(self.score_usage / 100, 2),
            "structure": round(self.score_structure / 100, 2),
        }

    def __str__(self) -> str:
        return self.name


class Membership(models.Model):
    """A login's place in an organization. Owners and admins reach every workspace of it;
    a member reaches only the workspaces a `WorkspaceAccess` row gives them, with that
    row's role. See docs/decisions/0051."""

    class Role(models.TextChoices):
        OWNER = "owner"
        ADMIN = "admin"
        MEMBER = "member"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER)
    created = models.DateTimeField(auto_now_add=True)
    # Set when someone is removed. The row stays, so their name stays on their work and an
    # owner or admin can restore them; it is deleted once SUSPENDED_DAYS have passed.
    suspended = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "organisation"], name="one_membership_per_org")
        ]


class WorkspaceAccess(models.Model):
    """One member's way into one workspace. Owners and admins need none."""

    class Role(models.TextChoices):
        MEMBER = "member"
        VIEWER = "viewer"
        GUEST = "guest"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="+")
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="access")
    role = models.CharField(max_length=16, choices=Role.choices)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "membership"], name="one_access_per_workspace")
        ]


class BriefAssignment(models.Model):
    """A guest given one brief to work on."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="+")
    brief = models.ForeignKey("briefs.Brief", on_delete=models.CASCADE, related_name="+")
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="assignments")
    # The draft's revision when they were given it: what was taken out before then is not theirs to read.
    history_from = models.PositiveIntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["brief", "membership"], name="one_assignment_per_guest")
        ]


# The roles a person can hold in a workspace, highest first: the organization's owner and
# admin roles, then the three a workspace's own access list gives.
ROLES = ("owner", "admin", "member", "viewer", "guest")


class SignInAttempt(models.Model):
    """A recent sign-in attempt that has not been followed by a success.

    Counted per email and per address to slow down password guessing (see
    docs/decisions/0014). Rows are short-lived and belong to no workspace: they are
    written before anyone is signed in. Test messages are counted here too (docs/decisions/0214).
    """

    key = models.CharField(max_length=80)
    at = models.DateTimeField()

    class Meta:
        indexes = [
            models.Index(fields=["key", "at"], name="sign_in_attempt_key_at"),
            models.Index(fields=["at"], name="sign_in_attempt_at"),
        ]


def hold_workspace(workspace_id, *, wait: bool = True) -> bool:
    """Lock the workspace row FOR KEY SHARE until the transaction ends, and say whether
    it still exists. Deleting a workspace takes the row FOR UPDATE first, so it waits
    for work that holds the row, and work that starts later finds it gone. Holders do
    not wait for each other, nor for the inserts that point at the row. Without `wait`, one
    being deleted counts as gone already."""
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT 1 FROM "{Workspace._meta.db_table}" WHERE "id" = %s FOR KEY SHARE'
            + ("" if wait else " SKIP LOCKED"),
            [workspace_id],
        )
        return cursor.fetchone() is not None


def new_link_token() -> tuple[str, str]:
    """A fresh token for an invite or reset link, and the hash that is stored.

    Only the hash is kept, so a copy of the database cannot be turned into links.
    """
    token = secrets.token_urlsafe(32)
    return token, hash_link_token(token)


def hash_link_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Invite(models.Model):
    """A single-use link that lets one person join a workspace. See docs/decisions/0020."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="invites")
    email = models.EmailField()
    # Any of ROLES: owner and admin give that organization role, the others that role in
    # the invite's workspace.
    role = models.CharField(max_length=16, choices=[(r, r) for r in ROLES], default="member")
    token_hash = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    expires = models.DateTimeField()
    accepted = models.DateTimeField(null=True, blank=True)
    # Who accepted it. Only this ties an account to the invite: an email address alone
    # could be anyone's, invited or not.
    accepted_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    revoked = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]
        constraints = [
            # One live link per email in a workspace: a second would be a second grant.
            models.UniqueConstraint(
                fields=["workspace", "email"],
                condition=models.Q(accepted__isnull=True, revoked__isnull=True),
                name="one_live_invite_per_email",
            )
        ]


class ResetLink(models.Model):
    """A single-use link that sets a new password, made by an owner or from the server."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="reset_links")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reset_links")
    token_hash = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    expires = models.DateTimeField()
    used = models.DateTimeField(null=True, blank=True)
