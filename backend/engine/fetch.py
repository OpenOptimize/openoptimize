"""Fetch a page's HTML. A plain request first; Firecrawl only if that fails."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import math
import os
import re
import socket
import time
import tomllib
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from . import cache, meter, providers

# The page that says what is read, how to allow it and how to block it.
BOT_GUIDE = "https://docs.openoptimize.io/read-your-site/"
# Kept to what a header and a robots.txt line can carry.
_INSTALL_NAME = re.compile(r"[^A-Za-z0-9 ._-]")


def _version() -> str:
    try:
        with (Path(__file__).resolve().parents[1] / "pyproject.toml").open("rb") as f:
            return str(tomllib.load(f)["project"]["version"])
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "dev"


def user_agent(install: str | None = None) -> str:
    """Who is reading: `OpenOptimizeBot/<version> (+<guide>)`. A self-hosted install can add
    its name (`OPENOPTIMIZE_INSTALL_NAME`), so a site can tell one install from another.
    The first word is the name robots.txt rules match, so `User-agent: OpenOptimizeBot`
    reaches every install."""
    install = os.environ.get("OPENOPTIMIZE_INSTALL_NAME", "") if install is None else install
    name = " ".join(_INSTALL_NAME.sub("", install).split())[:60]
    return f"OpenOptimizeBot/{_version()} (+{BOT_GUIDE}{f'; {name}' if name else ''})"


USER_AGENT = user_agent()
MAX_BYTES = 4_000_000
MAX_REDIRECTS = 5
UNRESOLVED = "Host does not resolve"
IMPORT_CACHE = "page-import"
IMPORT_MAX_AGE = 24 * 60 * 60
IMPORT_DIRECT_TIMEOUT = 8
IMPORT_FALLBACK_TIMEOUT = 12
# The whole of one direct read of an address a person typed. The timeouts on the request only
# apply between chunks, so without this a page that trickles could hold a worker for hours.
TYPED_DIRECT_TIMEOUT = 20
_FALLBACK_RESPONSE_SECONDS = 2
# This Azure platform endpoint looks like a globally routable IPv4 address.
_AZURE_WIRESERVER = ipaddress.IPv4Address("168.63.129.16")
# asyncio.run waits for its default executor at shutdown. A timed-out system
# DNS lookup can finish in this pool without holding up the request. Leave room
# for new imports while the system resolver finishes several slow lookups.
_IMPORT_DNS = ThreadPoolExecutor(max_workers=16, thread_name_prefix="page-dns")
# Reads from a shared cache, for the same reason: one that stalls past an import's
# deadline finishes here without holding up the request.
_CACHE_READS = ThreadPoolExecutor(max_workers=16, thread_name_prefix="cache-read")
# What one Firecrawl credit costs on the entry paid plan, for the spend tally.
FIRECRAWL_USD_PER_CREDIT = 0.001


@dataclass
class Fetched:
    url: str
    html: str | None
    via: str  # "direct", "firecrawl" or "none"
    error: str | None
    cached: bool = False
    final_url: str | None = None
    # For a paid read: "paid", "none" (nothing was charged), or "maybe" (the request went
    # and no answer came, so it may have been charged). Empty for any other read.
    charge: str = ""


class Blocked(ValueError):
    pass


class _PageTooLarge(httpx.HTTPError):
    pass


def web_url(url: str, *, standard_ports: bool = False) -> httpx.URL:
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, ValueError) as e:
        raise Blocked("Invalid web address") from e
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise Blocked("Not an http(s) address")
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise Blocked("Invalid port")
    if standard_ports and parsed.port not in (None, 80, 443):
        raise Blocked("Only standard web ports are allowed")
    return parsed


def added_address(text: str) -> str:
    """A page address a person typed, checked before it is kept, without its fragment.

    The rules are those of a page import. What a name resolves to is checked when the
    page is read (`check_public`), as it can change in between.
    """
    address = web_url(text.strip(), standard_ports=True)
    host = address.raw_host.decode("ascii")
    if address.userinfo:
        raise Blocked("Address contains credentials")
    try:
        public = is_public(host)
    except ValueError:
        public = not private_name(host)
    if not public:
        raise Blocked("Address is not public")
    return str(address.copy_with(fragment=None))


def page_key(url: str) -> str:
    """The same for addresses that almost always give the same page: with or without
    `www.`, a slash at the end or a fragment, and over http or https."""
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, ValueError):
        return url
    path, _, query = parsed.raw_path.decode("ascii").partition("?")
    port = f":{parsed.port}" if parsed.port not in (None, 80, 443) else ""
    host = parsed.host.lower().removeprefix("www.")
    return f"{host}{port}{path.rstrip('/')}{'?' if query else ''}{query}"


PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")


def private_name(host: str) -> bool:
    """Whether a host name can only mean a machine on a private network: one with no dot,
    such as `localhost` or `intranet`, or one under a suffix kept for private use."""
    host = host.lower().rstrip(".")
    return "." not in host or host.endswith(PRIVATE_SUFFIXES)


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return is_public(str(ip.ipv4_mapped))
        if ip.is_site_local or ip.scope_id:
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and ip != _AZURE_WIRESERVER


def check_public(url: str, *, standard_ports: bool = False) -> list[str]:
    """Refuse anything that is not a public http(s) address (SSRF guard).

    Returns the addresses the name resolved to, IPv4 first. The request must go to
    one of these and not look the name up again: a name can be made to answer with
    a public address for the check and a private one a moment later.
    """
    if standard_ports:
        address = web_url(url, standard_ports=True)
        hostname = address.raw_host.decode("ascii")
        if ":" not in hostname and private_name(hostname):
            raise Blocked("Address is not public")
        scheme, port = address.scheme, address.port
    else:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise Blocked("Not an http(s) address")
        hostname, scheme, port = parts.hostname, parts.scheme, parts.port
    try:
        infos = socket.getaddrinfo(
            hostname, port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM
        )
    except (socket.gaierror, UnicodeError) as e:
        raise Blocked(UNRESOLVED) from e
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if standard_ports:
        allowed = bool(addresses) and all(map(is_public, addresses))
    else:
        allowed = all(ipaddress.ip_address(address).is_global for address in addresses)
    if not allowed:
        raise Blocked("Address is not public")
    return sorted(addresses, key=lambda address: ":" in address)


async def _resolve(url: str, standard_ports: bool) -> list[str]:
    return await asyncio.get_running_loop().run_in_executor(
        _IMPORT_DNS if standard_ports else None, partial(check_public, url, standard_ports=standard_ports)
    )


def pinned_request(url: str, address: str) -> tuple[httpx.URL, dict[str, str], dict[str, str]]:
    """The same request aimed at one checked address: where to send it, the Host
    header, and the name the certificate must still match."""
    named = httpx.URL(url)
    host = named.raw_host.decode("ascii")
    extensions = {} if host == address else {"sni_hostname": host}
    return (
        named.copy_with(host=address, username=None, password=None),
        {"Host": named.netloc.decode("ascii")},
        extensions,
    )


async def _send_pinned(
    client: httpx.AsyncClient,
    url: str,
    addresses: list[str],
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, object] | None = None,
) -> httpx.Response:
    """Send the request to the first checked address that accepts a connection."""
    for i, address in enumerate(addresses):
        target, host, extensions = pinned_request(url, address)
        request = client.build_request(
            method, target, headers={**(headers or {}), **host}, extensions=extensions, json=payload
        )
        try:
            return await client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if i == len(addresses) - 1:
                raise
    raise httpx.ConnectError("No address to connect to")


async def _body(response: httpx.Response, limit: int, *, identity_only: bool) -> bytearray:
    if identity_only and response.headers.get("content-encoding", "identity").strip().lower() != "identity":
        raise httpx.HTTPError("Unsupported content encoding")
    body = bytearray()
    chunks = response.aiter_raw() if identity_only else response.aiter_bytes()
    async for chunk in chunks:
        if len(body) + len(chunk) > limit:
            raise _PageTooLarge("Page too large")
        body.extend(chunk)
    return body


async def _direct(url: str, *, for_import: bool = False) -> tuple[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en",
    }
    options = {}
    if for_import:
        headers["Accept-Encoding"] = "identity"
        # Two hosts on the same checked IP may need different TLS connections.
        options["limits"] = httpx.Limits(max_keepalive_connections=0)
    async with httpx.AsyncClient(
        follow_redirects=False,
        trust_env=not for_import,
        timeout=httpx.Timeout(IMPORT_DIRECT_TIMEOUT / 2) if for_import else httpx.Timeout(20, connect=10),
        headers=headers,
        **options,
    ) as client:
        for hop in range(MAX_REDIRECTS + 1):
            response = await _send_pinned(client, url, await _resolve(url, for_import))
            try:
                if response.is_redirect and response.headers.get("location"):
                    location = response.headers["location"]
                    if for_import:
                        try:
                            destination = web_url(url).join(location)
                        except (httpx.InvalidURL, ValueError) as e:
                            raise Blocked("Invalid redirect address") from e
                        url = str(destination.copy_with(username=None, password=None, fragment=None))
                        # Even a redirect beyond the hop limit must pass validation before fallback.
                        if hop == MAX_REDIRECTS:
                            await _resolve(url, True)
                    else:
                        url = urljoin(url, location)
                    continue
                if response.status_code != 200:
                    raise httpx.HTTPError(f"HTTP {response.status_code}")
                if "html" not in response.headers.get("content-type", "html"):
                    raise httpx.HTTPError("Not an HTML page")
                body = await _body(response, MAX_BYTES, identity_only=for_import)
                return body.decode(response.encoding or "utf-8", errors="replace"), url
            finally:
                await response.aclose()
        raise httpx.HTTPError("Too many redirects")


SITE_FILE_MAX_BYTES = 10_000_000


async def _site_file(url: str, accept: str, limit: int) -> tuple[bytes, str, str]:
    """One plain read of a file on someone's site, with the import's checks (decision 0034):
    a public address on a standard port, looked up once and connected to as checked, and
    every redirect checked again before it is followed. Never paid for."""
    headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Encoding": "identity"}
    async with httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(20, connect=10),
        headers=headers,
        limits=httpx.Limits(max_keepalive_connections=0),
    ) as client:
        for _hop in range(MAX_REDIRECTS + 1):
            response = await _send_pinned(client, url, await _resolve(url, True))
            try:
                if response.is_redirect and response.headers.get("location"):
                    try:
                        destination = web_url(url).join(response.headers["location"])
                    except (httpx.InvalidURL, ValueError) as e:
                        raise Blocked("Invalid redirect address") from e
                    url = str(destination.copy_with(username=None, password=None, fragment=None))
                    continue
                if response.status_code != 200:
                    raise httpx.HTTPError(f"HTTP {response.status_code}")
                body = await _body(response, limit, identity_only=True)
                return bytes(body), url, response.headers.get("content-type", "")
            finally:
                await response.aclose()
        raise httpx.HTTPError("Too many redirects")


def read_site_file(
    url: str, *, accept: str = "*/*", limit: int = SITE_FILE_MAX_BYTES, seconds: float | None = None
) -> tuple[bytes, str, str]:
    """The bytes of a file such as a sitemap or `robots.txt`, the address it was finally
    read from and its content type. Raises `Blocked` for an address that is not public,
    and `httpx.HTTPError` for one that could not be read, or not within `seconds` in all."""

    async def whole() -> tuple[bytes, str, str]:
        try:
            return await asyncio.wait_for(_site_file(url, accept, limit), seconds)
        except TimeoutError as e:
            raise httpx.ReadTimeout("It took too long") from e

    return asyncio.run(whole())


@dataclass
class SiteRead:
    """One plain read of a page of the user's own site, for the site index (issue #259).

    `status` is the last answer's code, or None when no answer came. `hops` are the addresses
    that redirected, in order, starting with the one asked for; `address` is where the read
    ended. A 304 means the page has not changed since the `etag` or `last_modified` sent."""

    status: int | None
    address: str
    hops: list[str]
    html: str | None = None
    etag: str = ""
    last_modified: str = ""
    robots: str = ""  # the X-Robots-Tag header
    error: str | None = None
    # True when a redirect led to an address the site's rules say not to read: never asked for.
    stopped: bool = False


def _site_page(
    url: str,
    etag: str,
    last_modified: str,
    allowed: Callable[[str], bool] | None,
    pace: Callable[[], AbstractContextManager[None]] | None,
) -> SiteRead:
    # Only the address last read can answer "not modified": a redirect's destination is
    # another page, whose own validators may match by chance.
    conditional = {}
    if etag:
        conditional["If-None-Match"] = etag
    if last_modified:
        conditional["If-Modified-Since"] = last_modified
    hops: list[str] = []
    # Cookies a redirect sets go with the next request, as one client's would.
    jar = httpx.Cookies()
    for _hop in range(MAX_REDIRECTS + 1):
        # Each address is checked before it is asked for, redirects included (decision 0034),
        # and every request keeps to the site's pace.
        address = asyncio.run(_resolve(url, True))
        # The request goes in the site's turn, taken after the lookup so a slow lookup never
        # shortens the gap, and outside the event loop so it can use the database (issue #303).
        with pace() if pace is not None else nullcontext():
            read, destination = asyncio.run(
                _site_request(url, address, conditional if not hops else None, hops, jar)
            )
        if destination is None:
            return read
        hops.append(url)
        url = destination
        if allowed is not None and not allowed(url):
            return SiteRead(read.status, url, hops, error="Redirects where it may not read", stopped=True)
    # Never asked for, but handed on to the paid fallback: it must pass the same check.
    asyncio.run(_resolve(url, True))
    return SiteRead(None, url, hops, error="Too many redirects")


async def _site_request(
    url: str, address: list[str], conditional: dict[str, str] | None, hops: list[str], jar: httpx.Cookies
) -> tuple[SiteRead, str | None]:
    """One request for a page of the user's site: what it answered, and where it redirects
    to when it does (with a `SiteRead` holding only the redirect's status). Cookies it sets
    are added to `jar`."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en",
        "Accept-Encoding": "identity",
    }
    async with httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(20, connect=10),
        headers=headers,
        limits=httpx.Limits(max_keepalive_connections=0),
        cookies=jar,
    ) as client:
        response = await _send_pinned(client, url, address, headers=conditional)
        # Replaced whole, so a cookie the answer deleted is gone from the next request too.
        jar.clear()
        jar.update(client.cookies)
        try:
            if response.is_redirect and response.headers.get("location"):
                try:
                    destination = web_url(url).join(response.headers["location"])
                except (httpx.InvalidURL, ValueError) as e:
                    raise Blocked("Invalid redirect address") from e
                to = str(destination.copy_with(username=None, password=None, fragment=None))
                return SiteRead(response.status_code, url, list(hops)), to
            read = SiteRead(
                response.status_code,
                url,
                list(hops),
                etag=response.headers.get("etag", "")[:300],
                last_modified=response.headers.get("last-modified", "")[:100],
                robots=response.headers.get("x-robots-tag", "")[:300],
            )
            if response.status_code == 304:
                return read, None
            if response.status_code != 200:
                read.error = f"HTTP {response.status_code}"
                return read, None
            if "html" not in response.headers.get("content-type", "html"):
                read.error = "Not an HTML page"
                return read, None
            try:
                body = await _body(response, MAX_BYTES, identity_only=True)
            except _PageTooLarge:
                # Keep what its headers said, X-Robots-Tag included, for the paid read.
                read.error = "Page too large"
                return read, None
            read.html = body.decode(response.encoding or "utf-8", errors="replace")
            return read, None
        finally:
            await response.aclose()


