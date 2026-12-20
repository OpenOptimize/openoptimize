"""Finding a site's page addresses from its sitemaps and `robots.txt`.

Plain reads only: nothing here is ever paid for. Every file is cached on disk for a day,
so finding pages twice in one day reads each file once. A sitemap is cached as the
addresses it lists, not as the file, so what the cache holds grows with the addresses.
Every address, the sitemaps' own included, passes the import's checks before it is read,
and every redirect is checked again (decision 0034).
"""

from __future__ import annotations

import gzip
import io
import re
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

import httpx

from . import cache, fetch

KIND = "site-file"
SITEMAP_KIND = "site-sitemap"
MAX_AGE = 24 * 60 * 60
# A sitemap may hold 50,000 addresses and 50 MB uncompressed (sitemaps.org).
MAX_UNZIPPED = 50 * 1024 * 1024
# How many sitemap files one run reads, indexes included, and how deep indexes nest.
MAX_FILES = 1_000
MAX_DEPTH = 4
# How many page addresses one run holds. Each sitemap may list 50,000, so a thousand files
# could list fifty million: far more than one job should hold in memory. A site this large
# is read up to here, and its other pages are kept as they were.
MAX_ADDRESSES = 500_000

_DOCUMENT_TYPE = re.compile(rb"<!(?:DOCTYPE|ENTITY)", re.IGNORECASE)
_ENCODING = re.compile(rb"(?:\xef\xbb\xbf)?\s*<\?xml[^>]*?encoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']")
_ASCII_LIKE = {
    b"utf-8",
    b"utf8",
    b"us-ascii",
    b"ascii",
    b"iso-8859-1",
    b"latin-1",
    b"latin1",
    b"windows-1252",
}
_LEADING = re.compile(rb"(?:\xef\xbb\xbf)?\s*")


class Unreadable(Exception):
    """A file that a plain read could not get, or could not make sense of. `status` is the
    site's HTTP answer when it gave one."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Found:
    """What one run found: the addresses in the order first seen, and what went wrong."""

    addresses: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    sitemaps_read: int = 0
    from_cache: int = 0
    # False when a file could not be read or a limit stopped the run: then a page missing
    # from `addresses` may still be listed somewhere this run did not see.
    complete: bool = True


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


def _status(error: Exception) -> int | None:
    message = str(error)
    if message.startswith("HTTP ") and message[5:].isdigit():
        return int(message[5:])
    return None


def _read(url: str) -> bytes:
    try:
        body, _final, _type = fetch.read_site_file(url, accept="application/xml,text/xml,text/plain,*/*")
    except httpx.HTTPError as e:
        raise Unreadable(_reason(e), _status(e)) from e
    return _unzipped(body) if body[:2] == b"\x1f\x8b" else body


def read_file(url: str) -> tuple[str, bool]:
    """The text of a file on the site, and whether it came from the day's cache. Raises
    `fetch.Blocked` for an address that is not public and `Unreadable` for the rest. A
    failure is not cached: the next run tries again."""
    key = fetch.cache_key(url)
    hit = cache.get(KIND, key, max_age=MAX_AGE)
    if isinstance(hit, dict) and isinstance(hit.get("text"), str):
        return hit["text"], True
    text = _read(url).decode("utf-8", errors="replace")
    cache.put(KIND, key, {"text": text}, max_age=MAX_AGE)
    return text, False


def read_sitemap(url: str, limit: int | None = None) -> tuple[str, list[str], bool, bool]:
    """A sitemap's kind, the addresses it lists (no more than `limit`), whether it came from
    the day's cache, and whether it was cut short by `limit`. Raises as `read_file` does. A
    sitemap cut short is not cached, so a later run with room for it reads it whole."""
    key = fetch.cache_key(url)
    hit = cache.get(SITEMAP_KIND, key, max_age=MAX_AGE)
    if (
        isinstance(hit, dict)
        and hit.get("kind") in ("sitemapindex", "urlset")
        and isinstance(hit.get("addresses"), list)
    ):
        listed = [a for a in hit["addresses"] if isinstance(a, str)]
        cut = limit is not None and len(listed) > limit
        return hit["kind"], listed[:limit] if cut else listed, True, cut
    kind, listed = parse(_read(url), None if limit is None else limit + 1)
    if limit is not None and len(listed) > limit:
        return kind, listed[:limit], False, True
    cache.put(SITEMAP_KIND, key, {"kind": kind, "addresses": listed}, max_age=MAX_AGE)
    return kind, listed, False, False


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse(data: bytes | str, limit: int | None = None) -> tuple[str, list[str]]:
    """Whether the file is a sitemap index or a list of pages, and the addresses in it, no
    more than `limit`. Read as it goes, so a large file is never held as one tree."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    # The document-type check below reads bytes, so it only works for an encoding that
    # spells `<!DOCTYPE` in ASCII. Sitemaps must be UTF-8 (sitemaps.org).
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data[:4]:
        raise Unreadable("the sitemap is not UTF-8")
    declared = _ENCODING.match(data)
    if declared and declared.group(1).lower() not in _ASCII_LIKE:
        raise Unreadable("the sitemap is not UTF-8")
    # A document type can define entities that expand without end; a sitemap never needs one.
    if _DOCUMENT_TYPE.search(data):
        raise Unreadable("the sitemap declares a document type, which is not allowed")
    source = io.BytesIO(data)
    # An XML declaration must come first, but some sites put a blank line before it.
    match = _LEADING.match(data)
    source.seek(match.end() if match else 0)
    kind = ""
    found: list[str] = []
    depth = 0
    try:
        for event, element in ElementTree.iterparse(source, events=("start", "end")):
            if event == "start":
                depth += 1
                if depth == 1:
                    kind = _local(element.tag)
                    if kind not in ("sitemapindex", "urlset"):
                        raise Unreadable("the file is not a sitemap")
                continue
            depth -= 1
            # A <loc> in an entry: the root, then <url> or <sitemap>, then <loc>.
            if depth == 2 and _local(element.tag) == "loc" and element.text and element.text.strip():
                found.append(element.text.strip())
                if limit is not None and len(found) >= limit:
                    break
            elif depth == 1:
                element.clear()
    except ElementTree.ParseError as e:
        raise Unreadable("the file is not a sitemap") from e
    if not kind:
        raise Unreadable("the file is not a sitemap")
    return kind, found


