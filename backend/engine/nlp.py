"""The words Google's Natural Language service recognises in the ranking pages (decision 0078).

Optional: it needs a Google key of the person's own, and without one nothing here runs.
Only the ranking pages' text is sent, never the draft. Each reply is cached by the exact
text sent, so a page is paid for once and a rebuild reads the same words again.

This module asks and tidies. `terms.choose` decides which words become terms.
"""

from __future__ import annotations

import contextlib
import hashlib
import math
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import httpx

from . import cache, meter, providers, scorer
from .extract import Page

KIND = "google-entities"
# A reply that was paid for but could not be used is not asked for again for a day.
FAILED = "google-entities-failed"
FAILURE_KEPT_FOR = 24 * 60 * 60.0
# What is sent for one page at most. Google takes up to a million bytes.
MAX_CHARS = 100_000
# Google charges by the thousand characters or part of one, for each request.
UNIT_CHARS = 1000
REQUESTS_AT_ONCE = 4
TRIES = 2
RETRY_AFTER = 2.0
# What Google calls these is never a word to write about.
IGNORED = frozenset({"NUMBER", "PRICE", "DATE", "PHONE_NUMBER", "ADDRESS"})

REFUSED = "Google refused the key"
BUSY = "Google's limit for this key was reached"
UNREACHABLE = "Google could not be reached"
UNUSABLE = "Google's reply could not be used"
DECLINED = "Google did not accept the request"
SPOILED = "A reply saved from Google could not be read"
UNREADABLE = "The saved replies could not be reached"
UNSAVED = "The reply could not be saved, so nothing was asked"


class LanguageError(RuntimeError):
    """Google gave no usable answer. The message is one of the fixed ones above: nothing Google
    or the HTTP library said is repeated, because either could hold the key."""


@dataclass
class Word:
    """One word or name Google recognised, over every page it was found on."""

    name: str
    keys: set[str]  # how the scorer matches it
    types: Counter = field(default_factory=Counter)
    pages: dict[int, list] = field(default_factory=dict)  # page index -> [salience, mentions]
    forms: Counter = field(default_factory=Counter)
    proper: int = 0  # mentions Google reads as a name, such as "Sydney"
    mentions: int = 0
    links: dict[str, tuple[float, str]] = field(default_factory=dict)  # wikipedia, mid -> (salience, value)
    out: str = ""  # why it is not a term

    @property
    def type(self) -> str:
        return min(self.types, key=lambda t: (-self.types[t], t))

    def add(self, other: Word) -> None:
        """Take in another word that turned out to be the same term."""
        self.keys |= other.keys
        self.types.update(other.types)
        self.forms.update(other.forms)
        self.proper += other.proper
        self.mentions += other.mentions
        for page, (salience, mentions) in other.pages.items():
            mine = self.pages.setdefault(page, [0.0, 0])
            mine[0] += salience
            mine[1] += mentions
        for name, found in other.links.items():
            if name not in self.links or found[0] > self.links[name][0]:
                self.links[name] = found


def page_text(page: Page) -> str:
    """The page's main text as it is sent."""
    return "\n".join(b["text"] for b in page.blocks)[:MAX_CHARS]


def cache_key(text: str) -> str:
    return f"v1|entities|en|{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def _text(mention: dict) -> str:
    return " ".join(mention["text"]["content"].split())


def words(replies: list[dict]) -> list[Word]:
    """Every word Google recognised, one for each way the scorer matches it, most widely found first."""
    seen: list[tuple[int, str, dict, list[str]]] = []
    for page, reply in enumerate(replies):
        for entity in reply.get("entities", []):
            name = " ".join(str(entity.get("name") or "").split())
            if entity.get("type") in IGNORED or not any(c.isalpha() for c in name):
                continue
            seen.append((page, name, entity, entity.get("mentions") or []))
    said = [name for _, name, _, _ in seen]
    texts = list(dict.fromkeys(said + [_text(m) for _, _, _, mentions in seen for m in mentions]))
    match = dict(zip(texts, scorer.keys(texts), strict=True)) if texts else {}
    found: dict[str, Word] = {}
    for page, name, entity, mentions in seen:
        key = match[name]
        if not key:
            continue
        salience = float(entity.get("salience") or 0.0)
        meta = entity.get("metadata") or {}
        links = {
            ours: (salience, str(meta[theirs]))
            for ours, theirs in (("wikipedia", "wikipedia_url"), ("mid", "mid"))
            if meta.get(theirs)
        }
        word = Word(
            name,
            {key},
            Counter({str(entity.get("type") or "OTHER"): max(1, len(mentions))}),
            {page: [salience, max(1, len(mentions))]},
            # As the page writes it, where that is the same word and not "it" or a longer name.
            Counter(t for m in mentions if match[t := _text(m)] == key) or Counter([name]),
            sum(1 for m in mentions if m.get("type") == "PROPER"),
            max(1, len(mentions)),
            links,
        )
        if key in found:
            found[key].add(word)
        else:
            found[key] = word
    for word in found.values():
        word.name = min(word.forms, key=lambda f: (-word.forms[f], f))
    return sorted(found.values(), key=lambda w: (-len(w.pages), w.name.lower(), w.name))


