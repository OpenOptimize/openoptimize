"""The few parts of Cloudflare's API that putting a Worker on a site needs. Checked against its
reference in January 2027 (docs/decisions/0240).

The token comes from a person for one piece of work and is never kept. No error here carries the
token, the request or Cloudflare's own words: each is raised `from None`, and nothing is logged.
"""

from __future__ import annotations

import base64
import json
import re
import time
from collections.abc import Generator
from typing import Any
from urllib.parse import quote

import httpx

BASE = "https://api.cloudflare.com/client/v4"
TIMEOUT = 15
MAX_BYTES = 5_000_000
# What the Workers runtime should act as. Moved on only once the Worker has been tried against it.
COMPATIBLE = "2026-12-01"

SCRIPTS = "Workers Scripts: Edit"
ROUTES = "Workers Routes: Edit"
ZONE = "Zone: Read"
DNS = "DNS: Read"

_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_TOKEN = re.compile(r"[\x21-\x7e]{20,500}")


class CloudflareError(Exception):
    """Something went wrong at Cloudflare."""


class Unreachable(CloudflareError):
    """No useful answer, so what was asked for may have been done or not."""


class Throttled(CloudflareError):
    """Cloudflare wants a pause. Nothing was done."""


class TokenRefused(CloudflareError):
    """Cloudflare doesn't take this token at all."""


class NotPermitted(CloudflareError):
    """The token lacks a permission, named in `needs`."""

    def __init__(self, needs: str) -> None:
        super().__init__()
        self.needs = needs


class Missing(CloudflareError):
    """There is no such thing."""


class Exists(CloudflareError):
    """Something has that name or pattern already."""


class Refused(CloudflareError):
    """Cloudflare won't do this as asked."""


class Cut(CloudflareError):
    """Only part of a list came, so what is missing from it isn't known."""


class _Bearer(httpx.Auth):
    """Puts the token on a request as it leaves, so the client and its settings never show it."""

    def __init__(self, token: str) -> None:
        self._token = token

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request

    def __repr__(self) -> str:
        return "<Cloudflare token>"


