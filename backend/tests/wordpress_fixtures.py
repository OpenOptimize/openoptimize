"""Recorded WordPress requests and responses from the #260 spike (decision 0055).

Each file under fixtures/wordpress/captured/ is one exchange with a real
WordPress 7.2, with secrets replaced by placeholders. Tests replay them through
httpx.MockTransport, so nothing reaches a network.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

CAPTURED = Path(__file__).parent / "fixtures" / "wordpress" / "captured"
# The spike ran on plain http on localhost; tests stand it in for the https
# address a real site would have. Fixtures whose result depends on plain http
# (the production-type install in connect/http-*) say so in their note.
SITE = "https://wp.example.test"

# Files that record something other than one HTTP exchange.
NOT_EXCHANGES = {"wp-cli", "browser", "summary", "hand-written"}


def load(group: str, name: str) -> dict[str, Any]:
    """One fixture, with {{SITE}} standing for SITE."""
    text = (CAPTURED / group / f"{name}.json").read_text()
    text = text.replace("{{SITE_URLENCODED}}", quote(SITE, safe="")).replace("{{SITE}}", SITE)
    return json.loads(text)


def exchanges() -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Every recorded HTTP exchange as (group, name, fixture)."""
    for path in sorted(CAPTURED.glob("*/*.json")):
        fixture = load(path.parent.name, path.stem)
        if fixture.get("kind") in NOT_EXCHANGES:
            continue
        # A file that is neither is broken: fail rather than quietly skip it.
        if "request" not in fixture or "response" not in fixture:
            raise ValueError(f"{path} is not an exchange and has no known kind")
        yield path.parent.name, path.stem, fixture


def response_for(fixture: dict[str, Any]) -> httpx.Response:
    recorded = fixture["response"]
    headers = dict(recorded["headers"])
    if recorded.get("set_cookie"):
        headers["set-cookie"] = "{{COOKIE}}"
    if recorded.get("json") is not None:
        return httpx.Response(recorded["status"], headers=headers, json=recorded["json"])
    return httpx.Response(recorded["status"], headers=headers, text=recorded.get("text") or "")


def transport(*fixtures: dict[str, Any]) -> httpx.MockTransport:
    """A transport that answers each recorded request, in order, with its recorded response."""
    queue = list(fixtures)

    def handle(request: httpx.Request) -> httpx.Response:
        if not queue:
            raise AssertionError(f"No recorded response left for {request.method} {request.url}")
        fixture = queue.pop(0)
        expected = fixture["request"]
        assert request.method == expected["method"], (request.method, expected["method"])
        assert str(request.url) == expected["url"], (str(request.url), expected["url"])
        if "json" in expected:
            assert json.loads(request.content) == expected["json"]
        elif "form" in expected:
            assert dict(httpx.QueryParams(request.content.decode())) == expected["form"]
        elif "bytes" in expected:
            assert len(request.content) == expected["bytes"]
        else:
            assert request.content == b"", "no body was recorded"
        # Every recorded header must be sent as recorded, and no credentials
        # may be sent where none were.
        for name, value in expected["headers"].items():
            assert request.headers.get(name) == value, (name, request.headers.get(name), value)
        for name in ("Authorization", "Cookie"):
            if name not in expected["headers"]:
                assert name not in request.headers, f"unexpected {name}"
        return response_for(fixture)

    return httpx.MockTransport(handle)