@dataclass
class Asked:
    """What Google said about the pages: the words, or why there are none."""

    words: list[Word] | None = None
    error: str = ""


def ready(language: str = "en") -> bool:
    """Whether to ask: there is a key, and the brief is in English, as our lists of everyday
    words and places are. Without a key nothing is used, cached replies included."""
    return language == "en" and providers.get("language").ready()


def ask(pages: list[Page], before_paying: Callable[[], None] = lambda: None) -> Asked:
    """The words Google recognises in the pages, cached or fresh.

    All the pages or none: a brief built from some of them would change on its next
    rebuild, when the rest arrive. The replies that did come are cached, so trying again
    pays only for the others. `before_paying` runs before each request and raises to stop.
    """
    stopped = threading.Event()

    def one(page: Page) -> dict | LanguageError | None:
        if stopped.is_set():
            return None
        try:
            return _reply(page_text(page), before_paying)
        except LanguageError as e:
            stopped.set()
            return e
        except BaseException:
            stopped.set()
            raise

    with ThreadPoolExecutor(max_workers=REQUESTS_AT_ONCE) as pool:
        got = list(pool.map(meter.carry(one), pages))
    failed = next((g for g in got if isinstance(g, LanguageError)), None)
    if failed is not None:
        return Asked(error=str(failed))
    return Asked(words([g for g in got if isinstance(g, dict)]))


def _reply(text: str, before_paying: Callable[[], None]) -> dict:
    """Google's reply for one page's text, from the cache when it has been asked before."""
    key = cache_key(text)
    found = _saved(key)
    if found is not None:
        return found
    slot = int(hashlib.sha256(key.encode("utf-8")).hexdigest(), 16) % 4096
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(cache.locked(f"google-paying/{slot}.lock"))
        except OSError:
            raise LanguageError(UNSAVED) from None
        # Another build may have asked while this one waited.
        found = _saved(key)
        return found if found is not None else _buy(text, key, before_paying)


def _saved(key: str) -> dict | None:
    try:
        found = cache.get(KIND, key)
        spent = cache.get(FAILED, key, max_age=FAILURE_KEPT_FOR) if found is None else None
    except OSError:
        raise LanguageError(UNREADABLE) from None
    except (ValueError, KeyError, TypeError):
        raise _spoiled(key) from None
    if spent is not None:
        raise LanguageError(UNUSABLE)
    if found is None:
        return None
    if not usable(found):
        raise _spoiled(key)
    meter.hit(meter.PAGES, providers.get("language").name, "language: a page")
    return found


def _spoiled(key: str) -> LanguageError:
    """Drop a saved reply that cannot be read, and wait a day before paying for it again."""
    with contextlib.suppress(OSError):
        cache.put(FAILED, key, True, max_age=FAILURE_KEPT_FOR)
        cache.remove(KIND, key)
    return LanguageError(SPOILED)


def _buy(text: str, key: str, before_paying: Callable[[], None]) -> dict:
    try:
        # A full disk is found out before paying, not after.
        cache.put(f"{KIND}-check", key, True)
        cache.remove(f"{KIND}-check", key)
    except OSError:
        raise LanguageError(UNSAVED) from None
    provider = providers.get("language")
    if not provider.sendable():
        raise LanguageError(REFUSED)
    for tries_left in reversed(range(TRIES)):
        before_paying()
        try:
            with cache.missed(KIND, key):
                reply = provider.entities(text)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if not tries_left:
                raise LanguageError(UNREACHABLE) from None
        except providers.NotCached:
            raise
        except OSError:
            raise LanguageError(UNSAVED) from None  # the shared lock was lost: nothing was sent
        except Exception:  # noqa: BLE001 - what the library says can hold the key, so it goes no further
            # It was sent, so Google may have charged for it.
            _record(provider.name, text, None, "language: a page (no reply, may be charged)")
            raise LanguageError(UNREACHABLE) from None
        else:
            status = reply.response.status_code
            if status == 200:
                break
            if status < 500 or not tries_left:
                raise LanguageError(_refusal(status, reply))
        time.sleep(RETRY_AFTER)
    _record(provider.name, text, reply.cost, "language: a page (cost not reported)")
    if reply.unreadable is not None or not usable(reply.data):
        with contextlib.suppress(OSError):
            cache.put(FAILED, key, True, max_age=FAILURE_KEPT_FOR)
        raise LanguageError(UNUSABLE)
    with contextlib.suppress(OSError):
        cache.put(KIND, key, reply.data)
    return reply.data


