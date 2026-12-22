"""Connecting Google in Settings, for owners and admins. See docs/decisions/0070."""

from __future__ import annotations

import secrets
import time
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace

from . import connections, google
from .models import ORGANISATION, WORKSPACE, Connection

router = Router(auth=django_auth)

# What was started and not finished: kept in the session, which only this browser has.
PENDING = "google_connect"
PENDING_SECONDS = 15 * 60
CALLBACK = "/api/google/callback"
# Where everyone lands after Google. Never taken from the request.
LANDING = "/settings/sites"
NO_KEYS = "This install has no Google keys yet. The guide says how to add them."


class LevelIn(Schema):
    level: Literal["organisation", "workspace"]


class ConnectOut(Schema):
    url: str


class ConnectionOut(Schema):
    connected: datetime
    connected_by: str
    problem: str
    checked: datetime | None


class GoogleOut(Schema):
    # Whether the install has a Google client ID and secret.
    configured: bool
    # What to give Google as the redirect address when making them.
    redirect_uri: str
    organisation_name: str
    organisation: ConnectionOut | None
    workspace: ConnectionOut | None


class DisconnectOut(GoogleOut):
    # False when Google could not be told: the person removes access there themselves.
    revoked: bool


def install_origin(request: HttpRequest) -> str:
    """This install's own address: the configured https origin people use behind a proxy, or
    the request's own host, already checked against DJANGO_ALLOWED_HOSTS.

    The configured origin for the host in use comes first, since only that host has the
    session Google's answer is checked against.
    """
    origins = [o.rstrip("/") for o in settings.CSRF_TRUSTED_ORIGINS if "*" not in o]
    for origin in origins:
        if urlsplit(origin).netloc.lower() == request.get_host().lower():
            return origin
    if origins and not settings.DEBUG:
        return origins[0]
    return request.build_absolute_uri("/").rstrip("/")


def _connection(row: Connection | None) -> dict | None:
    if row is None:
        return None
    by = row.connected_by
    return {
        "connected": row.connected,
        "connected_by": (by.name or by.email) if by else "",
        "problem": row.problem,
        "checked": row.checked,
    }


def _status(request: HttpRequest, workspace: Workspace) -> dict:
    return {
        "configured": google.configured(),
        "redirect_uri": install_origin(request) + CALLBACK,
        "organisation_name": workspace.organisation.name,
        "organisation": _connection(connections.find(ORGANISATION, workspace)),
        "workspace": _connection(connections.find(WORKSPACE, workspace)),
    }


@router.get("/google", response=GoogleOut)
def status(request: HttpRequest):
    return _status(request, allowed(request, Action.MANAGE).workspace)


@router.post("/google/check", response=GoogleOut)
def check(request: HttpRequest):
    """Ask Google whether the connections still work, so one that ended says so."""
    workspace = allowed(request, Action.MANAGE).workspace
    connections.check(workspace)
    return _status(request, workspace)


@router.post("/google/connect", response=ConnectOut)
def connect(request: HttpRequest, payload: LevelIn, response: HttpResponse):
    workspace = allowed(request, Action.MANAGE).workspace
    if not google.configured():
        raise HttpError(409, NO_KEYS)
    pending = {
        "state": secrets.token_urlsafe(32),
        "verifier": secrets.token_urlsafe(48),
        "redirect_uri": install_origin(request) + CALLBACK,
        "level": payload.level,
        "workspace": str(workspace.id),
        "user": str(request.user.pk),
        "started": int(time.time()),
    }
    request.session[PENDING] = pending
    response["Cache-Control"] = "no-store"
    return {"url": google.authorise_url(pending["state"], pending["verifier"], pending["redirect_uri"])}


@router.get("/google/callback", auth=None, include_in_schema=False)
def callback(request: HttpRequest):
    """Where Google sends the person back. Always answers with a redirect to the same
    screen, which says how it went: the code never stays in the address bar."""
    response = HttpResponseRedirect(f"{LANDING}?google={_finish(request)}")
    response["Cache-Control"] = "no-store"
    return response


def _finish(request: HttpRequest) -> str:
    if not request.user.is_authenticated:
        return "expired"
    pending = request.session.get(PENDING)
    state = request.GET.get("state", "")
    if not isinstance(pending, dict) or not secrets.compare_digest(
        state.encode(), str(pending.get("state", "")).encode()
    ):
        # What was started stays: a made-up address must not cancel it.
        return "expired"
    # Used once, whatever comes next, and saved now so a second try finds it gone.
    del request.session[PENDING]
    request.session.save()
    if time.time() - pending["started"] > PENDING_SECONDS or pending["user"] != str(request.user.pk):
        return "expired"
    if request.GET.get("iss", google.ISSUER) != google.ISSUER:
        return "failed"
    place = access.current(request)
    if place is None or str(place.workspace.id) != pending["workspace"]:
        return "moved"
    if not place.allows(Action.MANAGE):
        return "not-allowed"
    if request.GET.get("error"):
        return "denied" if request.GET["error"] == "access_denied" else "failed"
    code = request.GET.get("code", "")
    if not code:
        return "failed"
    try:
        token = google.trade_code(code, pending["verifier"], pending["redirect_uri"])
        connections.save(pending["level"], place.workspace, request.user.pk, token)
    except google.ScopeMissing:
        return "scope"
    except google.KeysRefused:
        return "keys"
    except google.GoogleError:
        return "failed"
    except connections.NotAllowed:
        return "not-allowed"
    return "connected"


@router.post("/google/disconnect", response=DisconnectOut)
def disconnect(request: HttpRequest, payload: LevelIn):
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        revoked = connections.disconnect(payload.level, workspace, request.user.pk)
    except connections.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    return {**_status(request, workspace), "revoked": revoked}
