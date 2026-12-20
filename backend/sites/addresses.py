"""Checks on the addresses a site is made of: its scopes, home page and sources.

Nothing here looks a name up. A scope names a part of the public web, so it is refused if
it could only mean a private machine, by the same name rules page imports use (decision
0034). Reading a page later still checks every address it fetches.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from engine.fetch import private_name

from .models import ADDRESS_MAX, HOST_MAX, PATH_MAX

_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


class Refused(ValueError):
    """Why an address can't be used, in words for the person who typed it."""


def public_host(raw: str) -> str:
    """A host name in one spelling (lower case, ASCII), or Refused if it is an IP address,
    a private name or not a host name at all."""
    host = unicodedata.normalize("NFKC", raw.strip()).rstrip(".").lower()
    if "://" in host or "/" in host or "@" in host or ":" in host.strip("[]"):
        raise Refused("enter the host name on its own, such as example.com")
    if not host:
        raise Refused("enter a host name")
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        raise Refused("use a host name, not an IP address")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise Refused("that is not a valid host name") from None
    if len(host) > HOST_MAX or not all(_LABEL.match(label) for label in host.split(".")):
        raise Refused("that is not a valid host name")
    if private_name(host):
        raise Refused("that name is not on the public web")
    if host.replace(".", "").isdigit():
        raise Refused("use a host name, not an IP address")
    return host


def has_control(text: str) -> bool:
    """Whether the text holds a control character, which Postgres may not store (a NUL)."""
    return any(ord(c) < 32 or 127 <= ord(c) < 160 for c in text)


def scope_path(raw: str) -> str:
    """A path a scope covers: starts with a slash, with no query or fragment."""
    path = raw.strip() or "/"
    if not path.startswith("/"):
        path = "/" + path
    if "?" in path or "#" in path or any(c.isspace() for c in path):
        raise Refused("a scope's path can't have a query, a # part or spaces")
    if has_control(path):
        raise Refused("a path can't contain control characters")
    if len(path) > PATH_MAX:
        raise Refused(f"keep the path under {PATH_MAX} characters")
    return path


def path_pattern(raw: str) -> str:
    """A path pattern to leave in or out, such as /tag/."""
    try:
        return scope_path(raw)
    except Refused:
        raise Refused(f"{raw.strip()[:100]} is not a path such as /tag/") from None


def page_address(raw: str) -> str:
    """An http(s) address on a public host, without its # part."""
    text = raw.strip()
    # Spaces and control characters are never part of an address, and Postgres can't store a
    # NUL: refuse them here rather than fail on the insert.
    if any(c.isspace() for c in text) or has_control(text):
        raise Refused("an address can't contain spaces or control characters")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise Refused("that is not a web address") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Refused("enter an http or https address")
    if parts.username or parts.password:
        raise Refused("an address can't carry a user name or password")
    if port not in (None, 80, 443):
        raise Refused("only the standard web ports are allowed")
    host = public_host(parts.hostname)
    # A port is kept unless it is the scheme's own: http on 443 is not the same address.
    netloc = host if port in (None, {"http": 80, "https": 443}[parts.scheme]) else f"{host}:{port}"
    address = urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
    # Counted in bytes: an index entry has a byte limit, and a character outside ASCII takes
    # up to four.
    if len(address.encode()) > ADDRESS_MAX:
        raise Refused("that address is too long")
    return address


def page_key(address: str) -> tuple[str, str, str]:
    """One spelling of a page's address, for matching it across sources: the key, its host
    and its path (with any query). Built on the page cache's key (decision 0034): lower-case
    host, no default port, a path of at least "/", no fragment. Unlike that key it has no
    scheme, so the http and https copies of an address are one page. Only an address that
    `page_address` accepted is passed here."""
    parts = urlsplit(address)
    host = (parts.hostname or "").lower()
    port = parts.port
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    return f"{netloc}{path}", host, path
