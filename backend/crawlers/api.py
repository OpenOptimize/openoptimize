"""Where a site's crawler requests are sent, and the settings for it. See docs/decisions/0185."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from ipaddress import ip_address
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace
from briefs import limits
from googledata.api import install_origin
from sites.models import Site

from . import connecting, logs
from . import sending as senders
from .models import CrawlerLog, LogUpload
from .reading import TooBig, Unreadable

router = Router(auth=django_auth)
# No session and no cookie: the secret says whose requests they are.
sending = Router()

GONE = "That site no longer exists. Reload and try again."
UNKNOWN = "This address and secret don't match a site here."
BUSY = "Another file is being read for this site. Add this one when it is done."
NOT_PUBLIC = (
    "Cloudflare can only send to a public https address, and this OpenOptimize isn’t at one. Open it at its "
    "public address, then try again."
)
NO_LENGTH = "Send a Content-Length with this, so none of it is missed. Nothing was taken."
BEHIND = "Too much is waiting to be counted. Check the worker is running, then try again."


class CountsOut(Schema):
    """What became of each line."""

    lines: int = 0
    kept: int = 0
    # Not from a crawler, so dropped.
    people: int = 0
    # A second line for one request, from the network in front of the site.
    inner: int = 0
    # For an address the site doesn't cover.
    outside: int = 0
    # Dated in the future, or over three years ago.
    dates: int = 0
    unreadable: int = 0


class FoundOut(Schema):
    """What was found on counting the ones kept."""

    new: int = 0
    # Counted before.
    repeats: int = 0
    # On a day whose single requests have been cleared out, so a repeat couldn't be told.
    late: int = 0
    # Tried again and again, and never counted.
    lost: int = 0


class UploadOut(Schema):
    id: UUID
    name: str
    status: str
    error: str
    counts: CountsOut
    found: FoundOut
    started: datetime


class CloudflareOut(Schema):
    """Our Worker in the site's Cloudflare account (decision 0240)."""

    zone: str
    worker: str
    routes: list[str]
    # Whether Cloudflare said the routes carry on without it past the plan's daily limit.
    fail_open: bool
    connected_at: datetime


class TokenIn(Schema):
    # Used for the one request and never kept. What is wrong with it is said by `cloudflare`, as an error
    # from a check here could quote it.
    token: str


class LogOut(Schema):
    # Whether anything may be sent.
    on: bool
    # Where to send it, on this install.
    path: str
    # The same in full, and whether something outside this network could get there.
    address: str
    public: bool
    # This install's own address, and whether Cloudflare could send to it.
    install: str
    install_public: bool
    cloudflare: CloudflareOut | None
    # Empty when it can't be read again, as the install's link key was changed.
    secret: str
    received_at: datetime | None
    received: CountsOut | None
    first_kept_at: datetime | None
    kept_at: datetime | None
    # Requests that came in and could never be counted.
    lost: int
    uploads: list[UploadOut]


class ConnectedOut(Schema):
    log: LogOut
    # What else to look at, or empty.
    note: str


def _site(workspace: Workspace, site_id: UUID) -> None:
    if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
        raise HttpError(404, GONE)


def _upload(row: LogUpload) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "status": row.status,
        "error": row.error,
        "counts": row.counts,
        "found": row.found,
        "started": row.started,
    }


def _is_public(address: str) -> bool:
    """Whether a server elsewhere could send here, going by the address alone."""
    parts = urlsplit(address)
    host = parts.hostname or ""
    try:
        return parts.scheme == "https" and ip_address(host).is_global
    except ValueError:
        local = host.endswith((".local", ".localhost", ".internal", ".lan", ".home.arpa"))
        return parts.scheme == "https" and "." in host and not local


