"""What OpenOptimize asks WordPress when a draft is sent: images, a post, and its SEO fields.

Everything here follows the findings of docs/decisions/0055. Each request is made once: what to
do about one that failed is `publishing.send`'s to decide, from the kind of error raised.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import unquote

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from briefs.models import SLUG_MAX

from . import requests, wordpress
from .models import ADDRESS_MAX, TERM_NAME_MAX, SeoPlugin
from .requests import Answer, SignIn

# An image can take a slow site a while to store and resize.
UPLOAD_SECONDS = 120
# Making a post runs whatever plugins the site has. Better to wait than to have to go looking.
CREATE_SECONDS = 60
POST_FIELDS = (
    "id,link,status,type,slug,generated_slug,permalink_template,date_gmt,modified_gmt,title.raw,author,"
    "meta,aioseo_meta_data,_links"
)
# And what is compared to tell whether someone has changed it.
WHOLE_FIELDS = f"{POST_FIELDS},content.raw,excerpt.raw,categories,tags,featured_media,parent"
# Enough to say which post it is.
NAMING_FIELDS = "id,link,status,type,slug,date_gmt,modified_gmt,title,parent"
# How many posts a search by title lists of each type.
FOUND_MAX = 10
# What WordPress says when its user may not edit a post, or any of its type.
NOT_THEIRS = frozenset({"rest_forbidden_context", "rest_cannot_edit"})
TITLE_MAX = 300
# How much of WordPress's own message is looked at, tags and all.
SAID_MAX = 4000
# What WordPress says when it refuses a post before making anything. After any other refusal one
# may be there: it stores the post first and its terms and fields after, and a firewall can
# block the answer alone.
MADE_NOTHING = frozenset(
    {
        "rest_cannot_create",
        "rest_cannot_edit_others",
        "rest_cannot_publish",
        "rest_cannot_assign_term",
        "rest_invalid_param",
        "rest_missing_callback_param",
        "rest_no_route",
        "rest_not_logged_in",
    }
)
# How many of the user's newest posts are looked through for one whose answer was lost.
LOOK_BACK = 100

BUSY = "WordPress was busy or had a problem of its own."
SILENT = "WordPress didn't answer in time."
SIGNED_OUT = "WordPress no longer accepts the password it was connected with. Reconnect it, then try again."

# The WordPress permission each thing needs, for saying which is missing.
NEEDS = {
    "image": "upload_files",
    "posts": "edit_posts",
    "pages": "edit_pages",
}


class Refusal(Exception):
    """WordPress said no, and would again. The message is for the person. `code` is WordPress's
    own for it, if it gave one."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class SignedOut(Refusal):
    """The password is no longer accepted."""


class TryAgain(Exception):
    """No answer, or not a useful one. It may work soon, and may have worked already."""


@dataclass(frozen=True)
class Media:
    id: int
    url: str


@dataclass(frozen=True)
class Post:
    id: int
    link: str
    status: str
    type: str
    slug: str
    modified: datetime | None
    # As answered, for reading SEO fields back.
    data: dict = field(repr=False)
    code: int = 200
    # Its newest old version, and how many WordPress keeps. None if it doesn't say.
    revision: int | None = None
    revisions: int | None = None
    # When it is dated, which for a scheduled one is when it goes live.
    date: datetime | None = None


@dataclass
class Pattern:
    """A post's address with `%postname%` where the slug goes, and what else of that post it may
    hold: WordPress has filled in everything but the slug."""

    template: str
    id: int
    # By the site's clock, "2027-01-05T09:00:00", and as a moment.
    date: str
    moment: datetime | None
    # Whether someone chose that date. A draft's otherwise moves until it is published.
    dated: bool
    parent: bool
    categories: list[int]
    # The slugs of its terms, and of its author. None if they weren't told.
    terms: list[str] | None
    author: list[str] | None


def _pattern(row: dict) -> Pattern | None:
    template = _web_address(row.get("permalink_template")).replace("%pagename%", "%postname%")
    if not template or not _is_id(row):
        return None

    def text(name: str) -> str:
        return row[name] if isinstance(row.get(name), str) else ""

    def slugs(name: str) -> list[str] | None:
        found = row.get("_embedded")
        lists = found.get(name) if isinstance(found, dict) else None
        if not isinstance(lists, list):
            return None
        # Terms come as a list for each taxonomy.
        rows = [one for each in lists for one in (each if isinstance(each, list) else [each])]
        if not all(isinstance(one, dict) and isinstance(one.get("slug"), str) for one in rows):
            return None
        return [unquote(one["slug"]).lower() for one in rows if one["slug"]]

    moment, date = _moment(row.get("date_gmt")), text("date")
    was, saved = _moment(date), _moment(text("modified"))
    categories = row.get("categories")
    return Pattern(
        template=template,
        id=row["id"],
        date=date,
        moment=moment,
        # WordPress gives a draft nobody has dated the time it was last saved.
        dated=was is not None and saved is not None and abs((saved - was).total_seconds()) > 2,
        parent=bool(row.get("parent")),
        categories=[n for n in categories if isinstance(n, int)] if isinstance(categories, list) else [],
        terms=slugs("wp:term"),
        author=slugs("author"),
    )


