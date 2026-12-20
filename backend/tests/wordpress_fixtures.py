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

import httpx

CAPTURED = Path(__file__).parent / "fixtures" / "wordpress" / "captured"
SITE = "https://wp.example.test"


def load(group: str, name: str) -> dict[str, Any]:
    """One fixture, with {{SITE}} standing for SITE."""
    text = (CAPTURED / group / f"{name}.json").read_text()
    return json.loads(text.replace("{{SITE}}", SITE))


def exchanges() -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Every recorded HTTP exchange as (group, name, fixture)."""
    for path in sorted(CAPTURED.glob("*/*.json")):
        fixture = load(path.parent.name, path.stem)
        if "request" in fixture and "response" in fixture:
            yield path.parent.name, path.stem, fixture


def response_for(fixture: dict[str, Any]) -> httpx.Response:
    recorded = fixture["response"]
    headers = dict(recorded["headers"])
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
        return response_for(fixture)

    return httpx.MockTransport(handle)
