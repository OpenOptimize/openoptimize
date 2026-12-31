"""The Bing Webmaster Tools API, read only. Checked against Microsoft's reference in December
2026 (docs/decisions/0180).

The key travels in the address, as Bing asks. So no error here carries the request, the key or
Bing's answer: each is raised `from None`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

BASE = "https://ssl.bing.com/webmaster/api.svc/json/"
TIMEOUT = 60


class BingError(Exception):
    """Something went wrong at Bing."""


class Unreachable(BingError):
    """No useful answer. Trying again later may work."""


class Throttled(BingError):
    """Bing wants a pause before the next request."""


class KeyRefused(BingError):
    """Bing no longer takes this key."""


class NoAccess(BingError):
    """The key's account can't read this site."""


class Refused(BingError):
    """Bing won't answer this request as made."""


# Bing's ApiErrorCode. Any other number counts as no answer.
_ERRORS: dict[int, type[BingError]] = {
    3: KeyRefused,  # InvalidApiKey
    6: KeyRefused,  # UserBlocked
    10: KeyRefused,  # UserNotFound
    4: Throttled,  # ThrottleUser
    5: Throttled,  # ThrottleHost
    13: NoAccess,  # NotAllowed
    14: NoAccess,  # NotAuthorized
    7: Refused,  # InvalidUrl
    8: Refused,  # InvalidParameter
    11: Refused,  # NotFound
    16: Refused,  # Deprecated
}


def call(key: str, method: str, **params: str | int) -> Any:
    """What Bing wraps in `d`. Text other than the site's address goes as a quoted JSON string,
    which is how Microsoft's samples send it."""
    query: dict[str, str] = {"apikey": key}
    for name, value in params.items():
        bare = name == "siteUrl" or isinstance(value, int)
        query[name] = str(value) if bare else json.dumps(value)
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
            response = client.get(BASE + method, params=query, headers={"Accept": "application/json"})
    except httpx.HTTPError:
        raise Unreachable from None
    try:
        body = response.json()
    except ValueError:
        body = None
    if response.status_code == 200 and isinstance(body, dict) and "d" in body:
        return body["d"]
    if response.status_code == 429:
        raise Throttled
    code = body.get("ErrorCode") if isinstance(body, dict) else None
    raise _ERRORS.get(code if isinstance(code, int) else -1, Unreachable)


# --- reading what came back ---------------------------------------------------------------

_DATE = re.compile(r"/Date\((-?\d+)([+-])?(\d\d)?(\d\d)?\)/")
# .NET's "no date" reads as a year long before Bing.
_EARLIEST = date(2000, 1, 1)
_BIGGEST = 2**62


def day(value: Any) -> date | None:
    """The calendar date of `/Date(milliseconds-0700)/`, in the zone Bing names."""
    found = _DATE.fullmatch(value) if isinstance(value, str) else None
    if not found:
        return None
    millis, sign, hours, minutes = found.groups()
    offset = timedelta(hours=int(hours or 0), minutes=int(minutes or 0))
    try:
        moment = datetime.fromtimestamp(int(millis) / 1000, UTC) + (-offset if sign == "-" else offset)
    except (ValueError, OverflowError, OSError):
        return None
    return moment.date() if moment.date() >= _EARLIEST else None


def number(value: Any) -> int | None:
    """A count. None when it is missing or isn't one, and never 0 in its place."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < _BIGGEST:
        return None
    return value


def text(value: Any) -> str:
    """Without what Postgres can't hold: NUL, and halves of a surrogate pair."""
    if not isinstance(value, str):
        return ""
    return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def rows(found: Any) -> list[dict]:
    if found is None:
        return []
    if not isinstance(found, list):
        # An answer in a shape that can't be read. Asking again would not change it.
        raise Refused
    return [row for row in found if isinstance(row, dict)]


@dataclass(frozen=True)
class UserSite:
    url: str
    verified: bool


def user_sites(key: str) -> list[UserSite]:
    found = rows(call(key, "GetUserSites"))
    return [UserSite(text(r.get("Url")), r.get("IsVerified") is True) for r in found if text(r.get("Url"))]
