"""Looking for a post that is there already, before a draft makes a second one. See
docs/decisions/0127.

Two rules, in this order. The page the draft came from, if it is on this site. Then any post or page
with the slug the draft would ask for: WordPress keeps slugs apart within one type only, so a page
and a post can end up at one address.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from briefs.models import Brief

from . import posts, wordpress
from .models import Publication, PublishAttempt, PublishConnection
from .posts import Client, Post, Refusal

SOURCE, SLUG = "source", "slug"


@dataclass(frozen=True)
class Match:
    post: Post
    # Which rule found it: `SOURCE` or `SLUG`. Empty for one looked for by hand.
    by: str = ""
    # Whether the site's own user may change it.
    can_update: bool = True


@dataclass(frozen=True)
class Found:
    match: Match | None = None
    # The page the draft came from is on this site, and WordPress has no post at its address.
    missing: str = ""


def source_of(brief: Brief, saved: PublishConnection) -> str:
    """The address of the page this draft came from, if that is on this site."""
    address = brief.page.address if brief.page_id else brief.imported_from
    return address if address and on_site(address, saved) else ""


def on_site(address: str, saved: PublishConnection) -> bool:
    if not wordpress.same_site(address, saved.address):
        return False
    folder = _path(saved.address)
    return f"{_path(address)}/".startswith(f"{folder}/")


def look(client: Client, saved: PublishConnection, source: str, slug: str) -> Found:
    """What is there already for a draft that came from `source` and would ask for `slug`."""
    if source and (post := by_address(client, saved, source)):
        return Found(_match(client, saved, post, SOURCE))
    same = _in_every_type(client, saved, {"slug": slug}) if slug else []
    # One people can see matters most.
    post = min(same, key=lambda post: post.status != "publish", default=None)
    return Found(_match(client, saved, post, SLUG) if post else None, missing=source)


def by_address(client: Client, saved: PublishConnection, address: str) -> Post | None:
    """The post at this address. One with a plain address is known by its number."""
    asked = parse_qs(urlsplit(address).query)
    number = next((asked[name][0] for name in ("p", "page_id") if name in asked), "")
    if number:
        return next(iter(_numbered(client, saved, number)), None)
    path = _path(address)
    if path == _path(saved.address):
        # The home page: WordPress doesn't say here whether a page of its own is shown there.
        return None
    last = path.rsplit("/", 1)[-1]
    rows = _in_every_type(client, saved, {"slug": re.sub(r"\.\w{2,5}$", "", last)})
    rows += _numbered(client, saved, last)
    return next((row for row in rows if _same_address(row.link, address)), None)


def titled(client: Client, saved: PublishConnection, words: str) -> list[Post]:
    """Posts whose title holds these words, that the site's user may change."""
    query = {"search": words, "search_columns": "post_title", "orderby": "relevance"}
    query["per_page"] = posts.FOUND_MAX
    return [post for kind in saved.post_types for post in client.those(kind["rest_base"], query)]


def whole(client: Client, saved: PublishConnection, kind: str, post_id: int) -> Post | None:
    """The post with everything an update compares, or None if the site's user may not change it."""
    rest_base = next((k["rest_base"] for k in saved.post_types if k["type"] == kind), None)
    if rest_base is None:
        return None
    try:
        return client.read(rest_base, post_id)
    except Refusal as e:
        if e.code in posts.NOT_THEIRS:
            return None
        raise


def last_sent_by(row: Publication | None, saved: PublishConnection, post_id: int) -> str:
    """The keyword of another brief here that has sent to this post, the latest if there are more."""
    rows = Publication.objects.in_workspace(saved.workspace).filter(
        connection__rest_root=saved.rest_root, post_id=post_id, sent_at__isnull=False
    )
    if row is not None:
        rows = rows.exclude(id=row.id)
    return rows.order_by("-sent_at").values_list("brief__keyword", flat=True).first() or ""


def may_be_lost(row: Publication | None) -> bool:
    """Whether a send may have made a post nobody heard about. The worker looks for that itself."""
    if row is None:
        return False
    attempts = PublishAttempt.objects.in_workspace(row.workspace)
    return attempts.filter(publication=row, create_began__isnull=False).exists()


def _match(client: Client, saved: PublishConnection, post: Post, by: str) -> Match:
    full = whole(client, saved, post.type, post.id)
    return Match(full or post, by, can_update=full is not None)


def _numbered(client: Client, saved: PublishConnection, number: str) -> list[Post]:
    if not re.fullmatch(r"[0-9]{1,18}", number):
        return []
    return _in_every_type(client, saved, {"include": int(number)})


def _in_every_type(client: Client, saved: PublishConnection, query: dict) -> list[Post]:
    found: dict[int, Post] = {}
    for kind in saved.post_types:
        rows = client.those(kind["rest_base"], query)
        others = "edit_others_pages" if kind["type"] == "page" else "edit_others_posts"
        if others not in saved.capabilities:
            # WordPress leaves out what this user may not edit, which would read as "there is none".
            rows += client.those(kind["rest_base"], query, editable=False)
        for row in rows:
            found.setdefault(row.id, row)
    return list(found.values())


def _path(address: str) -> str:
    return unquote(urlsplit(address).path).rstrip("/")


def _same_address(one: str, other: str) -> bool:
    return bool(one) and wordpress.same_site(one, other) and _path(one) == _path(other)
