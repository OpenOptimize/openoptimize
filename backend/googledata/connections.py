"""Making, using and ending a Google connection. See docs/decisions/0070.

Locks follow docs/decisions/0040: the workspace, the person's membership, then the
connection. One advisory lock for the install makes changes take turns, since the same Google
account may be behind any two connections. No request to Google is made inside a transaction.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from django.db import connection as database
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace, hold_workspace
from briefs import linktokens

from . import google
from .models import ORGANISATION, WORKSPACE, Connection, Ending, OrganisationConnection, WorkspaceConnection

log = logging.getLogger(__name__)

LEVELS = (ORGANISATION, WORKSPACE)
Problem = Connection.Problem


# Longer than telling Google can take. A disconnect that never finished stops counting then.
ENDING_FOR = timedelta(minutes=2)


class NotAllowed(Exception):
    """The person may no longer manage the workspace."""


class Moved(Exception):
    """The browser has signed out or gone to another workspace since."""


class Busy(Exception):
    """A connection is being ended at Google right now."""


class Replaced(Exception):
    """The connection is not the one the person was looking at."""


class AlreadyGone(Exception):
    """There is no connection to end. Whether Google was told isn't known here."""


def _rows(level: str, workspace: Workspace):
    if level == ORGANISATION:
        return OrganisationConnection.objects.filter(organisation_id=workspace.organisation_id)
    return WorkspaceConnection.objects.in_workspace(workspace)


def find(level: str, workspace: Workspace) -> Connection | None:
    """The connection this workspace can use at this level, if there is one."""
    return _rows(level, workspace).select_related("connected_by").first()


def reader(level: str, workspace: Workspace) -> Connection | None:
    """What a property is read through: the connection it was chosen with or, once that is gone,
    the other level's. So another account continues with the same history."""
    other = ORGANISATION if level == WORKSPACE else WORKSPACE
    return find(level, workspace) or find(other, workspace)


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
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ["google grants"])


def _being_ended(given: datetime | None = None) -> bool:
    """Whether a grant is being ended now, or was since this one was `given`."""
    running = Q(finished=None, started__gt=timezone.now() - ENDING_FOR)
    return Ending.objects.filter(running | Q(finished__gte=given) if given else running).exists()


def save(
    level: str,
    workspace: Workspace,
    user_id,
    token: str,
    replaces: str = "",
    given: datetime | None = None,
    still_here: Callable[[], bool] = lambda: True,
) -> None:
    """Keep a new grant, in place of the one named by `replaces`. `given` is a
    moment before Google gave it. `still_here` is asked last, once the locks are held: whether
    the browser is still signed in to this workspace.

    The grant it replaces is not revoked: Google ends every grant the account has given this
    install at once, so revoking the old one would end the new one with it.
    """
    with transaction.atomic():
        _change(workspace, user_id)
        if not still_here():
            raise Moved
        if _being_ended(given):
            raise Busy
        row = _rows(level, workspace).select_for_update().first()
        if (revision(row) if row else "") != replaces:
            raise Replaced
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
    # A grant ended at Google between its being given and being saved says so at once.
    with contextlib.suppress(google.GoogleError):
        access_token(row, workspace)


def access_token(row: Connection, workspace: Workspace, user_id=None) -> str:
    """A working access token for this connection. Raises `google.GoogleError`; when only
    the person can put it right, the connection says so from then on. Given a `user_id`, what
    Google said is written down only if they still manage the workspace."""
    asked = timezone.now()
    token = _token(row)
    if token is None:
        log.warning("A Google connection's token can't be read. Has the link key changed?")
        _note(row, workspace, Problem.RECONNECT, user_id)
        raise google.Withdrawn
    if not google.configured():
        raise google.KeysRefused
    try:
        found = google.fresh_access(google.SEARCH_CONSOLE, token)
    except google.Withdrawn:
        _note(row, workspace, Problem.RECONNECT, user_id)
        raise
    except google.KeysRefused:
        _note(row, workspace, Problem.KEYS, user_id, asked)
        raise
    _note(row, workspace, Problem.NONE, user_id, asked)
    return found


def _note(
    row: Connection, workspace: Workspace, problem: str, user_id, asked: datetime | None = None
) -> None:
    """Write how the connection stands, unless it was replaced since `row` was read. An answer
    that may since have changed says when Google was `asked`, and gives way to a later one.
    A withdrawn grant never comes back, so that is always written."""
    with transaction.atomic():
        if user_id is None:
            if not hold_workspace(workspace.id):
                return
        elif not access.allows(access.held_role(user_id, workspace), Action.MANAGE):
            raise NotAllowed
        rows = _rows(row.level, workspace).filter(id=row.id, token_sealed=row.token_sealed)
        if asked is not None:
            rows = rows.filter(Q(checked=None) | Q(checked__lte=asked))
        rows.update(problem=problem, checked=timezone.now())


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
    # Google may have taken its time without anything being noted: what follows is for a manager.
    if not access.can(user_id, Action.MANAGE, workspace):
        raise NotAllowed


def revision(row: Connection) -> str:
    """Names this very grant, so a disconnect can't reach one that replaced it. A fresh seal
    is never the same twice, and its hash says nothing about the token."""
    return hashlib.sha256(row.token_sealed.encode()).hexdigest()[:32]


def disconnect(level: str, workspace: Workspace, user_id, seen: str) -> bool:
    """Forget the connection and end the grant at Google. False when Google could not be told,
    so the person has to remove it in their Google account."""
    with transaction.atomic():
        _change(workspace, user_id)
        row = _rows(level, workspace).select_for_update().first()
        if row is None:
            raise Busy if _being_ended() else AlreadyGone
        if revision(row) != seen:
            raise Replaced
        _rows(level, workspace).filter(id=row.id).delete()
        now = timezone.now()
        # Kept well past the time a trade can take, for one that began before it finished.
        Ending.objects.filter(started__lt=now - 5 * ENDING_FOR).delete()
        ending = Ending.objects.create(started=now)
    token = _token(row)
    ended = token is not None and google.revoke(token)
    if token is None:
        Ending.objects.filter(id=ending.id).delete()
    elif ended:
        Ending.objects.filter(id=ending.id).update(finished=timezone.now())
    else:
        # Google may have the request and act on it late, so the wait starts from now.
        Ending.objects.filter(id=ending.id).update(started=timezone.now())
    return ended
