"""Making, using and ending a Google connection. See docs/decisions/0070.

Locks follow docs/decisions/0040: the workspace, the person's membership, then the
connection. An advisory lock for the organisation makes changes to its connections, and its
workspaces' connections, take turns. No request to Google is made inside a transaction.
"""

from __future__ import annotations

import contextlib
import logging
import uuid

from django.db import connection as database
from django.db import transaction
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace, hold_workspace
from briefs import linktokens

from . import google
from .models import ORGANISATION, WORKSPACE, Connection, OrganisationConnection, WorkspaceConnection

log = logging.getLogger(__name__)

LEVELS = (ORGANISATION, WORKSPACE)
Problem = Connection.Problem


class NotAllowed(Exception):
    """The person may no longer manage the workspace."""


def _rows(level: str, workspace: Workspace):
    if level == ORGANISATION:
        return OrganisationConnection.objects.filter(organisation_id=workspace.organisation_id)
    return WorkspaceConnection.objects.in_workspace(workspace)


def find(level: str, workspace: Workspace) -> Connection | None:
    """The connection this workspace can use at this level, if there is one."""
    return _rows(level, workspace).select_related("connected_by").first()


def _seal(row_id: uuid.UUID, token: str) -> str:
    return linktokens.seal(f"{row_id}:{token}", purpose=linktokens.GOOGLE_PURPOSE)


def _token(row: Connection) -> str | None:
    """The refresh token: the one place it is unsealed. None when it was sealed with a link
    key this server no longer has, or for another row."""
    opened = linktokens.unseal(row.token_sealed, purpose=linktokens.GOOGLE_PURPOSE)
    owner, _, token = (opened or "").partition(":")
    return token if token and owner == str(row.id) else None


def _change(workspace: Workspace, user_id) -> None:
    """Start a change to a connection: the person still manages the workspace, and no one
    else is changing one. Call inside a transaction."""
    if not access.allows(access.held_role(user_id, workspace), Action.MANAGE):
        raise NotAllowed
    with database.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"google {workspace.organisation_id}"])


def save(level: str, workspace: Workspace, user_id, token: str) -> None:
    """Keep a new grant, in place of any the level had.

    The one it replaces is not revoked: Google ends every grant the account has given this
    install at once, so revoking the old one would end the new one with it.
    """
    with transaction.atomic():
        _change(workspace, user_id)
        row = _rows(level, workspace).select_for_update().first()
        if row is None:
            row = (
                OrganisationConnection(organisation_id=workspace.organisation_id)
                if level == ORGANISATION
                else WorkspaceConnection(workspace=workspace)
            )
        now = timezone.now()
        row.token_sealed = _seal(row.id, token)
        row.connected, row.checked, row.connected_by_id, row.problem = now, now, user_id, Problem.NONE
        row.save()


def access_token(row: Connection, workspace: Workspace) -> str:
    """A working access token for this connection. Raises `google.GoogleError`; when only
    the person can put it right, the connection says so from then on."""
    token = _token(row)
    if token is None:
        log.warning("A Google connection's token can't be read. Has the link key changed?")
        _note(row, workspace, Problem.RECONNECT)
        raise google.Withdrawn
    if not google.configured():
        raise google.KeysRefused
    try:
        found = google.fresh_access(token)
    except google.Withdrawn:
        _note(row, workspace, Problem.RECONNECT)
        raise
    except google.KeysRefused:
        _note(row, workspace, Problem.KEYS)
        raise
    _note(row, workspace, Problem.NONE)
    return found


def _note(row: Connection, workspace: Workspace, problem: str) -> None:
    """Write how the connection stands, unless it was replaced since `row` was read."""
    with transaction.atomic():
        if hold_workspace(workspace.id):
            _rows(row.level, workspace).filter(id=row.id, token_sealed=row.token_sealed).update(
                problem=problem, checked=timezone.now()
            )


def check(workspace: Workspace) -> None:
    """Ask Google whether each connection this workspace can use still works."""
    if not google.configured():
        return
    for level in LEVELS:
        row = find(level, workspace)
        if row is not None:
            # Noted on the row, or Google didn't answer and nothing new is known.
            with contextlib.suppress(google.GoogleError):
                access_token(row, workspace)


def disconnect(level: str, workspace: Workspace, user_id) -> bool:
    """Forget the connection, then end the grant at Google. False when Google could not be
    told, so the person has to remove it in their Google account."""
    with transaction.atomic():
        _change(workspace, user_id)
        row = _rows(level, workspace).select_for_update().first()
        if row is None:
            return True
        token = _token(row)
        row.delete()
    return token is not None and google.revoke(token)