def _out(request: HttpRequest, workspace: Workspace, site_id: UUID) -> dict:
    log = logs.of_site(workspace, site_id)
    if log is None:
        log = CrawlerLog()
    on = bool(log.token_hash)
    path = f"/api/crawler-logs/{log.id}" if on else ""
    install = install_origin(request)
    address = install + path if on else ""
    return {
        "on": on,
        "path": path,
        "address": address,
        "public": on and _is_public(address),
        "install": install,
        "install_public": _is_public(install),
        "cloudflare": {
            "zone": log.cloudflare_zone,
            "worker": log.cloudflare_worker,
            "routes": log.cloudflare_routes,
            "fail_open": log.cloudflare_fail_open,
            "connected_at": log.cloudflare_connected_at,
        }
        if log.cloudflare_connected_at
        else None,
        "secret": (log.secret() or "") if on else "",
        "received_at": log.received_at,
        "received": log.received if log.received_at else None,
        "first_kept_at": log.first_kept_at,
        "kept_at": log.kept_at,
        "lost": log.lost,
        "uploads": [_upload(row) for row in logs.uploads(log)] if log.workspace_id else [],
    }


def _reader(request: HttpRequest) -> Callable[[int], bytes]:
    """How to read the body, with an OSError when it ends before it should.

    One sent in chunks has no length, and Django then takes it to be empty: everything in it would be
    lost, and the sender told it had arrived. One whose sender went away just ends, as if whole."""
    length = request.META.get("CONTENT_LENGTH")
    if length:
        left = int(length)

        def counted(size: int) -> bytes:
            nonlocal left
            piece = request.read(size)
            left -= len(piece)
            if not piece and size and left > 0:
                raise OSError("The body ended early")
            return piece

        return counted
    # Set by a server that ends the body itself, as gunicorn does. Read past its end on one that
    # doesn't and it would wait for ever.
    if request.META.get("wsgi.input_terminated"):

        def chunked(size: int) -> bytes:
            try:
                return request.META["wsgi.input"].read(size)
            except Exception as e:
                raise OSError("The body can't be read") from e

        return chunked
    if request.headers.get("Transfer-Encoding"):
        raise HttpError(411, NO_LENGTH)
    return request.read


def _change(request: HttpRequest, site_id: UUID, change: Callable[..., None]) -> dict:
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        change(workspace, request.user.pk, site_id)
    except logs.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except logs.Gone:
        raise HttpError(404, GONE) from None
    return _out(request, workspace, site_id)


@router.get("/sites/{site_id}/crawler-log", response=LogOut)
def crawler_log(request: HttpRequest, site_id: UUID):
    """Where the site's requests are sent. For owners and admins, as it holds the secret."""
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    return _out(request, workspace, site_id)


@router.get("/sites/{site_id}/crawler-log/senders/{what}")
def sender(request: HttpRequest, site_id: UUID, what: Literal["worker", "script", "wordpress"]):
    """Something to install that sends the site's requests here, with its address and secret in it."""
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    said = _out(request, workspace, site_id)
    if not said["on"]:
        raise HttpError(409, "Create an address for this site first.")
    if not said["secret"]:
        raise HttpError(409, "The secret can't be read any more. Make a new one first.")
    form = senders.SENDERS[what]
    try:
        body = senders.made(what, said["address"], said["secret"])
    except ValueError:
        raise HttpError(400, "This install's address can't be put into code.") from None
    response = HttpResponse(body, content_type=form.type)
    response["Content-Disposition"] = f'attachment; filename="{form.file}"'
    # It holds the secret.
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.post("/sites/{site_id}/crawler-log", response=LogOut)
def turn_on(request: HttpRequest, site_id: UUID):
    """Give the site an address to send to. One it has already stays as it is."""
    return _change(request, site_id, logs.turn_on)


@router.post("/sites/{site_id}/crawler-log/secret", response=LogOut)
def replace_secret(request: HttpRequest, site_id: UUID):
    """Make a new secret. Whatever still sends the one before is turned away."""
    return _change(request, site_id, logs.replace)


@router.delete("/sites/{site_id}/crawler-log", response=LogOut)
def turn_off(request: HttpRequest, site_id: UUID):
    """Take nothing more. What came in stays, and log files can still be added."""
    return _change(request, site_id, logs.turn_off)