def read_site_page(
    url: str,
    *,
    etag: str = "",
    last_modified: str = "",
    allowed: Callable[[str], bool] | None = None,
    pace: Callable[[], AbstractContextManager[None]] | None = None,
) -> SiteRead:
    """Read a page of the user's site with a plain request, asking only for a changed page
    when an `etag` or `last_modified` from the last read is given. Never paid for. A redirect
    to an address `allowed` refuses is not followed (`stopped`). Raises `Blocked` for an
    address that is not public. Every request, redirects included, goes inside a turn `pace`
    gives."""
    try:
        return _site_page(url, etag, last_modified, allowed, pace)
    except Blocked:
        raise
    except _PageTooLarge:
        return SiteRead(None, url, [], error="Page too large")
    except (httpx.HTTPError, TimeoutError, ValueError) as e:
        # ValueError: a redirect to a name that cannot be a host, raised from inside the request.
        return SiteRead(None, url, [], error=str(e) or type(e).__name__)


def read_paid(url: str, error: str | None, before_paying: Callable[[], None]) -> Fetched:
    """The page from the paid fallback, for a page of the user's site the plain read could not
    get. The same payment record as a build's read: a page paid for in the last 24 hours, or
    whose payment may have been cut off part way, is not paid for again. Nothing is kept for
    good, so a page read after that day is paid for again rather than served stale.
    `before_paying` runs holding the address's paying lock, right before any request, and
    raises to stop it."""
    with _holding_now(url):
        hit = cache.get(PAID, cache_key(url), max_age=PAID_WINDOW)
        bought = hit is None
        if bought:
            # Only a request that may be paid for needs the go-ahead: a page already paid for
            # in the last day is read from that payment.
            before_paying()
        if hit is not None:
            html, final_url = _clean(hit["html"] or ""), hit.get("final_url") or url
        else:
            try:
                with cache.missed(PAID, cache_key(url)):
                    html, final_url = asyncio.run(_firecrawl(url, deadline=None, mark_first=True))
            except (httpx.HTTPError, TimeoutError, ValueError, KeyError, AttributeError, TypeError) as e:
                refused = isinstance(e, (_NotCharged, httpx.ConnectError, httpx.ConnectTimeout))
                if refused:
                    charge = "none"
                elif isinstance(e, _ChargedNoPage):
                    charge = "paid"  # what it cost is known and recorded
                else:
                    charge = "maybe"
                return Fetched(
                    url,
                    None,
                    "none",
                    f"{error}; {e}" if error else str(e) or type(e).__name__,
                    charge=charge,
                )
    charge = "paid" if bought else "none"
    if not html:
        return Fetched(
            url, None, "none", error or "The page-fetch service could not read the page", charge=charge
        )
    if not bought:
        meter.hit(meter.PAGES, providers.choice("page_fallback"), f"scrape: {url}")
    return Fetched(url, html, "firecrawl", None, final_url=final_url, charge=charge)


