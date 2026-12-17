"""Fetch a page's HTML. A plain request first; Firecrawl only if that fails."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import math
import os
import socket
import time
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from urllib.parse import urljoin, urlsplit

import httpx

from . import cache

USER_AGENT = "Mozilla/5.0 (compatible; OpenOptimize/0.1; +https://openoptimize.io)"
MAX_BYTES = 4_000_000
MAX_REDIRECTS = 5
IMPORT_CACHE = "page-import"
IMPORT_MAX_AGE = 24 * 60 * 60
IMPORT_DIRECT_TIMEOUT = 8
IMPORT_FALLBACK_TIMEOUT = 12
_FALLBACK_RESPONSE_SECONDS = 2
# This Azure platform endpoint looks like a globally routable IPv4 address.
_AZURE_WIRESERVER = ipaddress.IPv4Address("168.63.129.16")
# asyncio.run waits for its default executor at shutdown. A timed-out system
# DNS lookup can finish in this pool without holding up the request. Leave room
# for new imports while the system resolver finishes several slow lookups.
_IMPORT_DNS = ThreadPoolExecutor(max_workers=16, thread_name_prefix="page-dns")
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


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return _is_public(str(ip.ipv4_mapped))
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
        host = hostname.lower().rstrip(".")
        if ("." not in host and ":" not in host) or host.endswith(
            (".localhost", ".local", ".internal", ".home.arpa")
        ):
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
        raise Blocked("Host does not resolve") from e
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if standard_ports:
        allowed = bool(addresses) and all(map(_is_public, addresses))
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


def _scrape_reply(body: bytes | bytearray) -> dict:
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("data"), dict):
        raise httpx.HTTPError("Unreadable reply from the page-fetch service")
    return data


def _credits(metadata: dict) -> float:
    """Credits the service says it used, or one when it does not say clearly."""
    try:
        credits = float(metadata.get("creditsUsed") or 1)
    except (TypeError, ValueError, OverflowError):
        return 1.0
    return credits if math.isfinite(credits) and credits > 0 else 1.0


async def _firecrawl(url: str, *, deadline: float | None) -> tuple[str, str]:
    key = os.environ.get("FIRECRAWL_API_KEY")
    if not key:
        raise httpx.HTTPError("No Firecrawl key set")
    endpoint = "https://api.firecrawl.dev/v2/scrape"
    headers = {"Authorization": f"Bearer {key}"}
    payload: dict[str, object] = {"url": url, "formats": ["rawHtml"], "onlyMainContent": False}
    timeout = IMPORT_FALLBACK_TIMEOUT if deadline is not None else 90
    async with httpx.AsyncClient(timeout=timeout, trust_env=deadline is None) as client:
        if deadline is not None:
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
                raise httpx.HTTPError(f"Firecrawl HTTP {response.status_code}")
            # From here the service may have charged, whatever happens to the reply.
            _mark_paid(url, None, url)
            try:
                # JSON can escape each byte of HTML as six characters.
                body = await _body(response, 6 * MAX_BYTES + 65_536, identity_only=deadline is not None)
                data = _scrape_reply(body)
            except BaseException:
                # What it cost is in the reply that could not be read.
                cache.record_spend("firecrawl", FIRECRAWL_USD_PER_CREDIT, f"scrape: {url} (estimated)")
                raise
        finally:
            await response.aclose()
    page = data["data"]
    metadata = page.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    credits = _credits(metadata)
    cache.record_spend("firecrawl", credits * FIRECRAWL_USD_PER_CREDIT, f"scrape: {url}", units=credits)
    if data.get("success") is not True:
        raise httpx.HTTPError("The page-fetch service could not read the page")
    final_url = next(
        (u for u in (metadata.get("url"), metadata.get("sourceURL")) if isinstance(u, str) and u), url
    )
    raw = page.get("rawHtml")
    # A lone surrogate escaped in the JSON cannot be written out again as UTF-8.
    html = raw.encode("utf-8", "replace").decode("utf-8") if isinstance(raw, str) else ""
    _mark_paid(url, html, final_url)
    return html, final_url


def fetch(
    url: str,
    usable: Callable[[str, str], bool] = lambda html, _url: bool(html),
    *,
    for_import: bool = False,
    aliases: tuple[str, ...] = (),
) -> Fetched:
    """Return the page HTML, cached. `usable` decides whether the direct fetch
    is good enough or Firecrawl should be tried (for example, too little text).
    `aliases` are other spellings of the address that older entries may be kept under."""
    return asyncio.run(_fetch(url, usable, for_import=for_import, aliases=aliases))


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


def _keys(url: str, aliases: tuple[str, ...] = ()) -> list[str]:
    # Entries written before keys were normalised are kept under the address as it was given.
    keys = [cache_key(url), url, *aliases, *map(cache_key, aliases)]
    return list(dict.fromkeys(keys))


def _first(kind: str, keys: list[str], *, max_age: float | None = None) -> dict | None:
    return next((hit for key in keys if (hit := cache.get(kind, key, max_age=max_age)) is not None), None)


def _mark_paid(url: str, html: str | None, final_url: str) -> None:
    cache.put(
        PAID,
        cache_key(url),
        {"paid_at": time.time(), "html": html, "final_url": final_url},
        max_age=PAID_WINDOW,
    )


def _paid(url: str, aliases: tuple[str, ...] = ()) -> tuple[str, str] | None:
    """A page the service has already been paid for, and what it gave, if anything."""
    keys = _keys(url, aliases)
    hit = _first(PAID, keys, max_age=PAID_WINDOW)
    if hit is not None:
        return hit["html"] or "", hit.get("final_url") or url
    # Payments recorded before there was a separate record.
    hit = _first(IMPORT_CACHE, keys, max_age=IMPORT_MAX_AGE)
    if hit is not None and hit["via"] == "firecrawl":
        return hit["html"] if isinstance(hit["html"], str) else "", hit.get("final_url") or url
    page = _first("page", keys)
    if page is not None and page.get("fallback_html") is not None:
        return page["fallback_html"], page.get("fallback_url") or url
    if page is not None and page["via"] == "firecrawl" and page["html"]:
        return page["html"], page.get("final_url") or url
    return None


def _save_import(url: str, html: str, final_url: str) -> None:
    key = cache_key(url)
    earlier = cache.get(IMPORT_CACHE, key, max_age=IMPORT_MAX_AGE)
    if earlier is not None and earlier["via"] == "firecrawl":
        # An older version kept its paid pages here; a direct read must not replace one.
        return
    cache.put(
        IMPORT_CACHE,
        key,
        {"html": html, "via": "direct", "error": None, "final_url": final_url},
        max_age=IMPORT_MAX_AGE,
    )


# Paying for one address, or writing its builder entry, holds one of these
# locks. A fixed set of files keeps the folder from growing.
_PAYING_LOCKS = 256


@asynccontextmanager
async def _holding(url: str) -> AsyncIterator[None]:
    folder = cache.cache_dir() / "paying"
    folder.mkdir(exist_ok=True)
    slot = int(hashlib.sha256(cache_key(url).encode("utf-8")).hexdigest(), 16) % _PAYING_LOCKS
    with (folder / f"{slot}.lock").open("a+") as handle:
        # Poll so the caller's deadline can still cancel the wait.
        while not cache.try_lock(handle):
            await asyncio.sleep(0.05)
        try:
            yield
        finally:
            cache.unlock(handle)


async def _save_page(url: str, entry: dict) -> None:
    """Keep the builder's result, unless another builder has kept one meanwhile.

    The builder entry never expires and may hold a paid page; a slower builder
    that failed must not replace it.
    """
    async with _holding(url):
        if cache.get("page", cache_key(url)) is None:
            cache.put("page", cache_key(url), entry)


async def _cached_import(
    url: str, usable: Callable[[str, str], bool], aliases: tuple[str, ...]
) -> tuple[Fetched | None, bool]:
    """Return a cached result and whether the page has already been paid for."""
    keys = _keys(url, aliases)
    # Each with whether it still has to be held to the import's size cap: only
    # the import's own direct reads were read under it.
    candidates: list[tuple[str, str, str, bool]] = []
    direct = _first(IMPORT_CACHE, keys, max_age=IMPORT_MAX_AGE)
    if direct is not None and direct["via"] == "direct" and direct["html"]:
        candidates.append((direct["html"], "direct", direct.get("final_url") or url, False))
    page = _first("page", keys)
    if page is not None and isinstance(page["html"], str) and page["html"]:
        candidates.append((page["html"], page["via"], page.get("final_url") or url, True))
    paid = _paid(url, aliases)
    if paid is not None:
        candidates.append((paid[0], "firecrawl", paid[1], True))
    for html, via, final_url, capped in candidates:
        try:
            async with asyncio.timeout(IMPORT_DIRECT_TIMEOUT):
                await _resolve(url, True)
                if final_url != url:
                    await _resolve(final_url, True)
        except Blocked as e:
            return Fetched(url, None, "none", str(e), cached=True), False
        except TimeoutError:
            return Fetched(url, None, "none", "Page took too long to read", cached=True), False
        if html and (not capped or len(html.encode("utf-8")) <= MAX_BYTES) and usable(html, final_url):
            return Fetched(url, html, via, None, cached=True, final_url=final_url), False
    return None, paid is not None


def _from_builder(url: str, hit: dict) -> Fetched:
    return Fetched(
        url, hit["html"], hit["via"], hit["error"], cached=True, final_url=hit.get("final_url") or url
    )


async def _fetch(
    url: str, usable: Callable[[str, str], bool], *, for_import: bool, aliases: tuple[str, ...] = ()
) -> Fetched:
    already_paid = False
    if for_import:
        imported, already_paid = await _cached_import(url, usable, aliases)
        if imported is not None:
            return imported
    else:
        hit = _first("page", _keys(url, aliases))
        if hit is not None:
            return _from_builder(url, hit)
    html, via, error = None, "none", None
    final_url = url
    paid: tuple[str, str] | None = None
    try:
        if not for_import:
            await _resolve(url, False)
        async with asyncio.timeout(IMPORT_DIRECT_TIMEOUT if for_import else None):
            html, final_url = await _direct(url, for_import=for_import)
        via = "direct"
        if not usable(html, final_url):
            html, error = None, "Too little readable text"
    except Blocked as e:
        if not for_import:
            await _save_page(url, {"html": None, "via": "none", "error": str(e)})
        return Fetched(url, None, "none", str(e))
    except TimeoutError:
        error = "Page took too long to read"
    except httpx.HTTPError as e:
        error = str(e) or type(e).__name__
    # A page that does not exist will not exist for Firecrawl either.
    gone = error in ("HTTP 404", "HTTP 410")
    if html is None and not gone and not already_paid:
        try:
            async with asyncio.timeout(IMPORT_FALLBACK_TIMEOUT if for_import else None) as budget:
                async with _holding(url):
                    # Another builder or import may have paid while this one read the page directly.
                    if not for_import and (hit := _first("page", _keys(url, aliases))) is not None:
                        return _from_builder(url, hit)
                    paid = _paid(url, aliases)
                    if paid is None:
                        paid = await _firecrawl(url, deadline=budget.when())
                candidate, destination = paid
                if for_import:
                    await _resolve(destination, True)
            if (not for_import or len(candidate.encode("utf-8")) <= MAX_BYTES) and usable(
                candidate, destination
            ):
                html, via, error, final_url = candidate, "firecrawl", None, destination
            else:
                error = error or "Too little readable text"
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, AttributeError, TypeError) as e:
            if for_import:
                error = error or "The fallback could not read the page"
            else:
                error = f"{error}; {e}" if error else str(e)
    via = via if html else "none"
    if not for_import:
        entry: dict[str, str | None] = {"html": html, "via": via, "error": error, "final_url": final_url}
        if html is None and paid is not None:
            # Keep a paid page the builder rejected, so an import can use it without paying again.
            entry["fallback_html"], entry["fallback_url"] = paid
        await _save_page(url, entry)
    elif html and via == "direct":
        _save_import(url, html, final_url)
    return Fetched(url, html, via, error, final_url=final_url)
