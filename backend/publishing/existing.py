"""Looking for a post that is there already, before a draft makes a second one. See
docs/decisions/0127.

Two rules, in this order. The page the draft came from, if it is on this site. Then any post or page
with the slug the draft would ask for: WordPress keeps slugs apart within one type only, so a page
and a post can end up at one address.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, unquote, urlsplit

from briefs.models import Brief

from . import posts, wordpress
from .models import Publication, PublishAttempt, PublishConnection
from .posts import Client, Post, Refusal, SignedOut, TryAgain

SOURCE, SLUG = "source", "slug"
# How long one look may take in all, however many types the site has. The Send window's is shorter.
LOOK_SECONDS = 30

# Added to addresses to tell where a visitor came from. They say nothing of which page it is.
_TRACKING = re.compile(
    r"utm_\w+|hsa_\w+|_hs\w+|mc_[ce]id|_ga|_gl|gclid|gclsrc|gbraid|wbraid|dclid|fbclid|msclkid|yclid"
    r"|ttclid|twclid|igshid|srsltid",
    re.IGNORECASE,
)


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
    # Nothing was found, but not everywhere could be looked in. `again` is whether that may pass.
    unchecked: bool = False
    again: bool = False


def came_from(brief: Brief) -> str:
    """The address of the page this draft came from, on any site."""
    return (brief.page.address if brief.page_id else brief.imported_from) or ""


def on_site(address: str, saved: PublishConnection) -> bool:
    """Whether an address is on this site. WordPress can be in a folder of its own, with the pages
    outside it."""

    def under(home: str) -> bool:
        return wordpress.same_site(address, home) and f"{_path(address)}/".startswith(f"{_path(home)}/")

    return any(under(home) for home in _homes(saved))


# --- where to look ----------------------------------------------------------------------------------


@dataclass
class _Look:
    """One look through the site, and what went wrong on the way."""

    client: Client
    saved: PublishConnection
    # Called before each type, as a site can have many.
    alive: Callable[[], None] = lambda: None
    failed: bool = False
    again: bool = False
    # What a connection made before 1.9 doesn't know, and the site wouldn't say.
    unknown: set[str] = field(default_factory=set)

    def went_wrong(self, error: Exception) -> None:
        if isinstance(error, SignedOut):
            raise error
        self.failed = True
        self.again = self.again or isinstance(error, TryAgain)

    def learn(self) -> None:
        """Ask for what a connection made before 1.9 doesn't have, once."""
        rows = PublishConnection.objects.in_workspace(self.saved.workspace).filter(id=self.saved.id)
        for name, ask, empty in (("home", self.client.home, ""), ("searched", self.client.types, [])):
            if getattr(self.saved, name):
                continue
            try:
                value = ask()
            except (Refusal, TryAgain) as e:
                if isinstance(e, SignedOut):
                    raise
                value = empty
            if not value:
                self.unknown.add(name)
                continue
            setattr(self.saved, name, value)
            # Not over what reconnecting it may have saved meanwhile.
            rows.filter(**{name: empty}).update(**{name: value})

    def kinds(self, first: str) -> list[dict]:
        """Every type to look in, the likeliest first. `edits` is whether its user may write there."""
        mine = {k["type"]: f"wp/v2/{k['rest_base']}" for k in self.saved.post_types}
        always = {k["type"]: f"wp/v2/{k['rest_base']}" for k in wordpress.POST_TYPES}
        paths = always | {k["type"]: k["path"] for k in self.saved.searched} | mine
        order = [first, "page", "post"]
        names = sorted(paths, key=lambda name: order.index(name) if name in order else len(order))
        return [{"type": name, "path": paths[name], "edits": name in mine} for name in names]

    def rows(self, kind: dict, query: dict) -> list[Post]:
        """The posts of one type that a query picks. One that can't be asked hides none of the rest."""
        self.alive()
        found: dict[int, Post] = {}
        others = "edit_others_pages" if kind["type"] == "page" else "edit_others_posts"
        mine = self._ask(kind, query, editable=True) if kind["edits"] else None
        if mine is None or others not in self.saved.capabilities:
            # WordPress leaves out what this user may not edit, which would read as "there is none".
            public = self._ask(kind, query, editable=False)
            if public is None:
                self.failed = True
            mine = [*(mine or []), *(public or [])]
        for row in mine:
            found.setdefault(row.id, row)
        return list(found.values())

    def _ask(self, kind: dict, query: dict, *, editable: bool) -> list[Post] | None:
        try:
            return self.client.those(kind["path"], query, editable=editable)
        except (Refusal, TryAgain) as e:
            self.went_wrong(e)
            return []


