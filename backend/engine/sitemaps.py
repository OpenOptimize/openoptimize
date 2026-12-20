"""Finding a site's page addresses from its sitemaps and `robots.txt`.

Plain reads only: nothing here is ever paid for. Every file is cached on disk for a day,
so finding pages twice in one day reads each file once. Every address, the sitemaps' own
included, passes the import's checks before it is read, and every redirect is checked
again (decision 0034).
"""

from __future__ import annotations

import gzip
import io
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

import httpx

from . import cache, fetch

KIND = "site-file"
MAX_AGE = 24 * 60 * 60
# A sitemap may hold 50,000 addresses and 50 MB uncompressed (sitemaps.org).
MAX_UNZIPPED = 50 * 1024 * 1024
# How many sitemap files one run reads, indexes included, and how deep indexes nest.
MAX_FILES = 1_000
MAX_DEPTH = 4


class Unreadable(Exception):
    """A file that a plain read could not get, or could not make sense of."""


@dataclass
class Found:
    """What one run found: the addresses in the order first seen, and what went wrong."""

    addresses: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    sitemaps_read: int = 0
    from_cache: int = 0


def _unzipped(body: bytes) -> bytes:
    """A gzip file's contents, read no further than the limit."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as unzipped:
            data = unzipped.read(MAX_UNZIPPED + 1)
    except (OSError, EOFError, zlib.error) as e:
        raise Unreadable("the compressed sitemap could not be opened") from e
    if len(data) > MAX_UNZIPPED:
        raise Unreadable("the sitemap is larger than 50 MB")
    return data


def _reason(error: Exception) -> str:
    message = str(error)
    if message.startswith("HTTP "):
        return f"the site answered {message.removeprefix('HTTP ')}"
    if "too large" in message.lower():
        return "the file is larger than 10 MB"
    return "the site could not be reached"


def read_file(url: str) -> tuple[str, bool]:
    """The text of a file on the site, and whether it came from the day's cache. Raises
    `fetch.Blocked` for an address that is not public and `Unreadable` for the rest. A
    failure is not cached: the next run tries again."""
    key = fetch.cache_key(url)
    hit = cache.get(KIND, key, max_age=MAX_AGE)
    if isinstance(hit, dict) and isinstance(hit.get("text"), str):
        return hit["text"], True
    try:
        body, _final, _type = fetch.read_site_file(url, accept="application/xml,text/xml,text/plain,*/*")
    except httpx.HTTPError as e:
        raise Unreadable(_reason(e)) from e
    if body[:2] == b"\x1f\x8b":
        body = _unzipped(body)
    text = body.decode("utf-8", errors="replace")
    cache.put(KIND, key, {"text": text}, max_age=MAX_AGE)
    return text, False


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse(text: str) -> tuple[str, list[str]]:
    """Whether the file is a sitemap index or a list of pages, and the addresses in it."""
    # A document type can define entities that expand without end; a sitemap never needs one.
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise Unreadable("the sitemap declares a document type, which is not allowed")
    try:
        root = ElementTree.fromstring(text.lstrip("\ufeff \r\n\t"))
    except ElementTree.ParseError as e:
        raise Unreadable("the file is not a sitemap") from e
    kind = _local(root.tag)
    if kind not in ("sitemapindex", "urlset"):
        raise Unreadable("the file is not a sitemap")
    found = []
    for entry in root:
        for child in entry:
            if _local(child.tag) == "loc" and child.text and child.text.strip():
                found.append(child.text.strip())
    return kind, found


def robots(home: str) -> tuple[RobotFileParser | None, list[str], str | None]:
    """The home host's `robots.txt`: its rules, the sitemaps it names, and a problem if it
    could not be read. A missing file means everything is allowed and no sitemaps."""
    parts = urlsplit(home)
    url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        text, _ = read_file(url)
    except fetch.Blocked:
        return None, [], "robots.txt: not a public address"
    except Unreadable as e:
        if "answered 404" in str(e) or "answered 410" in str(e):
            return None, [], None
        return None, [], f"robots.txt: {e}"
    parser = RobotFileParser(url)
    parser.parse(text.splitlines())
    named = [
        line.split(":", 1)[1].strip()
        for line in text.splitlines()
        if line.strip().lower().startswith("sitemap:")
    ]
    return parser, [n for n in named if n], None


def discover(sitemaps: list[str], allowed: Callable[[str], bool] = lambda _url: True) -> Found:
    """Every page address the sitemaps list, following indexes. `allowed` says whether a
    sitemap may be read at all (robots.txt, when the site follows it)."""
    found = Found()
    seen_files: set[str] = set()
    seen_pages: set[str] = set()
    queue = [(url, 0) for url in sitemaps]
    while queue:
        url, depth = queue.pop(0)
        key = fetch.cache_key(url)
        if key in seen_files:
            continue
        seen_files.add(key)
        if found.sitemaps_read >= MAX_FILES:
            found.problems.append(f"Stopped after reading {MAX_FILES} sitemap files.")
            break
        if not allowed(url):
            found.problems.append(f"{url}: robots.txt asks not to read it")
            continue
        try:
            text, cached = read_file(url)
            kind, addresses = parse(text)
        except fetch.Blocked:
            found.problems.append(f"{url}: not a public address")
            continue
        except Unreadable as e:
            found.problems.append(f"{url}: {e}")
            continue
        found.sitemaps_read += 1
        found.from_cache += cached
        if kind == "sitemapindex":
            if depth + 1 > MAX_DEPTH:
                found.problems.append(f"{url}: sitemap indexes nested too deep")
                continue
            queue.extend((child, depth + 1) for child in addresses)
            continue
        for address in addresses:
            if address not in seen_pages:
                seen_pages.add(address)
                found.addresses.append(address)
    return found
