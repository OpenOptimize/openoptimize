"""Requests to an address a person typed: the site's CMS. The rules are the webhooks' (0033).

https only, and never an address inside the server's own network, unless the install allows it
(`OPENOPTIMIZE_PUBLISH_ALLOW_PRIVATE`). Every answer to the name lookup is checked, and the
connection goes to one of those checked addresses, so a name can't answer with a public address
for the check and a private one a moment later. No proxy, no redirects followed here, a limit on
what is read, and one deadline for the whole exchange.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import ssl
import time
from base64 import b64encode
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import httpx
from django.conf import settings

from engine.fetch import is_public, pinned_request, private_name

USER_AGENT = "OpenOptimize-Publishing/1"
TIMEOUT_SECONDS = 20
MAX_BYTES = 2_000_000
# A slow name lookup can outlive its deadline: it finishes here without holding up the request,
# and without taking the threads that webhooks and page reads look names up in.
_DNS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="publish-dns")


class Refused(ValueError):
    """An address OpenOptimize won't send to. The message is for the person."""

    def __init__(self, message: str, code: str = "address") -> None:
        super().__init__(message)
        self.code = code


class Unreachable(Exception):
    """No usable answer came back. Its text is safe to show: never an address or a header."""


class NotConnected(Unreachable):
    """Nothing answered at the address at all."""


class BadCertificate(NotConnected):
    """Something answered, with a certificate that can't be trusted."""


@dataclass(frozen=True)
class SignIn:
    """A user name and application password. Never printed."""

    login: str
    password: str = field(repr=False)

    def header(self) -> str:
        return "Basic " + b64encode(f"{self.login}:{self.password}".encode()).decode("ascii")


@dataclass(frozen=True)
class Answer:
    url: str
    status: int
    headers: httpx.Headers
    body: bytes = field(repr=False)

    def json(self) -> Any:
        """The body as JSON, or None when it isn't: a wrong address answers with a web page."""
        if "json" not in self.headers.get("content-type", ""):
            return None
        try:
            return json.loads(self.body)
        except (ValueError, RecursionError):
            return None

    @property
    def redirect(self) -> str | None:
        return self.headers.get("location") if self.status in (301, 302, 303, 307, 308) else None


HTTP_ONLY = (
    "This site doesn't use https. WordPress only accepts application passwords over https, so "
    "turn on https for the site first."
)
OFFLINE = "OpenOptimize couldn't connect to the site. Check it's online, then try again."
BAD_CERTIFICATE = (
    "This site's https certificate isn't trusted or has expired, so OpenOptimize didn't connect. "
    "Ask your web host to fix it."
)
PRIVATE = "That address is inside a private network, so OpenOptimize can't connect to it."


def check_url(url: str) -> httpx.URL:
    """What an address must look like before anything is sent to it."""
    try:
        parsed = httpx.URL(url)
        port_ok = parsed.port is None or 1 <= parsed.port <= 65535
    except (httpx.InvalidURL, ValueError) as e:
        raise Refused("Enter your site's web address, such as https://example.com") from e
    if parsed.scheme not in ("http", "https") or not parsed.host or not port_ok:
        raise Refused("Enter your site's web address, such as https://example.com")
    if parsed.userinfo:
        raise Refused("Leave the user name and password out of the address.")
    if parsed.scheme != "https" and not settings.PUBLISH_ALLOW_PRIVATE:
        raise Refused(HTTP_ONLY, "http_only")
    return parsed


def _resolve(host: str) -> list[str]:
    found = {info[4][0]: None for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    return sorted(found, key=lambda address: ":" in address)


def check_destination(url: str) -> list[str]:
    """The addresses the site's name resolves to, or refuse if any is not public."""
    host = check_url(url).raw_host.decode("ascii")
    private_ok = settings.PUBLISH_ALLOW_PRIVATE
    if not private_ok and not _literal(host) and private_name(host):
        raise Refused(PRIVATE, "private")
    try:
        found = _resolve(host)
    except (OSError, UnicodeError) as e:
        raise Unreachable("That address could not be found. Check the spelling.") from e
    if not private_ok and not all(is_public(address) for address in found):
        raise Refused(PRIVATE, "private")
    return found


def _literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def send(
    method: str,
    url: str,
    *,
    sign_in: SignIn | None = None,
    headers: Mapping[str, str] | None = None,
    payload: Any = None,
    content: bytes | None = None,
    timeout: float = TIMEOUT_SECONDS,
    max_bytes: int = MAX_BYTES,
    truncate: bool = False,
) -> Answer:
    """Look up, check and send, within one deadline. A redirect is returned, not followed.

    Only a failure to connect moves on to the site's next address: nothing was sent then. With
    `truncate`, a long body is cut short instead of refused."""
    deadline = time.monotonic() + timeout
    sent = {"User-Agent": USER_AGENT, "Accept": "application/json, */*;q=0.5", "Accept-Encoding": "identity"}
    sent |= headers or {}
    if sign_in is not None:
        sent["Authorization"] = sign_in.header()
    try:
        return asyncio.run(_exchange(method, url, deadline, sent, payload, content, max_bytes, truncate))
    except TimeoutError as e:
        raise Unreachable("The site took too long to answer. Try again.") from e
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        raise NotConnected(OFFLINE) from e
    except httpx.HTTPError as e:
        # The type only: what httpx says can name the address it was given.
        raise Unreachable(OFFLINE) from e


async def _exchange(method, url, deadline, headers, payload, content, max_bytes, truncate) -> Answer:
    failed, untrusted = None, False
    try:
        async with asyncio.timeout(max(deadline - time.monotonic(), 0)):
            found = await asyncio.get_running_loop().run_in_executor(_DNS, check_destination, url)
            async with _client(max(deadline - time.monotonic(), 0.1)) as client:
                for address in found:
                    target, host, extensions = pinned_request(url, address)
                    request = client.build_request(
                        method,
                        target,
                        headers=headers | host,
                        json=payload,
                        content=content,
                        extensions=extensions,
                    )
                    try:
                        response = await client.send(request, stream=True)
                    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                        failed, untrusted = e, untrusted or _bad_certificate(e)
                        continue
                    try:
                        body = await _body(response, max_bytes, truncate)
                        return Answer(url, response.status_code, response.headers, body)
                    finally:
                        await response.aclose()
    except TimeoutError:
        # A later address that never answers says less than a certificate that is bad.
        if not untrusted:
            raise
    if untrusted:
        raise BadCertificate(BAD_CERTIFICATE)
    raise failed or httpx.ConnectError("No address to connect to")


def _bad_certificate(error: BaseException | None) -> bool:
    """Whether a failed connection was a certificate, which httpx only says further down."""
    while error is not None:
        if isinstance(error, ssl.SSLCertVerificationError):
            return True
        error = error.__cause__ or error.__context__
    return False


def _client(timeout: float) -> httpx.AsyncClient:
    # Two hosts on the same checked address may need different TLS connections, so none is reused.
    return httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(timeout, connect=min(timeout, 10)),
        limits=httpx.Limits(max_keepalive_connections=0),
    )


async def _body(response: httpx.Response, limit: int, truncate: bool) -> bytes:
    # Asked for uncompressed, so a small answer can't unpack into a huge one.
    if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
        if truncate:
            return b""
        raise Unreachable("The site sent an answer OpenOptimize couldn't read.")
    body = bytearray()
    async for chunk in response.aiter_raw():
        body.extend(chunk[: limit - len(body) + 1])
        if len(body) > limit:
            if truncate:
                return bytes(body[:limit])
            raise Unreachable("The site's answer was too long to read.")
    return bytes(body)