def address_when_live(post: Post) -> str:
    """Where a scheduled post will be. Until then WordPress links to it by number. Empty if it doesn't
    say."""
    template = _web_address(post.data.get("permalink_template"))
    slug = post.data.get("generated_slug") or post.slug
    if not template or not isinstance(slug, str) or not slug:
        return ""
    return _web_address(template.replace("%pagename%", slug).replace("%postname%", slug))


def _words(value: Any) -> str:
    """Text as it reads, however it was escaped on the way."""
    text = html.unescape(value).replace("\x00", "") if isinstance(value, str) else ""
    return " ".join(text.split())


def _moment(value: Any) -> datetime | None:
    try:
        found = parse_datetime(value) if isinstance(value, str) else None
    except ValueError:
        return None
    if found is None or found.year < 1000:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def _web_address(value: Any) -> str:
    """An address safe to show as a link, or nothing."""
    ok = isinstance(value, str) and len(value) <= ADDRESS_MAX and re.match(r"https?://[^\s\"'<>]+$", value)
    return value if ok else ""


class Client:
    """One site, signed in to. It never follows a redirect: the password would go with it."""

    def __init__(self, root: str, sign_in: SignIn, seconds: float = requests.TIMEOUT_SECONDS) -> None:
        self.root, self._sign_in, self._seconds = root, sign_in, seconds
        # The site's own clock when it last answered. Posts are dated by it.
        self.clock: datetime | None = None
        self._limit: wordpress.Clock | None = None

    def within(self, seconds: float) -> Client:
        """The same site, asked several things that share this much time."""
        hurried = Client(self.root, self._sign_in, self._seconds)
        hurried._limit = wordpress.Clock(seconds)
        return hurried

    # --- asking --------------------------------------------------------------------------

    def _ask(self, method: str, path: str, *, query: dict | None = None, **options: Any) -> Answer:
        url = wordpress.endpoint(self.root, path, **(query or {}))
        options.setdefault("timeout", self._seconds)
        try:
            if self._limit is not None:
                options["timeout"] = min(options["timeout"], self._limit.left)
            answer = requests.send(method, url, sign_in=self._sign_in, **options)
        except requests.Refused as e:
            raise Refusal(str(e)) from e
        except requests.Unreachable as e:
            raise TryAgain(SILENT) from e
        try:
            self.clock = parsedate_to_datetime(answer.headers.get("date", "")).astimezone(UTC)
        except (ValueError, TypeError, OverflowError):
            self.clock = None
        return answer

    def _said(self, data: Any) -> str:
        """WordPress's own reason, as plain words, without anything it was sent in confidence."""
        said = data.get("message") if isinstance(data, dict) else None
        # Cut first, and tags can't nest: a hostile site must not be able to make this slow.
        text = _words(re.sub(r"<[^<>]*>", " ", said[:SAID_MAX])) if isinstance(said, str) else ""
        for secret in (self._sign_in.header().removeprefix("Basic "), self._sign_in.password):
            text = text.replace(secret, "…")
        return text[:200]

    def _checked(self, answer: Answer, what: str, needs: str) -> Any:
        """The answer's JSON, or the right error. `what` names what was being sent."""
        data = answer.json()
        code = data.get("code") if isinstance(data, dict) else None
        status = answer.status
        if answer.redirect is not None:
            raise Refusal(wordpress.PROBLEMS["moved"])
        if 200 <= status < 300:
            if data is None:
                raise TryAgain("WordPress sent an answer OpenOptimize couldn't read.")
            return data
        if status == 401:
            raise SignedOut(SIGNED_OUT, str(code or ""))
        if status == 403:
            if data is None:
                raise Refusal(
                    f"The site blocked {what}. A security plugin or the web host usually does this."
                )
            if str(code) == "rest_cannot_update":
                raise Refusal(f"WordPress wouldn't take {what}: {self._said(data)}", str(code))
            raise Refusal(
                f"The WordPress user can't send {what}: it needs the “{needs}” permission. "
                "Reconnect with an Editor, or change the user's role in WordPress.",
                str(code),
            )
        if status == 413:
            raise Refusal(
                f"The site says {what} is too big. Use a smaller file, or ask its web host to allow more."
            )
        # WordPress answers 500 to a file of a type it won't take: trying again won't help.
        if status == 429 or status >= 500 and not str(code).startswith("rest_upload"):
            raise TryAgain(BUSY)
        said = self._said(data)
        raise Refusal(f"WordPress wouldn't take {what}" + (f": {said}" if said else "."), str(code or ""))

    # --- before sending ------------------------------------------------------------------

    def check(self) -> None:
        """Whether the password still works, asked before anything is sent. Sets `clock`."""
        answer = self._ask("GET", "wp/v2/users/me", query={"_fields": "id"})
        self._checked(answer, "anything", "edit_posts")

    def missing_terms(self, rest_base: str, wanted: list[dict]) -> list[str]:
        """The names of the wanted terms WordPress no longer has. It drops those without a word."""
        found: set[int] = set()
        for start in range(0, len(wanted), 100):
            ids = ",".join(str(term["id"]) for term in wanted[start : start + 100])
            query = {"include": ids, "per_page": 100, "_fields": "id"}
            rows = self._checked(
                self._ask("GET", f"wp/v2/{rest_base}", query=query), "categories", "edit_posts"
            )
            found |= {row["id"] for row in _rows(rows)}
        return [term["name"] for term in wanted if term["id"] not in found]

    def terms(self, rest_base: str, search: str) -> list[dict]:
        """Up to a hundred categories or tags by name, as `{"id", "name"}`."""
        query = {"per_page": 100, "orderby": "name", "_fields": "id,name"}
        if search:
            query["search"] = search
        answer = self._ask("GET", f"wp/v2/{rest_base}", query=query)
        return [_term(row) for row in _rows(self._checked(answer, rest_base, "edit_posts"))]

    def add_term(self, rest_base: str, name: str) -> dict:
        """A new category or tag, or the one already there: WordPress names it when it refuses."""
        path, fields = f"wp/v2/{rest_base}", {"_fields": "id,name"}
        answer = self._ask("POST", path, query=fields, payload={"name": html.escape(name, quote=False)})
        data = answer.json()
        if isinstance(data, dict) and data.get("code") == "term_exists":
            more = data.get("data")
            there = {"id": more.get("term_id")} if isinstance(more, dict) else None
            if _is_id(there):
                answer = self._ask("GET", f"{path}/{there['id']}", query=fields)
        needs = "manage_categories" if rest_base == "categories" else "edit_posts"
        row = self._checked(answer, "a new category" if rest_base == "categories" else "a new tag", needs)
        if not _is_id(row):
            raise TryAgain("WordPress sent an answer OpenOptimize couldn't read.")
        return _term(row)

    # --- images --------------------------------------------------------------------------

    def media(self, ids: list[int]) -> dict[int, Media]:
        """Which of these are still in the media library."""
        found = {}
        for start in range(0, len(ids), 100):
            query = {
                "include": ",".join(map(str, ids[start : start + 100])),
                "per_page": 100,
                "_fields": "id,source_url",
            }
            rows = self._checked(self._ask("GET", "wp/v2/media", query=query), "images", "upload_files")
            found |= {row["id"]: _media(row) for row in _rows(rows) if _web_address(row.get("source_url"))}
        return found

    def find_media(self, stem: str) -> Media | None:
        """An image sent earlier whose answer was lost. Its file name is one no other has."""
        query = {"slug": stem, "_fields": "id,source_url"}
        rows = _rows(self._checked(self._ask("GET", "wp/v2/media", query=query), "images", "upload_files"))
        return next((_media(row) for row in rows if _web_address(row.get("source_url"))), None)

    def upload(self, stem: str, extension: str, kind: str, data: bytes, what: str) -> Media:
        answer = self._ask(
            "POST",
            "wp/v2/media",
            query={"_fields": "id,source_url"},
            headers={
                "Content-Type": kind,
                "Content-Disposition": f'attachment; filename="{stem}.{extension}"',
            },
            content=data,
            timeout=UPLOAD_SECONDS,
        )
        row = self._checked(answer, what, NEEDS["image"])
        if not _is_id(row) or not _web_address(row.get("source_url")):
            raise TryAgain("WordPress sent an answer OpenOptimize couldn't read.")
        return _media(row)

    def describe(self, media: Media, words: dict[str, str], what: str) -> None:
        """Set its `alt` text or `caption`, whichever is given."""
        payload = {}
        if "alt" in words:
            payload["alt_text"] = words["alt"]
        if "caption" in words:
            payload["caption"] = html.escape(words["caption"], quote=False)
        answer = self._ask("POST", f"wp/v2/media/{media.id}", query={"_fields": "id"}, payload=payload)
        self._checked(answer, what, NEEDS["image"])

    # --- the post -----------------------------------------------------------------------

    def create(self, rest_base: str, payload: dict) -> Post:
        answer = self._ask(
            "POST",
            f"wp/v2/{rest_base}",
            query={"context": "edit", "_fields": WHOLE_FIELDS},
            payload=payload,
            timeout=CREATE_SECONDS,
        )
        needs = NEEDS.get(rest_base, NEEDS["posts"])
        return _post(self._checked(answer, "the post", needs), answer.status)

    def read(self, rest_base: str, post_id: int) -> Post:
        query = {"context": "edit", "_fields": WHOLE_FIELDS}
        answer = self._ask("GET", f"wp/v2/{rest_base}/{post_id}", query=query)
        return _post(self._checked(answer, "the post", NEEDS["posts"]), answer.status)

    def update(self, rest_base: str, post_id: int, payload: dict) -> Post:
        answer = self._ask(
            "POST",
            f"wp/v2/{rest_base}/{post_id}",
            query={"context": "edit", "_fields": WHOLE_FIELDS},
            payload=payload,
            timeout=CREATE_SECONDS,
        )
        needs = NEEDS.get(rest_base, NEEDS["posts"])
        return _post(self._checked(answer, "the post", needs), answer.status)

    def address(self, rest_base: str, post_id: int | None, author: int | None) -> Pattern | None:
        """How a post's address is made. From this post, or else from the newest one there:
        WordPress tells an Editor its settings no other way."""
        fields = "id,date,date_gmt,modified,parent,categories,permalink_template,_links,_embedded"
        query: dict = {"context": "edit", "_fields": fields, "_embed": "author,wp:term"}
        if post_id is not None:
            answer = self._ask("GET", f"wp/v2/{rest_base}/{post_id}", query=query)
            row = self._checked(answer, "the post", NEEDS["posts"])
        else:
            query |= {"status": "any", "per_page": 1} | ({"author": author} if author else {})
            if rest_base == "pages":
                # One under another page has that page's address in its own.
                query["parent"] = 0
            answer = self._ask("GET", f"wp/v2/{rest_base}", query=query)
            row = next(iter(_rows(self._checked(answer, "the post", NEEDS["posts"]))), None)
        return _pattern(row) if isinstance(row, dict) else None

    def versions_since(self, rest_base: str, post_id: int, revision: int) -> int:
        """How many old versions the post has gained since this one. An autosave is a copy for
        whoever has it open, not a version."""
        query = {"context": "edit", "per_page": 20, "_fields": "id,slug"}
        answer = self._ask("GET", f"wp/v2/{rest_base}/{post_id}/revisions", query=query)
        try:
            rows = _rows(self._checked(answer, "the post", NEEDS["posts"]))
        except Refusal as e:
            if e.code == "rest_no_route":
                return 0  # this type keeps none
            raise
        return sum(row["id"] > revision and "autosave" not in str(row.get("slug")) for row in rows)

    def find(
        self,
        rest_base: str,
        author: int | None,
        title: str,
        slug: str,
        since: datetime,
        known: set[int],
    ) -> Post | None:
        """A post made by a request whose answer never came: this user's, with this title and
        slug, dated since the request was made, and not one another draft already has. There
        is no latest date: WordPress moves a draft's date each time someone saves it there.

        `title` is as it was sent. The newest are read and compared here, because WordPress
        changes a slug that is taken, and gives none to a contributor's post."""
        query = {
            "status": "any",
            "context": "edit",
            "orderby": "id",
            "order": "desc",
            "per_page": LOOK_BACK,
            "_fields": POST_FIELDS,
        }
        if author is not None:
            query["author"] = author
        rows = _rows(
            self._checked(self._ask("GET", f"wp/v2/{rest_base}", query=query), "the post", "edit_posts")
        )
        # The oldest that fits, as the first request to get through made it.
        for row in reversed(rows):
            made = _moment(row.get("date_gmt"))
            said = row.get("title")
            same_title = _words(said.get("raw") if isinstance(said, dict) else None) == _words(title)
            if (
                row["id"] not in known
                and made is not None
                and made >= since
                and same_title
                and _same_slug(slug, row.get("slug"))
            ):
                return _post(row, 200)
        return None

    def home(self) -> str:
        """The address of the site's home page. WordPress itself can be in a folder below it."""
        found = self._checked(self._ask("GET", "", query={"_fields": "home"}), "anything", "edit_posts")
        return wordpress.home_of(found if isinstance(found, dict) else {})

    def types(self) -> list[dict]:
        """Every type of post the site has that can be looked in."""
        # Asked both ways, as connecting does: only the second says which types nobody can visit, and
        # only the first has those this user can't edit.
        everyone, editable = (
            self._checked(self._ask("GET", "wp/v2/types", query=query), "anything", "edit_posts")
            for query in ({}, {"context": "edit"})
        )
        return wordpress.searched(everyone, editable)

    def those(self, path: str, query: dict, *, editable: bool = True) -> list[Post] | None:
        """The posts of one type that `query` picks, whatever their status, that the user may edit.
        Without `editable`, the ones anyone can read. None if they may not be listed that way. The
        trash is never among them."""
        query = {"_fields": NAMING_FIELDS, "per_page": 100} | query
        if editable:
            query |= {"status": "any", "context": "edit"}
        answer = self._ask("GET", path, query=query)
        if _status_refused(answer):
            return None
        try:
            data = self._checked(answer, "the post", NEEDS["posts"])
        except Refusal as e:
            if e.code in NOT_THEIRS:
                return None
            if e.code == "rest_no_route":
                return []  # the type was taken off the site
            raise
        if not isinstance(data, list):
            raise TryAgain("WordPress sent an answer OpenOptimize couldn't read.")
        rows = _rows(data)
        return [post for post in (_post(row, 200) for row in rows) if post.status != "trash"]

    # --- SEO fields ---------------------------------------------------------------------

    def rank_math(self, post_id: int, seo: dict, cleared: Sequence[str] = ()) -> None:
        meta = _named(SeoPlugin.RANK_MATH, seo, cleared)
        payload = {"objectType": "post", "objectID": post_id, "meta": meta}
        answer = self._ask("POST", "rankmath/v1/updateMeta", payload=payload)
        self._checked(answer, "the SEO fields", "edit_posts")


