"""Fetch a page's HTML. A plain request first; Firecrawl only if that fails."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import socket
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial

import httpx

from . import cache

USER_AGENT = "Mozilla/5.0 (compatible; OpenOptimize/0.1; +https://openoptimize.io)"
MAX_BYTES = 4_000_000
MAX_REDIRECTS = 5
IMPORT_CACHE = "page-import"
IMPORT_MAX_AGE = 24 * 60 * 60
IMPORT_DIRECT_TIMEOUT = 8
IMPORT_FALLBACK_TIMEOUT = 12
# This Azure platform endpoint looks like a globally routable IPv4 address.
_AZURE_WIRESERVER = ipaddress.IPv4Address("168.63.129.16")
# asyncio.run waits for its default executor at shutdown. A timed-out system
# DNS lookup can finish in this bounded pool without holding up the request.
_DNS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="page-dns")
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
    parts = web_url(url, standard_ports=standard_ports)
    host = parts.raw_host.decode("ascii").lower().rstrip(".")
    if ("." not in host and ":" not in host) or host.endswith(
        (".localhost", ".local", ".internal", ".home.arpa")
    ):
        raise Blocked("Address is not public")
    try:
        infos = socket.getaddrinfo(
            parts.raw_host.decode("ascii"),
            parts.port or (443 if parts.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except (socket.gaierror, UnicodeError) as e:
        raise Blocked("Host does not resolve") from e
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses or not all(map(_is_public, addresses)):
        raise Blocked("Address is not public")
    return sorted(addresses, key=lambda address: ":" in address)


async def _resolve(url: str, standard_ports: bool) -> list[str]:
    return await asyncio.get_running_loop().run_in_executor(
        _DNS, partial(check_public, url, standard_ports=standard_ports)
    )


def _pinned(url: str, address: str) -> tuple[httpx.URL, dict[str, str], dict[str, str]]:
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


async def _open(
    client: httpx.AsyncClient,
    url: str,
    *,
    standard_ports: bool,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, object] | None = None,
) -> httpx.Response:
    """Send the request to the first checked address that accepts a connection."""
    addresses = await _resolve(url, standard_ports)
    for i, address in enumerate(addresses):
        target, host, extensions = _pinned(url, address)
        request = client.build_request(
            method, target, headers={**(headers or {}), **host}, extensions=extensions, json=payload
        )
        try:
            return await client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if i == len(addresses) - 1:
                raise
    raise httpx.ConnectError("No address to connect to")


async def _body(response: httpx.Response, limit: int) -> bytearray:
    if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
        raise httpx.HTTPError("Unsupported content encoding")
    body = bytearray()
    async for chunk in response.aiter_raw():
        if len(body) + len(chunk) > limit:
            raise httpx.HTTPError("Page too large")
        body.extend(chunk)
    return body


async def _direct(url: str, *, for_import: bool = False) -> tuple[str, str]:
    async with httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        # Two hosts on the same checked IP may need different TLS connections.
        limits=httpx.Limits(max_keepalive_connections=0),
        timeout=httpx.Timeout(IMPORT_DIRECT_TIMEOUT / 2) if for_import else httpx.Timeout(20, connect=10),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en",
            "Accept-Encoding": "identity",
        },
    ) as client:
        for hop in range(MAX_REDIRECTS + 1):
            response = await _open(client, url, standard_ports=for_import)
            try:
                if response.is_redirect and response.headers.get("location"):
                    try:
                        destination = web_url(url).join(response.headers["location"])
                    except (httpx.InvalidURL, ValueError) as e:
                        raise Blocked("Invalid redirect address") from e
                    url = str(destination.copy_with(username=None, password=None, fragment=None))
                    # Even a redirect beyond the hop limit must pass validation before fallback.
                    if hop == MAX_REDIRECTS:
                        await _resolve(url, for_import)
                    continue
                if response.status_code != 200:
                    raise httpx.HTTPError(f"HTTP {response.status_code}")
                if "html" not in response.headers.get("content-type", "html"):
                    raise httpx.HTTPError("Not an HTML page")
                body = await _body(response, MAX_BYTES)
                return body.decode(response.encoding or "utf-8", errors="replace"), url
            finally:
                await response.aclose()
        raise httpx.HTTPError("Too many redirects")


async def _firecrawl(url: str, *, timeout: float, for_import: bool) -> tuple[str, str]:
    key = os.environ.get("FIRECRAWL_API_KEY")
    if not key:
        raise httpx.HTTPError("No Firecrawl key set")
    await _resolve(url, for_import)
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        response = await _open(
            client,
            "https://api.firecrawl.dev/v2/scrape",
            standard_ports=True,
            method="POST",
            headers={"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"},
            payload={
                "url": str(web_url(url).copy_with(username=None, password=None, fragment=None)),
                "formats": ["rawHtml"],
                "onlyMainContent": False,
                "timeout": int(timeout * 1000),
            },
        )
        try:
            if response.status_code != 200:
                raise httpx.HTTPError(f"Firecrawl HTTP {response.status_code}")
            # JSON can escape each byte of HTML as six characters.
            data = json.loads(await _body(response, 6 * MAX_BYTES + 65_536))
        finally:
            await response.aclose()
    if not data.get("success"):
        raise httpx.HTTPError("Firecrawl could not read the page")
    page = data["data"]
    metadata = page.get("metadata") or {}
    credits = float(metadata.get("creditsUsed") or 1)
    cache.record_spend("firecrawl", credits * FIRECRAWL_USD_PER_CREDIT, f"scrape: {url}", units=credits)
    final_url = metadata.get("url") or metadata.get("sourceURL") or url
    await _resolve(final_url, for_import)
    return page.get("rawHtml") or "", final_url


def fetch(
    url: str,
    usable: Callable[[str, str], bool] = lambda html, _url: bool(html),
    *,
    for_import: bool = False,
) -> Fetched:
    """Return the page HTML, cached. `usable` decides whether the direct fetch
    is good enough or Firecrawl should be tried (for example, too little text)."""
    return asyncio.run(_fetch(url, usable, for_import=for_import))


async def _fetch(url: str, usable: Callable[[str, str], bool], *, for_import: bool) -> Fetched:
    kind = IMPORT_CACHE if for_import else "page"
    direct_budget = IMPORT_DIRECT_TIMEOUT if for_import else None
    fallback_timeout = IMPORT_FALLBACK_TIMEOUT if for_import else 90
    hit = cache.get(kind, url, max_age=IMPORT_MAX_AGE if for_import else None)
    if hit is not None:
        final_url = hit.get("final_url") or url
        if for_import:
            try:
                async with asyncio.timeout(direct_budget):
                    await _resolve(url, True)
                    if final_url != url:
                        await _resolve(final_url, True)
            except Blocked as e:
                return Fetched(url, None, "none", str(e), cached=True)
            except TimeoutError:
                return Fetched(url, None, "none", "Page took too long to read", cached=True)
        return Fetched(url, hit["html"], hit["via"], hit["error"], cached=True, final_url=final_url)
    html, via, error = None, "none", None
    final_url = url
    try:
        async with asyncio.timeout(direct_budget):
            html, final_url = await _direct(url, for_import=for_import)
        via = "direct"
        if not usable(html, final_url):
            html, error = None, "Too little readable text"
    except Blocked as e:
        if not for_import:
            cache.put(kind, url, {"html": None, "via": "none", "error": str(e)})
        return Fetched(url, None, "none", str(e))
    except TimeoutError:
        error = "Page took too long to read"
    except httpx.HTTPError as e:
        error = str(e) or type(e).__name__
    # A page that does not exist will not exist for Firecrawl either.
    gone = error in ("HTTP 404", "HTTP 410")
    if html is None and not gone:
        try:
            async with asyncio.timeout(fallback_timeout if for_import else None):
                candidate, destination = await _firecrawl(
                    url, timeout=fallback_timeout, for_import=for_import
                )
            if len(candidate.encode("utf-8")) <= MAX_BYTES and usable(candidate, destination):
                html, via, error, final_url = candidate, "firecrawl", None, destination
            else:
                error = error or "Too little readable text"
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, AttributeError, TypeError):
            error = error or "The fallback could not read the page"
    via = via if html else "none"
    if html or not for_import:
        cache.put(kind, url, {"html": html, "via": via, "error": error, "final_url": final_url})
    return Fetched(url, html, via, error, final_url=final_url)