def _scrape_reply(body: bytes | bytearray) -> dict:
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("data"), dict):
        raise httpx.HTTPError("Unreadable reply from the page-fetch service")
    return data


def _reported_credits(metadata: dict) -> float | None:
    """Credits the service says it used, or None when it does not say clearly."""
    value = metadata.get("creditsUsed")
    if value is None or isinstance(value, bool):
        return None
    try:
        credits = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return credits if math.isfinite(credits) and credits >= 0 else None


def _credits(metadata: dict) -> float:
    """Credits the service says it used, or one when it does not say clearly."""
    reported = _reported_credits(metadata)
    return 1.0 if reported is None else reported


FIRECRAWL_ENDPOINT = "https://api.firecrawl.dev/v2/scrape"


async def _fallback_addresses(url: str) -> list[str] | None:
    """For an import: the checks `_firecrawl` makes before it sends, made ahead of it.
    The page's address must be public, and the service's address is looked up. Done
    before the last check that the import is still wanted, so nothing slow comes between
    that check and the request. None when there is no key, so no request is made."""
    if not os.environ.get("FIRECRAWL_API_KEY"):
        return None
    await _resolve(url, True)
    return await _resolve(FIRECRAWL_ENDPOINT, True)


class DirectRead(providers.Provider):
    """A plain request from this server. Free, so its cost is always nothing."""

    name = "direct"
    role = "page"

    async def read(self, url: str, *, for_import: bool = False) -> providers.Reply:
        self.check_cache(providers.PAGES, cache_key(url))
        html, final_url = await _direct(url, for_import=for_import)
        return providers.Reply(data=(html, final_url), cost=0.0)


