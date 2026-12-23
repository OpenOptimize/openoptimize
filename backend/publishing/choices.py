"""What a brief's WordPress section holds: where it goes, how it is filed, and the lists of
categories and tags to choose from. See docs/decisions/0068."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from django.utils import timezone

from accounts.models import Workspace
from briefs.models import Brief

from . import connect, send
from .models import Publication, PublishConnection, SeoPlugin, default_settings
from .posts import Client, Refusal, SignedOut
from .requests import SignIn

STATUSES = ("draft", "pending")
TAXONOMIES = {"categories": "category", "tags": "post_tag"}
# While someone waits at the screen.
LIST_SECONDS = 10
# Each of these holds one of the web server's few threads for as long as the site takes, so a
# slow one must not be able to take them all.
_ASKING = threading.BoundedSemaphore(2)


class Refused(Exception):
    """It can't be kept or done. The message is for the person."""


class Crowded(Exception):
    """Too many are waiting on a site at once."""


@contextmanager
def _in_turn() -> Iterator[None]:
    if not _ASKING.acquire(blocking=False):
        raise Crowded("Other people are waiting for a site to answer. Try again in a moment.")
    try:
        yield
    finally:
        _ASKING.release()


def seo_support(saved: PublishConnection) -> str:
    """What becomes of the SEO title and meta description on this site."""
    plugin = saved.seo_plugin_used
    if plugin in (SeoPlugin.NONE, SeoPlugin.SEO_FRAMEWORK):
        return "no"
    return "unconfirmed" if plugin == SeoPlugin.RANK_MATH else "yes"


def chosen(connections: list[PublishConnection], rows: list[Publication], site_id) -> UUID | None:
    """The connection the section opens on: the one last chosen, or else one of the brief's
    own site, or else the first."""
    live = {c.id for c in connections}
    picked = [row for row in rows if row.connection_id in live]
    if picked:
        return max(picked, key=lambda row: row.chosen).connection_id
    own = [c.id for c in connections if site_id is not None and c.site_id == site_id]
    return next(iter(own or [c.id for c in connections]), None)


def keep(workspace: Workspace, brief_id: UUID, connection_id: UUID, wanted: dict) -> Publication:
    """Choose a connection for a brief and how it is filed there. Call it in a transaction with
    the person's role held. `wanted` holds only what changes."""
    saved = (
        PublishConnection.objects.in_workspace(workspace)
        .select_for_update()
        .get(id=connection_id, removed__isnull=True)
    )
    brief = Brief.objects.in_workspace(workspace).select_for_update().get(id=brief_id)
    rows = Publication.objects.in_workspace(workspace)
    found = rows.select_for_update().filter(brief=brief, connection=saved).first()
    if found is None:
        found = Publication.objects.create(workspace=workspace, brief=brief, connection=saved)
    if found.sending and wanted:
        raise Refused("It is being sent now. Change this once that is done.")
    now = default_settings() | found.settings
    kind = wanted.get("post_type", now["post_type"])
    if "post_type" in wanted and kind not in {k["type"] for k in saved.post_types}:
        raise Refused("That post type isn't on the site. Choose another.")
    if found.sent and kind != now["post_type"]:
        raise Refused("It has already been sent as another type. Change its type in WordPress.")
    if wanted.get("status", STATUSES[0]) not in STATUSES:
        raise Refused("Drafts can only be sent as a draft or for review for now.")
    found.settings, found.chosen = now | wanted, timezone.now()
    found.save(update_fields=["settings", "chosen"])
    return found


# --- the site's own lists -------------------------------------------------------------------------


def _client(workspace: Workspace, connection_id: UUID) -> tuple[PublishConnection, Client]:
    saved = (
        PublishConnection.objects.in_workspace(workspace)
        .filter(id=connection_id, removed__isnull=True)
        .first()
    )
    if saved is None:
        raise PublishConnection.DoesNotExist
    if why := connect.stopped(saved, workspace):
        raise Refused(send.STOPPED[why])
    password = saved.password
    if password is None:
        raise Refused(send.STOPPED["unreadable"])
    return saved, Client(saved.rest_root, SignIn(saved.login, password), seconds=LIST_SECONDS)


def can_add(saved: PublishConnection, kind: str) -> bool:
    """Whether its user may make a new one. Whoever may write a post may add a tag."""
    return kind == "tags" or "manage_categories" in saved.capabilities


def terms(workspace: Workspace, connection_id: UUID, kind: str, search: str) -> list[dict]:
    """The site's categories or tags whose names hold `search`: the first hundred by name."""
    saved, client = _client(workspace, connection_id)
    began = timezone.now()
    try:
        with _in_turn():
            return client.terms(kind, search)
    except SignedOut:
        connect.mark_refused(workspace, saved.id, began)
        raise


def add_term(workspace: Workspace, connection_id: UUID, kind: str, name: str) -> dict:
    """Make one in WordPress, or find the one there with that name."""
    saved, client = _client(workspace, connection_id)
    if not can_add(saved, kind):
        raise Refusal("The WordPress user can't add categories: it needs the “manage_categories” permission.")
    began = timezone.now()
    try:
        with _in_turn():
            return client.add_term(kind, name)
    except SignedOut:
        connect.mark_refused(workspace, saved.id, began)
        raise
