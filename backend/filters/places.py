"""How an address someone types is matched to a page's."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from urllib.parse import quote

from django.db import connection

from sites.addresses import Refused, page_address, page_key

from . import patterns
from .tree import Part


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


def key_of(address: str) -> str:
    return page_key(address)[0]


def address_test(part: Part) -> Callable[[str, str], bool]:
    """Whether an address, given with its key, passes, before any "not". Not for patterns."""
    typed = [spelled(value, whole=part.test != "starts_with") for value in part.values]
    if part.test in ("is", "in"):
        keys, paths = {s.key for s in typed if s.key}, {s.path for s in typed if s.path}

        def one_of(_address: str, key: str) -> bool:
            key = ascii_path(key)
            return key in keys or (bool(paths) and path_of(key) in paths)

        return one_of
    if part.test == "starts_with":
        starts = tuple(s.key.casefold() for s in typed if s.key)
        under = tuple(s.path.casefold() for s in typed if s.path)

        def begins(_address: str, key: str) -> bool:
            key = ascii_path(key).casefold()
            return key.startswith(starts) or (bool(under) and path_of(key).startswith(under))

        return begins
    values = [ascii_path(value).casefold() for value in part.values]
    return lambda address, _key: any_of(part, ascii_path(address).casefold(), values)


def path_of(key: str) -> str:
    return key[key.find("/") :] if "/" in key else ""


def any_of(part: Part, text: str, values: list[str]) -> bool:
    tests = {"contains": str.__contains__, "starts_with": str.startswith, "ends_with": str.endswith}
    return any(tests[part.test](text, value) for value in values)


def matching(texts: Collection[str], written: Collection[str]) -> set[str]:
    """Those of the texts any of the patterns is found in, told by Postgres."""
    found: set[str] = set()
    with connection.cursor() as cursor:
        for one in written:
            pattern = patterns.read(one)
            sign = "~" if pattern.capitals else "~*"
            cursor.execute(
                f"SELECT t FROM unnest(%s::text[]) AS t WHERE t {sign} %s", [list(texts), pattern.text]
            )
            found.update(text for (text,) in cursor.fetchall())
    return found
