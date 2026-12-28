"""Search results from DataForSEO. One paid request per new keyword and market."""

from __future__ import annotations

import contextlib
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from . import cache, meter, providers

log = logging.getLogger(__name__)

ENDPOINT = providers.DATAFORSEO_SERP
CONVERTER = providers.DATAFORSEO_CONVERTER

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
    def __init__(self, message: str, maybe_charged: bool = False):
        super().__init__(message)
        self.maybe_charged = maybe_charged


# A search sent but cut off before its reply, or paid for but not saved, noted
# so a build waiting on the same search does not buy it again at once.
CUT_OFF = "serp-cut-off"
# Wrapped links resolved by the converter. The old kind was written when the
# links were sent under the wrong field, so an empty one there is not trusted.
LINKS = "serp-goto"
OLD_LINKS = "serp-links"
CUT_OFF_KEPT_FOR = 10 * 60


@dataclass
class SerpResult:
    rank: int
    url: str
    domain: str
    title: str
    description: str
    unresolved: bool = False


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
    # Google's AI Overview item as DataForSEO gave it, when the results had one.
    ai_overview: dict | None = None


def _tidy(keyword: str) -> str:
    return " ".join(keyword.split()).lower()


def _key(keyword: str, country: str, language: str, device: str, depth: int) -> str:
    key = f"{keyword}|{country}|{language}|{device}|{depth}"
    if request_keyword(keyword) != keyword:
        # Searches of these keywords saved before "+" and "%" were escaped
        # were of the wrong words: they are searched again, once.
        key += "|escaped"
    return key


def may_cost(keyword: str, country: str, language: str, device: str, depth: int) -> bool:
    """Whether `search` could have to pay for this keyword: its results are not in the
    cache, or some of their links are still wrapped and the converter has not answered.
    Reads the cache alone. When that can't be read, the answer is yes."""
    keyword = _tidy(keyword)
    key = _key(keyword, country, language, device, depth)
    try:
        raw = cache.get("serp", key)
        if raw is None:
            return True
        found = _readable(raw, keyword, country, language, device, True)
        if not any(_is_redirect(r.url) for r in found.results):
            return False
        return cache.get(LINKS, key) is None and not cache.get(OLD_LINKS, key)
    except (OSError, ValueError, SerpError):
        return True


def search(
    keyword: str,
    country: str = "AU",
    language: str = "en",
    device: str = "desktop",
    depth: int = 10,
    cache_only: bool = False,
    ai_overview: bool = False,
    before_paying: Callable[[], None] = lambda: None,
) -> Serp | None:
    """The results for a keyword. With `cache_only`, None when the search was never paid for.

    `before_paying` runs just before each paid request (the search, and the converter
    for wrapped links). It raises to stop: the brief it was for may have been deleted.

    With `ai_overview`, a new search also waits for an AI Overview that loads
    after the page (a fifth of a US cent more, refunded when there is none or
    when it did not need the wait).
    """
    keyword = _tidy(keyword)
    if country not in LOCATIONS:
        raise SerpError(f"Unsupported country: {country}")
    key = _key(keyword, country, language, device, depth)
    if cache_only:
        raw = cache.get("serp", key)
        if raw is None:
            return None
        found = _readable(raw, keyword, country, language, device, True)
        meter.hit(meter.SEARCH, providers.choice("search"), f"serp: {keyword} ({country})")
        _resolve_links(found, key, cache_only, before_paying)
        return found
    # Two builds of the same keyword at once pay for one search, and for one
    # conversion of any links it leaves wrapped.
    with cache.locked(_lock_path(key)):
        raw = cache.get("serp", key)
        if raw is None:
            if cache.get(CUT_OFF, key, max_age=CUT_OFF_KEPT_FOR) is not None:
                raise SerpError(
                    "The last search for this keyword may have been charged but was not saved. "
                    "Try again in a few minutes."
                )
            before_paying()
            # Noted before paying, so that if nothing can be saved afterwards
            # (a full disk, a crash) a build waiting on this lock does not buy
            # it again at once. Removed once the search is saved.
            try:
                cache.put(CUT_OFF, key, {"error": "pending"}, max_age=CUT_OFF_KEPT_FOR)
            except OSError as e:
                raise SerpError(
                    f"Could not write to the search cache, so nothing was bought: {type(e).__name__}"
                ) from e
            # The note can wait on the disk while the build stops: checked again.
            try:
                before_paying()
            except BaseException:
                with contextlib.suppress(OSError):
                    cache.remove(CUT_OFF, key)
                raise
            try:
                with cache.missed("serp", key):
                    raw = _request(keyword, country, language, device, depth, ai_overview)
            except SerpError as e:
                if not e.maybe_charged:
                    with contextlib.suppress(OSError):
                        cache.remove(CUT_OFF, key)
                raise
            # Read before it is kept: a reply that can't be read is not
            # saved for every later build to fail on. The note stays: it
            # was paid for.
            found = _readable(raw, keyword, country, language, device, False)
            try:
                cache.put("serp", key, raw)
            except OSError as e:
                # Paid for but not saved: the note stays. This build still uses it.
                log.warning("Could not cache the search: %s", type(e).__name__)
            else:
                with contextlib.suppress(OSError):
                    cache.remove(CUT_OFF, key)
        else:
            found = _readable(raw, keyword, country, language, device, True)
            meter.hit(meter.SEARCH, providers.choice("search"), f"serp: {keyword} ({country})")
        _resolve_links(found, key, cache_only, before_paying)
    return found


