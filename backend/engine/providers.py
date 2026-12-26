"""Every outside service the brief builder calls, behind one interface (decision 0047).

There are five roles, each filled by one provider chosen in the environment:

- search: search results, and the targets of Google's wrapped links (DataForSEO)
- answers: what AI engines say about a keyword, and a small model's labels for a draft
  someone asked to check (DataForSEO)
- page: a plain request for a page (this server, free)
- page_fallback: a page the plain request could not read (Firecrawl)
- language: the words a page's text is about (Google, optional; decision 0078)

The rest of the engine asks `get(role)` for its provider and never calls a
service's client itself. A provider only sends: the caller reads the cache
first, keeps what comes back, records spend and decides what a failure means.
Each call returns the cost in US dollars when the service reports one.

A provider refuses to run unless its caller is acting on a cache miss
(`cache.missed`), so no call can skip the cache.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from . import cache


@dataclass(frozen=True)
class Reply:
    """What a provider sent back. `cost` is in US dollars, as the service reported
    it; None when it did not say."""

    response: httpx.Response | None = None
    data: Any = None
    cost: float | None = None
    # Why the reply could not be read as JSON, when it could not.
    unreadable: ValueError | None = None

    def json(self) -> Any:
        if self.unreadable is not None:
            raise self.unreadable
        return self.data


class NotCached(RuntimeError):
    """A provider was asked for something without the cache being read first."""


class Provider:
    name = ""
    role = ""

    def check_cache(self, kinds: tuple[str, ...], key: str | None = None) -> None:
        """Refuse unless the caller is acting on a cache miss for one of the kinds of
        entry this call's reply is kept as (and for `key`, when the provider knows
        it), and still holds every shared lock it took, so it is still the one to pay."""
        missed = cache.miss()
        if missed is None or missed[0] not in kinds or (key is not None and missed[1] != key):
            raise NotCached(f"{self.name} was called without the cache being checked first")
        cache.confirm_held()


def reported_cost(value: object) -> float | None:
    """A cost a service reported, or None when it did not report a usable one."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        cost = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return cost if math.isfinite(cost) and cost >= 0 else None


# The cache kinds each call's reply is kept as, so a miss for one kind of entry
# never lets a different call through.
SEARCHES = ("serp",)
LINKS = ("serp-goto",)
ANSWERS = ("ai-answer",)
AI_MODE = ("ai-mode",)
CHECKS = ("ai-check",)
PAGES = ("page", "page-import")
PAID_PAGES = ("page-paid",)
LANGUAGE = ("google-entities",)

DATAFORSEO_SERP = "https://api.dataforseo.com/v3/serp/google/organic/live/advanced"
DATAFORSEO_CONVERTER = "https://api.dataforseo.com/v3/appendix/goto_url_converter"
# An AI engine's own website, not its API (decision 0043).
DATAFORSEO_WEBSITE = "https://api.dataforseo.com/v3/ai_optimization/{engine}/llm_scraper/live/advanced"
# A small model's API, asked only which facts a draft covers (decision 0077). Never what an
# engine says about a keyword: that is read from its website.
DATAFORSEO_CHECK = "https://api.dataforseo.com/v3/ai_optimization/gemini/llm_responses/live"
DATAFORSEO_AI_MODE = "https://api.dataforseo.com/v3/serp/google/ai_mode/live/advanced"