def since(clock: datetime | None) -> datetime:
    """When a request about to be made starts, by the site's clock, or well before by ours."""
    return clock - timedelta(seconds=2) if clock else timezone.now() - timedelta(minutes=10)


def _status_refused(answer: Answer) -> bool:
    """Whether WordPress won't list posts by status for this user, as for an Author and pages. It
    calls that a bad parameter, not a missing permission."""
    said = answer.json() if answer.status == 400 else None
    more = said.get("data") if isinstance(said, dict) and said.get("code") == "rest_invalid_param" else None
    params = more.get("params") if isinstance(more, dict) else None
    return isinstance(params, dict) and "status" in params


def _is_id(row: Any) -> bool:
    found = row.get("id") if isinstance(row, dict) else None
    return isinstance(found, int) and not isinstance(found, bool) and 0 < found < 2**63


def _rows(data: Any) -> list[dict]:
    return [row for row in data if _is_id(row)] if isinstance(data, list) else []


def _term(row: dict) -> dict:
    return {"id": row["id"], "name": _words(row.get("name"))[:TERM_NAME_MAX] or f"Number {row['id']}"}


def _media(row: dict) -> Media:
    return Media(row["id"], row["source_url"])


def _post(data: Any, code: int) -> Post:
    if not _is_id(data):
        raise TryAgain("WordPress sent an answer OpenOptimize couldn't read.")

    def text(name: str, most: int) -> str:
        value = data.get(name)
        return value.replace("\x00", "")[:most] if isinstance(value, str) else ""

    links = data.get("_links")
    links = links if isinstance(links, dict) else {}

    def linked(name: str, key: str) -> int | None:
        rows = links.get(name)
        value = rows[0].get(key) if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
        return value if isinstance(value, int) else None

    count = linked("version-history", "count")
    return Post(
        id=data["id"],
        link=_web_address(data.get("link")),
        status=text("status", 20),
        type=text("type", 60),
        # Letters outside a to z come back encoded.
        slug=unquote(text("slug", 2000)).replace("\x00", "")[: SLUG_MAX * 2],
        modified=_moment(data.get("modified_gmt")),
        data=data,
        code=code,
        revision=linked("predecessor-version", "id") or (0 if count == 0 else None),
        revisions=count,
        date=_moment(data.get("date_gmt")),
    )


