"""What OpenOptimize asks WordPress when a site is connected: where its REST API is, whether an
application password works, and what its user may do. Everything here follows the findings of
docs/decisions/0055; nothing is written to the site.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urljoin

import httpx
from django.conf import settings

from . import requests
from .models import SeoPlugin
from .requests import Answer, SignIn

MAX_REDIRECTS = 5
# For finding a site, and again for signing in to it: several requests each, while someone waits.
WHOLE_SECONDS = 30
HOME_BYTES = 300_000
ROOT_FIELDS = "name,description,url,home,gmt_offset,timezone_string,namespaces,authentication"
TITLE_MAX = 200

# Each plugin's own REST namespace. The SEO Framework has none: only its comment in the page shows it.
SEO_NAMESPACES = (
    ("yoast/v1", SeoPlugin.YOAST),
    ("rankmath/v1", SeoPlugin.RANK_MATH),
    ("aioseo/v1", SeoPlugin.AIOSEO),
    ("seopress/v1", SeoPlugin.SEOPRESS),
)
SEO_FRAMEWORK_MARK = b"<!-- The SEO Framework by"

POST_TYPES = [
    {
        "type": "post",
        "rest_base": "posts",
        "name": "Posts",
        "singular": "Post",
        "taxonomies": ["category", "post_tag"],
    },
    {"type": "page", "rest_base": "pages", "name": "Pages", "singular": "Page", "taxonomies": []},
]

NO_HTTPS = (
    "Nothing answered at that address over https. Check the address and that the site is online. "
    "WordPress only accepts application passwords over https, so the site needs that too."
)

PROBLEMS = {
    "http_only": requests.HTTP_ONLY,
    "not_wordpress": (
        "OpenOptimize couldn't find WordPress at that address. Enter the address of the site's home page. "
        "Sites hosted on WordPress.com can't be connected yet."
    ),
    "rest_blocked": (
        "This site blocks WordPress's REST API, which OpenOptimize needs. A security plugin or the web host "
        "usually does this. Ask whoever looks after the site to allow it for signed-in users, then try again."
    ),
    "app_passwords_off": (
        "Application passwords are switched off on this site. A security plugin or the web host usually does "
        "this. Ask whoever looks after the site to turn them on, then try again."
    ),
    "header_stripped": (
        "WordPress made the password, then didn't see it when OpenOptimize signed in. The site's web host is "
        "probably removing the Authorization header. Ask the host to pass it on to WordPress, then try "
        "again. The new password can be revoked on your WordPress profile page."
    ),
    "wrong_password": (
        "WordPress didn't accept that user name and application password. Check both, and use an application "
        "password, not the one you log in with. If they are right, the web host may be removing the "
        "Authorization header: ask the host to pass it on to WordPress."
    ),
    "no_writing": "That WordPress user can't write posts. Connect one with the Editor role instead.",
    "moved": (
        "The site sent OpenOptimize to another address when it signed in, so it stopped. Connect the site "
        "again with its current address."
    ),
    "site_error": "WordPress had a problem of its own and didn't answer properly. Try again soon.",
}


class Fault(Exception):
    """Something that stops a site being connected, in words for the person."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or PROBLEMS[code])
        self.code = code


@dataclass(frozen=True)
class Site:
    """A WordPress site as found from its address."""

    root: str
    address: str
    title: str = ""
    # The site's Authorize application screen, when it says it has one.
    authorise: str | None = None
    seo_hint: str = SeoPlugin.NONE


@dataclass(frozen=True)
class Account:
    """What the site says once signed in."""

    user_id: int
    role: str
    capabilities: list[str]
    address: str
    title: str
    time_zone: str
    seo_plugin: str
    post_types: list[dict] = field(default_factory=list)
    home: str = ""
    searched: list[dict] = field(default_factory=list)

    @property
    def is_admin(self) -> bool:
        return is_admin(self.role, self.capabilities)


def is_admin(role: str, capabilities: list[str]) -> bool:
    return role == "administrator" or "manage_options" in capabilities


# --- finding the site ------------------------------------------------------------------------