def _record(provider: str, text: str, cost: float | None, what: str) -> None:
    """Google does not say what it charged, so only the units are known."""
    units = max(1, math.ceil(len(text) / UNIT_CHARS))
    with contextlib.suppress(OSError):
        cache.record_spend(provider, cost or 0.0, what, units, kind=meter.PAGES)


def _refusal(status: int, reply: providers.Reply) -> str:
    if status in (401, 403):
        return REFUSED
    if status == 429:
        return BUSY
    if status >= 500:
        return UNREACHABLE
    # A wrong key is a plain 400, told apart only by the reason inside.
    return REFUSED if "API_KEY" in str(reply.data) else DECLINED


def usable(reply: object) -> bool:
    """Whether a reply has the shape the rest of this module reads. Google leaves an empty list out."""
    if not isinstance(reply, dict) or not ("entities" in reply or "language" in reply):
        return False
    entities = reply.get("entities", [])
    return isinstance(entities, list) and all(
        isinstance(e, dict)
        and isinstance(e.get("name"), str)
        and isinstance(e.get("type", ""), str)
        and isinstance(e.get("salience", 0.0), (int, float))
        and isinstance(e.get("metadata", {}), dict)
        and isinstance(e.get("mentions", []), list)
        and all(
            isinstance(m, dict)
            and isinstance(m.get("text"), dict)
            and isinstance(m["text"].get("content"), str)
            for m in e.get("mentions", [])
        )
        for e in entities
    )


# Words found on fewer pages than this are counted but not listed: they are most of what
# Google returns, and would make every brief several times larger.
LISTED_PAGES = 2


def summary(words: list[Word], terms: list[dict], pages: int) -> dict:
    """What the brief keeps: each word, where Google found it, and the term it is or why it is not one.

    Also marks each term Google recognises, in place, with the id of its word.
    """
    spelled = list(dict.fromkeys(v for t in terms for v in t["variants"]))
    match = dict(zip(spelled, scorer.keys(spelled), strict=True)) if spelled else {}
    owner: dict[str, int] = {}
    for i, t in enumerate(terms):
        for v in t["variants"]:
            owner.setdefault(match[v], i)
    # Two words can be one term ("feed" and "feeding"): together they are that term's word.
    mine: dict[int, Word] = {}
    rest: list[Word] = []
    for word in words:
        i = next((owner[k] for k in sorted(word.keys) if k in owner), None)
        if i is None:
            rest.append(word)
        elif i in mine:
            mine[i].add(word)
        else:
            mine[i] = word
    of = {id(word): i for i, word in mine.items()}
    listed = [w for w in [*mine.values(), *rest] if id(w) in of or len(w.pages) >= LISTED_PAGES]
    listed.sort(key=lambda w: (-len(w.pages), -sum(s for s, _ in w.pages.values()), w.name.lower(), w.name))
    out = []
    for n, word in enumerate(listed):
        entity: dict = {
            "id": f"g{n}",
            "name": word.name,
            "type": word.type,
            # Averaged over every page read, as TF is: a page without it counts as nought.
            "salience": round(sum(s for s, _ in word.pages.values()) / pages, 5),
            "pages": [
                {"page": p, "salience": round(s, 5), "mentions": m}
                for p, (s, m) in sorted(word.pages.items())
            ],
            **{name: value for name, (_, value) in sorted(word.links.items())},
        }
        if id(word) in of:
            term = terms[of[id(word)]]
            entity["term"] = term["id"]
            term["google"] = entity["id"]
        else:
            entity["out"] = word.out or ("pages" if len(word.pages) < 3 else "repeat")
        out.append(entity)
    return {"entities": out, "unlisted": len(rest) + len(mine) - len(listed)}
