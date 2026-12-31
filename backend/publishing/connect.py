"""Connecting a site: the attempt kept in the person's session, and the row it ends in.

The person types an address, WordPress is found, and they either approve OpenOptimize on
WordPress's own screen or paste an application password. In between, what was found is kept in
their session under a random `state`, which the return address carries. So only the browser
that started can finish, and it finishes with the site it started with.
"""

from __future__ import annotations

import re
import secrets
import time
from datetime import datetime
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

import httpx
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.http import HttpRequest
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.api import held
from accounts.mail import install_address
from accounts.models import Workspace
from sites import api as sites_api

from . import requests, wordpress
from .models import NAME_MAX, PublishConnection
from .requests import SignIn

SESSION_KEY = "publish_connect"
# Long enough to log in to WordPress and find a password manager.
LASTS_SECONDS = 30 * 60
MOST_WAITING = 5
CALLBACK = "/api/publishing/callback"
# WordPress uses this to tell apps apart in its list of application passwords.
APP_ID = "0b8f5a52-7d43-4d0c-9a39-6a5e1b1f2c77"

PROBLEMS = wordpress.PROBLEMS | {
    "expired": "That took too long, or it was already used. Connect the site again.",
    "cancelled": "Nothing was connected: OpenOptimize wasn't approved in WordPress.",
    "workspace": "You moved to another workspace part way through. Connect the site again from this one.",
    "different": "That's a different WordPress site. Add it as a new connection instead.",
    "gone": "That connection no longer exists. Reload and try again.",
    "already": "That WordPress site is already connected here. Reconnect it from the list instead.",
    "address": "OpenOptimize can't connect to that address.",
    "private": "That address is inside a private network, so OpenOptimize can't connect to it.",
    "unreachable": requests.OFFLINE,
    "signed_out": (
        "You were signed out of OpenOptimize part way through, so nothing was connected. Connect the site "
        "again, and revoke the password WordPress just made."
    ),
}


