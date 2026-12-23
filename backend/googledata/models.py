"""The Google accounts an organisation or a workspace reads Search Console with. See
docs/decisions/0070.

A connection is Google's refresh token and nothing else that is secret. The token is kept
sealed (`token_sealed`) and is unsealed in one place, `connections._token`.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models

from accounts.models import Organisation
from briefs.models import WorkspaceOwned

ORGANISATION, WORKSPACE = "organisation", "workspace"


class Connection(models.Model):
    class Problem(models.TextChoices):
        NONE = ""
        # Google no longer takes the grant, or its sealed token can't be read here.
        RECONNECT = "reconnect"
        # Google refused this install's own client ID and secret.
        KEYS = "keys"

    # Bound to the row's id, so a sealed copy moved to another row reads as nothing.
    token_sealed = models.TextField(editable=False)
    connected = models.DateTimeField()
    connected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    problem = models.CharField(max_length=16, choices=Problem.choices, blank=True, default=Problem.NONE)
    # When Google last answered for this connection, whatever it said.
    checked = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True


class OrganisationConnection(Connection):
    """One every workspace of the organisation can use."""

    level = ORGANISATION

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation"], name="one_google_connection_per_org")]


class WorkspaceConnection(Connection, WorkspaceOwned):
    """One workspace's own, such as a client's Google account."""

    level = WORKSPACE

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace"], name="one_google_connection_per_workspace")
        ]


class Ending(models.Model):
    """A grant this install is ending at Google, or has just ended. Google ends every grant of that
    account at once, and which account it is isn't known, so nothing new is connected anywhere
    on the install meanwhile. It says nothing about whose it is."""

    started = models.DateTimeField()
    # When Google said it was done. A grant given before then may have ended with it.
    finished = models.DateTimeField(null=True, blank=True)


class ConnectAttempt(WorkspaceOwned):
    """Someone sent to Google who isn't back yet. A row, not part of the session: it is taken
    by deleting it, so only one answer can use it, and the session is never saved from an
    old copy when they come back."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    # Hashes of the `state` sent to Google and of the session that started this.
    state_hash = models.CharField(max_length=64, unique=True)
    session_hash = models.CharField(max_length=64)
    verifier = models.CharField(max_length=128)
    redirect_uri = models.CharField(max_length=500)
    level = models.CharField(max_length=12)
    # The connection it was started to replace (`connections.revision`), or empty for none. If
    # someone else has connected since, theirs stays.
    replaces = models.CharField(max_length=64, blank=True, default="")
    started = models.DateTimeField()