def _nothing_allowed(url: str) -> RobotFileParser:
    parser = RobotFileParser(url)
    parser.disallow_all = True
    return parser


def robots(home: str) -> tuple[RobotFileParser | None, list[str], str | None]:
    """The home host's `robots.txt`: its rules, the sitemaps it names, and a problem if it
    could not be read. As RFC 9309 says: a file the site answers 4xx for means everything
    is allowed and no sitemaps, and one it fails to serve (5xx, or no answer) means nothing
    is allowed until it can be read."""
    parts = urlsplit(home)
    url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        text, _ = read_file(url)
    except fetch.Blocked:
        return None, [], "robots.txt: not a public address"
    except Unreadable as e:
        if e.status is not None and 400 <= e.status < 500:
            return None, [], None
        return (
            _nothing_allowed(url),
            [],
            f"robots.txt could not be read ({e}). Try again later.",
        )
    parser = RobotFileParser(url)
    parser.parse(text.splitlines())
    named = [
        line.split(":", 1)[1].strip()
        for line in text.splitlines()
        if line.strip().lower().startswith("sitemap:")
    ]
    return parser, [n for n in named if n], None


def discover(
    sitemaps: list[str],
    allowed: Callable[[str], bool] = lambda _url: True,
    tick: Callable[[], None] = lambda: None,
) -> Found:
    """Every page address the sitemaps list, following indexes. `allowed` says whether a
    sitemap may be read at all (robots.txt, when the site follows it). `tick` is called
    before each file, so a long run can show it is still alive."""
    found = Found()
    seen_files: set[str] = set()
    seen_pages: set[str] = set()
    queue: list[tuple[str, int, str]] = []
    queued: set[str] = set()

    def add(url: str, depth: int) -> None:
        # Each file once, so `queue` holds only files still to read and the budget left
        # for an index's children is exact.
        key = fetch.cache_key(url)
        if key not in seen_files and key not in queued:
            queued.add(key)
            queue.append((url, depth, key))

    for url in sitemaps:
        add(url, 0)
    tried = 0
    while queue:
        url, depth, key = queue.pop(0)
        queued.discard(key)
        seen_files.add(key)
        if not allowed(url):
            found.problems.append(f"{url}: robots.txt asks not to read it")
            found.complete = False
            continue
        # Every file tried counts, read or not, so sitemaps that all time out still end.
        if tried >= MAX_FILES:
            found.problems.append(f"Stopped after trying {MAX_FILES:,} sitemap files.")
            found.complete = False
            break
        tried += 1
        tick()
        room = MAX_ADDRESSES - len(found.addresses)
        files_left = max(MAX_FILES - tried - len(queue), 0)
        try:
            kind, addresses, cached, cut = read_sitemap(url, max(room, files_left))
        except fetch.Blocked:
            found.problems.append(f"{url}: not a public address")
            found.complete = False
            continue
        except Unreadable as e:
            found.problems.append(f"{url}: {e}")
            found.complete = False
            continue
        found.sitemaps_read += 1
        found.from_cache += cached
        if kind == "sitemapindex":
            if depth + 1 > MAX_DEPTH:
                found.problems.append(f"{url}: sitemap indexes nested too deep")
                found.complete = False
                continue
            # Each child once, by the spelling the cache uses, and only if not read or queued.
            fresh: dict[str, str] = {}
            for child in addresses:
                child_key = fetch.cache_key(child)
                if child_key not in seen_files and child_key not in queued:
                    fresh.setdefault(child_key, child)
            if cut or len(fresh) > files_left:
                found.problems.append(f"{url}: lists more sitemaps than one run reads")
                found.complete = False
            for child in list(fresh.values())[:files_left]:
                add(child, depth + 1)
            continue
        for address in addresses[:room]:
            if address not in seen_pages:
                seen_pages.add(address)
                found.addresses.append(address)
        if cut or len(addresses) > room:
            found.problems.append(f"Stopped at {MAX_ADDRESSES:,} page addresses.")
            found.complete = False
            break
    return found