def title(post: Post) -> str:
    """Its title as it reads. Someone who may not edit it is given it as HTML."""
    said = post.data.get("title")
    said = said if isinstance(said, dict) else {}
    raw = said.get("raw")
    rendered = said.get("rendered")
    if isinstance(raw, str):
        return _words(raw)[:TITLE_MAX]
    return (
        _words(re.sub(r"<[^<>]*>", "", rendered[:SAID_MAX]))[:TITLE_MAX] if isinstance(rendered, str) else ""
    )


def as_it_is(post: Post) -> dict:
    """What an edit in WordPress would change, to compare with how a send left the post. Its
    modified time alone won't do: it is in whole seconds. Its status is dealt with on its own."""
    data = post.data

    def ids(name: str) -> list[int]:
        value = data.get(name)
        return sorted(n for n in value if isinstance(n, int)) if isinstance(value, list) else []

    return {
        "modified": post.modified.isoformat() if post.modified else "",
        "slug": post.slug,
        "title": _words(_raw(data, "title")),
        "content": _hash(_raw(data, "content")),
        "excerpt": _words(_raw(data, "excerpt")),
        "categories": ids("categories"),
        "tags": ids("tags"),
        "featured_media": data.get("featured_media") or 0,
        "seo": _seo_held(data),
    }


