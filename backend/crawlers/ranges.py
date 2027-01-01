"""The lists of addresses that crawlers' makers publish, and reading whether one is in them.

A maker's method is data, in `data/checks.json`. Docs: docs/decisions/0186.
"""

from __future__ import annotations

import json
import tomllib
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from pathlib import Path

FILE = Path(__file__).parent / "data" / "checks.json"
# A list of more than this, or with a range wider than these, is broken or has been tampered with:
# it could pass anyone off as the crawler.
ENTRIES_MAX = 50_000
WIDEST = {4: 8, 6: 19}
_NAMES = ("ipv4Prefix", "ipv6Prefix", "ip_prefix", "ipv6_prefix")


@dataclass(frozen=True, slots=True)
class Method:
    """How a maker says its crawler can be checked."""

    source: str
    lists: tuple[str, ...]
    # What its address's own name looks like: reverse DNS, then forward again.
    names: tuple[str, ...]
    # Ranges its docs give in words, with no file to read.
    prefixes: tuple[str, ...]
    # False when the maker says there are others, so not being in them proves nothing.
    complete: bool


@cache
def _said() -> dict:
    return json.loads(FILE.read_text("utf-8"))


@cache
def methods() -> dict[str, Method]:
    return {
        crawler: Method(
            row["source"],
            tuple(row.get("lists", ())),
            tuple(row.get("names", ())),
            tuple(row.get("prefixes", ())),
            row["complete"],
        )
        for crawler, row in _said()["crawlers"].items()
    }


def address_of(name: str) -> str:
    """Where a list is published. What follows a `#` is the part of the file that is meant."""
    return _said()["lists"][name]


def parse(body: bytes, part: str = "") -> list[str]:
    """The ranges in a published list: JSON in any of the shapes makers use, one on each line, or a
    named set in a SAIL file. Raises ValueError for anything else, and for one too wide to be real."""
    text = body.decode("utf-8-sig")
    if part:
        sets = [s for s in tomllib.loads(text).get("prefix_sets", []) if s.get("name") == part]
        found = [p for s in sets for key in ("ipv4_prefixes", "ipv6_prefixes") for p in s.get(key, [])]
    elif text.lstrip().startswith("{"):
        rows = json.loads(text).get("prefixes")
        if not isinstance(rows, list):
            raise ValueError("no prefixes")
        found = [row[name] for row in rows if isinstance(row, dict) for name in _NAMES if row.get(name)]
    else:
        found = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]
    if not 0 < len(found) <= ENTRIES_MAX:
        raise ValueError(f"{len(found)} entries")
    ranges = [ip_network(entry, strict=False) for entry in found]
    if any(r.prefixlen < WIDEST[r.version] for r in ranges):
        raise ValueError("a range too wide to be a crawler's")
    return sorted({str(r) for r in ranges})


class Ranges:
    """Ranges to look addresses up in, quick however many there are."""

    def __init__(self, entries: Iterable[str]) -> None:
        self._held: dict[tuple[int, int], set[int]] = defaultdict(set)
        for entry in entries:
            r = ip_network(entry, strict=False)
            self._held[r.version, r.max_prefixlen - r.prefixlen].add(
                int(r.network_address) >> r.max_prefixlen - r.prefixlen
            )

    def __contains__(self, ip: IPv4Address | IPv6Address) -> bool:
        return any(v == ip.version and int(ip) >> shift in held for (v, shift), held in self._held.items())


def plain(text: str) -> IPv4Address | IPv6Address | None:
    """The address, with an IPv4 one dressed as IPv6 undressed, or None if it isn't one."""
    try:
        ip = ip_address(text.strip())
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip
