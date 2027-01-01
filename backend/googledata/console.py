"""The Search Console API: which properties an account can read, and a property's figures for
one day. Reads only. Checked against Google's reference in December 2026.

Like `google`, no error carries what was sent or what came back.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote

import httpx

from .google import GoogleError, Unreachable

BASE = "https://www.googleapis.com/webmasters/v3/sites"
TIMEOUT = 60
# For the days that aren't final, which hold up the thread for other work and can do without.
FRESH_TIMEOUT = 20
# The most rows Google returns at once, and the most it has for one day of one property.
PAGE_ROWS = 25_000
DAY_ROWS = 50_000
# How often a day is read when its pages repeat a row.
DAY_READS = 3
# Waits before asking again after no answer or a server error.
RETRIES = (2, 5)
QUOTA_REASONS = {"quotaExceeded", "rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded"}


class QuotaUsed(GoogleError):
    """Google wants a pause before the next request."""


class TokenRefused(GoogleError):
    """The access token no longer works. A fresh one may."""


class NoAccess(GoogleError):
    """The account can't read this property."""


class ApiOff(GoogleError):
    """The Search Console API is not turned on in the install's Google project."""


class BadRequest(GoogleError):
    """Google didn't accept the request."""


@dataclass(frozen=True)
class Row:
    keys: tuple[str, ...]
    clicks: int
    impressions: int
    # None where Google gives none.
    position: float | None


@dataclass(frozen=True)
class Feed:
    """Which of Google's sets of figures to ask for."""

    type: str = "web"
    # Only what generative AI features showed.
    ai: bool = False
    # Whether Google gives a position.
    position: bool = True
    # Whether Google can count by property and not by page. It is then told to, so it can only
    # refuse and never count another way.
    by_property: bool = True


WEB = Feed()


def _ask(
    token: str,
    method: str,
    url: str,
    body: dict | None = None,
    alive: Callable[[], None] | None = None,
    timeout: int = TIMEOUT,
    again: bool = True,
) -> dict:
    for wait in (*(RETRIES if again else ()), None):
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                response = client.request(
                    method, url, json=body, headers={"Authorization": f"Bearer {token}"}
                )
        except httpx.HTTPError:
            response = None
        if response is not None and response.status_code < 500:
            break
        if wait is None:
            raise Unreachable
        time.sleep(wait)
        if alive is not None:
            alive()
    try:
        found = response.json()
    except ValueError:
        found = None
    if response.status_code == 200:
        if not isinstance(found, dict):
            raise Unreachable
        return found
    reasons = _reasons(found)
    if response.status_code == 429 or reasons & QUOTA_REASONS:
        raise QuotaUsed
    if response.status_code == 401:
        raise TokenRefused
    if reasons & {"accessNotConfigured", "SERVICE_DISABLED"}:
        raise ApiOff
    if response.status_code in (403, 404):
        raise NoAccess
    raise BadRequest


def _reasons(found: object) -> set[str]:
    """Google's own words for what went wrong, from either shape of its errors."""
    error = found.get("error") if isinstance(found, dict) else None
    if not isinstance(error, dict):
        return set()
    items = [*(error.get("errors") or []), *(error.get("details") or [])]
    return {i["reason"] for i in items if isinstance(i, dict) and isinstance(i.get("reason"), str)}


def properties(token: str) -> list[tuple[str, str]]:
    """Each web property the account can read, with its permission level."""
    entries = _ask(token, "GET", BASE).get("siteEntry") or []
    return [
        (e["siteUrl"], e.get("permissionLevel", ""))
        for e in entries
        if isinstance(e, dict)
        and str(e.get("siteUrl", "")).startswith(("http://", "https://", "sc-domain:"))
        and e.get("permissionLevel") != "siteUnverifiedUser"
    ]