def unchanged(post: Post, left: dict, sent: dict) -> bool:
    """Whether the post is as a send left it. `sent` is what that send held."""
    now = as_it_is(post)
    # Rank Math shows none of its fields, so only what was sent says what a copy of them holds.
    seo = sent.get("seo", {})
    unread = SEO_FIELDS if seo.get("plugin") == SeoPlugin.RANK_MATH else ()
    copies = {(field, _words(_plain(seo.get(field)))) for field in unread}
    same = all(now[name] == left.get(name) for name in now if name != "seo")
    return same and _same_seo(post, left["seo"], left, copies)


def knows_social(left: dict) -> bool:
    """Whether what a send left says which social fields the post had. Those from before 1.9 don't."""
    return bool(left.get("social"))


def _was_seen(name: str, left: dict) -> bool:
    """Whether a send that left the post like this would have written this field down."""
    if _field_of(name) in SOCIAL_FIELDS and not knows_social(left):
        return False
    # Moving a site from another plugin fills this in by itself.
    return name != _AIOSEO_SOURCE or left.get("plugin") == SeoPlugin.AIOSEO


def unasked(post: Post, left: dict, heard: dict[str, str]) -> dict[str, str]:
    """The social fields in WordPress that aren't an edit since the last send, but that nobody has
    been asked about either. `heard` is what an update whose answer was lost wrote."""
    new = {
        name: words
        for name, words in _seo_held(post.data).items()
        if name not in left["seo"] and not _was_seen(name, left)
    }
    return {
        name: words for name, words in (left.get("unasked", {}) | new).items() if heard.get(name) != words
    }


