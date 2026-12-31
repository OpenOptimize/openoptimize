"""How an address someone types is matched to a page's."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote

from sites.addresses import Refused, page_address, page_key


@dataclass(frozen=True)
class Spelled:
    """One address or the start of one, as it was typed."""

    # With its host and no scheme, as pages are kept, or empty when it isn't an address.
    key: str
    # Only a path was typed, so it is that path on any of the site's hosts.
    path: str = ""


def spelled(typed: str) -> Spelled:
    typed = typed.strip()
    if typed.startswith("/"):
        return Spelled("", ascii_path(typed))
    try:
        key = page_key(page_address(typed))[0]
    except Refused:
        return Spelled(typed)
    # The start of an address isn't always a whole one: `example.com` is, and has no slash.
    bare = typed.split("://", 1)[-1]
    return Spelled(ascii_path(key if "/" in bare else key.rstrip("/")))


def ascii_path(text: str) -> str:
    """As Google writes an address: anything but plain letters is in percent."""
    return text if text.isascii() else quote(text, safe="/%?=&:;,+@!$'()*~#[]")
