"""Connecting Google in Settings, for owners and admins. See docs/decisions/0070 and 0140."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from django.conf import settings
from django.contrib.auth import HASH_SESSION_KEY as HASH_KEY
from django.contrib.auth import SESSION_KEY as LOGIN_KEY
from django.contrib.sessions.backends.db import SessionStore
from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import User, Workspace

from . import connections, google, properties
from .models import ConnectAttempt, Connection

router = Router(auth=django_auth)

# How long someone has to answer Google.
PENDING_FOR = timedelta(minutes=15)
CALLBACK = "/api/google/callback"
# Where everyone lands after Google. Never taken from the request.
LANDING = "/settings/integrations"
REPLACED = "Someone changed this connection since you opened the page. Reload it first."
ALREADY_GONE = (
    "This is already disconnected. If nobody saw that Google was told, remove OpenOptimize in the "
    "Google account too."
)
NO_KEYS = "This install has no Google keys yet. The guide says how to add them."


class SeenIn(Schema):
    # The connection the person was looking at, so one made since is never changed instead.
    account: UUID
    revision: str = Field(max_length=64)


class ConnectIn(Schema):
    product: Literal["search_console", "analytics"]
    level: Literal["organisation", "workspace"]
    # The account to renew and the grant the person was shown for it. Neither to add one.
    account: UUID | None = None
    revision: str = Field("", max_length=64)


class ConnectOut(Schema):
    url: str


class AccountOut(Schema):
    id: UUID
    product: str
    level: str
    # Empty for one connected before OpenOptimize asked for it.
    email: str
    connected: datetime
    connected_by: str
    problem: str
    checked: datetime | None
    revision: str


class GoogleOut(Schema):
    # Whether the install has a Google client ID and secret.
    configured: bool
    # What to give Google as the redirect address when making them.
    redirect_uri: str
    organisation_name: str
    # In the order they are tried.
    accounts: list[AccountOut]


class DisconnectOut(GoogleOut):
    # "shared": left at Google, as something else here may be using that account. "untold": Google
    # could not be told, and the person removes the access there themselves.
    ended: Literal["ended", "shared", "untold"]


def install_origin(request: HttpRequest) -> str:
    """This install's own address: the configured https origin people use behind a proxy, or
    the request's own host, already checked against DJANGO_ALLOWED_HOSTS. For showing, and for
    a client that sends no Origin.
    """
    origins = [o.rstrip("/") for o in settings.CSRF_TRUSTED_ORIGINS if "*" not in o]
    for origin in origins:
        if urlsplit(origin).netloc.lower() == request.get_host().lower():
            return origin
    if origins and not settings.DEBUG:
        return origins[0]
    return request.build_absolute_uri("/").rstrip("/")


def _account(row: Connection) -> dict:
    by = row.connected_by
    return {
        "id": row.id,
        "product": row.product,
        "level": row.level,
        "email": row.email,
        "connected": row.connected,
        "connected_by": (by.name or by.email) if by else "",
        "problem": row.problem,
        "checked": row.checked,
        "revision": connections.revision(row),
    }


def _status(request: HttpRequest, workspace: Workspace) -> dict:
    return {
        "configured": google.configured(),
        "redirect_uri": install_origin(request) + CALLBACK,
        "organisation_name": workspace.organisation.name,
        "accounts": [
            _account(row)
            for product in connections.PRODUCTS
            for row in connections.accounts(product, workspace)
        ],
    }


@router.get("/google", response=GoogleOut)
def status(request: HttpRequest):
    return _status(request, allowed(request, Action.MANAGE).workspace)


@router.post("/google/check", response=GoogleOut)
def check(request: HttpRequest):
    """Ask Google whether the connections still work, so one that ended says so."""
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        connections.check(workspace, request.user.pk)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    return _status(request, workspace)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@router.post("/google/connect", response=ConnectOut)
def connect(request: HttpRequest, payload: ConnectIn, response: HttpResponse):
    workspace = allowed(request, Action.MANAGE).workspace
    if not google.configured():
        raise HttpError(409, NO_KEYS)
    # Google has to come back to the address this browser is on: only there is it signed in.
    # The CSRF check has already refused an Origin that isn't this install's.
    origin = request.headers.get("Origin") or install_origin(request)
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    now = timezone.now()
    with transaction.atomic():
        if not access.allows(access.held_role(request.user.pk, workspace), Action.MANAGE):
            raise HttpError(403, refusal(Action.MANAGE))
        level = payload.level
        if payload.account is not None:
            row = connections.get(workspace, payload.account)
            if row is None or row.product != payload.product or connections.revision(row) != payload.revision:
                raise HttpError(409, REPLACED)
            level = row.level
        attempts = ConnectAttempt.objects.in_workspace(workspace)
        attempts.filter(started__lt=now - PENDING_FOR).delete()
        ConnectAttempt.objects.create(
            workspace=workspace,
            user=request.user,
            state_hash=_hash(state),
            session_hash=_hash(request.session.session_key),
            verifier=verifier,
            redirect_uri=origin + CALLBACK,
            product=payload.product,
            level=level,
            account=payload.account,
            replaces=payload.revision if payload.account else "",
            started=now,
        )
    response["Cache-Control"] = "no-store"
    return {"url": google.authorise_url(payload.product, state, verifier, origin + CALLBACK)}


@router.get("/google/callback", auth=None, include_in_schema=False)
def callback(request: HttpRequest):
    """Where Google sends the person back. Always answers with a redirect to the same
    screen, which says how it went: the code never stays in the address bar."""
    attempt = _claim(request) if request.user.is_authenticated else None
    said = {"google": _finish(request, attempt) if attempt else "expired"}
    if attempt:
        said["product"] = attempt.product
    response = HttpResponseRedirect(f"{LANDING}?{urlencode(said)}")
    response["Cache-Control"] = "no-store"
    return response


def _still_here(request: HttpRequest, workspace_id) -> bool:
    """Whether this browser is signed in as the same person to this workspace, by the session
    as it is stored now, not as it was when the request began."""
    now = SessionStore(session_key=request.session.session_key).load()
    # The person too: a changed password signs out every other browser, by this hash.
    person = User.objects.filter(pk=request.user.pk, is_active=True).first()
    return (
        person is not None
        and now.get(LOGIN_KEY) == str(person.pk)
        and constant_time_compare(now.get(HASH_KEY, ""), person.get_session_auth_hash())
        and now.get(access.SESSION_KEY) == str(workspace_id)
    )


def _claim(request: HttpRequest) -> ConnectAttempt | None:
    """What this browser started with this `state`, for the one request that gets it. A
    `state` from anywhere else takes nothing, so a made-up address cancels nothing.

    Found by its `state` before the workspace is known, as a share link is by its token."""
    attempt = (
        ConnectAttempt.objects.select_related("workspace__organisation")
        .filter(
            state_hash=_hash(request.GET.get("state", "")),
            session_hash=_hash(request.session.session_key or ""),
            user=request.user.pk,
        )
        .first()
    )
    if attempt is None:
        return None
    mine = ConnectAttempt.objects.in_workspace(attempt.workspace_id).filter(id=attempt.id)
    taken = mine._raw_delete(mine.db)
    return attempt if taken and attempt.started > timezone.now() - PENDING_FOR else None


def _finish(request: HttpRequest, attempt: ConnectAttempt) -> str:
    if request.GET.get("iss", google.ISSUER) != google.ISSUER:
        return "failed"
    workspace = attempt.workspace
    if not _still_here(request, workspace.id):
        return "moved"
    if not access.can(request.user.pk, Action.MANAGE, workspace):
        return "not-allowed"
    if request.GET.get("error"):
        return "denied" if request.GET["error"] == "access_denied" else "failed"
    code = request.GET.get("code", "")
    if not code:
        return "failed"
    try:
        given = timezone.now()
        grant = google.trade_code(attempt.product, code, attempt.verifier, attempt.redirect_uri)
        old = connections.get(workspace, attempt.account, attempt.level) if attempt.account else None
        as_asked = connections.save(
            attempt.product,
            attempt.level,
            workspace,
            request.user.pk,
            grant,
            (attempt.account, attempt.replaces) if attempt.account else None,
            given,
            lambda: _still_here(request, workspace.id),
            properties.loses_nothing(workspace, old, grant) if old else True,
        )
    except google.ScopeMissing:
        return "scope"
    except google.KeysRefused:
        return "keys"
    except google.GoogleError:
        return "failed"
    except connections.NotAllowed:
        return "not-allowed"
    except connections.Moved:
        return "moved"
    except connections.Busy:
        return "busy"
    except connections.Replaced:
        return "replaced"
    return "connected" if as_asked else "another"


class AfterProperty(Schema):
    name: str
    # The address of the account that takes it over: empty when that isn't known, null when no
    # account is left.
    taken_by: str | None
    # False when that account couldn't be asked whether it can read the property.
    sure: bool


class AfterOut(Schema):
    # Whether the access stays at Google, as something else here may be using that account.
    stays: bool
    properties: list[AfterProperty]


@router.get("/google/accounts/{account_id}/after", response=AfterOut)
def after(request: HttpRequest, account_id: UUID):
    """What disconnecting this account would do in this workspace. Asks Google."""
    workspace = allowed(request, Action.MANAGE).workspace
    row = connections.get(workspace, account_id)
    if row is None:
        raise HttpError(404, ALREADY_GONE)
    try:
        found = properties.after(workspace, request.user.pk, row)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    return {"stays": connections.elsewhere(row), "properties": found}


@router.post("/google/disconnect", response=DisconnectOut)
def disconnect(request: HttpRequest, payload: SeenIn):
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        ended = connections.disconnect(workspace, request.user.pk, payload.account, payload.revision)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except connections.Replaced:
        raise HttpError(
            409, "This connection was replaced since you opened the page. Reload it first."
        ) from None
    except connections.AlreadyGone:
        raise HttpError(409, ALREADY_GONE) from None
    except connections.Busy:
        raise HttpError(409, "It is being disconnected already. Reload in a moment.") from None
    return {**_status(request, workspace), "ended": ended}
