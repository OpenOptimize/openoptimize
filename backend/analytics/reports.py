"""Google Analytics' own APIs: which properties an account can read, what one is, and one kind of
figures for a day. Reads only. Checked against Google's reference in December 2026:
https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport

Like `googledata.google`, no error carries what was sent or what came back.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import quote

from googledata import console
from googledata.google import GoogleError, Unreachable

ADMIN = "https://analyticsadmin.googleapis.com/v1beta"
DATA = "https://analyticsdata.googleapis.com/v1beta"
# The most rows Google gives at once.
PAGE_ROWS = 250_000
LISTED = 200
# No property is this deep, so a list that never ends is given up on.
PAGES_MAX = 100
# What Google allows a property a day, an hour, and an hour for each install. A paid one has ten
# times as much: https://developers.google.com/analytics/devguides/reporting/data/v1/quotas
ALLOWED = {"tokensPerDay": 200_000, "tokensPerHour": 40_000, "tokensPerProjectPerHour": 14_000}


@dataclass(frozen=True)
class Listed:
    number: str
    name: str
    # The Analytics account it is in, to tell two of the same name apart.
    account: str


@dataclass(frozen=True)
class About:
    name: str
    zone: str
    currency: str
    made: date | None
    paid: bool


@dataclass
class Answer:
    # Each row's splits, then its figures, in the order they were asked for.
    rows: list[tuple[tuple[str, ...], tuple[float, ...]]] = field(default_factory=list)
    sampled: bool = False
    held_back: bool = False
    rolled_up: bool = False
    revenue_hidden: bool = False
    currency: str = ""
    # What is left of each allowance in `ALLOWED`, where Google said.
    left: dict[str, int] = field(default_factory=dict)


def figures_api_on(token: str) -> bool | None:
    """Whether the API that gives figures is turned on, or None when Google doesn't say. Asks what
    every property can be split by, which needs no property:
    https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/getMetadata"""
    try:
        console._ask(token, "GET", f"{DATA}/properties/0/metadata", timeout=10, again=False)
    except console.ApiOff:
        return False
    except GoogleError:
        return None
    return True


def _number(name: object) -> str:
    number = str(name or "").removeprefix("properties/")
    return number if number.isascii() and number.isdigit() and len(number) <= 20 else ""


def properties(token: str) -> list[Listed]:
    """Every property the account can read."""
    found: list[Listed] = []
    page = ""
    for _ in range(PAGES_MAX):
        more = f"&pageToken={page}" if page else ""
        said = console._ask(token, "GET", f"{ADMIN}/accountSummaries?pageSize={LISTED}{more}")
        for account in _list(said, "accountSummaries"):
            for row in _list(account, "propertySummaries"):
                if number := _number(row.get("property")):
                    name = str(row.get("displayName") or number)[:300]
                    found.append(Listed(number, name, str(account.get("displayName") or "")[:300]))
        page = _token(said.get("nextPageToken"))
        if not page:
            return found
    raise Unreachable


def _token(said: object) -> str:
    return quote(said, safe="") if isinstance(said, str) else ""


def _list(said: dict, name: str) -> list[dict]:
    rows = said.get(name) or []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def about(token: str, number: str, alive: Callable[[], None]) -> About:
    said = console._ask(token, "GET", f"{ADMIN}/properties/{number}", alive=alive)
    try:
        made = datetime.fromisoformat(str(said["createTime"]).replace("Z", "+00:00")).date()
    except (KeyError, ValueError):
        made = None
    return About(
        str(said.get("displayName") or number)[:300],
        str(said.get("timeZone") or "")[:64],
        str(said.get("currencyCode") or "")[:3],
        made,
        said.get("serviceLevel") == "GOOGLE_ANALYTICS_360",
    )


def report(
    token: str,
    number: str,
    first: date,
    last: date,
    dimensions: tuple[str, ...],
    metrics: tuple[str, ...],
    alive: Callable[[], None],
    more_than_none: str = "",
    titles: list[str] | None = None,
) -> Answer:
    """Every row Google gives. With `more_than_none`, only those with some of that figure, and with
    `titles`, only those with one of these in the page's title."""
    body: dict = {
        "dateRanges": [{"startDate": first.isoformat(), "endDate": last.isoformat()}],
        "dimensions": [{"name": d} for d in dimensions],
        "metrics": [{"name": m} for m in metrics],
        "limit": str(PAGE_ROWS),
        # Rows in a fixed order, so none is lost between two pages of them.
        "orderBys": [{"dimension": {"dimensionName": d}} for d in dimensions],
        "returnPropertyQuota": True,
    }
    if more_than_none:
        body["metricFilter"] = {
            "filter": {
                "fieldName": more_than_none,
                "numericFilter": {"operation": "GREATER_THAN", "value": {"doubleValue": 0}},
            }
        }
    if titles is not None:
        body["dimensionFilter"] = {
            "orGroup": {
                "expressions": [
                    {
                        "filter": {
                            "fieldName": "pageTitle",
                            "stringFilter": {"matchType": "CONTAINS", "value": t, "caseSensitive": False},
                        }
                    }
                    for t in titles
                ]
            }
        }
    found = Answer()
    while True:
        said = console._ask(
            token,
            "POST",
            f"{DATA}/properties/{number}:runReport",
            {**body, "offset": str(len(found.rows))},
            alive,
        )
        rows = _rows(said, len(dimensions), len(metrics))
        found.rows += rows
        _note(found, said)
        alive()
        if not rows or len(found.rows) >= _whole(said.get("rowCount")):
            return found


def _whole(said: object) -> int:
    try:
        return int(said or 0)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        raise Unreachable from None


def _rows(said: dict, splits: int, figures: int) -> list[tuple[tuple[str, ...], tuple[float, ...]]]:
    try:
        rows = [
            (
                tuple(str(d.get("value", "")) for d in r.get("dimensionValues") or []),
                tuple(float(m["value"]) for m in r["metricValues"]),
            )
            for r in said.get("rows") or []
        ]
    except (AttributeError, KeyError, TypeError, ValueError):
        raise Unreachable from None
    if any((len(names), len(values)) != (splits, figures) for names, values in rows):
        raise Unreachable
    return rows


def _note(found: Answer, said: dict) -> None:
    """What Google says about the figures it gave."""
    about = said.get("metadata")
    about = about if isinstance(about, dict) else {}
    found.sampled |= bool(about.get("samplingMetadatas"))
    found.held_back |= about.get("subjectToThresholding") is True
    found.rolled_up |= about.get("dataLossFromOtherRow") is True
    found.currency = str(about.get("currencyCode") or found.currency)[:3]
    limits = about.get("schemaRestrictionResponse")
    for one in _list(limits, "activeMetricRestrictions") if isinstance(limits, dict) else []:
        # Google doesn't say what it gives in the rows then, so those figures are never used.
        found.revenue_hidden |= one.get("metricName") == "totalRevenue"
    quota = said.get("propertyQuota")
    for name in ALLOWED if isinstance(quota, dict) else ():
        one = quota.get(name)
        # Google leaves out a figure that is 0.
        if isinstance(one, dict):
            found.left[name] = _whole(one.get("remaining"))