class _ChargedNoPage(httpx.HTTPError):
    """The service answered, charged what it said, and had no page."""


class _NotCharged(httpx.HTTPError):
    """The page-fetch service was not asked, or turned the request away: nothing was paid."""


class Firecrawl(providers.Provider):
    """The page-fetch service, for a page a plain request could not read."""

    name = "firecrawl"
    role = "page_fallback"

    async def read(
        self,
        url: str,
        *,
        deadline: float | None,
        addresses: list[str] | None = None,
        on_charged: Callable[[], None] = lambda: None,
    ) -> providers.Reply:
        """The service's reply, with `data` its JSON. `on_charged` runs once the
        service has accepted the request, so may have charged, before the page
        arrives. An import passes the `deadline` the whole request must meet."""
        self.check_cache(providers.PAID_PAGES, cache_key(url))
        key = os.environ.get("FIRECRAWL_API_KEY")
        if not key:
            raise _NotCharged("No Firecrawl key set")
        endpoint = FIRECRAWL_ENDPOINT
        headers = {"Authorization": f"Bearer {key}"}
        payload: dict[str, object] = {"url": url, "formats": ["rawHtml"], "onlyMainContent": False}
        timeout = IMPORT_FALLBACK_TIMEOUT if deadline is not None else 90
        async with httpx.AsyncClient(timeout=timeout, trust_env=deadline is None) as client:
            if deadline is not None:
                if addresses is None:
                    await _resolve(url, True)
                    addresses = await _resolve(endpoint, True)
                remaining = deadline - asyncio.get_running_loop().time()
                timeout_ms = int((remaining - _FALLBACK_RESPONSE_SECONDS) * 1000)
                if timeout_ms <= 0:
                    raise TimeoutError("Too little time left for the page-fetch service")
                payload["url"] = str(web_url(url).copy_with(username=None, password=None, fragment=None))
                payload["timeout"] = timeout_ms
                headers["Accept-Encoding"] = "identity"
                response = await _send_pinned(
                    client, endpoint, addresses, method="POST", headers=headers, payload=payload
                )
            else:
                request = client.build_request("POST", endpoint, headers=headers, json=payload)
                response = await client.send(request, stream=True)
            try:
                if response.status_code != 200:
                    raise _NotCharged(f"Firecrawl HTTP {response.status_code}")
                on_charged()
                # JSON can escape each byte of HTML as six characters.
                body = await _body(response, 6 * MAX_BYTES + 65_536, identity_only=deadline is not None)
                data = _scrape_reply(body)
            finally:
                await response.aclose()
        metadata = data["data"].get("metadata")
        credits = _reported_credits(metadata) if isinstance(metadata, dict) else None
        cost = None if credits is None else credits * FIRECRAWL_USD_PER_CREDIT
        return providers.Reply(data=data, cost=cost)


