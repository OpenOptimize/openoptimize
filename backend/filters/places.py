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


def spelled(typed: str, *, whole: bool = True) -> Spelled:
    """Not `whole` for the start of an address, where `example.com` has no slash yet."""
    typed = typed.strip()
    if typed.startswith("/"):
        return Spelled("", ascii_path(typed))
    try:
        key = page_key(page_address(typed))[0]
    except Refused:
        return Spelled(typed)
    host_only = "/" not in typed.split("://", 1)[-1]
    return Spelled(ascii_path(key.rstrip("/") if host_only and not whole else key))


def ascii_path(text: str) -> str:
    """As Google writes an address: anything but plain letters is in percent."""
    return text if text.isascii() else quote(text, safe="/%?=&:;,+@!$'()*~#[]")