def goes_over(post: Post, sent: dict, found: dict[str, str]) -> bool:
    """Whether this would replace or empty one of `found`, or a new plugin's copy of it. The same
    words again lose nothing."""
    written, new = seo_written(sent), seo_sent(sent)
    theirs = {(_field_of(name), words) for name, words in found.items()}
    return any(
        name in written and (_field_of(name), words) in theirs and new.get(name) != words
        for name, words in _seo_held(post.data).items()
    )


def seo_sent(sent: dict) -> dict[str, str]:
    """The SEO fields a send wrote, by the names a post holds them under."""
    seo = sent["seo"]
    return _seo_held(seo_payload(seo["plugin"], seo))


def seo_written(sent: dict) -> set[str]:
    """The SEO fields a send filled in or emptied, by the names a post holds them under."""
    cleared = [n.removeprefix("seo_") for n in sent.get("cleared", []) if n.startswith("seo_")]
    seo = sent["seo"]
    return {name for field in (*seo_given(seo), *cleared) for name in _seo_names(seo["plugin"], field)}


def out_of_sight(post: Post, seo: dict[str, str]) -> dict[str, str]:
    """Which of these SEO fields WordPress no longer answers with at all, as when their plugin has
    been switched off. One that is there and empty is not among them: someone emptied it."""
    meta = post.data.get("meta")
    meta = meta if isinstance(meta, dict) else {}

    def answered(name: str) -> bool:
        return "aioseo_meta_data" in post.data if name.startswith("aioseo_") else name in meta

    return {name: words for name, words in seo.items() if not answered(name)}


def _same_seo(post: Post, expected: dict[str, str], left: dict, known: set[tuple[str, str]]) -> bool:
    """Whether the post holds the SEO fields it should. A change of plugin is not an edit: the old
    one's fields go out of sight, and the new one may show a copy of them, or of `known`. A field the
    last send would not have written down says nothing either: see `unasked`."""
    gone = out_of_sight(post, expected)
    copies = known | {(_field_of(name), words) for name, words in gone.items()}

    def counts(name: str, words: str) -> bool:
        return (_field_of(name), words) not in copies and _was_seen(name, left)

    now = {
        name: words for name, words in _seo_held(post.data).items() if name in expected or counts(name, words)
    }
    return now == {name: words for name, words in expected.items() if name not in gone}