providers.register("page", DirectRead.name, DirectRead)
providers.register("page_fallback", Firecrawl.name, Firecrawl)


async def _firecrawl(
    url: str, *, deadline: float | None, addresses: list[str] | None = None, mark_first: bool = False
) -> tuple[str, str]:
    """Pay the fallback for the page. With `mark_first`, the payment is recorded before the
    request goes, so a worker killed while waiting for the answer never pays twice: the page
    then waits out the payment window instead. Taken back if the request surely cost nothing."""
    provider = providers.get("page_fallback")
    charged = False
    if mark_first:
        _mark_paid(url, None, url, in_flight=True)

    def on_charged() -> None:
        # From here the service may have charged, whatever happens to the reply. While
        # the body arrives the record says so, and anyone else waits on this address's lock.
        nonlocal charged
        _mark_paid(url, None, url, in_flight=True)
        charged = True
        if (paid_now := _paid_now.get()) is not None:
            paid_now[0] = True

    try:
        reply = await provider.read(url, deadline=deadline, addresses=addresses, on_charged=on_charged)
    except BaseException as e:
        if charged:
            # What it cost is in the reply that could not be read.
            cache.record_spend(
                provider.name, FIRECRAWL_USD_PER_CREDIT, f"scrape: {url} (estimated)", kind=meter.PAGES
            )
            _mark_paid(url, None, url)
        elif mark_first and isinstance(e, (_NotCharged, httpx.ConnectError, httpx.ConnectTimeout)):
            # Refused before it was charged (no key, an error answer): nothing was paid.
            cache.remove(PAID, cache_key(url))
        raise
    data = reply.data
    page = data["data"]
    metadata = page.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    credits = _credits(metadata)
    cost = reply.cost if reply.cost is not None else credits * FIRECRAWL_USD_PER_CREDIT
    cache.record_spend(provider.name, cost, f"scrape: {url}", units=credits, kind=meter.PAGES)
    if data.get("success") is not True:
        _mark_paid(url, None, url)
        raise _ChargedNoPage("The page-fetch service could not read the page")
    final_url = next(
        (u for u in (metadata.get("url"), metadata.get("sourceURL")) if isinstance(u, str) and u), url
    )
    raw = page.get("rawHtml")
    html = _clean(raw) if isinstance(raw, str) else ""
    _mark_paid(url, html, final_url)
    return html, final_url


@dataclass
class _Unpaid:
    """Where a builder's read stands when only Firecrawl is left to try."""

    html: str | None
    via: str
    error: str | None
    final_url: str


# Set for the length of one `fetch`, and marked when that read paid for its page.
_paid_now: ContextVar[list[bool] | None] = ContextVar("fetch_paid_now", default=None)


def fetch(
    url: str,
    usable: Callable[[str, str], bool] = lambda html, _url: bool(html),
    *,
    for_import: bool = False,
    before_paying: Callable[[], None] | None = None,
    strict: bool = False,
) -> Fetched:
    """Return the page HTML, cached. `usable` decides whether the direct fetch
    is good enough or Firecrawl should be tried (for example, too little text).

    `before_paying` runs before a builder's read turns to Firecrawl, outside the event
    loop so it can use the database. It raises to stop the read: the brief it was for
    may have been deleted since the build began.

    `strict` is for an address a person typed. A builder's read then follows an import's
    rules, for the address and wherever it leads: public addresses and standard ports only.
    """
    paid = [False]
    token = _paid_now.set(paid)
    try:
        got = _fetch_sync(url, usable, for_import=for_import, before_paying=before_paying, strict=strict)
    finally:
        _paid_now.reset(token)
    if strict and got.html and (got.cached or got.via != "direct"):
        # A direct read is checked at each hop as it goes. A cached copy may have been read
        # under the looser rules, and the page-fetch service follows redirects itself. What it
        # was paid for stays in the cache, so a rebuild is refused again without paying again.
        for address in dict.fromkeys((url, got.final_url or url)):
            try:
                check_public(address, standard_ports=True)
            except Blocked as e:
                # A name that does not answer today leads nowhere, inside or out: a rebuild
                # uses the copy it has rather than lose the page to a passing DNS failure.
                if got.cached and str(e) == UNRESOLVED:
                    continue
                return Fetched(url, None, "none", str(e), cached=got.cached)
    if got.via == "firecrawl" and got.html and not paid[0]:
        # A page paid for before, read again for nothing (decision 0050).
        meter.hit(meter.PAGES, providers.choice("page_fallback"), f"scrape: {url}")
    return got


