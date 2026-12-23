"""Settings → Publishing: the websites drafts can be sent to. Owners and admins only. Then sending
a draft to one, for anyone who may change a brief.

No answer here holds a password, sealed or not. See docs/decisions/0068.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.utils import timezone
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.api import allowed, held
from accounts.models import Workspace
from briefs.models import Brief
from sites.models import Site

from . import connect, wordpress
from . import send as sending
from .models import NAME_MAX, Publication, PublishAttempt, PublishConnection, SeoPlugin
from .requests import Refused, Unreachable

router = Router(auth=django_auth)

SETTINGS_PAGE = "/settings/publishing"
UNKNOWN = "Something went wrong. Connect the site again."


class SiteRef(Schema):
    id: UUID
    name: str


class ConnectionOut(Schema):
    id: UUID
    name: str
    site: SiteRef | None
    address: str
    site_title: str
    login: str
    role: str
    # The WordPress user is an administrator, which is more than publishing needs.
    is_admin: bool
    time_zone: str
    seo_plugin_found: str
    seo_plugin_override: str
    connected_by: str
    connected_at: datetime
    # Why it sends nothing until it is reconnected: the person who connected it lost access,
    # WordPress stopped accepting its password, or the password can't be read with this
    # install's link key. Empty while it works.
    stopped: Literal["", "access", "refused", "unreadable"]


class ConnectionsOut(Schema):
    connections: list[ConnectionOut]
    # What the `problem` in the page's address means, after coming back from WordPress.
    problem: str | None


class StartIn(Schema):
    address: str = Field(min_length=1, max_length=1000)
    # Which site it belongs to, or which connection to reconnect.
    site: UUID | None = None
    connection: UUID | None = None
    name: str = Field(default="", max_length=NAME_MAX)


class StartOut(Schema):
    state: str
    address: str
    site_title: str
    # Send the person here to approve it in WordPress. Null: they paste a password instead.
    authorise_url: str | None
    # Where they make one by hand.
    profile_url: str


class FinishIn(Schema):
    state: str = Field(max_length=100)
    login: str = Field(max_length=200)
    password: str = Field(max_length=200)


class ConnectionPatch(Schema):
    name: str | None = Field(default=None, max_length=NAME_MAX)
    # Empty goes back to the plugin that was found.
    seo_plugin_override: (
        Literal["", "none", "yoast", "rank_math", "aioseo", "seopress", "seo_framework"] | None
    ) = None


def _out(row: PublishConnection, workspace: Workspace) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "site": row.site,
        "address": row.address,
        "site_title": row.site_title,
        "login": row.login,
        "role": row.role,
        "is_admin": wordpress.is_admin(row.role, row.capabilities),
        "time_zone": row.time_zone,
        "seo_plugin_found": row.seo_plugin,
        "seo_plugin_override": row.seo_plugin_override,
        "connected_by": (row.connected_by.name or row.connected_by.email) if row.connected_by else "",
        "connected_at": row.connected_at,
        "stopped": connect.stopped(row, workspace),
    }


def _live(workspace: Workspace):
    return PublishConnection.objects.in_workspace(workspace).filter(removed__isnull=True)


def _one(workspace: Workspace, connection_id: UUID) -> dict:
    row = _live(workspace).select_related("site", "connected_by").filter(id=connection_id).first()
    if row is None:
        raise HttpError(404, connect.PROBLEMS["gone"])
    return _out(row, workspace)


@router.get("", response=ConnectionsOut)
def list_connections(request: HttpRequest, problem: str = ""):
    workspace = allowed(request, Action.MANAGE).workspace
    rows = _live(workspace).select_related("site", "connected_by").order_by("site__name", "name", "id")
    return {
        "connections": [_out(row, workspace) for row in rows],
        "problem": connect.PROBLEMS.get(problem, UNKNOWN) if problem else None,
    }


@router.post("/start", response=StartOut)
def start(request: HttpRequest, payload: StartIn):
    """Find WordPress at an address and say how to sign in to it. Saves nothing yet."""
    workspace = allowed(request, Action.MANAGE).workspace
    if payload.connection is not None:
        row = _live(workspace).filter(id=payload.connection).first()
        if row is None:
            raise HttpError(404, connect.PROBLEMS["gone"])
        site_id, name = row.site_id, row.name
    else:
        row, site_id, name = None, payload.site, " ".join(payload.name.split())
        if site_id is None or not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
            raise HttpError(400, "Choose which site this belongs to.")
    try:
        found = wordpress.find(payload.address)
    except (Refused, Unreachable, wordpress.Fault) as e:
        raise HttpError(400, str(e)) from e
    if row is not None:
        if not wordpress.same_install(row.rest_root, found.root):
            raise HttpError(400, connect.PROBLEMS["different"])
    elif any(
        wordpress.same_install(root, found.root)
        for root in _live(workspace).filter(site_id=site_id).values_list("rest_root", flat=True)
    ):
        # Before WordPress makes a password nobody will use. Checked again when it is saved.
        raise HttpError(400, connect.PROBLEMS["already"])
    state = connect.remember(request, workspace, site_id, name, found, row.id if row else None)
    return {
        "state": state,
        "address": found.address,
        "site_title": found.title,
        "authorise_url": connect.authorise_url(request, found, state),
        "profile_url": f"{found.address.rstrip('/')}/wp-admin/profile.php#application-passwords-section",
    }


@router.post("/finish", response={201: ConnectionOut})
def finish(request: HttpRequest, payload: FinishIn):
    """Connect with a pasted user name and application password."""
    workspace = allowed(request, Action.MANAGE).workspace
    try:
        waiting = connect.recall(request, payload.state, workspace)
        sign_in = connect.credentials(payload.login, payload.password)
        saved = connect.finish(request, waiting, sign_in, just_made=False)
    except (Refused, Unreachable, wordpress.Fault, connect.Problem) as e:
        # The attempt stays, so a mistyped password can be corrected.
        raise HttpError(400, str(e)) from e
    connect.forget(request, payload.state)
    return Status(201, _one(workspace, saved.id))


@router.get("/callback", auth=None, include_in_schema=False)
def callback(request: HttpRequest):
    """Where WordPress sends the person back, with a new password in the address.

    The address is hidden in the logs (`config.redact`), and this answers with a move to a clean
    one straight away, whatever happened. So it checks who is asking itself: an error page would
    leave the password in the address bar."""
    place = access.current(request)
    if place is None:
        return _back("?problem=signed_out")
    workspace = place.workspace
    given = request.GET
    state = given.get("state", "")
    try:
        waiting = connect.recall(request, state, workspace)
        # Used up now, whatever comes of it: the address must not work twice.
        connect.forget(request, state)
        if not place.allows(Action.MANAGE):
            raise connect.Problem("workspace")
        if given.get("success") == "false" or not given.get("password"):
            raise connect.Problem("cancelled")
        # The password is for the site that sent it, so it goes to no other.
        if not wordpress.same_site(given.get("site_url", ""), waiting["root"]):
            raise connect.Problem("different")
        sign_in = connect.credentials(given.get("user_login", "")[:200], given["password"][:200])
        connect.finish(request, waiting, sign_in, just_made=True)
    except (Refused, wordpress.Fault, connect.Problem) as e:
        return _back(f"?problem={e.code}")
    except Unreachable:
        return _back("?problem=unreachable")
    except HttpError as e:
        # Lost their role, or the site was deleted, while they were away.
        return _back("?problem=" + ("gone" if e.status_code == 400 else "expired"))
    return _back("?connected=1")


def _back(query: str) -> HttpResponse:
    response = HttpResponseRedirect(f"{SETTINGS_PAGE}{query}")
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


@router.patch("/connections/{connection_id}", response=ConnectionOut)
def change(request: HttpRequest, connection_id: UUID, payload: ConnectionPatch):
    allowed(request, Action.MANAGE)
    with transaction.atomic():
        workspace = held(request, Action.MANAGE)
        row = _live(workspace).select_for_update().filter(id=connection_id).first()
        if row is None:
            raise HttpError(404, connect.PROBLEMS["gone"])
        if payload.name is not None:
            row.name = " ".join(payload.name.split())
            if not row.name:
                raise HttpError(400, "Give the connection a name.")
        if payload.seo_plugin_override is not None:
            row.seo_plugin_override = (
                SeoPlugin(payload.seo_plugin_override) if payload.seo_plugin_override else ""
            )
        row.save(update_fields=["name", "seo_plugin_override"])
        return _one(workspace, row.id)


@router.delete("/connections/{connection_id}", response={204: None})
def remove(request: HttpRequest, connection_id: UUID):
    """Forget the password. What was sent stays listed, and nothing changes in WordPress."""
    allowed(request, Action.MANAGE)
    with transaction.atomic():
        workspace = held(request, Action.MANAGE)
        row = _live(workspace).select_for_update().filter(id=connection_id).first()
        if row is None:
            raise HttpError(404, connect.PROBLEMS["gone"])
        row.password_sealed, row.removed = "", timezone.now()
        row.save(update_fields=["password_sealed", "removed"])
    return Status(204, None)


# --- sending a draft ----------------------------------------------------------------------------


class ChoiceOut(Schema):
    """A site this draft can go to, with no more than someone who writes needs to choose it."""

    id: UUID
    name: str
    address: str
    stopped: Literal["", "access", "refused", "unreadable"]


class PostOut(Schema):
    link: str
    # The post in WordPress's own editor.
    edit_link: str
    status: str
    slug: str


class PublicationOut(Schema):
    connection: UUID
    sending: bool
    # What a send under way is doing now.
    progress: str
    # Why the last one didn't work, and what couldn't go with one that did.
    error: str
    left_out: dict
    post: PostOut | None
    sent_at: datetime | None


class SendingOut(Schema):
    connections: list[ChoiceOut]
    publications: list[PublicationOut]


class SendIn(Schema):
    connection: UUID


def _publication(row: Publication) -> dict:
    last = PublishAttempt.objects.in_workspace(row.workspace).filter(publication=row).first()
    address = row.connection.address.rstrip("/")
    return {
        "connection": row.connection_id,
        "sending": row.sending,
        "progress": row.progress,
        "error": last.error if last else "",
        "left_out": last.left_out if last else {},
        "post": {
            "link": row.post_link or "",
            "edit_link": f"{address}/wp-admin/post.php?post={row.post_id}&action=edit",
            "status": row.post_status or "",
            "slug": row.post_slug or "",
        }
        if row.sent
        else None,
        "sent_at": row.sent_at,
    }


def _brief_or_404(workspace: Workspace, brief_id: UUID) -> None:
    if not Brief.objects.in_workspace(workspace).filter(id=brief_id).exists():
        raise HttpError(404, "Brief not found")


@router.get("/briefs/{brief_id}", response=SendingOut)
def sending_for(request: HttpRequest, brief_id: UUID):
    """Where this draft can be sent, and how each send stands. Read again while one is under way."""
    workspace = allowed(request, Action.CHANGE).workspace
    _brief_or_404(workspace, brief_id)
    rows = Publication.objects.in_workspace(workspace).filter(brief_id=brief_id)
    return {
        "connections": [
            {
                "id": row.id,
                "name": row.name,
                "address": row.address,
                "stopped": connect.stopped(row, workspace),
            }
            for row in _live(workspace).order_by("name", "id")
        ],
        "publications": [_publication(row) for row in rows.select_related("connection").order_by("created")],
    }


@router.post("/briefs/{brief_id}/send", response={202: PublicationOut})
def send_draft(request: HttpRequest, brief_id: UUID, payload: SendIn):
    """Start sending the draft as it is saved now. The worker does the rest."""
    allowed(request, Action.CHANGE)
    with transaction.atomic():
        workspace = held(request, Action.CHANGE)
        try:
            row = sending.start(workspace, request.user, brief_id, payload.connection)
        except sending.Busy as e:
            raise HttpError(409, str(e)) from e
        except Brief.DoesNotExist as e:
            raise HttpError(404, "Brief not found") from e
        except PublishConnection.DoesNotExist as e:
            raise HttpError(404, connect.PROBLEMS["gone"]) from e
        return Status(202, _publication(row))
