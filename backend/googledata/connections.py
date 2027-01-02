"""Making, using and ending a Google connection. See docs/decisions/0070 and 0140.

Locks follow docs/decisions/0040: the workspace, the person's membership, then the
connection, and last the properties a merge moves, by id. One advisory lock for the install
makes changes take turns, since the same Google account may be behind any two connections. No
request to Google is made inside a transaction.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import uuid
from collections.abc import Callable, Collection
from datetime import datetime, timedelta
from typing import Literal

from django.db import connection as database
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace, hold_workspace
from briefs import linktokens

from . import google
from .models import (
    ORGANISATION,
    WORKSPACE,
    Connection,
    Ending,
    OrganisationConnection,
    Property,
    WorkspaceConnection,
)

log = logging.getLogger(__name__)

PRODUCTS = tuple(google.SCOPES)
Problem = Connection.Problem
Ended = Literal["ended", "shared", "untold"]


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


def _level(level: str, workspace: Workspace):
    if level == ORGANISATION:
        return OrganisationConnection.objects.filter(organisation_id=workspace.organisation_id)
    return WorkspaceConnection.objects.in_workspace(workspace)


def _rows(product: str, level: str, workspace: Workspace):
    return _level(level, workspace).filter(product=product)


def accounts(product: str, workspace: Workspace) -> list[Connection]:
    """Every account the workspace can read the product with, in the order they are tried: its own
    before the organization's, and the longest connected first."""
    return [
        row
        for level in (WORKSPACE, ORGANISATION)
        for row in _rows(product, level, workspace).select_related("connected_by").order_by("connected", "id")
    ]


def get(workspace: Workspace, account_id: uuid.UUID, level: str = "") -> Connection | None:
    """The account by its id, if this workspace can use it. Quicker with its level."""
    for at in [level] if level else [WORKSPACE, ORGANISATION]:
        if row := _level(at, workspace).filter(id=account_id).first():
            return row
    return None


def pick(
    rows: list[Connection], level: str, account: uuid.UUID | None, tried: Collection[str] = ()
) -> Connection | None:
    """The one of these accounts to read a property with: the one it was last read with (`level`
    and `account`) while that works, then the others in order. Never one already `tried`, and one
    Google withdrew only when there is nothing better."""
    left = [row for row in rows if str(row.id) not in tried]
    # With no account remembered, those at its level go first. One that is gone says nothing.
    return min(
        left,
        key=lambda r: (r.problem == Problem.RECONNECT, r.id != account, account is None and r.level != level),
        default=None,
    )