class Problem(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(PROBLEMS[code])
        self.code = code


# --- the attempt in the session --------------------------------------------------------------


def _waiting(request: HttpRequest) -> list[dict]:
    now = time.time()
    return [row for row in request.session.get(SESSION_KEY, []) if row["until"] > now]


def remember(
    request: HttpRequest,
    workspace: Workspace,
    site_id: UUID,
    name: str,
    found: wordpress.Site,
    reconnect: UUID | None,
) -> str:
    """Keep what was found until the person comes back, and return the `state` that names it."""
    state = secrets.token_urlsafe(32)
    row = {
        "state": state,
        "until": time.time() + LASTS_SECONDS,
        "workspace": str(workspace.id),
        "site": str(site_id),
        "name": name,
        "root": found.root,
        "address": found.address,
        "title": found.title,
        "seo_hint": str(found.seo_hint),
        # The row this makes. Fixed now, so finishing twice can't make two.
        "connection": str(reconnect or uuid4()),
        "reconnect": reconnect is not None,
    }
    request.session[SESSION_KEY] = [*_waiting(request), row][-MOST_WAITING:]
    return state


def recall(request: HttpRequest, state: str, workspace: Workspace) -> dict:
    row = next(
        (
            r
            for r in _waiting(request)
            if secrets.compare_digest(r["state"].encode(), state.encode(errors="replace"))
        ),
        None,
    )
    if row is None:
        raise Problem("expired")
    if row["workspace"] != str(workspace.id):
        raise Problem("workspace")
    return row


def forget(request: HttpRequest, state: str) -> None:
    request.session[SESSION_KEY] = [row for row in _waiting(request) if row["state"] != state]


# --- WordPress's own approval screen ----------------------------------------------------------


LOOPBACK = ("127.0.0.1", "::1")


def _origin(request: HttpRequest) -> str:
    """This install as the person's browser sees it, so they come back still signed in."""
    host = request.get_host()
    for origin in settings.CSRF_TRUSTED_ORIGINS:
        if urlsplit(origin).netloc == host:
            return origin.rstrip("/")
    # They are signed in where the browser says it is open, so over http, or on their own
    # computer, another listed address is no use to come back to. WordPress then takes a loopback
    # address, and nothing else over http. A proxy's rewritten Host won't match the browser's.
    opened = urlsplit(request.headers.get("origin", ""))
    listed = install_address(request)
    if opened.netloc != host or (opened.scheme != "http" and opened.hostname not in LOOPBACK):
        return listed
    # A cookie isn't tied to a port or a scheme, so the same name over https is still signed in.
    https = urlsplit(listed)
    if opened.hostname not in LOOPBACK and https.scheme == "https" and https.hostname == opened.hostname:
        return listed
    return f"{opened.scheme}://{host}"


def authorise_url(request: HttpRequest, found: wordpress.Site, state: str) -> str | None:
    """WordPress's Authorise application screen for this attempt, or None if it can't be used.

    A live WordPress refuses to send a password to a plain http address other than the
    computer's own. One that is itself on http is a development copy, which allows it."""
    if found.authorise is None:
        return None
    back = httpx.URL(_origin(request))
    if back.scheme != "https" and back.host not in LOOPBACK and found.root.startswith("https"):
        return None
    made = timezone.localtime().strftime("%d %b %Y %H:%M")
    query = urlencode(
        {
            # Dated, so an old password is easy to pick out and revoke.
            "app_name": f"OpenOptimize on {back.host}, {made} UTC",
            "app_id": APP_ID,
            "success_url": f"{str(back).rstrip('/')}{CALLBACK}?{urlencode({'state': state})}",
        }
    )
    return found.authorise + ("&" if "?" in found.authorise else "?") + query


# --- finishing --------------------------------------------------------------------------------


def credentials(login: str, password: str) -> SignIn:
    """WordPress shows an application password in groups of four; the spaces don't count."""
    login, password = login.strip(), re.sub(r"\s+", "", password)
    printable = login.isprintable() and password.isascii() and password.isprintable()
    if not login or not password or ":" in login or not printable:
        raise wordpress.Fault("wrong_password")
    return SignIn(login, password)


def finish(request: HttpRequest, row: dict, sign_in: SignIn, *, just_made: bool) -> PublishConnection:
    """Check the password with WordPress, then seal and save it. Raises `wordpress.Fault`,
    `Problem`, or the request errors of `publishing.requests`."""
    found = wordpress.Site(
        root=row["root"], address=row["address"], title=row["title"], seo_hint=row["seo_hint"]
    )
    account = wordpress.sign_in(found, sign_in, just_made=just_made)
    with transaction.atomic():
        workspace = held(request, Action.MANAGE)
        if row["workspace"] != str(workspace.id):
            raise Problem("workspace")
        saved = _row(workspace, row)
        saved.password = sign_in.password
        saved.login = sign_in.login
        saved.remote_user_id = account.user_id
        saved.role = account.role
        saved.capabilities = account.capabilities
        saved.address = account.address
        saved.site_title = account.title
        saved.time_zone = account.time_zone
        saved.seo_plugin = account.seo_plugin
        saved.post_types = account.post_types
        saved.home = account.home
        saved.searched = account.searched
        saved.connected_by = request.user
        saved.connected_at = timezone.now()
        saved.suspended = False
        saved.refused = False
        saved.removed = None
        if not row["reconnect"] or not saved.name:
            host = urlsplit(account.address).netloc
            saved.name = (row["name"] or account.title or host)[:NAME_MAX]
        try:
            with transaction.atomic():
                saved.save()
        except IntegrityError as e:
            # The same attempt, finished twice at once.
            raise Problem("expired") from e
    return saved


def _row(workspace: Workspace, row: dict) -> PublishConnection:
    """The connection this attempt ends in, locked if it exists already."""
    rows = PublishConnection.objects.in_workspace(workspace).select_for_update()
    if row["reconnect"]:
        saved = rows.filter(id=row["connection"], removed__isnull=True).first()
        if saved is None:
            raise Problem("gone")
        if not wordpress.same_install(saved.rest_root, row["root"]):
            raise Problem("different")
        # It can have changed since: `www.` added, or tidy links turned on.
        saved.rest_root = row["root"]
        return saved
    with connection.cursor() as cursor:
        # One site is connected at a time, so the same WordPress is never added twice at once.
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"connect {row['site']}"])
    sites_api.hold(workspace.id, UUID(row["site"]))
    # Connected before and removed: pick the same row up again. It knows which posts are whose, so
    # a brief sent earlier updates its post instead of making a second one.
    held_rows = rows.filter(site_id=row["site"]).order_by("id")
    same = [saved for saved in held_rows if wordpress.same_install(saved.rest_root, row["root"])]
    if any(saved.removed is None for saved in same):
        raise Problem("already")
    if same:
        latest = max(same, key=lambda saved: saved.removed)
        latest.rest_root = row["root"]
        return latest
    return PublishConnection(
        id=UUID(row["connection"]), workspace=workspace, site_id=UUID(row["site"]), rest_root=row["root"]
    )


# --- using it, once connected ------------------------------------------------------


def stopped(saved: PublishConnection, workspace: Workspace) -> str:
    """Why nothing can be sent to this connection until it is reconnected, or nothing if it can.
    Asked each time: access can end, or the link key change, without a signal."""
    if saved.suspended or not access.has_access(saved.connected_by_id, workspace):
        return "access"
    if saved.refused:
        return "refused"
    if saved.password is None:
        return "unreadable"
    return ""


def mark_refused(workspace: Workspace, connection_id: UUID, asked: datetime) -> None:
    """WordPress said no to the password: nothing is sent there until it is reconnected. Not if
    it was reconnected after `asked`, when the request that was refused began."""
    rows = PublishConnection.objects.in_workspace(workspace)
    with transaction.atomic():
        now = rows.select_for_update().filter(id=connection_id).first()
        if now is not None and now.connected_at < asked:
            rows.filter(id=now.id).update(refused=True)


def usable(saved: PublishConnection, workspace: Workspace) -> bool:
    return saved.removed is None and not stopped(saved, workspace)
