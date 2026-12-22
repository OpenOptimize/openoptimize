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