class DataForSEO(Provider):
    """Search results, wrapped-link targets and AI answers, all from one account."""

    name = "dataforseo"

    @staticmethod
    def credentials() -> tuple[str, str] | None:
        login, password = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
        return (login, password) if login and password else None

    def ready(self) -> bool:
        return self.credentials() is not None

    def _post(self, endpoint: str, task: dict, timeout: float, kinds: tuple[str, ...]) -> Reply:
        """One task sent. Raises httpx's errors as they are: the caller decides
        whether a lost reply may have been charged for."""
        self.check_cache(kinds)
        auth = self.credentials()
        if auth is None:
            raise RuntimeError("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are not set")
        response = httpx.post(endpoint, json=[task], auth=auth, timeout=timeout)
        try:
            data = response.json()
        except ValueError as e:
            return Reply(response, unreadable=e)
        cost = reported_cost(data.get("cost")) if isinstance(data, dict) else None
        return Reply(response, data, cost)

    def search(self, task: dict) -> Reply:
        return self._post(DATAFORSEO_SERP, task, timeout=320, kinds=SEARCHES)

    def resolve_links(self, urls: list[str]) -> Reply:
        return self._post(DATAFORSEO_CONVERTER, {"goto_urls": urls}, timeout=300, kinds=LINKS)

    def ask(self, source: str, task: dict, timeout: float) -> Reply:
        """`source` is an engine id (chat_gpt, gemini), "ai_mode", or "check" for a draft's facts."""
        if source == "check":
            return self._post(DATAFORSEO_CHECK, task, timeout=timeout, kinds=CHECKS)
        if source == "ai_mode":
            return self._post(DATAFORSEO_AI_MODE, task, timeout=timeout, kinds=AI_MODE)
        return self._post(DATAFORSEO_WEBSITE.format(engine=source), task, timeout=timeout, kinds=ANSWERS)


GOOGLE_ENTITIES = "https://language.googleapis.com/v1/documents:analyzeEntities"


class GoogleLanguage(Provider):
    """Google's Natural Language service. Version 1: version 2 does not say how central a word is."""

    name = "google-language"

    @staticmethod
    def key() -> str:
        return os.environ.get("GOOGLE_LANGUAGE_API_KEY", "").strip()

    def ready(self) -> bool:
        return bool(self.key())

    def sendable(self) -> bool:
        """Whether the key can go in a header. One that cannot is refused here, because the
        HTTP library's own error repeats it."""
        return self.key().isascii() and self.key().isprintable() and " " not in self.key()

    def entities(self, text: str) -> Reply:
        """One page's text sent. The key goes in a header: an address is logged and put in errors."""
        self.check_cache(LANGUAGE)
        response = httpx.post(
            GOOGLE_ENTITIES,
            json={"document": {"type": "PLAIN_TEXT", "language": "en", "content": text}},
            headers={"X-Goog-Api-Key": self.key()},
            timeout=60,
        )
        try:
            return Reply(response, response.json())
        except ValueError as e:
            return Reply(response, unreadable=e)


ROLES = ("search", "answers", "page", "page_fallback", "language")
SWITCHES = {
    "search": "OPENOPTIMIZE_SEARCH_PROVIDER",
    "answers": "OPENOPTIMIZE_ANSWERS_PROVIDER",
    "page": "OPENOPTIMIZE_PAGE_PROVIDER",
    "page_fallback": "OPENOPTIMIZE_PAGE_FALLBACK_PROVIDER",
    "language": "OPENOPTIMIZE_LANGUAGE_PROVIDER",
}
DEFAULTS = {
    "search": "dataforseo",
    "answers": "dataforseo",
    "page": "direct",
    "page_fallback": "firecrawl",
    "language": "google",
}

_makers: dict[str, dict[str, Callable[[], Provider]]] = {role: {} for role in ROLES}


def register(role: str, name: str, make: Callable[[], Provider]) -> None:
    """Offer a provider for a role. A new service is added by writing one and
    registering it here; nothing else in the engine changes."""
    _makers[role][name] = make


register("search", "dataforseo", DataForSEO)
register("answers", "dataforseo", DataForSEO)
register("language", "google", GoogleLanguage)


def choice(role: str) -> str:
    """The provider the environment picks for a role, or the default."""
    return os.environ.get(SWITCHES[role], "").strip().lower() or DEFAULTS[role]


def get(role: str) -> Any:
    """The provider for a role. Raises ValueError for a name nothing registered."""
    if role.startswith("page"):
        from . import fetch  # noqa: F401 - registers the page readers it holds

    name = choice(role)
    make = _makers[role].get(name)
    if make is None:
        raise ValueError(f"{SWITCHES[role]}: no provider called {name!r}")
    return make()


def offered(role: str) -> list[str]:
    if role.startswith("page"):
        from . import fetch  # noqa: F401

    return sorted(_makers[role])
