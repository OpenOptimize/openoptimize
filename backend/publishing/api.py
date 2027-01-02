"""Settings → Publishing: the websites drafts can be sent to. Owners and admins only. Then a
brief's WordPress section: where its draft goes, how it is filed, sending it, and what was sent.

No answer here holds a password, sealed or not. See docs/decisions/0068.
"""

from __future__ import annotations

import html
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Literal
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.utils import timezone
from ninja import Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.api import allowed, held
from accounts.models import Workspace
from briefs.models import Brief
from sites.models import Site

from . import choices, connect, existing, posts, times, wordpress
from . import send as sending
from .models import (
    ADDRESS_MAX,
    NAME_MAX,
    TERM_NAME_MAX,
    Publication,
    PublishAttempt,
    PublishConnection,
    SeoPlugin,
    default_settings,
)
from .posts import Refusal, TryAgain
from .requests import Refused, Unreachable

router = Router(auth=django_auth)

SETTINGS_PAGE = "/settings/integrations"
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
    who_publishes_live: Literal["members", "admins"]
    tokens_publish_live: bool
    description_as_excerpt: bool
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
    # The site has an approval screen, but WordPress won't send a password to this install's address.
    approval_needs_https: bool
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
    who_publishes_live: Literal["members", "admins"] | None = None
    tokens_publish_live: bool | None = None
    description_as_excerpt: bool | None = None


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
        "who_publishes_live": row.who_publishes_live,
        "tokens_publish_live": row.tokens_publish_live,
        "description_as_excerpt": row.description_as_excerpt,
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
    authorise_url = connect.authorise_url(request, found, state)
    return {
        "state": state,
        "address": found.address,
        "site_title": found.title,
        "authorise_url": authorise_url,
        "approval_needs_https": found.authorise is not None and authorise_url is None,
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
    one right away, whatever happened. So it checks who is asking itself: an error page would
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
        rules = ("who_publishes_live", "tokens_publish_live", "description_as_excerpt")
        for name in rules:
            if (value := getattr(payload, name)) is not None:
                setattr(row, name, value)
        row.save(update_fields=["name", "seo_plugin_override", *rules])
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


# --- a brief's WordPress section ------------------------------------------------------------------


class PostTypeOut(Schema):
    type: str
    name: str
    # What one of them is called. Empty for a site connected before 1.9.
    singular: str = ""
    taxonomies: list[str]
    # Whether the site's own user may publish one.
    can_publish: bool


class ChoiceOut(Schema):
    """A site this draft can go to, with no more than someone who writes needs to choose it."""

    id: UUID
    name: str
    address: str
    stopped: Literal["", "access", "refused", "unreadable"]
    post_types: list[PostTypeOut]
    can_add_categories: bool
    # Whether this person may schedule or publish there, or change what is live.
    can_go_live: bool
    # The site's own: a named zone or an offset. Every time here is by its clock.
    time_zone: str
    # What becomes of the SEO title and meta description there: kept and read back, sent
    # without the site confirming it, or not taken at all.
    seo: Literal["yes", "unconfirmed", "no"]
    description_as_excerpt: bool


class TermOut(Schema):
    id: int
    name: str


class FilingOut(Schema):
    """How the post is filed when it is sent."""

    post_type: str
    status: str
    # When to publish it, if it is scheduled: "2027-01-05T09:00" by the site's clock.
    date: str | None
    categories: list[TermOut]
    tags: list[TermOut]


class PostOut(Schema):
    link: str
    # The post in WordPress's own editor.
    edit_link: str
    status: str
    slug: str
    # When it goes live, if it is scheduled, by the site's clock.
    date: str | None
    # The one that was asked for, which WordPress may have changed.
    asked_slug: str
    # It was there before the draft, and the draft was pointed at it.
    linked: bool
    # Whether that can be undone: nothing has gone there from here.
    can_unlink: bool


class FoundOut(Schema):
    """A post that is on the site already."""

    id: int
    type: str
    title: str
    # Its address, and the version `overwrite` agrees to.
    link: str
    version: str
    status: str
    slug: str
    # Whether it is under another page, where the same slug is no clash.
    nested: bool = False
    # Which rule found it: the page the draft came from, one at that address but for its query, or the
    # slug it would ask for.
    by: Literal["source", "near", "slug"]
    can_update: bool
    # Whether WordPress would keep what an update replaces.
    keeps_versions: bool
    # The keyword of another brief here that last sent to it.
    other: str


class UnreadOut(Schema):
    """A post that was found and couldn't then be read."""

    title: str
    link: str


class AsksOut(Schema):
    """Why the last send stopped to ask. Nothing was written."""

    why: Literal["changed", "unsure", "trashed", "deleted", "live", "exists", "unchecked"]
    # Names the post as it was found. Sent back as `overwrite` to write over that version only.
    version: str = ""
    link: str = ""
    # Whether WordPress has old versions of it to go back to.
    keeps_versions: bool = False
    # The post that is there already, when that is the question.
    found: FoundOut | None = None
    # The post that was found and couldn't be read, when that is why it is `unchecked`.
    seen: UnreadOut | None = None


class PublicationOut(Schema):
    connection: UUID
    settings: FilingOut
    # Whether someone picked the status. If not, a post there already keeps its own.
    status_chosen: bool
    sending: bool
    # What a send under way is doing now.
    progress: str
    # Why the last one didn't work, and what couldn't go with one that did.
    error: str
    left_out: dict
    asks: AsksOut | None
    post: PostOut | None
    sent_at: datetime | None


class SeenOut(Schema):
    """All that someone who only reads is told: which site, how the post stands there, its link."""

    site: str
    status: str
    link: str


class SectionOut(Schema):
    can_send: bool
    # Where it goes unless another is picked.
    chosen: UUID | None = None
    connections: list[ChoiceOut] = []
    publications: list[PublicationOut] = []
    # For people who only read, in place of the two above.
    seen: list[SeenOut] = []


class TermIn(Schema):
    id: int = Field(gt=0, lt=2**63)
    # Postgres refuses a NUL in text.
    name: str = Field(min_length=1, max_length=TERM_NAME_MAX, pattern=r"^[^\x00]*$")


class SettingsIn(Schema):
    """Only what is given is changed."""

    connection: UUID
    post_type: str | None = Field(default=None, max_length=60)
    status: str | None = Field(default=None, max_length=20)
    date: str | None = Field(default=None, pattern=times.WALL_PATTERN)
    categories: list[TermIn] | None = Field(default=None, max_length=100)
    tags: list[TermIn] | None = Field(default=None, max_length=100)


class ShownIn(Schema):
    post_type: str = Field(max_length=60)
    status: str = Field(max_length=20)
    date: str | None = Field(default=None, pattern=times.WALL_PATTERN)
    categories: list[TermIn] = Field(max_length=100)
    tags: list[TermIn] = Field(max_length=100)


class SendIn(Schema):
    """The last three answer what a send stopped to ask."""

    connection: UUID
    # How the person was told it would be filed. If that has changed since, nothing is sent.
    shown: ShownIn | None = None
    # The draft they had on screen, for the same reason.
    revision: int | None = None
    overwrite: str = Field(default="", max_length=64)
    live: bool = False
    as_new: bool = False


class AddressOut(Schema):
    # Empty where it can't be told.
    address: str
    # Looked for only while the draft has no post there.
    found: FoundOut | None = None
    # The page the draft came from, if it is on this site and WordPress has no post for it.
    missing: str = ""
    # Nothing was found, but the site couldn't be looked through.
    unchecked: bool = False
    # Unless this is set: it was found, and couldn't then be read.
    seen: UnreadOut | None = None


class ListedPostOut(Schema):
    id: int
    type: str
    title: str
    link: str
    status: str


class ListedPostsOut(Schema):
    posts: list[ListedPostOut]


class LinkIn(Schema):
    type: str = Field(max_length=60)
    id: int = Field(gt=0, lt=2**63)


class TermsOut(Schema):
    terms: list[TermOut]


class NewTermIn(Schema):
    kind: Literal["categories", "tags"]
    name: str = Field(min_length=1, max_length=TERM_NAME_MAX)


class HistoryRow(Schema):
    status: str
    link: str
    # Null for people who only read: they see the status and link.
    id: UUID | None = None
    at: datetime | None = None
    by: str | None = None
    site: str | None = None
    action: Literal["create", "update"] | None = None
    sending: bool = False
    error: str = ""
    left_out: dict = {}
    # Why it stopped to ask, having written nothing.
    asked: str = ""


class HistoryOut(Schema):
    attempts: list[HistoryRow]


class SentOut(Schema):
    """Exactly what one attempt sent."""

    title: str
    slug: str
    status: str
    excerpt: str
    seo_title: str
    description: str
    social_title: str
    social_description: str
    social_image: bool
    categories: list[str]
    tags: list[str]
    featured: bool
    images: int
    content: str


def _publication(row: Publication) -> dict:
    attempts = PublishAttempt.objects.in_workspace(row.workspace).filter(publication=row)
    last = attempts.order_by("-created", "-id").first()
    address = row.connection.address.rstrip("/")
    post = None
    if row.sent:
        made = attempts.filter(post_id=row.post_id).order_by("-created", "-id").first()
        post = {
            "link": row.post_link or "",
            "edit_link": f"{address}/wp-admin/post.php?post={row.post_id}&action=edit",
            "status": (status := sending.stands(row)),
            # Not one to offer for a post that is no longer there.
            "slug": "" if status in ("trash", "deleted") else row.post_slug or "",
            "date": times.wall(row.post_date, row.connection.time_zone)
            if row.post_date and status == sending.SCHEDULED
            else None,
            "asked_slug": made.sent.get("slug", "") if made else "",
            "linked": row.linked,
            "can_unlink": sending.only_linked(row),
        }
    asks = row.asks or None
    if asks and (found := asks.get("found")):
        other = existing.last_sent_by(row, row.connection, found["id"])
        asks = asks | {"found": _found(found | {"other": other}, asks)}
    return {
        "connection": row.connection_id,
        "settings": default_settings() | row.settings,
        "status_chosen": sending.status_chosen(row.settings),
        "sending": row.sending,
        "progress": row.progress,
        "error": last.error if last else "",
        "left_out": last.left_out if last else {},
        "asks": asks,
        "post": post,
        "sent_at": row.sent_at,
    }


def _found(post: dict, more: dict) -> dict:
    return post | {name: more[name] for name in ("link", "version", "keeps_versions")}


def _place(request: HttpRequest, brief_id: UUID) -> tuple[access.Place, UUID | None, bool]:
    """Where the person is, the brief's site and whether they may send, for anyone who sees every
    brief. A guest is refused: the section names the client's site."""
    place = allowed(request, Action.SEE_ALL)
    brief = Brief.objects.in_workspace(place.workspace).filter(id=brief_id).only("id", "site_id").first()
    if brief is None:
        raise HttpError(404, "Brief not found")
    return place, brief.site_id, place.allows(Action.CHANGE)


@router.get("/briefs/{brief_id}", response=SectionOut)
def section(request: HttpRequest, brief_id: UUID):
    """Where this draft can be sent, and how each send stands. Read again while one is under way."""
    place, site_id, can_send = _place(request, brief_id)
    workspace = place.workspace
    rows = list(
        Publication.objects.in_workspace(workspace)
        .filter(brief_id=brief_id)
        .select_related("connection")
        .order_by("created", "id")
    )
    if not can_send:
        return {
            "can_send": False,
            "seen": [
                {"site": r.connection.name, "status": sending.stands(r), "link": r.post_link or ""}
                for r in rows
                if r.sent
            ],
        }
    live = list(_live(workspace).order_by("name", "id"))
    return {
        "can_send": True,
        "chosen": choices.chosen(live, rows, site_id),
        "connections": [
            {
                "id": row.id,
                "name": row.name,
                "address": row.address,
                "stopped": connect.stopped(row, workspace),
                "post_types": [
                    kind | {"can_publish": sending.can_publish(row, kind["type"])} for kind in row.post_types
                ],
                "can_add_categories": choices.can_add(row, "categories"),
                "can_go_live": sending.may_go_live(row, place.allows(Action.MANAGE)),
                "time_zone": row.time_zone,
                "seo": choices.seo_support(row),
                "description_as_excerpt": row.description_as_excerpt,
            }
            for row in live
        ],
        "publications": [_publication(row) for row in rows],
    }


@router.put("/briefs/{brief_id}/settings", response=PublicationOut)
def keep_settings(request: HttpRequest, brief_id: UUID, payload: SettingsIn):
    """Choose where the draft goes and how it is filed there. Nothing is sent."""
    allowed(request, Action.CHANGE)
    wanted = payload.dict(exclude_unset=True, exclude_none=True)
    connection_id = wanted.pop("connection")
    with transaction.atomic():
        workspace = held(request, Action.CHANGE)
        with said_plainly():
            manages = _manages(request, workspace)
            return _publication(choices.keep(workspace, brief_id, connection_id, wanted, manages=manages))


def _manages(request: HttpRequest, workspace: Workspace) -> bool:
    """Whether the person is an owner or admin. Their role is held."""
    return access.can(request.user.pk, Action.MANAGE, workspace)


@router.get("/briefs/{brief_id}/connections/{connection_id}/address", response=AddressOut)
def live_address(
    request: HttpRequest, brief_id: UUID, connection_id: UUID, slug: str = Query("", max_length=200)
):
    """Where the post will be once it is live, and any post that is there already which this draft may
    be meant for, asked of the site now."""
    workspace = allowed(request, Action.CHANGE).workspace
    with said_plainly():
        ahead = choices.ahead(workspace, brief_id, connection_id, slug.strip())
    match = ahead.found.match
    return {
        "address": ahead.address,
        "missing": ahead.found.missing,
        "unchecked": ahead.found.unchecked,
        "seen": ahead.found.seen and sending.as_seen(ahead.found.seen),
        "found": match
        and _found(sending.as_found(match) | {"other": ahead.other}, sending.as_asked(match.post)),
    }


@router.put("/briefs/{brief_id}/connections/{connection_id}/link", response=PublicationOut)
def link_post(request: HttpRequest, brief_id: UUID, connection_id: UUID, payload: LinkIn):
    """Have the draft update a post that is there already. Nothing is written in WordPress."""
    workspace = allowed(request, Action.CHANGE).workspace
    with said_plainly():
        post = choices.read_post(workspace, connection_id, payload.type, payload.id)
        with transaction.atomic():
            workspace = held(request, Action.CHANGE)
            return _publication(choices.link(workspace, brief_id, connection_id, post))


@router.delete("/briefs/{brief_id}/connections/{connection_id}/link", response=PublicationOut)
def unlink_post(request: HttpRequest, brief_id: UUID, connection_id: UUID):
    """Undo that, while nothing has been sent to it from here."""
    allowed(request, Action.CHANGE)
    with transaction.atomic():
        workspace = held(request, Action.CHANGE)
        with said_plainly():
            return _publication(choices.unlink(workspace, brief_id, connection_id))


@router.get("/connections/{connection_id}/posts", response=ListedPostsOut)
def list_posts(request: HttpRequest, connection_id: UUID, search: str = Query("", max_length=ADDRESS_MAX)):
    """The site's posts at an address or with these words in their titles, asked for now."""
    workspace = allowed(request, Action.CHANGE).workspace
    with said_plainly():
        found = choices.find_posts(workspace, connection_id, search.strip())
    return {
        "posts": [
            {"id": p.id, "type": p.type, "title": posts.title(p), "link": p.link, "status": p.status}
            for p in found
        ]
    }


@router.post("/briefs/{brief_id}/send", response={202: PublicationOut})
def send_draft(request: HttpRequest, brief_id: UUID, payload: SendIn):
    """Start sending the draft as it is saved now. The worker does the rest."""
    allowed(request, Action.CHANGE)
    with transaction.atomic():
        workspace = held(request, Action.CHANGE)
        with said_plainly():
            answers = payload.dict(exclude={"connection"})
            manages = _manages(request, workspace)
            row = sending.start(
                workspace, request.user, brief_id, payload.connection, manages=manages, **answers
            )
        return Status(202, _publication(row))


@contextmanager
def said_plainly() -> Iterator[None]:
    """What went wrong, as an answer for the person."""
    try:
        yield
    except sending.NotAllowed as e:
        raise HttpError(403, str(e)) from e
    except (sending.Busy, choices.Refused, Refusal) as e:
        raise HttpError(409, str(e)) from e
    except choices.Crowded as e:
        raise HttpError(429, str(e)) from e
    except TryAgain as e:
        raise HttpError(502, f"{e} Try again.") from e
    except Brief.DoesNotExist as e:
        raise HttpError(404, "Brief not found") from e
    except PublishConnection.DoesNotExist as e:
        raise HttpError(404, connect.PROBLEMS["gone"]) from e


@router.get("/connections/{connection_id}/terms", response=TermsOut)
def list_terms(
    request: HttpRequest,
    connection_id: UUID,
    kind: Literal["categories", "tags"] = "categories",
    search: str = Query("", max_length=TERM_NAME_MAX),
):
    """The site's own categories or tags, asked for now."""
    workspace = allowed(request, Action.CHANGE).workspace
    with said_plainly():
        return {"terms": choices.terms(workspace, connection_id, kind, search.strip())}


@router.post("/connections/{connection_id}/terms", response={201: TermOut})
def add_term(request: HttpRequest, connection_id: UUID, payload: NewTermIn):
    """Make a category or tag in WordPress right away."""
    workspace = allowed(request, Action.CHANGE).workspace
    name = payload.name.strip()
    if not name:
        raise HttpError(400, "Give it a name.")
    with said_plainly():
        return Status(201, choices.add_term(workspace, connection_id, payload.kind, name))


HISTORY = 50


@router.get("/briefs/{brief_id}/history", response=HistoryOut)
def history(request: HttpRequest, brief_id: UUID):
    """Every send of this brief, newest first."""
    place, _, can_send = _place(request, brief_id)
    workspace = place.workspace
    rows = (
        PublishAttempt.objects.in_workspace(workspace)
        .filter(publication__brief_id=brief_id)
        .select_related("connection", "user")
        .defer("sent")
        .order_by("-created", "-id")
    )
    if not can_send:
        seen = rows.filter(post_id__isnull=False)[:HISTORY]
        return {"attempts": [{"status": r.post_status, "link": r.post_link} for r in seen]}
    return {
        "attempts": [
            {
                "id": r.id,
                "at": r.created,
                "by": (r.user.name or r.user.email) if r.user else "",
                "site": r.connection.name,
                "action": r.action,
                "status": r.post_status or r.status,
                "link": r.post_link,
                "sending": r.finished is None,
                "error": r.error,
                "left_out": r.left_out,
                "asked": r.asked,
            }
            for r in rows[:HISTORY]
        ]
    }


@router.get("/briefs/{brief_id}/history/{attempt_id}", response=SentOut)
def what_was_sent(request: HttpRequest, brief_id: UUID, attempt_id: UUID):
    workspace = allowed(request, Action.CHANGE).workspace
    rows = PublishAttempt.objects.in_workspace(workspace).filter(publication__brief_id=brief_id)
    row = rows.filter(id=attempt_id).first()
    if row is None:
        raise HttpError(404, "That publishing attempt no longer exists. Reload the page.")
    if not row.sent:
        raise HttpError(409, "Nothing was sent: it stopped before then.")
    sent = row.sent
    names = sent.get("term_names", {})
    return {
        **{name: sent[name] for name in ("slug", "status", "excerpt", "content")},
        "title": html.unescape(sent["title"]),
        "seo_title": sent["seo"]["title"],
        "description": sent["seo"]["description"],
        # One sent before 1.9 has none.
        "social_title": sent["seo"].get("social_title", ""),
        "social_description": sent["seo"].get("social_description", ""),
        "social_image": bool(sent["seo"].get("social_image")),
        "categories": names.get("categories", []),
        "tags": names.get("tags", []),
        "featured": bool(sent["featured_media"]),
        "images": len(sent["media"]),
    }
