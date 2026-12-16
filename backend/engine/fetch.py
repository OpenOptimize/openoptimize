"""Fetch a page's HTML. A plain request first; Firecrawl only if that fails."""

from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

import httpx

from . import cache

USER_AGENT = "Mozilla/5.0 (compatible; OpenOptimize/0.1; +https://openoptimize.io)"
MAX_BYTES = 4_000_000
MAX_REDIRECTS = 5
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


def web_url(url: str) -> httpx.URL:
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, ValueError) as e:
        raise Blocked("Invalid web address") from e
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise Blocked("Not an http(s) address")
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise Blocked("Invalid port")
    return parsed


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return _is_public(str(ip.ipv4_mapped))
        if ip.is_site_local or ip.scope_id:
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def check_public(url: str) -> list[str]:
    """Refuse anything that is not a public http(s) address (SSRF guard).

    Returns the addresses the name resolved to, IPv4 first. The request must go to
    one of these and not look the name up again: a name can be made to answer with
    a public address for the check and a private one a moment later.
    """
    parts = web_url(url)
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


def _open(client: httpx.Client, url: str, deadline: float | None) -> httpx.Response:
    """Start a GET to the first checked address that accepts a connection."""
    addresses = check_public(url)
    for i, address in enumerate(addresses):
        _check_deadline(deadline)
        target, headers, extensions = _pinned(url, address)
        request = client.build_request("GET", target, headers=headers, extensions=extensions)
        try:
            return client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if i == len(addresses) - 1:
                raise
    raise httpx.ConnectError("No address to connect to")


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and monotonic() >= deadline:
        raise httpx.ReadTimeout("Page took too long to read")


def _direct(url: str, *, budget: float | None = None) -> tuple[str, str]:
    deadline = None if budget is None else monotonic() + budget
    with httpx.Client(
        follow_redirects=False,
        trust_env=False,
        # Two hosts on the same checked IP may need different TLS connections.
        limits=httpx.Limits(max_keepalive_connections=0),
        timeout=httpx.Timeout(20, connect=10) if budget is None else httpx.Timeout(budget / 2),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en",
        },
    ) as client:
        for hop in range(MAX_REDIRECTS + 1):
            response = _open(client, url, deadline)
            try:
                if response.is_redirect and response.headers.get("location"):
                    try:
                        destination = web_url(url).join(response.headers["location"])
                    except (httpx.InvalidURL, ValueError) as e:
                        raise Blocked("Invalid redirect address") from e
                    url = str(destination.copy_with(username=None, password=None, fragment=None))
                    # Even a redirect beyond the hop limit must pass validation before fallback.
                    if hop == MAX_REDIRECTS:
                        check_public(url)
                    continue
                if response.status_code != 200:
                    raise httpx.HTTPError(f"HTTP {response.status_code}")
                if "html" not in response.headers.get("content-type", "html"):
                    raise httpx.HTTPError("Not an HTML page")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    _check_deadline(deadline)
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise httpx.HTTPError("Page too large")
                    chunks.append(chunk)
                return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace"), url
            finally:
                response.close()
        raise httpx.HTTPError("Too many redirects")


def _firecrawl(url: str, *, timeout: float) -> tuple[str, str]:
    key = os.environ.get("FIRECRAWL_API_KEY")
    if not key:
        raise httpx.HTTPError("No Firecrawl key set")
    response = httpx.post(
        "https://api.firecrawl.dev/v2/scrape",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "url": str(web_url(url).copy_with(username=None, password=None, fragment=None)),
            "formats": ["rawHtml"],
            "onlyMainContent": False,
            "timeout": int(timeout * 1000),
        },
        timeout=timeout,
        trust_env=False,
    )
    data = response.json()
    if response.status_code != 200 or not data.get("success"):
        raise httpx.HTTPError(f"Firecrawl HTTP {response.status_code}")
    page = data["data"]
    metadata = page.get("metadata") or {}
    credits = float(metadata.get("creditsUsed") or 1)
    cache.record_spend("firecrawl", credits * FIRECRAWL_USD_PER_CREDIT, f"scrape: {url}", units=credits)
    final_url = metadata.get("url") or metadata.get("sourceURL") or url
    check_public(final_url)
    return page.get("rawHtml") or "", final_url


def fetch(
    url: str,
    usable: Callable[[str, str], bool] = lambda html, _url: bool(html),
    *,
    verify_cached: bool = False,
    direct_budget: float | None = None,
    fallback_timeout: float = 90,
) -> Fetched:
    """Return the page HTML, cached. `usable` decides whether the direct fetch
    is good enough or Firecrawl should be tried (for example, too little text)."""
    hit = cache.get("page", url)
    if hit is not None:
        final_url = hit.get("final_url") or url
        if verify_cached:
            try:
                check_public(url)
                if final_url != url:
                    check_public(final_url)
            except Blocked as e:
                return Fetched(url, None, "none", str(e), cached=True)
        return Fetched(url, hit["html"], hit["via"], hit["error"], cached=True, final_url=final_url)
    html, via, error = None, "none", None
    final_url = url
    try:
        html, final_url = _direct(url, budget=direct_budget)
        via = "direct"
        if not usable(html, final_url):
            html, error = None, "Too little readable text"
    except Blocked as e:
        cache.put("page", url, {"html": None, "via": "none", "error": str(e)})
        return Fetched(url, None, "none", str(e))
    except httpx.HTTPError as e:
        error = str(e) or type(e).__name__
    # A page that does not exist will not exist for Firecrawl either.
    gone = error in ("HTTP 404", "HTTP 410")
    if html is None and not gone:
        try:
            check_public(url)
            candidate, destination = _firecrawl(url, timeout=fallback_timeout)
            if len(candidate.encode("utf-8")) <= MAX_BYTES and usable(candidate, destination):
                html, via, error, final_url = candidate, "firecrawl", None, destination
            else:
                error = error or "Too little readable text"
        except (httpx.HTTPError, ValueError, KeyError, AttributeError, TypeError):
            error = error or "The fallback could not read the page"
    via = via if html else "none"
    cache.put("page", url, {"html": html, "via": via, "error": error, "final_url": final_url})
    return Fetched(url, html, via, error, final_url=final_url)