def version(post: Post) -> str:
    """A name for the post exactly as it is now."""
    return _hash(json.dumps(as_it_is(post), sort_keys=True))


def holds(post: Post, sent: dict, left: dict) -> bool:
    """Whether the post is what this update made of it: what was sent, over how it was left
    before. Anything else in it is someone's edit, and so is anything that can't be told."""
    now, cleared = as_it_is(post), sent.get("cleared", [])
    wanted = left | {"title": _words(sent["title"]), "content": _hash(sent["content"])}
    if sent["excerpt"] or "excerpt" in cleared:
        wanted["excerpt"] = _words(sent["excerpt"])
    for name in ("categories", "tags"):
        if sent[name] or name in cleared:
            wanted[name] = sorted(sent[name])
    if sent["featured_media"] or "featured_media" in cleared:
        wanted["featured_media"] = sent["featured_media"] or 0
    if not sent["slug_kept"] and _same_slug(sent["slug"], now["slug"]):
        wanted["slug"] = now["slug"]
    written = seo_written(sent)
    kept = {name: value for name, value in left["seo"].items() if name not in written}
    wanted["seo"] = kept | seo_sent(sent)
    # A plugin that took over since may show what was there before this update.
    before = {(_field_of(name), words) for name, words in out_of_sight(post, left["seo"]).items()}
    if sent.get("date_gmt") and post.date != datetime.fromisoformat(sent["date_gmt"]).replace(microsecond=0):
        return False
    return (
        post.status == sent["status"]
        and all(now[name] == wanted[name] for name in now if name not in ("modified", "seo"))
        and _same_seo(post, wanted["seo"], left, before)
    )


def says(post: Post, title: str, content: str) -> bool:
    now = as_it_is(post)
    return (now["title"], now["content"]) == (_words(title), _hash(content))


def _raw(data: dict, name: str) -> str:
    value = data.get(name)
    found = value.get("raw") if isinstance(value, dict) else None
    return found if isinstance(found, str) else ""