def _fetch_sync(
    url: str,
    usable: Callable[[str, str], bool],
    *,
    for_import: bool,
    before_paying: Callable[[], None] | None,
    strict: bool,
) -> Fetched:
    if before_paying is None:
        got = asyncio.run(_fetch(url, usable, for_import=for_import, strict=strict))
    else:
        got = asyncio.run(_fetch(url, usable, for_import=for_import, stop_before_paying=True, strict=strict))
        if isinstance(got, _Unpaid):
            # Checked holding this address's paying lock, right before the request: a
            # brief deleted while this read waited for the lock pays for nothing. An
            # import's wait for the lock comes out of its fallback budget.
            started = time.monotonic()
            try:
                with _holding_now(url, timeout=IMPORT_FALLBACK_TIMEOUT if for_import else None):
                    addresses = None
                    if for_import and _paid(url, locked=True, read_since=True) is None:
                        # An import that will pay looks addresses up first, so the check
                        # that it is still wanted comes straight before the request. One
                        # with a page already paid for sends nothing and looks up nothing.
                        left = IMPORT_FALLBACK_TIMEOUT - (time.monotonic() - started)
                        addresses = asyncio.run(asyncio.wait_for(_fallback_addresses(url), max(left, 0)))
                    before_paying()
                    left = IMPORT_FALLBACK_TIMEOUT - (time.monotonic() - started)
                    got = asyncio.run(
                        _fetch(
                            url,
                            usable,
                            for_import=for_import,
                            strict=strict,
                            direct=got,
                            lock_held=True,
                            fallback_budget=left,
                            addresses=addresses,
                        )
                    )
            except (Blocked, TimeoutError):
                if not for_import:
                    raise
                got = Fetched(
                    url,
                    None,
                    "none",
                    got.error or "The fallback could not read the page",
                    final_url=got.final_url,
                )
    assert isinstance(got, Fetched)
    return got


def _clean(html: str) -> str:
    """A lone surrogate escaped in JSON cannot be written out again as UTF-8."""
    return html.encode("utf-8", "replace").decode("utf-8")


# Every page the service was paid for, kept apart from the page caches so that
# no direct read, failure or race can erase it (decision 0034).
PAID = "page-paid"
PAID_WINDOW = IMPORT_MAX_AGE


def cache_key(url: str) -> str:
    """One spelling of an address for every cache entry and lock: lower-case
    scheme and host, no default port, a path of at least "/", no fragment."""
    try:
        parsed = httpx.URL(url)
        host = parsed.raw_host.decode("ascii").lower()
    except (httpx.InvalidURL, ValueError, UnicodeDecodeError):
        return url
    if not host:
        return url
    if ":" in host:
        host = f"[{host}]"
    port = "" if parsed.port in (None, {"http": 80, "https": 443}.get(parsed.scheme)) else f":{parsed.port}"
    return f"{parsed.scheme}://{host}{port}{parsed.raw_path.decode('ascii')}"


def _mark_paid(url: str, html: str | None, final_url: str, *, in_flight: bool = False) -> None:
    cache.put(
        PAID,
        cache_key(url),
        {"paid_at": time.time(), "html": html, "final_url": final_url, "in_flight": in_flight},
        max_age=PAID_WINDOW,
    )


def _paid(url: str, *, locked: bool, read_since: bool = False) -> tuple[str, str] | None:
    """A page the service has already been paid for, and what it gave, if anything.

    A payment still in flight only counts once this address's lock is held: by
    then its payer has either finished or died after paying. A page a build paid
    for and rejected is kept for good, but once the payment has run out it only
    stands in for a fresh direct read that has just failed (`read_since`): the
    site may have recovered, and where it pointed may be gone.
    """
    key = cache_key(url)
    hit = cache.get(PAID, key, max_age=PAID_WINDOW)
    if hit is not None and (locked or not hit.get("in_flight")):
        return _clean(hit["html"] or ""), hit.get("final_url") or url
    entry = cache.entry("page", key)
    page = entry["value"] if entry is not None else None
    if (
        page is not None
        and page.get("fallback_html")
        and (read_since or time.time() - entry["saved"] < PAID_WINDOW)
    ):
        return _clean(page["fallback_html"]), page.get("fallback_url") or url
    if page is not None and page["via"] == "firecrawl" and page["html"]:
        return _clean(page["html"]), page.get("final_url") or url
    return None


def _save_import(url: str, html: str, final_url: str) -> None:
    cache.put(
        IMPORT_CACHE,
        cache_key(url),
        {"html": html, "via": "direct", "error": None, "final_url": final_url},
        max_age=IMPORT_MAX_AGE,
    )


# Paying for one address, or writing its builder entry, holds one of these
# locks. A fixed set of files keeps the folder from growing.
_PAYING_LOCKS = 256


def _lock_file(url: str):
    slot = int(hashlib.sha256(cache_key(url).encode("utf-8")).hexdigest(), 16) % _PAYING_LOCKS
    return cache.lock_handle(f"paying/{slot}.lock")


