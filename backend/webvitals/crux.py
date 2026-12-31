"""Chrome's public figures for how pages felt to real people: the Chrome UX Report's History API.
Checked against Google's reference in December 2026:
https://developer.chrome.com/docs/crux/history-api

One request gives the last weeks for one address on one kind of device, the newest last. It is
free, and needs an API key. The key goes in a header, as an address is logged and put in errors.
No error carries what was sent or what came back.
"""

from __future__ import annotations

import math
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import httpx

from googledata.console import QUOTA_REASONS, _reasons

URL = "https://chromeuxreport.googleapis.com/v1/records:queryHistoryRecord"
TIMEOUT = 30
RETRIES = (2, 5)
# As many as Google gives, about nine months.
WEEKS = 40
FORMS = {"phone": "PHONE", "desktop": "DESKTOP"}
METRICS = {
    "lcp": "largest_contentful_paint",
    "inp": "interaction_to_next_paint",
    "cls": "cumulative_layout_shift",
}
# Up to the first is good, and over the second is poor: https://web.dev/articles/vitals
LIMITS = {"lcp": (2500, 4000), "inp": (200, 500), "cls": (0.1, 0.25)}
KEY_REASONS = {"API_KEY_INVALID", "API_KEY_EXPIRED", "API_KEY_SERVICE_BLOCKED", "API_KEY_IP_ADDRESS_BLOCKED"}
OFF_REASONS = {"SERVICE_DISABLED", "accessNotConfigured"}


class CruxError(Exception):
    """Google gave no answer about the address."""


class KeyRefused(CruxError):
    """The key is wrong, or may not be used for this or from here."""


class ApiOff(CruxError):
    """The Chrome UX Report API is not turned on in the key's Google project."""


class QuotaUsed(CruxError):
    """Google wants a pause before the next request."""


class BadAddress(CruxError):
    """Google doesn't take this address."""


class Unreachable(CruxError):
    """No answer, or one that can't be read."""


@dataclass(frozen=True)
class Figures:
    """What Google has for an address. Each metric is empty when Google gives none."""

    measured: str
    first_day: date
    last_day: date
    latest: dict[str, float | None]
    spread: dict[str, list[float]] = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)


def key() -> str:
    return os.environ.get("GOOGLE_CRUX_API_KEY", "").strip()


def ready() -> bool:
    return bool(key())


def ask(target: dict[str, str], form: str, before: Callable[[], None]) -> Figures | None:
    """The figures for a `url` or an `origin`. None when Google has too few visits to give any.
    `before` is called before each request."""
    secret = key()
    if not (secret.isascii() and secret.isprintable() and " " not in secret):
        # The HTTP library's own error would repeat it.
        raise KeyRefused
    body = {
        **target,
        "formFactor": FORMS[form],
        "metrics": list(METRICS.values()),
        "collectionPeriodCount": WEEKS,
    }
    for wait in (*RETRIES, None):
        before()
        try:
            response = httpx.post(URL, json=body, headers={"X-Goog-Api-Key": secret}, timeout=TIMEOUT)
        except httpx.HTTPError:
            response = None
        if response is not None and response.status_code < 500:
            break
        if wait is None:
            raise Unreachable
        time.sleep(wait)
    try:
        found = response.json()
    except ValueError:
        found = None
    if response.status_code == 200:
        return read(found)
    reasons = _reasons(found)
    if response.status_code == 429 or reasons & QUOTA_REASONS:
        raise QuotaUsed
    if reasons & OFF_REASONS:
        raise ApiOff
    if reasons & KEY_REASONS or response.status_code in (401, 403):
        raise KeyRefused
    if response.status_code == 404:
        return None
    if response.status_code == 400:
        raise BadAddress
    raise Unreachable


def read(found: object) -> Figures | None:
    record = found.get("record") if isinstance(found, dict) else None
    if not isinstance(record, dict):
        raise Unreachable
    periods = record.get("collectionPeriods")
    days = [_period(p) for p in periods] if isinstance(periods, list) else []
    if not days or days[-1] is None:
        raise Unreachable
    metrics = record.get("metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    series = {name: _series(metrics.get(said), len(days)) for name, said in METRICS.items()}
    history = []
    for n, period in enumerate(days):
        week = {name: series[name][n] for name in METRICS}
        if period is not None and any(value is not None for value in week.values()):
            history.append({"day": period[1].isoformat(), **week})
    about = record.get("key")
    about = about if isinstance(about, dict) else {}
    return Figures(
        measured=str(about.get("url") or about.get("origin") or ""),
        first_day=days[-1][0],
        last_day=days[-1][1],
        latest={name: series[name][-1] for name in METRICS},
        spread={n: s for n, said in METRICS.items() if (s := _spread(metrics.get(said), len(days)))},
        history=history,
    )


def _period(found: object) -> tuple[date, date] | None:
    try:
        first, last = (found[k] for k in ("firstDate", "lastDate"))  # type: ignore[index]
        return tuple(date(int(d["year"]), int(d["month"]), int(d["day"])) for d in (first, last))  # type: ignore[return-value]
    except (KeyError, TypeError, ValueError):
        return None


def _number(value: object) -> float | None:
    """Google writes layout shifts as text, and "NaN" or null for what it doesn't have."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _series(metric: object, weeks: int) -> list[float | None]:
    found = metric.get("percentilesTimeseries") if isinstance(metric, dict) else None
    values = found.get("p75s") if isinstance(found, dict) else None
    if not isinstance(values, list) or len(values) != weeks:
        # Which week each is for can't be told.
        return [None] * weeks
    return [_number(v) for v in values]


def _spread(metric: object, weeks: int) -> list[float]:
    """The parts of the last weeks' visits that were good, needed improving and were poor."""
    bins = metric.get("histogramTimeseries") if isinstance(metric, dict) else None
    if not isinstance(bins, list) or len(bins) != 3:
        return []
    parts = []
    for one in bins:
        found = one.get("densities") if isinstance(one, dict) else None
        parts.append(_number(found[-1]) if isinstance(found, list) and len(found) == weeks else None)
    return [round(p, 4) for p in parts if p is not None] if None not in parts else []


# --- what the figures come to -------------------------------------------------------------


def rating(metric: str, value: float | None) -> str:
    if value is None:
        return ""
    good, poor = LIMITS[metric]
    return "good" if value <= good else "poor" if value > poor else "improve"


def state(lcp: float | None, inp: float | None, cls: float | None) -> str:
    """Whether that passes, by Google's rule: every figure good, and Interaction to Next Paint left
    out of it when there is none. https://web.dev/articles/vitals"""
    if lcp is None and inp is None and cls is None:
        return "none"
    if lcp is None or cls is None:
        return "unsure"
    ratings = [rating("lcp", lcp), rating("inp", inp) or "good", rating("cls", cls)]
    return "passes" if all(r == "good" for r in ratings) else "fails"
