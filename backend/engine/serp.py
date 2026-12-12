"""Search results from DataForSEO. One paid request per new keyword and market."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from . import cache

ENDPOINT = "https://api.dataforseo.com/v3/serp/google/organic/live/advanced"

# DataForSEO location codes for the markets offered in the first release.
LOCATIONS = {
    "AU": (2036, "Australia", "google.com.au"),
    "US": (2840, "United States", "google.com"),
    "GB": (2826, "United Kingdom", "google.co.uk"),
    "CA": (2124, "Canada", "google.ca"),
    "NZ": (2554, "New Zealand", "google.co.nz"),
    "IE": (2372, "Ireland", "google.ie"),
    "SG": (2702, "Singapore", "google.com.sg"),
    "ZA": (2710, "South Africa", "google.co.za"),
    "IN": (2356, "India", "google.co.in"),
}


class SerpError(RuntimeError):
    pass


@dataclass
class SerpResult:
    rank: int
    url: str
    domain: str
    title: str
    description: str


@dataclass
class Serp:
    keyword: str
    country: str
    language: str
    device: str
    results: list[SerpResult]
    questions: list[str]
    related: list[str]
    cached: bool


def search(
    keyword: str, country: str = "AU", language: str = "en", device: str = "desktop", depth: int = 10
) -> Serp:
    keyword = " ".join(keyword.split()).lower()
    if country not in LOCATIONS:
        raise SerpError(f"Unsupported country: {country}")
    key = f"{keyword}|{country}|{language}|{device}|{depth}"
    raw = cache.get("serp", key)
    cached = raw is not None
    if raw is None:
        raw = _request(keyword, country, language, device, depth)
        cache.put("serp", key, raw)
    return _parse(raw, keyword, country, language, device, cached)


def _request(keyword: str, country: str, language: str, device: str, depth: int) -> dict:
    login, password = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    if not login or not password:
        raise SerpError("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are not set")
    body = [
        {
            "keyword": keyword,
            "location_code": LOCATIONS[country][0],
            "language_code": language,
            "device": device,
            "depth": depth,
        }
    ]
    try:
        response = httpx.post(ENDPOINT, json=body, auth=(login, password), timeout=60)
        data = response.json()
    except (httpx.HTTPError, ValueError) as e:
        raise SerpError(f"DataForSEO request failed: {type(e).__name__}") from e
    if data.get("status_code") != 20000:
        raise SerpError(f"DataForSEO: {data.get('status_message', 'unknown error')}")
    task = (data.get("tasks") or [{}])[0]
    if task.get("status_code") != 20000:
        raise SerpError(f"DataForSEO: {task.get('status_message', 'unknown error')}")
    cache.record_spend("dataforseo", float(data.get("cost") or 0), f"serp: {keyword} ({country})")
    return task


def _parse(task: dict, keyword: str, country: str, language: str, device: str, cached: bool) -> Serp:
    items = ((task.get("result") or [{}])[0] or {}).get("items") or []
    results: list[SerpResult] = []
    questions: list[str] = []
    related: list[str] = []
    for item in items:
        kind = item.get("type")
        if kind == "organic" and item.get("url"):
            results.append(
                SerpResult(
                    rank=len(results) + 1,
                    url=item["url"],
                    domain=(item.get("domain") or urlsplit(item["url"]).hostname or "").removeprefix("www."),
                    title=item.get("title") or "",
                    description=item.get("description") or "",
                )
            )
        elif kind == "people_also_ask":
            questions += [q["title"] for q in item.get("items") or [] if q.get("title")]
        elif kind == "related_searches":
            related += [str(r) for r in item.get("items") or []]
    return Serp(keyword, country, language, device, results, questions, related, cached)
