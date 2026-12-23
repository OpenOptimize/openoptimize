"""Access tokens and webhooks for the public API. See docs/decisions/0033.

Every row belongs to one workspace, and a token or a webhook never reaches past it.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid

from django.conf import settings
from django.db import models

from accounts.models import User, Workspace
from briefs import linktokens
from briefs.models import WorkspaceOwned

TOKEN_START = "oo_"
SECRET_START = "whsec_"

EVENTS = (
    "brief.ready",
    "brief.failed",
    "brief.choosing",
    "draft.done",
    "publication.sent",
    "publication.failed",
)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _id(hook_id) -> str:
    """One spelling of an id, whether it is a UUID or text in any case, with or without hyphens."""
    return str(uuid.UUID(str(hook_id)))


def seal_secret(hook_id, secret: str) -> str:
    """Seal a secret for one webhook. The row's id goes inside, so a sealed copy moved to another
    row (a bad repair or import, or a share link's sealed token) is not read as that row's secret."""
    return linktokens.seal(f"{_id(hook_id)}:{secret}", purpose=linktokens.WEBHOOK_PURPOSE)


def read_secret(hook_id, sealed: str) -> str | None:
    try:
        wanted = _id(hook_id)
    except ValueError:
        return None
    opened = linktokens.unseal(sealed, purpose=linktokens.WEBHOOK_PURPOSE)
    if opened is None:
        return None
    owner, _, secret = opened.partition(":")
    return secret if owner == wanted else None


class ApiToken(WorkspaceOwned):
    """A key for scripts and agents. Only its hash is kept, so a copy of the database opens nothing."""

    name = models.CharField(max_length=120)
    # The first few characters, kept readable so people can tell their tokens apart.
    prefix = models.CharField(max_length=12)
    token_hash = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)
    revoked = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    @classmethod
    def issue(cls, workspace: Workspace, name: str, user: User) -> tuple[ApiToken, str]:
        """Make a token. The secret is returned this once and never stored."""
        secret = TOKEN_START + secrets.token_urlsafe(32)
        row = cls.objects.create(
            workspace=workspace,
            name=name,
            prefix=secret[: len(TOKEN_START) + 6],
            token_hash=hash_token(secret),
            created_by=user,
        )
        return row, secret


class Webhook(WorkspaceOwned):
    url = models.URLField(max_length=500)
    events = models.JSONField(default=list)
    # Every delivery is signed with the secret, so it cannot be a one-way hash. It is kept
    # sealed with the link key (decision 0044) and unsealed only to sign a delivery.
    secret_sealed = models.CharField(max_length=300, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    # Turned off. The row stays so its delivery log can still be read.
    revoked = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def save(self, *args, **kwargs):
        if not self.secret_sealed:
            raise ValueError("A webhook needs a secret")
        super().save(*args, **kwargs)

    @staticmethod
    def new_secret() -> str:
        return SECRET_START + secrets.token_urlsafe(32)

    # Setting `secret` seals it, so `Webhook(secret=...)` and `objects.create(secret=...)` work.
    # Reading it unseals: do that only where a delivery is signed (`webhooks._claim`).
    @property
    def secret(self) -> str | None:
        """The signing secret, or None when it can't be read: it was sealed with a link key this
        server no longer has, or it was sealed for another row."""
        return read_secret(self.id, self.secret_sealed)

    # The secret is bound to the id the row has now: set `id` before `secret`.
    @secret.setter
    def secret(self, value: str) -> None:
        if self.id is None:
            raise ValueError("Set the webhook's id before its secret")
        self.secret_sealed = seal_secret(self.id, value)


class WebhookDelivery(WorkspaceOwned):
    """One event for one webhook, and how sending it went. The body is fixed when it is made."""

    class Status(models.TextChoices):
        PENDING = "pending"
        DELIVERED = "delivered"
        FAILED = "failed"

    webhook = models.ForeignKey(Webhook, on_delete=models.CASCADE, related_name="deliveries")
    event = models.CharField(max_length=40)
    # Not a foreign key: the log outlives a brief that is deleted.
    brief_id = models.UUIDField(null=True, blank=True)
    payload = models.JSONField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    history = models.JSONField(default=list)
    response_code = models.PositiveSmallIntegerField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    last_attempt = models.DateTimeField(null=True, blank=True)
    next_attempt = models.DateTimeField(null=True, blank=True)
    # The queue job and its attempt number that claimed the attempt in flight, if any.
    claimed_by = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["-created"]
        indexes = [models.Index(fields=["workspace", "webhook", "-created"])]