def _is_redirect(url: str) -> bool:
    parts = urlsplit(url)
    return (parts.hostname or "").removeprefix("www.") == "google.com" and parts.path == "/goto"


def _clean_url(url: str) -> str:
    """Drop Google's click-tracking parameter from a result address."""
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "srsltid"])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _resolve_links(
    found: Serp, key: str, cache_only: bool = False, before_paying: Callable[[], None] = lambda: None
) -> None:
    """Google wraps result links in a redirect (google.com/goto?url=...) that
    cannot be decoded. The search request asks DataForSEO to resolve them;
    any it leaves wrapped go to its converter, once, and the answer is cached.
    We never ask Google ourselves: it throttles and challenges such requests."""
    wrapped = [r for r in found.results if _is_redirect(r.url)]
    if not wrapped:
        return
    known: dict[str, str] | None = cache.get(LINKS, key)
    if known is None:
        # Kept from before links were sent the right way, but only when it
        # found something: an empty one may be a refusal of the old request.
        known = cache.get(OLD_LINKS, key) or None
    if known is None and (
        cache_only or cache.get(CUT_OFF, LINKS + key, max_age=CUT_OFF_KEPT_FOR) is not None
    ):
        known = {}
    if known is None:
        before_paying()
        # Noted before paying, as a search is, and removed once the links are
        # saved or the converter plainly was not charged. If the note cannot
        # be saved, the links stay wrapped this time and nothing is bought.
        try:
            cache.put(CUT_OFF, LINKS + key, {"error": "pending"}, max_age=CUT_OFF_KEPT_FOR)
        except OSError:
            converted, maybe_charged = None, True
        else:
            # The note can wait on the disk while the build stops: checked again.
            try:
                before_paying()
            except BaseException:
                with contextlib.suppress(OSError):
                    cache.remove(CUT_OFF, LINKS + key)
                raise
            with cache.missed(LINKS, key):
                converted, maybe_charged = _convert([r.url for r in wrapped])
        # A refusal is not cached: the links are tried again next time.
        known = converted or {}
        saved = False
        if converted is not None:
            try:
                cache.put(LINKS, key, known)
                saved = True
            except OSError:
                pass  # paid for but not saved: the note stays
        if saved or (converted is None and not maybe_charged):
            with contextlib.suppress(OSError):
                cache.remove(CUT_OFF, LINKS + key)
    for r in wrapped:
        target = known.get(r.url)
        if target:
            r.url = _clean_url(target)
            r.domain = (urlsplit(target).hostname or "").removeprefix("www.")
        else:
            r.unresolved = True


def _convert(urls: list[str]) -> tuple[dict[str, str] | None, bool]:
    """Each wrapped link's target, or None when the converter could not be
    asked; and whether a failed request may have been charged for."""
    provider = providers.get("search")
    if not provider.ready():
        return None, False
    try:
        reply = provider.resolve_links(urls)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return None, False
    except httpx.HTTPError:
        return None, True  # sent, but the reply was lost
    try:
        data = reply.json()
    except ValueError:
        return None, True
    if not reply.response.is_success or not isinstance(data, dict):
        return None, True
    _record_spend(reply, f"resolve {len(urls)} result links")
    charged = (reply.cost or 0) > 0
    tasks = data.get("tasks")
    if data.get("status_code") != 20000:
        return None, charged
    if not isinstance(tasks, list) or not tasks:
        return None, True  # accepted, but without the task: it may have run
    out: dict[str, str] = {}
    for task in tasks:
        if not isinstance(task, dict) or task.get("status_code") != 20000:
            return None, charged
        result = task.get("result")
        if not isinstance(result, list):
            return None, True  # ran, but sent nothing back: not kept
        for row in result:
            for item in (row.get("items") or [row]) if isinstance(row, dict) else []:
                if isinstance(item, dict) and item.get("goto") and item.get("url"):
                    out[item["goto"]] = item["url"]
    return out, False


# A fixed set of lock files keeps the folder from growing.
_PAYING_LOCKS = 64


def _lock_path(key: str) -> str:
    slot = int(hashlib.sha256(key.encode("utf-8")).hexdigest(), 16) % _PAYING_LOCKS
    return f"serp-paying/{slot}.lock"


def request_keyword(keyword: str) -> str:
    """The keyword as DataForSEO's Google endpoints read it: they decode "+" as a
    space and "%" as an escape, so "c++ jobs" would be searched as "c   jobs"."""
    return keyword.replace("%", "%25").replace("+", "%2B")