def _query(
    token: str,
    site_url: str,
    start: date,
    end: date,
    dimensions: list[str],
    row: int,
    alive: Callable[[], None],
    feed: Feed = WEB,
    appearance: str = "",
    fresh: bool = False,
) -> tuple[list[Row], object]:
    """The rows, and the first date Google says is still changing, if it named one."""
    more: dict = {}
    if feed.ai:
        more["scope"] = "generativeAi"
    if feed.by_property and not appearance and not {"page", "searchAppearance"} & set(dimensions):
        more["aggregationType"] = "byProperty"
    if appearance:
        only = {"dimension": "searchAppearance", "operator": "equals", "expression": appearance}
        more["dimensionFilterGroups"] = [{"filters": [only]}]
    found = _ask(
        token,
        "POST",
        f"{BASE}/{quote(site_url, safe='')}/searchAnalytics/query",
        {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "dimensions": dimensions,
            "type": feed.type,
            # Figures Google may still change are only asked for by name (docs/decisions/0085).
            # Nor does it give hours without this name, even of a day that is final.
            "dataState": "hourly_all" if "hour" in dimensions else "all" if fresh else "final",
            "rowLimit": PAGE_ROWS,
            "startRow": row,
            **more,
        },
        alive,
        FRESH_TIMEOUT if fresh else TIMEOUT,
    )
    try:
        rows = [
            Row(
                tuple(str(k) for k in r["keys"]),
                int(r["clicks"]),
                int(r["impressions"]),
                float(r["position"]) if feed.position else None,
            )
            for r in found.get("rows") or []
        ]
    except (KeyError, TypeError, ValueError):
        raise Unreachable from None
    if any(len(r.keys) != len(dimensions) for r in rows):
        raise Unreachable
    about = found.get("metadata")
    return rows, about.get("first_incomplete_date") if isinstance(about, dict) else None


def top_rows(token: str, site_url: str, start: date, end: date, dimension: str) -> list[Row]:
    """The most clicked countries or pages, for someone waiting: not for keeping, as the newest
    days can still change."""
    rows, _changing = _query(token, site_url, start, end, [dimension], 0, lambda: None, fresh=True)
    return rows


def days(
    token: str, site_url: str, start: date, end: date, alive: Callable[[], None], feed: Feed = WEB
) -> dict[date, Row]:
    """The days in the range Google has final figures for, oldest first, each with the property's
    own total. It leaves out a day with none."""
    try:
        rows, _changing = _query(token, site_url, start, end, ["date"], 0, alive, feed)
        return _by_day(rows)
    except ValueError:
        raise Unreachable from None


def _by_day(rows: list[Row]) -> dict[date, Row]:
    return dict(sorted(((date.fromisoformat(r.keys[0]), r) for r in rows), key=lambda found: found[0]))


def fresh_days(
    token: str, site_url: str, start: date, end: date, alive: Callable[[], None], feed: Feed = WEB
) -> tuple[dict[date, Row], date | None]:
    """The same for days that may not be final, and the first one Google is still counting."""
    try:
        rows, changing = _query(token, site_url, start, end, ["date"], 0, alive, feed, fresh=True)
        return _by_day(rows), date.fromisoformat(changing) if isinstance(changing, str) else None
    except ValueError:
        raise Unreachable from None


def day_rows(
    token: str,
    site_url: str,
    day: date,
    dimensions: list[str],
    alive: Callable[[], None],
    feed: Feed = WEB,
    appearance: str = "",
    fresh: bool = False,
) -> tuple[list[Row], bool]:
    """Every row Google gives for the day, and whether some are missing: it had more than it
    gives, or its pages never added up. With an `appearance`, only what was shown that way.

    Rows with equal clicks come in no fixed order, so one can turn up on two pages and push
    another off both. A repeat gives that away, and the day is read again to find the rest."""
    found: dict[tuple[str, ...], Row] = {}
    total = 0
    for _attempt in range(DAY_READS):
        for start, rows in _pages(token, site_url, day, dimensions, alive, feed, appearance, fresh):
            for row in rows:
                found.setdefault(row.keys, row)
            total = start + len(rows)
        if len(found) >= total:
            break
    return list(found.values()), total >= DAY_ROWS or len(found) < total


def _pages(
    token: str,
    site_url: str,
    day: date,
    dimensions: list[str],
    alive: Callable[[], None],
    feed: Feed,
    appearance: str,
    fresh: bool,
) -> Iterator[tuple[int, list[Row]]]:
    start = 0
    while True:
        rows, _changing = _query(token, site_url, day, day, dimensions, start, alive, feed, appearance, fresh)
        alive()
        yield start, rows
        start += len(rows)
        if len(rows) < PAGE_ROWS:
            return