def _hash(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").strip().encode()).hexdigest()


def _same_slug(asked: str, given: Any) -> bool:
    if not isinstance(given, str) or not given or not asked:
        return True  # nothing to compare: the title, user and time decide
    if not asked.isascii():
        return True  # WordPress writes these its own way
    # `-2` when the slug was taken. A very long one loses its end to make room.
    base = re.sub(r"-\d+$", "", given)
    return (
        given == asked or base == asked or (len(asked) > 190 and asked.startswith(base) and len(base) > 180)
    )


# --- the SEO plugins --------------------------------------------------------------------------

SOCIAL_FIELDS = ("social_title", "social_description", "social_image")
SEO_FIELDS = ("title", "description", *SOCIAL_FIELDS)

# What each plugin calls them. The first two keep theirs in the post's own `meta`. See
# docs/decisions/0120 for where each was found.
_NAMES = {
    SeoPlugin.YOAST: (
        "_yoast_wpseo_title",
        "_yoast_wpseo_metadesc",
        "_yoast_wpseo_opengraph-title",
        "_yoast_wpseo_opengraph-description",
        "_yoast_wpseo_opengraph-image",
    ),
    SeoPlugin.SEOPRESS: (
        "_seopress_titles_title",
        "_seopress_titles_desc",
        "_seopress_social_fb_title",
        "_seopress_social_fb_desc",
        "_seopress_social_fb_img",
    ),
    SeoPlugin.AIOSEO: ("title", "description", "og_title", "og_description", "og_image_custom_url"),
    SeoPlugin.RANK_MATH: (
        "rank_math_title",
        "rank_math_description",
        "rank_math_facebook_title",
        "rank_math_facebook_description",
        "rank_math_facebook_image",
    ),
}
_IN_META = (SeoPlugin.YOAST, SeoPlugin.SEOPRESS)
# Where All in One SEO takes the image from, when it isn't an address of its own.
_AIOSEO_SOURCE = "aioseo_og_image_type"
# What `_seo_held` calls each, and which field it is.
_HELD = {
    (f"aioseo_{name}" if plugin == SeoPlugin.AIOSEO else name): field
    for plugin, names in _NAMES.items()
    for field, name in zip(SEO_FIELDS, names, strict=True)
} | {_AIOSEO_SOURCE: "social_image"}


def _field_of(name: str) -> str:
    """Which field one of `_seo_held`'s names is, whichever plugin's."""
    return _HELD[name]


def _plain(value: Any) -> str:
    """A field as text: the social image is known by its address. Spaces alone are nothing, as they
    are everywhere else a draft is shown."""
    return ((value.get("url") or "") if isinstance(value, dict) else value or "").strip()


def seo_given(seo: dict) -> list[str]:
    """Which of the fields have something in them."""
    # A site with no plugin for it gives the image no address.
    return [f for f in SEO_FIELDS if isinstance(seo.get(f), dict) or _plain(seo.get(f))]


def _seo_held(data: dict) -> dict[str, str]:
    """The SEO and social fields a post holds, by the names the plugins give them. An empty one is
    left out: a plugin that was just installed adds them to every post."""
    meta, aioseo = data.get("meta"), data.get("aioseo_meta_data")
    meta, aioseo = (found if isinstance(found, dict) else {} for found in (meta, aioseo))
    held = {name: meta[name] for plugin in _IN_META for name in _NAMES[plugin] if name in meta}
    held |= {f"aioseo_{name}": aioseo[name] for name in _NAMES[SeoPlugin.AIOSEO] if name in aioseo}
    if aioseo.get("og_image_type") != "custom_image":
        # It keeps the address of an image it has been told not to use.
        held.pop("aioseo_og_image_custom_url", None)
        if aioseo.get("og_image_type") != "default":
            held[_AIOSEO_SOURCE] = aioseo.get("og_image_type")
    return {name: words for name, value in held.items() if (words := _words(value))}


def _seo_name(plugin: str, field: str) -> str:
    """What `_seo_held` calls a plugin's field."""
    names = _NAMES.get(plugin)
    name = names[SEO_FIELDS.index(field)] if names else f"{plugin}_{field}"
    return f"aioseo_{name}" if plugin == SeoPlugin.AIOSEO else name


def _seo_names(plugin: str, field: str) -> list[str]:
    """Everything `_seo_held` may call it, where writing it changes more than one thing."""
    source = plugin == SeoPlugin.AIOSEO and field == "social_image"
    return [_seo_name(plugin, field), *([_AIOSEO_SOURCE] if source else [])]


def still_filled(post: Post, sent: dict, before: Post) -> list[str]:
    """Which of the fields this send emptied hold what they did before."""
    now, was, plugin = as_it_is(post), as_it_is(before), sent["seo"]["plugin"]

    def held(what: dict, name: str) -> Any:
        if name.startswith("seo_"):
            return what.get("seo", {}).get(_seo_name(plugin, name.removeprefix("seo_")))
        return what.get(name)

    return [n for n in sent.get("cleared", []) if held(now, n) and held(now, n) == held(was, n)]


def _named(plugin: str, seo: dict, cleared: Sequence[str]) -> dict:
    """The fields to write, by the plugin's own names: those with something in them, and those in
    `cleared`, which were sent before and have been emptied since."""
    given = {
        name: _plain(seo.get(field))
        for field, name in zip(SEO_FIELDS, _NAMES[SeoPlugin(plugin)], strict=True)
        if _plain(seo.get(field)) or field in cleared
    }
    image = _NAMES[SeoPlugin(plugin)][SEO_FIELDS.index("social_image")]
    if image in given:
        # The address alone is not enough for any of them to show the image, or to show it at its size.
        media = (seo.get("social_image") or {}).get("id") if given[image] else None
        given |= {
            SeoPlugin.YOAST: {f"{image}-id": str(media or "")},
            SeoPlugin.SEOPRESS: {f"{image}_attachment_id": media or 0},
            SeoPlugin.AIOSEO: {"og_image_type": "custom_image" if media else "default"},
            SeoPlugin.RANK_MATH: {f"{image}_id": media or ""},
        }[SeoPlugin(plugin)]
    return given


def seo_payload(plugin: str, seo: dict, cleared: Sequence[str] = ()) -> dict:
    """What to add to the request for the post. Empty fields are left to the plugin, except those
    in `cleared`."""
    if plugin not in (*_IN_META, SeoPlugin.AIOSEO) or not (fields := _named(plugin, seo, cleared)):
        return {}
    return {"meta" if plugin in _IN_META else "aioseo_meta_data": fields}


def seo_missing(plugin: str, data: dict, seo: dict) -> list[str]:
    """Which fields the post did not keep. WordPress drops ones it doesn't know and answers 200."""
    held = _seo_held(data)
    return [
        field
        for field in SEO_FIELDS
        if (value := _words(_plain(seo.get(field)))) and held.get(_seo_name(plugin, field)) != value
    ]