def _request(
    keyword: str, country: str, language: str, device: str, depth: int, ai_overview: bool = False
) -> dict:
    provider = providers.get("search")
    if not provider.ready():
        raise SerpError("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are not set")
    task = {
        "keyword": request_keyword(keyword),
        "location_code": LOCATIONS[country][0],
        "language_code": language,
        "device": device,
        "depth": depth,
        # Resolving Google's redirect links adds a minute or so to the request.
        "resolve_goto_urls": True,
        **({"load_async_ai_overview": True} if ai_overview else {}),
    }
    try:
        reply = provider.search(task)
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        raise SerpError(f"DataForSEO request failed: {type(e).__name__}") from e
    except httpx.HTTPError as e:
        raise SerpError(f"DataForSEO request failed: {type(e).__name__}", maybe_charged=True) from e
    try:
        data = reply.json()
    except ValueError as e:
        raise SerpError(f"DataForSEO request failed: {type(e).__name__}", maybe_charged=True) from e
    if (
        not reply.response.is_success
        or not isinstance(data, dict)
        or not isinstance(data.get("status_code"), int)
    ):
        # Not DataForSEO's own reply (a gateway's, say): it may have run.
        raise SerpError("DataForSEO sent a reply that could not be read", maybe_charged=True)
    # Before any status: a request that failed can still be charged.
    _record_spend(reply, f"serp: {keyword} ({country})")
    charged = (reply.cost or 0) > 0
    if data.get("status_code") != 20000:
        raise SerpError(_refused(data.get("status_code")), maybe_charged=charged)
    tasks = data.get("tasks")
    task = tasks[0] if isinstance(tasks, list) and tasks else None
    if not isinstance(task, dict):
        raise SerpError("DataForSEO sent a reply that could not be read", maybe_charged=True)
    if task.get("status_code") == PARTIAL and _items(task):
        # Finished, but with only some of the results asked for: they are paid
        # for and used, and a later deeper search asks for the rest.
        return task
    if task.get("status_code") != 20000:
        raise SerpError(_refused(task.get("status_code")), maybe_charged=charged)
    result = task.get("result")
    if (
        not isinstance(result, list)
        or not result
        or not isinstance(result[0], dict)
        or "items" not in result[0]
    ):
        # Ran, but sent no result: not kept as a search that found nothing.
        raise SerpError("DataForSEO sent a search that could not be read", maybe_charged=True)
    return task


# DataForSEO's code for a task that finished with only part of its results.
PARTIAL = 40106


def _items(task: dict) -> list:
    result = task.get("result")
    first = result[0] if isinstance(result, list) and result else None
    items = first.get("items") if isinstance(first, dict) else None
    return items if isinstance(items, list) else []


def _refused(code: object) -> str:
    # DataForSEO's own message can speak of the account, and a failed build's
    # error is shown with the brief: only the code is kept.
    return (
        f"DataForSEO refused the search (status {code})"
        if isinstance(code, int)
        else "DataForSEO refused the search"
    )


def _record_spend(reply: providers.Reply, what: str) -> None:
    try:
        cache.record_spend(providers.choice("search"), reply.cost or 0.0, what, kind=meter.SEARCH)
    except (OSError, TypeError, ValueError) as e:
        # The search is paid for: losing it to a tally that cannot be written
        # would pay again next time.
        log.warning("Could not record search spend: %s", type(e).__name__)


def _readable(task: object, keyword: str, country: str, language: str, device: str, cached: bool) -> Serp:
    try:
        return _parse(task, keyword, country, language, device, cached)  # type: ignore[arg-type]
    except (AttributeError, TypeError, KeyError, IndexError) as e:
        raise SerpError("DataForSEO sent a search that could not be read") from e


def _parse(task: dict, keyword: str, country: str, language: str, device: str, cached: bool) -> Serp:
    items = ((task.get("result") or [{}])[0] or {}).get("items") or []
    results: list[SerpResult] = []
    questions: list[str] = []
    related: list[str] = []
    overview: dict | None = None
    nested: dict | None = None
    for item in items:
        kind = item.get("type")
        if kind == "organic" and item.get("url"):
            results.append(
                SerpResult(
                    rank=len(results) + 1,
                    url=item["url"] if _is_redirect(item["url"]) else _clean_url(item["url"]),
                    domain=(urlsplit(item["url"]).hostname or item.get("domain") or "").removeprefix("www."),
                    title=item.get("title") or "",
                    description=item.get("description") or "",
                )
            )
        elif kind == "people_also_ask":
            questions += [q["title"] for q in item.get("items") or [] if q.get("title")]
        elif kind == "related_searches":
            related += [str(r) for r in item.get("items") or []]
        elif kind == "ai_overview" and overview is None:
            overview = item
        elif kind == "knowledge_graph" and nested is None:
            # Google can put its overview inside the knowledge panel instead.
            nested = next(
                (
                    {**i, "type": "ai_overview"}
                    for i in item.get("items") or []
                    if isinstance(i, dict) and i.get("type") == "knowledge_graph_ai_overview_item"
                ),
                None,
            )
    return Serp(keyword, country, language, device, results, questions, related, cached, overview or nested)