def remember(workspace: Workspace, property_id: uuid.UUID, row: Connection) -> None:
    """Go on reading the property with this account, which has just been able to."""
    rows = Property.objects.in_workspace(workspace).filter(id=property_id)
    rows.exclude(level=row.level, account=row.id).update(level=row.level, account=row.id)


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
    product: str,
    level: str,
    workspace: Workspace,
    user_id,
    grant: google.Grant,
    renews: tuple[uuid.UUID, str] | None = None,
    given: datetime | None = None,
    still_here: Callable[[], bool] = lambda: True,
    loses_nothing: bool = True,
) -> bool:
    """Keep a new grant. One for an account that is listed already takes the place of its old one.
    `renews` names the connection it was asked for, by id and `revision`: False when the person
    then picked another Google account, which is added and leaves that one be. `given` is a
    moment before Google gave the grant. `still_here` is asked last, once the locks are held:
    whether the browser is still signed in to this workspace. `loses_nothing` is False when the new
    account may not read all that the one it renews does (`properties.loses_nothing`).

    The grant it replaces is not revoked: Google ends every grant the account has given this
    install at once, so revoking the old one would end the new one with it.
    """
    with transaction.atomic():
        _change(workspace, user_id)
        if not still_here():
            raise Moved
        if _being_ended(given):
            raise Busy
        rows = {row.id: row for row in _rows(product, level, workspace).select_for_update().order_by("id")}
        old = None
        if renews is not None:
            old = rows.get(renews[0])
            if old is None or revision(old) != renews[1]:
                raise Replaced
        row = next((r for r in rows.values() if r.subject == grant.subject), None)
        # One from before accounts had names is taken to be the one just picked for it, unless that would
        # leave a property nobody can read.
        as_asked = old is None or old.subject == grant.subject or (not old.subject and loses_nothing)
        if row is None and old is not None and as_asked:
            row = old
        if row is None:
            row = (
                OrganisationConnection(organisation_id=workspace.organisation_id)
                if level == ORGANISATION
                else WorkspaceConnection(workspace=workspace)
            )
        now = timezone.now()
        row.product, row.subject, row.email = product, grant.subject, grant.email
        row.token_sealed = _seal(row.id, grant.token)
        row.connected, row.checked, row.connected_by_id, row.problem = now, now, user_id, Problem.NONE
        row.save()
        if old is not None and as_asked and old.id != row.id:
            # It was an account that is listed by name too.
            theirs = Property.objects.in_workspace(workspace)
            if level == ORGANISATION:
                # Any of its workspaces may be reading through it.
                theirs = Property.objects.filter(workspace__organisation_id=workspace.organisation_id)
            held = theirs.filter(account=old.id).select_for_update(of=("self",)).order_by("id")
            Property.objects.filter(id__in=[p.id for p in held]).update(account=row.id)
            _rows(product, level, workspace).filter(id=old.id).delete()
    # A grant ended at Google between its being given and being saved says so at once.
    with contextlib.suppress(google.GoogleError):
        access_token(row, workspace)
    return as_asked


def access_token(row: Connection, workspace: Workspace, user_id=None) -> str:
    """A working access token for this connection. Raises `google.GoogleError`; when only
    the person can put it right, the connection says so from then on. Given a `user_id`, what
    Google said is written down only if they still manage the workspace."""
    asked = timezone.now()
    token = _token(row)
    if token is None:
        log.warning("This server's encryption key may have changed. Reconnect the Google account.")
        _note(row, workspace, Problem.RECONNECT, user_id)
        raise google.Withdrawn
    if not google.configured():
        raise google.KeysRefused
    try:
        found = google.fresh_access(row.product, token)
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
        rows = _rows(row.product, row.level, workspace).filter(id=row.id, token_sealed=row.token_sealed)
        if asked is not None:
            rows = rows.filter(Q(checked=None) | Q(checked__lte=asked))
        rows.update(problem=problem, checked=timezone.now())


def check(workspace: Workspace, user_id) -> None:
    """Ask Google whether each connection this workspace can use still works."""
    if not google.configured():
        return
    for product in PRODUCTS:
        for row in accounts(product, workspace):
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


def elsewhere(row: Connection) -> bool:
    """Whether anything else on the install may be reading with the same Google account: another
    product, workspace or organization. One without a name could be any account."""
    for model in (OrganisationConnection, WorkspaceConnection):
        # The install's, whoever's they are: only whether there is one is ever said.
        others = model._base_manager.exclude(id=row.id)
        if row.subject:
            others = others.filter(subject__in=("", row.subject))
        if others.exists():
            return True
    return False


def disconnect(workspace: Workspace, user_id, account_id: uuid.UUID, seen: str) -> Ended:
    """Forget the connection and, when nothing else may be using that Google account, end the grant
    at Google: that ends all of the account's at once. "shared" when it was left for that reason,
    and "untold" when Google could not be told, so the person has to remove it there."""
    with transaction.atomic():
        _change(workspace, user_id)
        named = get(workspace, account_id)
        row = (
            _rows(named.product, named.level, workspace).select_for_update().filter(id=named.id).first()
            if named
            else None
        )
        if row is None:
            raise Busy if _being_ended() else AlreadyGone
        if revision(row) != seen:
            raise Replaced
        shared = elsewhere(row)
        _rows(row.product, row.level, workspace).filter(id=row.id).delete()
        if shared:
            return "shared"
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
    return "ended" if ended else "untold"