class Cloudflare:
    """One person's token, for as long as one request to this app lasts."""

    def __init__(self, token: str, seconds: float) -> None:
        token = token.strip()
        if not _TOKEN.fullmatch(token):
            raise TokenRefused
        self._auth = _Bearer(token)
        self.allow(seconds)

    def allow(self, seconds: float) -> None:
        """How much longer all of this may take."""
        self._until = time.monotonic() + seconds

    def _answer(
        self, method: str, path: str, needs: str, *, params: dict | None = None, body: Any = None
    ) -> Any:
        left = self._until - time.monotonic()
        if left <= 0:
            raise Throttled
        status, raw = self._send(method, path, params, body, min(TIMEOUT, left))
        try:
            said = json.loads(raw)
        except (ValueError, RecursionError):
            said = None
        said = said if isinstance(said, dict) else {}
        if 200 <= status < 300 and said.get("success") is True:
            return said
        if status == 429:
            raise Throttled
        if status in (401, 403):
            raise NotPermitted(needs)
        errors = said.get("errors")
        codes = {e.get("code") for e in errors if isinstance(e, dict)} if isinstance(errors, list) else set()
        if 400 <= status < 500 and codes:
            # 10020 is a route's pattern that is in use.
            if status == 409 or 10020 in codes:
                raise Exists
            raise Missing if status == 404 else Refused
        raise Unreachable

    def _ask(self, method: str, path: str, needs: str, **more: Any) -> Any:
        return self._answer(method, path, needs, **more).get("result")

    def _send(
        self, method: str, path: str, params: dict | None, body: Any, timeout: float
    ) -> tuple[int, bytes]:
        raw = b""
        try:
            with (
                httpx.Client(timeout=timeout, follow_redirects=False, auth=self._auth) as client,
                client.stream(method, BASE + path, params=params, json=body) as response,
            ):
                for piece in response.iter_bytes():
                    raw += piece
                    if len(raw) > MAX_BYTES:
                        raise Unreachable
                return response.status_code, raw
        except httpx.HTTPError:
            raise Unreachable from None

    def _list(self, path: str, needs: str, **params: str) -> list[dict]:
        said = self._answer("GET", path, needs, params=params)
        found, info = said.get("result"), said.get("result_info")
        if not isinstance(found, list):
            # Never taken for "none": that would say nothing else is there.
            raise Unreachable
        total = info.get("total_count") if isinstance(info, dict) else None
        if isinstance(total, int) and total > len(found):
            raise Cut
        return [row for row in found if isinstance(row, dict)]

    # --- reading ------------------------------------------------------------------------------

    def zones(self, name: str) -> list[dict]:
        """The zones with exactly this name. The first thing asked, so it also tries the token out."""
        try:
            found = self._list("/zones", ZONE, name=name)
        except (NotPermitted, Refused):
            raise (NotPermitted(ZONE) if self._works() else TokenRefused) from None
        return [z for z in found if z.get("name") == name and _is_id(z.get("id")) and _is_id(_account(z))]

    def _works(self) -> bool:
        """Whether a token that was turned away is a good one. Only answers for a person's own token,
        not for one that belongs to an account."""
        try:
            said = self._ask("GET", "/user/tokens/verify", "")
        except (NotPermitted, Refused, Missing):
            return False
        return isinstance(said, dict) and said.get("status") == "active"

    def records(self, zone: str, name: str) -> list[dict]:
        found = self._list(f"/zones/{_part(zone)}/dns_records", DNS, name=name)
        return [r for r in found if r.get("type") in ("A", "AAAA", "CNAME")]

    def routes(self, zone: str) -> list[dict]:
        found = self._list(f"/zones/{_part(zone)}/workers/routes", ROUTES)
        if any(not isinstance(r.get("pattern"), str) or not _is_id(r.get("id")) for r in found):
            raise Unreachable
        return found

    def domains(self, account: str, hostname: str) -> list[dict]:
        """The Worker custom domains on exactly this host."""
        found = self._list(f"/accounts/{_part(account)}/workers/domains", SCRIPTS, hostname=hostname)
        return [d for d in found if str(d.get("hostname", "")).lower() == hostname]

    def worker(self, account: str, name: str) -> dict | None:
        try:
            found = self._ask("GET", f"/accounts/{_part(account)}/workers/workers/{_part(name)}", SCRIPTS)
        except Missing:
            return None
        return _with_id(found)

    # --- changing -----------------------------------------------------------------------------

    def make_worker(self, account: str, name: str, tags: list[str]) -> dict:
        """A new Worker with nothing in it yet. Refused by Cloudflare when the name is in use."""
        body = {
            "name": name,
            "tags": tags,
            # Only the site's own route leads to it.
            "subdomain": {"enabled": False, "previews_enabled": False},
            "observability": {"enabled": False},
            "logpush": False,
            "tail_consumers": [],
        }
        return _with_id(self._ask("POST", f"/accounts/{_part(account)}/workers/workers", SCRIPTS, body=body))

    def put_code(self, account: str, worker: str, file: str, code: bytes) -> None:
        """Give the Worker this code, and have it run for every request."""
        body = {
            "main_module": file,
            "compatibility_date": COMPATIBLE,
            "modules": [
                {
                    "name": file,
                    "content_type": "application/javascript+module",
                    "content_base64": base64.b64encode(code).decode(),
                }
            ],
        }
        path = f"/accounts/{_part(account)}/workers/workers/{_part(worker)}/versions"
        self._ask("POST", path, SCRIPTS, params={"deploy": "true"}, body=body)

    def delete_worker(self, account: str, worker: str) -> None:
        self._ask("DELETE", f"/accounts/{_part(account)}/workers/workers/{_part(worker)}", SCRIPTS)

    def make_route(self, zone: str, pattern: str, script: str) -> dict:
        """A new route, asked to carry on without the Worker once the plan's daily limit is passed. The
        reference leaves that setting out, so a refusal is tried once more without it."""
        path = f"/zones/{_part(zone)}/workers/routes"
        body = {"pattern": pattern, "script": script}
        try:
            return _with_id(self._ask("POST", path, ROUTES, body={**body, FAIL_OPEN: True}))
        except (Refused, Missing):
            return _with_id(self._ask("POST", path, ROUTES, body=body))

    def fail_open(self, zone: str, route: dict) -> bool:
        """Have a route that is there carry on without the Worker once the plan's daily limit is passed,
        and whether Cloudflare says it will. It is changed only when Cloudflare's answer has the setting,
        and is never taken to have worked."""
        path = f"/zones/{_part(zone)}/workers/routes/{_part(route['id'])}"
        now = self._ask("GET", path, ROUTES)
        if not isinstance(now, dict) or not isinstance(now.get(FAIL_OPEN), bool):
            return False
        if now[FAIL_OPEN]:
            return True
        if now.get("pattern") != route["pattern"] or now.get("script") != route["script"]:
            return False
        self._ask(
            "PUT", path, ROUTES, body={"pattern": now["pattern"], "script": now["script"], FAIL_OPEN: True}
        )
        after = self._ask("GET", path, ROUTES)
        return isinstance(after, dict) and after.get(FAIL_OPEN) is True

    def delete_route(self, zone: str, route: str) -> None:
        self._ask("DELETE", f"/zones/{_part(zone)}/workers/routes/{_part(route)}", ROUTES)


FAIL_OPEN = "request_limit_fail_open"


def _account(zone: dict) -> Any:
    account = zone.get("account")
    return account.get("id") if isinstance(account, dict) else None


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _part(value: str) -> str:
    """One part of an address, whatever Cloudflare gave as an id."""
    return quote(value, safe="")


def _with_id(found: Any) -> dict:
    if not isinstance(found, dict) or not _is_id(found.get("id")):
        raise Unreachable
    return found
