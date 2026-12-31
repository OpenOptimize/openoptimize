"""What is kept of a log: crawlers' requests for the site's own addresses, and nothing else. See
docs/decisions/0185.

People's requests are dropped here, before anything is stored. So is every user agent and IP
address.
"""

from __future__ import annotations

import hashlib
import posixpath
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from urllib.parse import quote, urlsplit
from uuid import UUID

from django.utils import timezone

from sites.addresses import has_control
from sites.finding import Rules
from sites.models import ADDRESS_MAX, Site, SiteScope

from . import known
from .models import CrawlerLog
from .reading import Line, line_of, moment, split_target, whole

# A log from longer ago than this is taken to have a wrong clock.
OLDEST = timedelta(days=3 * 366)
# Clocks differ a little, and a log can be written ahead of UTC with no zone in it.
AHEAD = timedelta(days=1)
SIZE_MAX = 2**50
# How many of a query's names are kept, and how long each can be.
QUERY_NAMES = 12
QUERY_NAME_MAX = 40
_NAME = re.compile(r"^[A-Za-z0-9_.~%\[\]-]+$")
# What a page can end in. Anything else with an ending is a file: a picture, a script, a feed.
_PAGE_ENDINGS = {"", ".html", ".htm", ".xhtml", ".shtml", ".php", ".asp", ".aspx", ".jsp", ".jspx", ".cfm"}
_ENDING = re.compile(r"^\.[a-z0-9]{1,8}$", re.I)


@dataclass(slots=True)
class Counts:
    """What became of each line."""

    lines: int = 0
    kept: int = 0
    # Not from a crawler, so dropped.
    people: int = 0
    # A second line for a request that has one already: `reading._inner`.
    inner: int = 0
    # For an address the site doesn't cover.
    outside: int = 0
    # From the future, or too long ago.
    dates: int = 0
    unreadable: int = 0

    def out(self) -> dict:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Request:
    at: int
    host: str
    path: str
    query: str
    status: int
    crawler: str
    size: int | None
    # What tells it from every other request: `_same`.
    same: str

    def row(self) -> list:
        """As a batch stores it: `Request(*row)` gives it back."""
        return [getattr(self, name) for name in self.__slots__]


def is_page(path: str) -> bool:
    """Whether the address is one a person could read, going by how it ends."""
    ending = posixpath.splitext(path.partition("?")[0])[1]
    return ending.lower() in _PAGE_ENDINGS or not _ENDING.match(ending)


def bare_query(query: str) -> str:
    """The names in a query without their values, in order. Values are where names, addresses and
    sign-in codes are, and a crawler can make up as many as it likes."""
    names = {part.partition("=")[0] for part in re.split("[&;]", query) if part}
    kept = sorted(n for n in names if len(n) <= QUERY_NAME_MAX and _NAME.match(n))
    return "&".join(kept[:QUERY_NAMES]) or ("…" if names else "")


def _twin(host: str) -> str:
    return host.removeprefix("www.") if host.startswith("www.") else f"www.{host}"


class Sieve:
    """What a site keeps. Made once for each batch or file, as it reads what the site covers."""

    def __init__(self, log: CrawlerLog, site: Site) -> None:
        scopes = list(SiteScope.objects.in_workspace(log.workspace_id).filter(site=site))
        self.rules = Rules(scopes, [], [], {})
        self.hosts = {host for host, _path in self.rules.covers}
        self.home = (urlsplit(site.home).hostname or "").lower()
        now = timezone.now()
        self.first, self.last = now - OLDEST, now + AHEAD
        self.counts = Counts()

    def _covered(self, host: str, path: str) -> bool:
        # The other spelling of the host is the same site, and usually sends people on to it.
        near = host if host in self.hosts else _twin(host)
        # Crawlers ask for robots.txt before anything else, wherever on the host the site is.
        return near in self.hosts and (path == "/robots.txt" or self.rules.in_scope(near, path))

    def take(self, raw: bytes | None) -> Request | None:
        self.counts.lines += 1
        line = None if raw is None else line_of(raw)
        if line is None:
            self.counts.unreadable += 1
            return None
        crawler = known.recognize(line.agent)
        if crawler is None:
            self.counts.people += 1
            return None
        if line.inner:
            self.counts.inner += 1
            return None
        return self._request(line, crawler)

    def _request(self, line: Line, crawler: str) -> Request | None:
        found = split_target(line.target, line.host)
        at, status = moment(line.at), whole(line.status, 599)
        if found is None or at is None or status is None or status < 100:
            self.counts.unreadable += 1
            return None
        host, path, query = found
        try:
            # A letter outside ASCII, or a space, as an address spells it.
            path = quote(path, safe="/%:@!$&'()*+,;=-._~")
        except UnicodeError:
            path = "\0"
        host = (host or self.home).lower()
        if (
            has_control(path + query + host)
            or len(path) + len(query) > ADDRESS_MAX
            or not query.isprintable()
        ):
            self.counts.unreadable += 1
            return None
        if not self.first <= at <= self.last:
            self.counts.dates += 1
            return None
        if not self._covered(host, path):
            self.counts.outside += 1
            return None
        self.counts.kept += 1
        return Request(
            int(at.timestamp()),
            host,
            path,
            query,
            status,
            crawler,
            whole(line.size, SIZE_MAX),
            _same(line, at, host, path, query, status),
        )


# Starts what the sender named itself.
_NAMED = "id "


def _uuid(*parts: object) -> UUID:
    text = "\n".join(str(part) for part in parts)
    return UUID(bytes=hashlib.sha256(text.encode("utf-8", "replace")).digest()[:16])


def _same(line: Line, at: datetime, host: str, path: str, query: str, status: int) -> str:
    """The sender's own name for a request, or everything that is always sent with one. Never the
    IP address: whoever has the rest could work it out from this. Nor the size, as a server and
    what sits in front of it count that differently."""
    if line.id:
        return _NAMED + str(_uuid("id", line.id))
    return str(_uuid("fields", int(at.timestamp()), host, path, query, status, line.agent))


def digests(requests: Iterable[Request]) -> list[UUID]:
    """A digest for each. Two alike in one batch are two requests in the same second, not a repeat,
    so each has its own: sent again, the same batch gives the same ones. With a name of its own, one
    that comes twice is a repeat wherever it is."""
    seen: dict[str, int] = {}
    found = []
    for request in requests:
        if request.same.startswith(_NAMED):
            found.append(UUID(request.same.removeprefix(_NAMED)))
            continue
        nth = seen[request.same] = seen.get(request.same, 0) + 1
        found.append(UUID(request.same) if nth == 1 else _uuid(request.same, nth))
    return found


def address_digest(host: str, path: str) -> UUID:
    return _uuid("address", host, path)
