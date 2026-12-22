"""Making, using and ending a Google connection. See docs/decisions/0070.

Locks follow docs/decisions/0040: the workspace, the person's membership, then the
connection. An advisory lock for the organisation makes changes to its connections, and its
workspaces' connections, take turns. No request to Google is made inside a transaction.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import uuid
from collections.abc import Callable
from datetime import timedelta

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


# Longer than telling Google can take. A disconnect that never finished stops counting then.
ENDING_FOR = timedelta(minutes=2)


class NotAllowed(Exception):
    """The person may no longer manage the workspace."""


class Moved(Exception):
    """The browser has signed out or gone to another workspace since."""


class Ending(Exception):
    """A connection is being ended at Google right now."""


class Replaced(Exception):
    """The connection is not the one the person was looking at."""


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


def _ending(row: Connection) -> bool:
    return row.ending is not None and row.ending > timezone.now() - ENDING_FOR


def save(
    level: str, workspace: Workspace, user_id, token: str, still_here: Callable[[], bool] = lambda: True
) -> None:
    """Keep a new grant, in place of any the level had. `still_here` is asked last, once the
    locks are held: whether the browser is still signed in to this workspace.

    The grant it replaces is not revoked: Google ends every grant the account has given this
    install at once, so revoking the old one would end the new one with it.
    """
    with transaction.atomic():
        _change(workspace, user_id)
        if not still_here():
            raise Moved
        # Either level: the same Google account may be behind both.
        rows = {each: _rows(each, workspace).select_for_update().first() for each in LEVELS}
        if any(row is not None and _ending(row) for row in rows.values()):
            raise Ending
        row = rows[level]
        if row is None:
            row = (
                OrganisationConnection(organisation_id=workspace.organisation_id)
                if level == ORGANISATION
                else WorkspaceConnection(workspace=workspace)
            )
        now = timezone.now()
        row.token_sealed = _seal(row.id, token)
        row.connected, row.checked, row.connected_by_id, row.problem = now, now, user_id, Problem.NONE
        row.ending = None
        row.save()
    # A grant ended at Google between its being given and being saved says so at once.
    with contextlib.suppress(google.GoogleError):
        access_token(row, workspace)


def access_token(row: Connection, workspace: Workspace, user_id=None) -> str:
    """A working access token for this connection. Raises `google.GoogleError`; when only
    the person can put it right, the connection says so from then on. Given a `user_id`, what
    Google said is written down only if they still manage the workspace."""
    if row.ending is not None:
        raise google.Withdrawn
    token = _token(row)
    if token is None:
        log.warning("A Google connection's token can't be read. Has the link key changed?")
        _note(row, workspace, Problem.RECONNECT, user_id)
        raise google.Withdrawn
    if not google.configured():
        raise google.KeysRefused
    try:
        found = google.fresh_access(token)
    except google.Withdrawn:
        _note(row, workspace, Problem.RECONNECT, user_id)
        raise
    except google.KeysRefused:
        _note(row, workspace, Problem.KEYS, user_id)
        raise
    _note(row, workspace, Problem.NONE, user_id)
    return found


def _note(row: Connection, workspace: Workspace, problem: str, user_id) -> None:
    """Write how the connection stands, unless it was replaced since `row` was read."""
    with transaction.atomic():
        if user_id is None:
            if not hold_workspace(workspace.id):
                return
        elif not access.allows(access.held_role(user_id, workspace), Action.MANAGE):
            raise NotAllowed
        _rows(row.level, workspace).filter(
            id=row.id, token_sealed=row.token_sealed, ending__isnull=True
        ).update(problem=problem, checked=timezone.now())


def check(workspace: Workspace, user_id) -> None:
    """Ask Google whether each connection this workspace can use still works."""
    if not google.configured():
        return
    for level in LEVELS:
        row = find(level, workspace)
        if row is not None:
            # Noted on the row, or Google didn't answer and nothing new is known.
            with contextlib.suppress(google.GoogleError):
                access_token(row, workspace, user_id)


def revision(row: Connection) -> str:
    """Names this very grant, so a disconnect can't reach one that replaced it. A fresh seal
    is never the same twice, and its hash says nothing about the token."""
    return hashlib.sha256(row.token_sealed.encode()).hexdigest()[:32]


def disconnect(level: str, workspace: Workspace, user_id, seen: str) -> bool:
    """End the grant at Google and forget the connection. False when Google could not be told,
    so the person has to remove it in their Google account.

    The row stays, marked as ending, until Google has answered: a new grant made meanwhile
    would be ended with the old one. If this stops part way, the row shows Reconnect and can
    be disconnected again.
    """
    with transaction.atomic():
        _change(workspace, user_id)
        row = _rows(level, workspace).select_for_update().first()
        if row is None:
            return True
        if revision(row) != seen:
            raise Replaced
        _rows(level, workspace).filter(id=row.id).update(ending=timezone.now(), problem=Problem.RECONNECT)
    token = _token(row)
    revoked = token is not None and google.revoke(token)
    with transaction.atomic():
        if hold_workspace(workspace.id):
            _rows(level, workspace).filter(id=row.id, token_sealed=row.token_sealed).delete()
    return revoked