@contextmanager
def _holding_now(url: str, *, timeout: float | None = None) -> Iterator[None]:
    """`_holding`, for a caller outside the event loop. Raises `TimeoutError` once
    `timeout` seconds pass without the lock."""
    give_up = None if timeout is None else time.monotonic() + timeout
    with _lock_file(url) as handle:
        while not cache.try_lock(handle):
            if give_up is not None and time.monotonic() >= give_up:
                raise TimeoutError
            time.sleep(0.05)
        try:
            with cache.hold(handle):
                yield
        finally:
            cache.unlock(handle)


@asynccontextmanager
async def _holding(url: str) -> AsyncIterator[None]:
    with _lock_file(url) as handle:
        # Poll so the caller's deadline can still cancel the wait.
        while not cache.try_lock(handle):
            await asyncio.sleep(0.05)
        try:
            with cache.hold(handle):
                yield
        finally:
            cache.unlock(handle)


async def _read[T](read: Callable[..., T], *args: object, **kwargs: object) -> T:
    """A cache read from the event loop. Shared storage can stall where a disk does
    not, so there it runs in a thread and an import's deadline can still end the
    wait. A read changes nothing, so one left running is harmless."""
    if cache.backend() == "disk":
        return read(*args, **kwargs)
    return await asyncio.get_running_loop().run_in_executor(_CACHE_READS, partial(read, *args, **kwargs))


def _kept_page(url: str, strict: bool) -> dict | None:
    """The builder's kept result. A failure under an added address's stricter rules only
    answers for those: the usual rules may well read the same page as a search result."""
    hit = cache.get("page", cache_key(url))
    return None if hit is not None and hit.get("strict") and not strict else hit


def _keep_page(url: str, entry: dict, strict: bool = False) -> None:
    """Keep the builder's result, unless another builder kept one first. Call it
    holding the address's lock: the entry never expires and may hold a paid page."""
    if _kept_page(url, strict) is None:
        cache.put(
            "page", cache_key(url), {**entry, "strict": True} if strict and not entry["html"] else entry
        )


async def _cached_import(
    url: str, usable: Callable[[str, str], bool], deadline: float, checked: set[str]
) -> Fetched | None:
    """A cached page good enough to import, checked within the import's direct deadline.
    Adds each address it found safe to `checked`, so none is looked up twice. A
    page whose destination is no longer public is skipped, not fatal: the page
    itself may have recovered, and its payment is still on record."""
    key = cache_key(url)
    # Each with whether it still has to be held to the import's size cap: only
    # the import's own direct reads were read under it.
    candidates: list[tuple[str, str, str, bool]] = []
    try:
        async with asyncio.timeout_at(deadline):
            direct = await _read(cache.get, IMPORT_CACHE, key, max_age=IMPORT_MAX_AGE)
            page = await _read(cache.get, "page", key)
            paid = await _read(_paid, url, locked=False)
    except TimeoutError:
        return Fetched(url, None, "none", "Page took too long to read", cached=True)
    if direct is not None and direct["via"] == "direct" and direct["html"]:
        candidates.append((_clean(direct["html"]), "direct", direct.get("final_url") or url, False))
    if page is not None and isinstance(page["html"], str) and page["html"]:
        candidates.append((_clean(page["html"]), page["via"], page.get("final_url") or url, True))
    if paid is not None and paid[0]:
        candidates.append((paid[0], "firecrawl", paid[1], True))
    for html, via, final_url, capped in candidates:
        try:
            async with asyncio.timeout_at(deadline):
                if url not in checked:
                    await _resolve(url, True)
                    checked.add(url)
                if final_url not in checked:
                    try:
                        await _resolve(final_url, True)
                    except Blocked:
                        continue
                    checked.add(final_url)
        except Blocked as e:
            return Fetched(url, None, "none", str(e), cached=True)
        except TimeoutError:
            return Fetched(url, None, "none", "Page took too long to read", cached=True)
        if (not capped or len(html.encode("utf-8")) <= MAX_BYTES) and usable(html, final_url):
            return Fetched(url, html, via, None, cached=True, final_url=final_url)
    return None


def _from_builder(url: str, hit: dict) -> Fetched:
    return Fetched(
        url, hit["html"], hit["via"], hit["error"], cached=True, final_url=hit.get("final_url") or url
    )


