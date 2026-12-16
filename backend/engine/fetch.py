"""Fetch a page's HTML. A plain request first; Firecrawl only if that fails."""

from __future__ import annotations

import ipaddress
import os
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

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


class Blocked(ValueError):
    pass


def check_public(url: str) -> list[str]:
    """Refuse anything that is not a public http(s) address (SSRF guard).

    Returns the addresses the name resolved to, IPv4 first. The request must go to
    one of these and not look the name up again: a name can be made to answer with
    a public address for the check and a private one a moment later.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Blocked("Not an http(s) address")
    try:
        infos = socket.getaddrinfo(
            parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM
        )
    except socket.gaierror as e:
        raise Blocked("Host does not resolve") from e
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    for address in addresses:
        if not ipaddress.ip_address(address).is_global:
            raise Blocked("Address is not public")
    return sorted(addresses, key=lambda address: ":" in address)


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


def _open(client: httpx.Client, url: str):
    """Start a GET to the first checked address that accepts a connection."""
    addresses = check_public(url)
    for i, address in enumerate(addresses):
        target, headers, extensions = pinned_request(url, address)
        request = client.build_request("GET", target, headers=headers, extensions=extensions)
        try:
            return client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if i == len(addresses) - 1:
                raise
    raise httpx.ConnectError("No address to connect to")


def _direct(url: str) -> str:
    with httpx.Client(
        follow_redirects=False,
        timeout=httpx.Timeout(20, connect=10),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en",
        },
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            response = _open(client, url)
            try:
                if response.is_redirect and response.headers.get("location"):
                    url = urljoin(url, response.headers["location"])
                    continue
                if response.status_code != 200:
                    raise httpx.HTTPError(f"HTTP {response.status_code}")
                if "html" not in response.headers.get("content-type", "html"):
                    raise httpx.HTTPError("Not an HTML page")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise httpx.HTTPError("Page too large")
                    chunks.append(chunk)
                return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
            finally:
                response.close()
        raise httpx.HTTPError("Too many redirects")


def _firecrawl(url: str) -> str:
    key = os.environ.get("FIRECRAWL_API_KEY")
    if not key:
        raise httpx.HTTPError("No Firecrawl key set")
    response = httpx.post(
        "https://api.firecrawl.dev/v2/scrape",
        headers={"Authorization": f"Bearer {key}"},
        json={"url": url, "formats": ["rawHtml"], "onlyMainContent": False},
        timeout=90,
    )
    data = response.json()
    if response.status_code != 200 or not data.get("success"):
        raise httpx.HTTPError(f"Firecrawl HTTP {response.status_code}")
    credits = float((data.get("data", {}).get("metadata", {}) or {}).get("creditsUsed") or 1)
    cache.record_spend("firecrawl", credits * FIRECRAWL_USD_PER_CREDIT, f"scrape: {url}", units=credits)
    return data["data"].get("rawHtml") or ""


def fetch(url: str, usable=lambda html: bool(html)) -> Fetched:
    """Return the page HTML, cached. `usable` decides whether the direct fetch
    is good enough or Firecrawl should be tried (for example, too little text)."""
    hit = cache.get("page", url)
    if hit is not None:
        return Fetched(url, hit["html"], hit["via"], hit["error"], cached=True)
    html, via, error = None, "none", None
    try:
        check_public(url)
        html = _direct(url)
        via = "direct"
        if not usable(html):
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
            candidate = _firecrawl(url)
            if usable(candidate):
                html, via, error = candidate, "firecrawl", None
            else:
                error = error or "Too little readable text"
        except (httpx.HTTPError, ValueError, KeyError) as e:
            error = f"{error}; {e}" if error else str(e)
    cache.put("page", url, {"html": html, "via": via if html else "none", "error": error})
    return Fetched(url, html, via if html else "none", error)