def _at_cloudflare(
    request: HttpRequest, site_id: UUID, do: Callable[[Workspace], str], asks: bool = True
) -> dict:
    workspace = allowed(request, Action.MANAGE).workspace
    _site(workspace, site_id)
    if asks:
        limits.by_cloudflare(site_id)
    try:
        note = do(workspace)
    except connecting.Problem as e:
        raise HttpError(e.status, str(e)) from None
    except logs.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except logs.Gone:
        raise HttpError(404, GONE) from None
    return {"log": _out(request, workspace, site_id), "note": note}


@router.post("/sites/{site_id}/crawler-log/cloudflare", response=ConnectedOut)
def connect_cloudflare(request: HttpRequest, site_id: UUID, payload: TokenIn):
    """Put the Worker on the site with a token from the person's Cloudflare, or bring the one there up
    to date. The token is used for this and forgotten."""
    install = install_origin(request)

    def do(workspace: Workspace) -> str:
        if not _is_public(install):
            raise connecting.Problem(NOT_PUBLIC)
        return connecting.connect(workspace, request.user.pk, site_id, install, payload.token)

    return _at_cloudflare(request, site_id, do)


@router.post("/sites/{site_id}/crawler-log/cloudflare/remove", response=ConnectedOut)
def remove_cloudflare(request: HttpRequest, site_id: UUID, payload: TokenIn):
    """Take the Worker out of Cloudflare again. It needs a token as well, used once."""

    def do(workspace: Workspace) -> str:
        connecting.remove(workspace, request.user.pk, site_id, payload.token)
        return ""

    return _at_cloudflare(request, site_id, do)


@router.delete("/sites/{site_id}/crawler-log/cloudflare", response=ConnectedOut)
def forget_cloudflare(request: HttpRequest, site_id: UUID):
    """Let go of a Worker that was deleted in Cloudflare by hand. Nothing is asked of Cloudflare."""

    def do(workspace: Workspace) -> str:
        connecting.forget(workspace, request.user.pk, site_id)
        return ""

    return _at_cloudflare(request, site_id, do, asks=False)


@router.put("/sites/{site_id}/crawler-log/files", response={201: UploadOut})
def add_file(request: HttpRequest, site_id: UUID, name: str = ""):
    """Add a log file, sent as the body itself. It is read as it arrives and never stored, so there
    is no form around it: Django would write that to the disk first. PUT, as Django looks in the
    body of a POST for a form."""
    workspace = allowed(request, Action.MANAGE).workspace
    named = "".join(c for c in name if c.isprintable())[:200]
    try:
        named.encode()
    except UnicodeError:
        named = ""
    try:
        upload = logs.take_file(workspace, request.user.pk, site_id, named, _reader(request))
    except logs.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except logs.Gone:
        raise HttpError(404, GONE) from None
    except logs.Busy:
        raise HttpError(409, BUSY) from None
    except logs.Behind:
        raise HttpError(503, BEHIND) from None
    return Status(201, _upload(upload))


@sending.post("/{log_id}", response=CountsOut)
def send(request: HttpRequest, log_id: str):
    """Take a batch of requests: one on each line, as JSON or as a server logs it, gzipped or
    not. The answer says what became of each. Sending the same batch again counts nothing twice."""
    kind, _, secret = request.headers.get("Authorization", "").partition(" ")
    try:
        log = logs.opened_by(UUID(log_id), secret.strip()) if kind.lower() == "bearer" else None
    except ValueError:
        log = None
    if log is None:
        limits.miss(request)
        # The same whether the address or the secret is wrong.
        raise HttpError(401, UNKNOWN)
    limits.by_crawler_log(log.id)
    try:
        return logs.take_batch(log, _reader(request)).out()
    except logs.Gone:
        raise HttpError(401, UNKNOWN) from None
    except logs.Behind:
        raise HttpError(503, BEHIND) from None
    except TooBig as e:
        raise HttpError(413, f"{e} Nothing was taken.") from None
    except Unreadable:
        raise HttpError(400, "The gzip data is damaged or incomplete. Nothing was taken.") from None
    except OSError:
        raise HttpError(400, "This stopped arriving part way. Nothing was taken.") from None