async def _fetch(
    url: str,
    usable: Callable[[str, str], bool],
    *,
    for_import: bool,
    strict: bool = False,
    stop_before_paying: bool = False,
    direct: _Unpaid | None = None,
    lock_held: bool = False,
    fallback_budget: float | None = None,
    addresses: list[str] | None = None,
) -> Fetched | _Unpaid:
    # An import's direct reads, cached and fresh, share one deadline (decision 0034).
    deadline = asyncio.get_running_loop().time() + IMPORT_DIRECT_TIMEOUT
    typed_until = asyncio.get_running_loop().time() + TYPED_DIRECT_TIMEOUT
    checked: set[str] = set()
    if direct is not None:
        # The direct read already happened in an earlier call: continue from its result.
        html, via, error, final_url = direct.html, direct.via, direct.error, direct.final_url
    else:
        if for_import:
            imported = await _cached_import(url, usable, deadline, checked)
            if imported is not None:
                return imported
        else:
            hit = _kept_page(url, strict)
            if hit is not None:
                return _from_builder(url, hit)
        html, via, error = None, "none", None
        final_url = url
        try:
            if not for_import:
                await _resolve(url, strict)
            async with asyncio.timeout_at(deadline if for_import else typed_until if strict else None):
                with cache.missed(IMPORT_CACHE if for_import else "page", cache_key(url)):
                    reply = await providers.get("page").read(url, for_import=for_import or strict)
                html, final_url = reply.data
            via = "direct"
            if not usable(html, final_url):
                html, error = None, "Too little readable text"
        except Blocked as e:
            # A refusal under the stricter rules is not kept: the same page can be a search
            # result, read under the usual ones. Asking again costs nothing.
            if not for_import and not strict:
                async with _holding(url):
                    _keep_page(url, {"html": None, "via": "none", "error": str(e)})
            return Fetched(url, None, "none", str(e))
        except TimeoutError:
            error = "Page took too long to read"
        except httpx.HTTPError as e:
            error = str(e) or type(e).__name__
    # A page that does not exist will not exist for Firecrawl either.
    gone = error in ("HTTP 404", "HTTP 410")
    if html is None and not gone and stop_before_paying:
        return _Unpaid(html, via, error, final_url)
    if html is None and not gone:
        try:
            budget_seconds = IMPORT_FALLBACK_TIMEOUT if fallback_budget is None else max(fallback_budget, 0)
            async with asyncio.timeout(budget_seconds if for_import else None) as budget:
                # Held until the builder has kept its result, so no other builder or import
                # pays for the page, or keeps a failure for it, in between.
                async with nullcontext() if lock_held else _holding(url):
                    if not for_import and (hit := _kept_page(url, strict)) is not None:
                        return _from_builder(url, hit)
                    paid = await _read(_paid, url, locked=True, read_since=True)
                    bought = paid is None
                    if paid is None:
                        with cache.missed(PAID, cache_key(url)):
                            paid = await _firecrawl(url, deadline=budget.when(), addresses=addresses)
                    candidate, destination = paid
                    if for_import:
                        # A page paid for earlier is only returned once its own address
                        # has passed the public-address check in this request.
                        for address in (destination,) if bought else (url, destination):
                            if address not in checked:
                                await _resolve(address, True)
                                checked.add(address)
                    if (not for_import or len(candidate.encode("utf-8")) <= MAX_BYTES) and usable(
                        candidate, destination
                    ):
                        html, via, error, final_url = candidate, "firecrawl", None, destination
                    else:
                        error = error or "Too little readable text"
                    if not for_import and html is None and not bought:
                        # Paid for elsewhere and unusable for this build only: nothing is kept
                        # for good, so a build after the payment runs out pays for it again.
                        return Fetched(url, None, "none", error, final_url=final_url)
                    if not for_import:
                        entry: dict[str, str | None] = {
                            "html": html,
                            "via": via if html else "none",
                            "error": error,
                            "final_url": final_url,
                        }
                        if html is None and candidate:
                            # A page this build paid for and rejected, kept for imports.
                            entry["fallback_html"], entry["fallback_url"] = candidate, destination
                        _keep_page(url, entry, strict)
                        return Fetched(url, html, via if html else "none", error, final_url=final_url)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, AttributeError, TypeError) as e:
            if for_import:
                error = error or "The fallback could not read the page"
            else:
                error = f"{error}; {e}" if error else str(e)
    via = via if html else "none"
    if not for_import:
        # A caller already holding the lock would wait on itself for good.
        async with nullcontext() if lock_held else _holding(url):
            _keep_page(url, {"html": html, "via": via, "error": error, "final_url": final_url}, strict)
    elif html and via == "direct":
        _save_import(url, html, final_url)
    return Fetched(url, html, via, error, final_url=final_url)


def normalize_cache() -> int:
    """Move page cache entries written before keys had one spelling to that spelling.

    Runs once per cache folder. Where two spellings meet, a paid page is kept
    over anything else. Paid pages the import cache kept before payments had
    their own record become paid records. Returns how many entries moved.
    """
    marker = "page-keys-normalised"
    if cache.has_flag(marker):
        return 0
    moved = 0
    with cache.locked("page-keys.lock"):
        if cache.has_flag(marker):
            return 0
        for path, entry in cache.entries(IMPORT_CACHE):
            value = entry["value"]
            if isinstance(value, dict) and value.get("via") == "firecrawl":
                paid = {
                    "paid_at": entry["saved"],
                    "html": value.get("html") if isinstance(value.get("html"), str) else None,
                    "final_url": value.get("final_url") or entry["key"],
                    "in_flight": False,
                }
                _rekey(PAID, cache_key(entry["key"]), entry["saved"], paid)
                path.unlink(missing_ok=True)
                moved += 1
        for kind in ("page", IMPORT_CACHE, PAID):
            for path, entry in cache.entries(kind):
                key = cache_key(entry["key"])
                if key == entry["key"]:
                    continue
                _rekey(kind, key, entry["saved"], entry["value"])
                path.unlink(missing_ok=True)
                moved += 1
        cache.set_flag(marker)
    return moved


def _worth(kind: str, value: object, saved: float) -> tuple[int, float]:
    """Which of two spellings' entries to keep: the newest payment; otherwise a paid page,
    then a readable one, then a failure, the newest of each."""
    if not isinstance(value, dict):
        return (0, saved)
    if kind == PAID:
        paid_at = value.get("paid_at")
        return (1, paid_at if isinstance(paid_at, (int, float)) else saved)
    paid = bool(value.get("fallback_html")) or (value.get("via") == "firecrawl" and bool(value.get("html")))
    return (2 if paid else 1 if value.get("html") else 0, saved)


def _rekey(kind: str, key: str, saved: float, value: object) -> None:
    there = cache.entry(kind, key)
    if there is not None and _worth(kind, there["value"], there["saved"]) >= _worth(kind, value, saved):
        return
    cache.put_saved(kind, key, value, saved)
