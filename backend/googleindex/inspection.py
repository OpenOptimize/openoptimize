"""Asking Google's URL Inspection API about one address, and reading its answer.

Checked against Google's reference in December 2026:
https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect and
https://developers.google.com/webmaster-tools/v1/urlInspection.index/UrlInspectionResult

It answers from Google's index. It can't test a live page, and there is no API for ordinary
pages to ask to be indexed.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_naive

from googledata import console
from googledata.google import Unreachable

URL = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"

# Google's `coverageState` is text, not a list of names, and it comes in the language asked for.
# These say a page is in the index although the verdict may not be PASS.
STILL_INDEXED = ("indexed", "submitted and indexed", "page is indexed", "page indexed without content")


def inspect(token: str, site_url: str, address: str, alive: Callable[[], None]) -> dict:
    """Google's whole answer for an address of the property. Raises `google.GoogleError`. Each try
    after the first is another request, so `alive` is called before it."""
    body = {"inspectionUrl": address, "siteUrl": site_url, "languageCode": "en-US"}
    found = console._ask(token, "POST", URL, body, alive).get("inspectionResult")
    if not isinstance(found, dict) or not isinstance(found.get("indexStatusResult"), dict):
        raise Unreachable
    return _clean(found)


def _clean(value: Any) -> Any:
    """Without what Postgres can't hold."""
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "replace").decode()
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    return value


def _said(part: object, name: str, most: int | None = None) -> str:
    value = part.get(name) if isinstance(part, dict) else None
    return value[:most] if isinstance(value, str) else ""


def _named(part: object, name: str, most: int) -> str:
    """One of Google's fixed names. Its word for not knowing is no name at all."""
    value = _said(part, name, most)
    return "" if value.endswith("_UNSPECIFIED") else value


def is_indexed(verdict: str, coverage: str) -> bool | None:
    said = coverage.strip().casefold()
    if verdict == "PASS" or said.startswith(STILL_INDEXED):
        return True
    # A reason Google adds later is still a reason for not being indexed.
    return False if verdict or said else None


def state(answer: dict) -> dict:
    """The answer as `IndexState` keeps it."""
    status = answer.get("indexStatusResult")
    verdict, coverage = _named(status, "verdict", 40), _said(status, "coverageState", 300)
    return {
        "verdict": verdict,
        "coverage": coverage,
        "indexed": is_indexed(verdict, coverage),
        "robots": _named(status, "robotsTxtState", 40),
        "indexing": _named(status, "indexingState", 60),
        "fetch": _named(status, "pageFetchState", 40),
        "google_canonical": _said(status, "googleCanonical"),
        "user_canonical": _said(status, "userCanonical"),
        "rich": _named(answer.get("richResultsResult"), "verdict", 40),
    }


def crawl(answer: dict) -> tuple[datetime | None, str]:
    """When Google last crawled it, and as what."""
    status = answer.get("indexStatusResult")
    return when(_said(status, "lastCrawlTime")), _named(status, "crawledAs", 40)


def when(value: object) -> datetime | None:
    """One of Google's times. It gives the start of 1970 for what has never happened."""
    try:
        at = parse_datetime(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return at if at is not None and not is_naive(at) and at.year >= 1990 else None