class Clock:
    """What is left of the time several requests share. A site that answers each one slowly would
    otherwise hold a web worker for minutes."""

    def __init__(self, seconds: float = WHOLE_SECONDS) -> None:
        self._until = time.monotonic() + seconds

    @property
    def left(self) -> float:
        left = self._until - time.monotonic()
        if left <= 0:
            raise requests.Unreachable("The site took too long to answer. Try again.")
        return min(left, requests.TIMEOUT_SECONDS)


def endpoint(root: str, path: str, **query: Any) -> str:
    """An address under the REST root, which is either `…/wp-json/` or `…?rest_route=/`."""
    params = "&".join(f"{name}={quote(str(value), safe=',')}" for name, value in query.items())
    return f"{root}{path}" + (("&" if "?" in root else "?") + params if params else "")


def home_address(typed: str) -> str:
    """The site's address from what was typed or pasted, which may be a page of its admin area."""
    text = typed.strip()
    if "://" not in text:
        text = f"https://{text}"
    elif text.lower().startswith("http://") and not settings.PUBLISH_ALLOW_PRIVATE:
        # Most sites have both, and only https will do.
        text = f"https://{text[7:]}"
    parsed = requests.check_url(text)
    path = re.split(r"/(?:wp-admin|wp-login\.php|wp-json|index\.php)(?:/|$)", parsed.path)[0]
    return str(parsed.copy_with(path=path if path.endswith("/") else f"{path}/", query=None, fragment=None))


def _follow(url: str, clock: Clock, **options: Any) -> Answer:
    """Read an address without signing in, checking every hop of a redirect like the first."""
    for _ in range(MAX_REDIRECTS + 1):
        answer = requests.send("GET", url, timeout=clock.left, **options)
        if answer.redirect is None:
            return answer
        try:
            url = str(httpx.URL(url).join(answer.redirect).copy_with(fragment=None))
        except (httpx.InvalidURL, ValueError) as e:
            raise requests.Refused("The site redirects to an address that doesn't work.") from e
    raise requests.Refused("The site redirects too many times.")


def _root(url: str) -> str:
    """The REST root an answer came from: its address without what was asked for."""
    url = re.sub(r"(?<=[?&])_fields=[^&]*&?", "", url).rstrip("?&")
    url = re.sub(r"rest_route=(?:%2F)?$", "rest_route=/", url, flags=re.IGNORECASE)
    return url if url.endswith("/") else f"{url}/"


def _advertised(home: Answer) -> str | None:
    link = home.headers.get("link", "")
    found = re.search(r'<([^<>]+)>\s*;\s*rel="?https://api\.w\.org/"?', link)
    return urljoin(home.url, found.group(1)) if found else None


def find(typed: str) -> Site:
    """Find WordPress from a typed address: its REST root, and what it says to a stranger."""
    address = home_address(typed)
    clock = Clock()
    try:
        home = _follow(address, clock, max_bytes=HOME_BYTES, truncate=True)
    except requests.BadCertificate:
        raise
    except requests.NotConnected as e:
        raise requests.Unreachable(NO_HTTPS if address.startswith("https:") else str(e)) from e
    hint = SeoPlugin.SEO_FRAMEWORK if SEO_FRAMEWORK_MARK in home.body else SeoPlugin.NONE
    base = str(httpx.URL(home.url).copy_with(query=None, fragment=None))
    base = base if base.endswith("/") else f"{base}/"
    advertised = _advertised(home)
    tries = [advertised, f"{base}wp-json/", f"{base}?rest_route=/"]
    seen_wordpress = advertised is not None or b"/wp-content/" in home.body
    for root in dict.fromkeys(filter(None, tries)):
        answer = _follow(endpoint(_root(root), "", _fields=ROOT_FIELDS), clock)
        data = answer.json()
        if not isinstance(data, dict):
            continue
        if answer.status in (401, 403) and "code" in data:
            # Closed to strangers. It may open with a password, so ask for one.
            root = _root(answer.url)
            return Site(root=root, address=_address(None, root, base), seo_hint=hint)
        if answer.status == 200 and "wp/v2" in _strings(data.get("namespaces")):
            return Site(
                root=_root(answer.url),
                address=_address(data.get("url"), _root(answer.url), base),
                title=_text(data.get("name")),
                authorise=_authorise(data, answer.url),
                seo_hint=hint,
            )
    raise Fault("rest_blocked" if seen_wordpress else "not_wordpress")