def look(
    client: Client,
    saved: PublishConnection,
    source: str,
    slug: str,
    *,
    first: str = "post",
    seconds: float = LOOK_SECONDS,
    alive: Callable[[], None] = lambda: None,
) -> Found:
    """What is there already for a draft that came from `source` and would ask for `slug`. `first` is
    the type it would be sent as. What can't be asked is said, never taken for "there is none"."""
    this = _Look(client.within(seconds), saved, alive)
    this.learn()
    if source and not on_site(source, saved):
        # Not knowing where the site starts is no reason to say the page isn't on it.
        near = "home" in this.unknown and wordpress.same_site(source, saved.address)
        source = source if near else ""
    kinds = this.kinds(first)
    post, same = _through(this, kinds, source, slug)
    by = SOURCE
    if post is None:
        # One people can see matters most.
        post, by = min(same, key=lambda one: one.status != "publish", default=None), SLUG
    match = None
    if post is not None:
        try:
            match = _match(this.client, saved, post, by)
        except (Refusal, TryAgain) as e:
            this.went_wrong(e)
    # A type nobody told us of could hold it.
    partly = this.failed or bool(source and this.unknown)
    if match is not None:
        return Found(match, missing=source if by == SLUG and not partly else "")
    return Found(missing="" if partly else source, unchecked=partly, again=this.again)


def _through(this: _Look, kinds: list[dict], source: str, slug: str) -> tuple[Post | None, list[Post]]:
    """The post at `source`, or else those with this slug. Both are asked for at once, and nothing
    more is asked once the first is found."""
    number, last = _number(source, this.saved), _last(source, this.saved)
    if number and (post := _numbered(this, kinds, source, number)):
        return post, []
    same = []
    wanted = ",".join(dict.fromkeys(name for name in (last, slug) if name))
    for kind in kinds if wanted else []:
        for row in this.rows(kind, {"slug": wanted}):
            if last and _same_address(row.link, source):
                return row, []
            if slug and (last == slug or row.slug != last):
                same.append(row)
    if last.isdigit():
        # Some sites have the number alone in the address.
        return _numbered(this, kinds, source, last), same
    return None, same


def by_address(
    client: Client, saved: PublishConnection, address: str, seconds: float = LOOK_SECONDS
) -> Post | None:
    """The post at an address someone gave. Raises `TryAgain` if that can't be told."""
    this = _Look(client.within(seconds), saved)
    this.learn()
    if not on_site(address, saved):
        raise NotHere
    post, _ = _through(this, this.kinds("post"), address, "")
    if post is None and (this.failed or this.unknown):
        raise TryAgain("OpenOptimize couldn't look through the whole site.")
    return post


class NotHere(Exception):
    """The address isn't on this site."""


def titled(client: Client, saved: PublishConnection, words: str) -> list[Post]:
    """Posts whose title holds these words, that the site's user may change."""
    query = {"search": words, "search_columns": "post_title", "orderby": "relevance"}
    query["per_page"] = posts.FOUND_MAX
    return [
        post for kind in saved.post_types for post in client.those(f"wp/v2/{kind['rest_base']}", query) or []
    ]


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


def _numbered(this: _Look, kinds: list[dict], source: str, number: str) -> Post | None:
    """The post with this number, if it is the one at `source`."""
    if not re.fullmatch(r"[0-9]{1,18}", number):
        return None
    plain = _number(source, this.saved) == number
    for kind in kinds:
        for row in this.rows(kind, {"include": int(number)}):
            if plain or _same_address(row.link, source):
                return row
    return None


def _homes(saved: PublishConnection) -> list[str]:
    return [address for address in (saved.home, saved.address) if address]


def _is_home(address: str, saved: PublishConnection) -> bool:
    return any(wordpress.same_site(address, h) and _path(address) == _path(h) for h in _homes(saved))


def _number(address: str, saved: PublishConnection) -> str:
    """The post's number in a plain address, `/?p=12`. Anywhere but on the home page, or with anything
    else asked for, it can mean something else."""
    asked = _asked(address)
    asked.pop("post_type", None)
    alone = len(asked) == 1 and _is_home(address, saved)
    return next((asked[name] for name in ("p", "page_id") if name in asked), "") if alone else ""


def _last(address: str, saved: PublishConnection) -> str:
    """The last part of an address, which is its post's slug. None for the home page: WordPress
    doesn't say here whether a page of its own is shown there."""
    if not address or _is_home(address, saved):
        return ""
    last = re.sub(r"\.\w{2,5}$", "", _path(address).rsplit("/", 1)[-1])
    return "" if "," in last else last


def _path(address: str) -> str:
    return unquote(urlsplit(address).path).rstrip("/")


def _asked(address: str) -> dict[str, str]:
    """What an address asks for after its `?`, without what only tracks visitors."""
    pairs = parse_qsl(urlsplit(address).query, keep_blank_values=True)
    return {name: value for name, value in pairs if not _TRACKING.fullmatch(name)}


def _same_address(one: str, other: str) -> bool:
    """Whether two addresses are one page. Another query can be another page: `?lang=fr`."""
    return (
        bool(one)
        and wordpress.same_site(one, other)
        and _path(one) == _path(other)
        and _asked(one) == _asked(other)
    )
