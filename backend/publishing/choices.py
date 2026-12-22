"""What a brief's WordPress section holds: where it goes, how it is filed, and the lists of
categories and tags to choose from. See docs/decisions/0068."""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import unquote
from uuid import UUID

from django.utils import timezone

from accounts.models import Workspace
from briefs import properties
from briefs.models import Brief

from . import connect, send, times
from .models import Publication, PublishConnection, SeoPlugin, default_settings
from .posts import Client, Pattern, Refusal, SignedOut
from .requests import SignIn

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


def keep(
    workspace: Workspace,
    brief_id: UUID,
    connection_id: UUID,
    wanted: dict,
    *,
    manages: bool,
    by_token: bool = False,
) -> Publication:
    """Choose a connection for a brief and how it is filed there. Call it in a transaction with
    the person's role held. `wanted` holds only what changes. `manages` is whether they are an
    owner or admin, `by_token` whether this came with an access token."""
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
    status = wanted.get("status", now["status"])
    if status not in send.STATUSES:
        raise Refused("That isn't a status a post can have.")
    if status in send.GOES_LIVE and wanted.keys() & {"status", "date", "post_type"}:
        send.check_live(saved, manages, kind, by_token=by_token)
    if wanted.get("date"):
        try:
            times.moment(wanted["date"], saved.time_zone)
        except times.NoSuchTime as e:
            raise Refused(str(e)) from e
    found.settings, found.chosen = now | wanted, timezone.now()
    found.save(update_fields=["settings", "chosen"])
    return found


def address(workspace: Workspace, brief_id: UUID, connection_id: UUID, slug: str) -> str:
    """Where the post will be once it is live, or "" where that can't be told: a site with plain
    addresses, or nothing on it yet to read the pattern from. `slug` is the draft's as it is on
    screen."""
    saved, client = _client(workspace, connection_id)
    row = Publication.objects.in_workspace(workspace).filter(brief_id=brief_id, connection=saved).first()
    brief = Brief.objects.in_workspace(workspace).get(id=brief_id)
    now = default_settings() | (row.settings if row else {})
    current = send.stands(row) if row is not None and row.sent else ""
    there = current not in ("", "trash", "deleted")
    kind = next((k for k in saved.post_types if k["type"] == now["post_type"]), None)
    if kind is None:
        return ""
    author = None if "edit_others_posts" in saved.capabilities else saved.remote_user_id
    began = timezone.now()
    try:
        with _in_turn():
            found = client.address(kind["rest_base"], row.post_id if there else None, author)
    except SignedOut:
        connect.mark_refused(workspace, saved.id, began)
        raise
    slug = slug or properties.slug_of(brief.keyword)
    if there and slug == send.last_asked(row):
        # It won't be asked for again, so it keeps the one WordPress gave it.
        slug = row.post_slug or slug
    if found is None or not slug or found.template.count("%postname%") != 1:
        return ""
    ends = send.becomes(now["status"], current) if there else now["status"]
    if ends == send.SCHEDULED and now["status"] == send.SCHEDULED and now["date"]:
        day = now["date"]
    elif there and (ends == current or found.dated) and not (ends == send.LIVE and _to_come(found, began)):
        day = found.date
    else:
        day = times.wall(began, saved.time_zone)
    home = saved.address.rstrip("/")
    inside = found.template.startswith(f"{home}/")
    path = _undated(found.template.removeprefix(home) if inside else found.template, found.date)
    # What is left is fixed text, or something of the post it was read from.
    rest = [part for part in unquote(path).lower().split("/") if part not in ("", DAY, "%postname%")]
    if there:
        chosen = sorted(term["id"] for term in now["categories"])
        moved = chosen != sorted(found.categories) if chosen else "categories" in row.filled
        known = not (moved and _holds(rest, found.terms))
        # Its hour or minute can be in there too.
        known = known and (day == found.date or not _numbered(rest, but=str(found.id)))
    else:
        known = not (
            found.parent or _holds(rest, found.terms) or _holds(rest, found.author) or _numbered(rest)
        )
    if not known:
        return ""
    parts = day[:10].split("-")[: _parts(found.template, found.date)]
    path = path.replace(DAY, "/".join(parts)).replace("%postname%", slug)
    return (home if inside else "") + path


DAY = "%day%"


def _to_come(found: Pattern, now: datetime) -> bool:
    """Published, a post with a date to come is given the time now instead."""
    return found.moment is not None and found.moment > now


def _parts(path: str, day: str) -> int:
    """How much of this day is in the path: 3 for its year, month and day, down to none."""
    was = day[:10].split("-")
    return next((n for n in (3, 2, 1) if len(was) == 3 and f"/{'/'.join(was[:n])}/" in path), 0)


def _undated(path: str, day: str) -> str:
    parts = _parts(path, day)
    return path.replace(f"/{'/'.join(day[:10].split('-')[:parts])}/", f"/{DAY}/", 1) if parts else path


def _holds(rest: list[str], slugs: list[str] | None) -> bool:
    """Whether the path may hold one of these. Not being told them is a maybe."""
    if not rest or slugs is None:
        return bool(rest)
    return any(f"-{slug}-" in f"-{part}-" for part in rest for slug in slugs)


def _numbered(rest: list[str], but: str = "") -> bool:
    return any(number != but for part in rest for number in re.findall(r"\d+", part))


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