def _authorise(data: dict, url: str) -> str | None:
    """The Authorize application screen, or a fault when the site takes no application passwords."""
    offered = data.get("authentication")
    passwords = offered.get("application-passwords") if isinstance(offered, dict) else None
    if not isinstance(passwords, dict):
        # WordPress switches them off itself on a live site without https.
        raise Fault("http_only" if url.startswith("http://") else "app_passwords_off")
    endpoints = passwords.get("endpoints")
    screen = endpoints.get("authorization") if isinstance(endpoints, dict) else None
    if not isinstance(screen, str):
        return None
    try:
        # The browser is sent here, so it must be a web address, and on the site itself: a
        # hostile site could name another one's screen, and be sent the password it gives out.
        return str(requests.check_url(screen)) if same_site(screen, url) else None
    except requests.Refused:
        return None


def same_site(one: str, other: str) -> bool:
    """Whether two addresses are on one host, with or without `www.` in front."""

    def host(url: str) -> tuple[str, int | None]:
        parsed = httpx.URL(url)
        return parsed.host.removeprefix("www."), parsed.port

    try:
        return host(one) == host(other)
    except (httpx.InvalidURL, ValueError):
        return False


def same_install(one: str, other: str) -> bool:
    """Whether two REST roots are one WordPress: on one host, in one folder, however its links are
    written. Turning on tidy links, or adding `www.`, changes the root and nothing else."""

    def folder(root: str) -> str:
        return re.sub(r"(?:wp-json/|index\.php)?$", "", httpx.URL(root).path)

    return one == other or same_site(one, other) and folder(one) == folder(other)


# --- signing in ------------------------------------------------------------------------------


def _ask(root: str, path: str, sign_in: SignIn, clock: Clock, **query: Any) -> Answer:
    """A signed-in read. Redirects are never followed: the password would go with them."""
    answer = requests.send("GET", endpoint(root, path, **query), sign_in=sign_in, timeout=clock.left)
    if answer.redirect is not None:
        raise Fault("moved")
    return answer


def sign_in(site: Site, credentials: SignIn, *, just_made: bool) -> Account:
    """Check an application password and read what its user may do.

    `just_made` says WordPress handed the password over itself a moment ago. It can't be
    mistyped, so a refusal then points at the web host (decision 0055)."""
    clock = Clock()
    answer = _ask(site.root, "wp/v2/users/me", credentials, clock, context="edit")
    me = answer.json()
    if answer.status == 401:
        raise Fault("header_stripped" if just_made else "wrong_password")
    if answer.status >= 500:
        raise Fault("site_error")
    if answer.status != 200 or not isinstance(me, dict) or not isinstance(me.get("id"), int):
        raise Fault("rest_blocked")
    granted = me.get("capabilities")
    capabilities = sorted(k for k, v in granted.items() if v is True) if isinstance(granted, dict) else []
    if "edit_posts" not in capabilities:
        raise Fault("no_writing")

    root = _ask(site.root, "", credentials, clock, _fields=ROOT_FIELDS).json()
    root = root if isinstance(root, dict) else {}
    editable = _ask(site.root, "wp/v2/types", credentials, clock, context="edit").json()
    roles = _strings(me.get("roles"))
    return Account(
        user_id=me["id"],
        role=roles[0][:60] if roles else "",
        # The levels are WordPress's old numbering, repeated from the names.
        capabilities=[name for name in capabilities if not name.startswith("level_")],
        address=_address(root.get("url"), site.root, site.address),
        title=_text(root.get("name")) or site.title,
        time_zone=_time_zone(root),
        seo_plugin=_seo_plugin(_strings(root.get("namespaces")), site.seo_hint),
        post_types=_post_types(editable),
        home=home_of(root),
        # Asked again as anyone may: the list above leaves out what this user can't edit.
        searched=searched(_ask(site.root, "wp/v2/types", credentials, clock).json(), editable),
    )


def _strings(value: Any) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _text(value: Any) -> str:
    return " ".join(value.split())[:TITLE_MAX] if isinstance(value, str) else ""


def _address(said: Any, root: str, typed: str) -> str:
    """Where WordPress is, which is where its admin area is. It is shown to the person, so it
    must be the host the password goes to, whatever the site calls itself."""
    for url in (said, typed):
        if isinstance(url, str) and len(url) <= 1000 and same_site(url, root):
            try:
                return str(requests.check_url(url))
            except requests.Refused:
                pass
    return re.sub(r"(?:wp-json/|(?:index\.php)?\?.*)$", "", root)


def _time_zone(root: dict) -> str:
    """Its named zone, or its fixed offset as "+10:00" when it has no name."""
    named = root.get("timezone_string")
    if isinstance(named, str) and named:
        return named[:60]
    try:
        minutes = round(float(root.get("gmt_offset") or 0) * 60)
    except (TypeError, ValueError, OverflowError):
        minutes = 0
    if abs(minutes) > 14 * 60:
        minutes = 0
    return f"{'-' if minutes < 0 else '+'}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def _seo_plugin(namespaces: list[str], hint: str) -> str:
    return next((plugin for name, plugin in SEO_NAMESPACES if name in namespaces), hint)


def home_of(root: dict) -> str:
    """The site's home page, or nothing if it doesn't say. Only ever compared with, never asked for
    anything, so it can be on another host than WordPress."""
    home = root.get("home")
    ok = isinstance(home, str) and len(home) <= 1000 and re.match(r"https?://[^\s\"'<>]+$", home)
    return home if ok else ""


# WordPress's own that are never a page of the site. Its newer ones all start with `wp_`.
_NOT_PAGES = ("attachment", "nav_menu_item")


def searched(everyone: Any, editable: Any = None) -> list[dict]:
    """Every type a post on the site can have, as `type` and the `path` its posts are listed at.
    Wider than the types a draft can become: an Author's own list has no pages in it."""
    editable = editable if isinstance(editable, dict) else {}
    found = []
    for name, kind in ((everyone if isinstance(everyone, dict) else {}) | editable).items():
        if not isinstance(kind, dict) or name.startswith("wp_") or name in _NOT_PAGES:
            continue
        # Only said of those the user may edit.
        if kind.get("viewable") is False:
            continue
        base, space = kind.get("rest_base"), kind.get("rest_namespace", "wp/v2")
        if not (isinstance(base, str) and re.fullmatch(r"[\w-]{1,60}", base)):
            continue
        if not (isinstance(space, str) and re.fullmatch(r"[\w-]{1,60}(?:/[\w-]{1,60}){0,3}", space)):
            continue
        found.append({"type": name[:60], "path": f"{space}/{base}"})
    return found


def _post_types(data: Any) -> list[dict]:
    """The types a draft can become: public ones that show in REST and use the editor."""
    found = []
    for name, kind in data.items() if isinstance(data, dict) else ():
        if (
            not isinstance(kind, dict)
            or not kind.get("viewable")
            or not isinstance(kind.get("rest_base"), str)
        ):
            continue
        supports = kind.get("supports")
        base = kind["rest_base"]
        if (
            not isinstance(supports, dict)
            or not supports.get("editor")
            or not re.fullmatch(r"[\w-]{1,60}", base)
        ):
            continue
        # A type with a REST namespace of its own is not under wp/v2, where drafts are sent.
        if kind.get("rest_namespace", "wp/v2") != "wp/v2":
            continue
        labels = kind.get("labels")
        found.append(
            {
                "type": name[:60],
                "rest_base": base,
                "singular": _text(labels.get("singular_name")) if isinstance(labels, dict) else "",
                "name": _text(kind.get("name")) or name[:60],
                "taxonomies": _strings(kind.get("taxonomies")),
            }
        )
    return found or POST_TYPES
