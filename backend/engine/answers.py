"""What AI engines say about a keyword, and the facts they repeat.

Each engine is asked the keyword a few times through DataForSEO, the same
account that pays for the searches. Google's AI Overview comes from the search
already made and AI Mode from one more request. Every answer is cached like a
search, so a brief built again never pays twice. See docs/decisions/0043.

The answers are split into sentences and list items on this machine, and a
sentence is kept as a fact only when at least two answers say much the same
thing. Nothing here scores a draft.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import httpx
from spacy.lang.en.stop_words import STOP_WORDS

from . import cache, meter, providers, serp

log = logging.getLogger(__name__)

LLM_ENDPOINT = providers.DATAFORSEO_LLM
AI_MODE_ENDPOINT = providers.DATAFORSEO_AI_MODE


@dataclass(frozen=True)
class Engine:
    id: str
    label: str
    model: str
    # Extra request fields. Web search is asked for wherever DataForSEO offers
    # it, since the engines people use answer from the web.
    request: dict = field(default_factory=dict)
    # Countries the engine's web search can be pointed at. None: any we offer.
    countries: frozenset[str] | None = None


# Small models. A request costs $0.0006 plus what the engine charges, and web
# search is charged on top at the engine's own rate (decision 0043).
ENGINES = (
    # A reasoning model, like every ChatGPT model still on offer after January 2027:
    # DataForSEO cannot force those to search, so it decides for itself.
    Engine("chat_gpt", "ChatGPT", "gpt-6-luna", {"web_search": True}),
    # Perplexity's Sonar models search by default; the request has no switch for it.
    Engine("perplexity", "Perplexity", "sonar"),
    Engine("gemini", "Gemini", "gemini-3.5-flash-lite", {"web_search": True}, frozenset()),
    Engine(
        "claude",
        "Claude",
        "claude-haiku-4-5",
        {"web_search": True, "force_web_search": True},
        frozenset({"AU", "CA", "GB", "IN", "NZ", "US", "ZA"}),
    ),
)
SAMPLES = 3
# A sentence is kept as a fact when this many answers say it.
MIN_SAMPLES = 2
REQUESTS_AT_ONCE = 8
# DataForSEO refuses a prompt longer than this.
MAX_PROMPT = 500
TIMEOUT = 150


# A request DataForSEO turned down for good (a field it does not accept, a
# country AI Mode is not offered in) is not asked again for a day.
FAILED = "ai-failed"
FAILURE_KEPT_FOR = 24 * 60 * 60


class AnswerError(RuntimeError):
    def __init__(self, message: str, cost: float = 0.0, lasting: bool = False, maybe_charged: bool = False):
        super().__init__(message)
        self.cost = cost
        self.lasting = lasting
        self.maybe_charged = maybe_charged


def _tidy(keyword: str) -> str:
    # Case is kept: "US tax rules" is not "us tax rules" to an engine.
    return " ".join(keyword.split())


def _money(value: object) -> float:
    try:
        return float(value or 0)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _key(source: str, n: int, body: dict) -> str:
    """The whole request is in the key, so a change to a model or a setting asks again."""
    return f"{source}|{n}|{json.dumps(body, sort_keys=True)}"


def _credentials() -> bool:
    return providers.get("answers").ready()


def _lasting(code: object) -> bool:
    """A task DataForSEO refused for what was asked, not for the account or a busy moment."""
    return isinstance(code, int) and (40400 <= code < 40600 or code == 40102)


def _post(source: str, body: dict, what: str) -> dict:
    provider = providers.get("answers")
    if not provider.ready():
        raise AnswerError("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are not set")
    try:
        reply = provider.ask(source, body, timeout=TIMEOUT)
        data = reply.json()
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        raise AnswerError(f"DataForSEO request failed: {type(e).__name__}") from e
    except (httpx.HTTPError, ValueError) as e:
        # Sent, but the reply was lost: DataForSEO may have charged for it.
        raise AnswerError(f"DataForSEO request failed: {type(e).__name__}", maybe_charged=True) from e
    if (
        not reply.response.is_success
        or not isinstance(data, dict)
        or not isinstance(data.get("status_code"), int)
    ):
        # Not DataForSEO's own reply (a gateway's, say): the request may
        # have run and been charged for.
        raise AnswerError("DataForSEO sent a reply that could not be read", maybe_charged=True)
    cost = reply.cost or 0.0
    # DataForSEO charges for a task that ran even when the answer is no use.
    try:
        cache.record_spend(provider.name, cost, what, kind=meter.ANSWERS)
    except OSError as e:
        # The answer is paid for: losing it to a full tally would pay twice.
        log.warning("Could not record AI answer spend: %s", type(e).__name__)
    code = data.get("status_code")
    if code != 20000:
        raise AnswerError(_refused(code), cost, lasting=_lasting(code))
    tasks = data.get("tasks")
    task = tasks[0] if isinstance(tasks, list) and tasks and isinstance(tasks[0], dict) else None
    if task is None or not isinstance(task.get("status_code"), int):
        # Accepted, but without the task: it may have run and been charged.
        raise AnswerError("DataForSEO sent a reply that could not be read", cost, maybe_charged=True)
    code = task.get("status_code")
    if code != 20000:
        raise AnswerError(_refused(code), cost, lasting=_lasting(code))
    return task


def _refused(code: object) -> str:
    # DataForSEO's own message can speak of the account, and the brief is
    # shared with writers: only the code is kept.
    return (
        f"DataForSEO refused the request (status {code})"
        if isinstance(code, int)
        else "DataForSEO refused the request"
    )


def web_search() -> bool:
    """Whether the engines are asked to search the web. On unless
    OPENOPTIMIZE_AI_WEB_SEARCH is set to something other than 1, true, yes or on;
    unset or empty, it is on."""
    # Left empty in .env, it takes the default.
    value = os.environ.get("OPENOPTIMIZE_AI_WEB_SEARCH", "").strip().lower() or "true"
    return value in {"1", "true", "yes", "on"}


_SEARCH_FIELDS = ("web_search", "force_web_search")


def _llm_body(engine: Engine, keyword: str, country: str, searching: bool = True) -> dict:
    # Sonar searches by default whatever the setting: the request has no switch for it.
    request = (
        engine.request if searching else {k: v for k, v in engine.request.items() if k not in _SEARCH_FIELDS}
    )
    body: dict = {"user_prompt": keyword[:MAX_PROMPT], "model_name": engine.model, **request}
    searches = request.get("web_search") or engine.id == "perplexity"
    allowed = engine.countries is None or country in engine.countries
    if searches and allowed:
        body["web_search_country_iso_code"] = country
    return body


@dataclass(frozen=True)
class _Job:
    id: str
    kind: str
    key: str
    # The engine id, or "ai_mode", as the answers provider names it.
    source: str
    body: dict
    what: str
    before_paying: Callable[[], None]


@dataclass
class _Outcome:
    id: str
    task: dict | None = None
    error: str | None = None
    cost: float = 0.0


class _Unreadable(Exception):
    pass


def _cached(kind: str, key: str, max_age: float | None = None) -> dict | None:
    """A cached entry, or None when there is none. Raises `_Unreadable` when
    there is one that cannot be read."""
    try:
        text = cache.read_text(kind, key)
    except (OSError, UnicodeError) as e:
        raise _Unreadable from e
    if text is None:
        return None
    try:
        entry = json.loads(text)
    except ValueError as e:
        raise _Unreadable from e
    if not isinstance(entry, dict) or "value" not in entry:
        raise _Unreadable
    if max_age is not None:
        saved = entry.get("saved")
        if not isinstance(saved, (int, float)):
            raise _Unreadable
        if time.time() - saved >= max_age:
            return None
    value = entry["value"]
    if not isinstance(value, dict):
        raise _Unreadable  # saved, but holding nothing it could be
    return value


UNREADABLE_CACHE = "The saved answer could not be read. Delete it from the cache to ask again."


def _from_cache(job: _Job) -> _Outcome | None:
    try:
        task = _cached(job.kind, job.key)
    except _Unreadable:
        # It was paid for: buying it again on every build would pay each time.
        return _Outcome(job.id, error=UNREADABLE_CACHE)
    if task is not None:
        return _Outcome(job.id, task, cost=_money(task.get("cost")))
    try:
        refused = _cached(FAILED, job.key, max_age=FAILURE_KEPT_FOR)
    except _Unreadable:
        # It may be the only record of an answer that was paid for: not
        # bought again until it would have lapsed.
        try:
            recent = cache.age(FAILED, job.key) < FAILURE_KEPT_FOR
        except OSError:
            recent = True  # shared storage could not say: not bought on a guess
        if recent:
            return _Outcome(job.id, error=UNREADABLE_CACHE)
        refused = None
    if refused is None:
        return None
    if not isinstance(refused.get("error"), str):
        # Read, but not a note this code wrote: treated as unreadable.
        return _Outcome(job.id, error=UNREADABLE_CACHE)
    return _Outcome(job.id, error=refused["error"], cost=_money(refused.get("cost")))


# Paying for one request holds one of these locks, so two builds of the same
# keyword (in any process) never buy the same answer. A fixed set keeps the
# folder from growing.
_PAYING_LOCKS = 64


def _lock_path(key: str) -> str:
    slot = int(hashlib.sha256(key.encode("utf-8")).hexdigest(), 16) % _PAYING_LOCKS
    return f"ai-paying/{slot}.lock"


def _one(job: _Job) -> _Outcome:
    """One request, from the cache when it has been made before."""
    found = _from_cache(job)
    # A note that it is being bought may be another build's, still waiting
    # on DataForSEO: read under the lock, once that build has finished.
    if found is not None and found.error != PENDING:
        return _counted(job, found)
    if not _credentials():
        return _Outcome(job.id)
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(cache.locked(_lock_path(job.key)))
        except OSError as e:
            # Without the lock two builds could both pay: this one asks nothing.
            return _Outcome(job.id, error=f"Could not lock the answer cache: {type(e).__name__}")
        # Another build may have bought it while this one waited.
        found = _from_cache(job)
        return _counted(job, found) if found is not None else _buy(job)


def _counted(job: _Job, found: _Outcome) -> _Outcome:
    """An answer from the cache, recorded as one that cost nothing this time."""
    if found.task is not None:
        meter.hit(meter.ANSWERS, providers.choice("answers"), job.what)
    return found


PENDING = "Asked, but the answer was not saved; it may have been charged. It is asked again after a day."


def _buy(job: _Job) -> _Outcome:
    # Raises when the build should stop (the brief was deleted, or the build
    # failed), so nothing more is paid for. Not caught: it ends the asking.
    job.before_paying()
    # Noted before paying, so that if nothing can be saved afterwards (a full
    # disk, a crash) the next build still knows it was asked.
    try:
        cache.put(FAILED, job.key, {"error": PENDING, "cost": 0}, max_age=FAILURE_KEPT_FOR)
    except OSError as e:
        return _Outcome(
            job.id, error=f"Could not write to the answer cache, so it was not asked: {type(e).__name__}"
        )
    # The note can wait on the disk while the build stops: checked again.
    try:
        job.before_paying()
    except BaseException:
        _forget_pending(job)
        raise
    try:
        with cache.missed(job.kind, job.key):
            task = _post(job.source, job.body, job.what)
    except AnswerError as e:
        # A refusal of what was asked, or one that was charged for, is not
        # asked again for a day: asking again would fail or pay again.
        if e.lasting or e.cost > 0 or e.maybe_charged:
            _remember_failure(job, str(e), e.cost)
        else:
            _forget_pending(job)
        return _Outcome(job.id, error=str(e), cost=e.cost)
    except providers.NotCached:
        raise  # a fault in this code, not in the reply: never hidden as one
    except Exception as e:  # noqa: BLE001 - an odd reply must not cost the person their brief
        # Kept as pending: it may have run.
        return _Outcome(job.id, error=f"Unexpected error: {type(e).__name__}")
    cost = _money(task.get("cost"))
    try:
        cache.put(job.kind, job.key, task)
    except OSError as e:
        error = f"Could not cache the answer: {type(e).__name__}"
        # Paid for but not saved: the note keeps the next build from buying
        # it again within the day.
        _remember_failure(job, error, cost)
        return _Outcome(job.id, task, error=error, cost=cost)
    _forget_pending(job)
    return _Outcome(job.id, task, cost=cost)


def _forget_pending(job: _Job) -> None:
    # Left in place when the disk refuses: the answer is then asked a day later.
    with contextlib.suppress(OSError):
        cache.remove(FAILED, job.key)


def _remember_failure(job: _Job, error: str, cost: float) -> None:
    # Not remembered when the disk refuses: it is only asked again next time.
    with contextlib.suppress(OSError):
        cache.put(FAILED, job.key, {"error": error, "cost": cost}, max_age=FAILURE_KEPT_FOR)


@dataclass
class Asked:
    samples: list[dict]
    failed: list[dict]
    # Every task that was paid for, kept or not, in US dollars.
    cost: float = 0.0


def ask(
    keyword: str,
    country: str = "AU",
    language: str = "en",
    device: str = "desktop",
    before_paying: Callable[[], None] = lambda: None,
) -> Asked:
    """Every engine's answers to the keyword, and AI Mode's, cached or fresh.

    Engines are asked to search the web unless OPENOPTIMIZE_AI_WEB_SEARCH
    turns it off. Without DataForSEO keys, only answers already in the cache are used. A
    request that fails is listed in `failed`; it is asked again next time
    unless DataForSEO refused it for what was asked. `before_paying` runs
    before each paid request and raises to stop.
    """
    keyword = _tidy(keyword)
    searching = web_search()
    jobs: list[_Job] = []
    for engine in ENGINES:
        body = _llm_body(engine, keyword, country, searching)
        for n in range(1, SAMPLES + 1):
            jobs.append(
                _Job(
                    f"{engine.id}-{n}",
                    "ai-answer",
                    _key(engine.id, n, body),
                    engine.id,
                    body,
                    f"ai answer: {engine.id} {n} ({keyword})",
                    before_paying,
                )
            )
    location = serp.LOCATIONS.get(country)
    if location is not None:
        body = {
            "keyword": serp.request_keyword(keyword),
            "location_code": location[0],
            "language_code": language,
            "device": device,
        }
        jobs.append(
            _Job(
                "ai_mode",
                "ai-mode",
                _key("ai_mode", 1, body),
                "ai_mode",
                body,
                f"ai mode: {keyword} ({country})",
                before_paying,
            )
        )
    with ThreadPoolExecutor(max_workers=REQUESTS_AT_ONCE) as pool:
        # When the build stops, map cancels the answers not yet started.
        done = list(pool.map(meter.carry(_one), jobs))
    asked = Asked([], [])
    for outcome in done:
        asked.cost += outcome.cost
        found = None
        if outcome.task is not None:
            try:
                if not _well_formed(outcome.task):
                    raise ValueError("no items")
                found = sample_from_task(outcome.id, outcome.task)
            except Exception as e:  # noqa: BLE001 - one odd answer must not fail the brief
                asked.failed.append({"id": outcome.id, "error": f"Unreadable answer: {type(e).__name__}"})
                continue
        if outcome.error is not None:
            asked.failed.append({"id": outcome.id, "error": outcome.error})
        if found is not None:
            asked.samples.append(found)
    return asked


def _well_formed(task: dict) -> bool:
    """A result with its list of items, even an empty one: AI Mode can have no answer."""
    result = task.get("result")
    return (
        isinstance(result, list)
        and bool(result)
        and isinstance(result[0], dict)
        and isinstance(result[0].get("items"), list)
    )


def sample_from_task(sample_id: str, task: dict) -> dict | None:
    """One DataForSEO task as a sample, or None when it holds no answer."""
    return _ai_mode_sample(task) if sample_id == "ai_mode" else _llm_sample(sample_id, task)


def _citations(annotations: list | None, seen: dict[str, dict]) -> None:
    for a in annotations or []:
        # Gemini's url is a redirect through Google; direct_url is the page.
        url = (a or {}).get("direct_url") or (a or {}).get("url")
        if url and url not in seen:
            seen[url] = {"title": a.get("title") or "", "url": url}


def _llm_sample(sample_id: str, task: dict) -> dict | None:
    result = (task.get("result") or [None])[0] or {}
    parts: list[str] = []
    cited: dict[str, dict] = {}
    for item in result.get("items") or []:
        if item.get("type") != "message":
            continue  # a reasoning model's notes to itself are not its answer
        _citations(item.get("annotations"), cited)
        # A section can be part of a sentence (Claude splits around each cited
        # phrase), so a message's sections are joined as written.
        message = ""
        for section in item.get("sections") or []:
            message += section.get("text") or ""
            _citations(section.get("annotations"), cited)
        if message.strip():
            parts.append(message.strip())
    text = "\n\n".join(parts).strip()
    if not text:
        return None
    engine = next(e for e in ENGINES if sample_id.startswith(e.id + "-"))
    return {
        "id": sample_id,
        "source": engine.id,
        "label": engine.label,
        "model": result.get("model_name") or engine.model,
        # What the response says, not what was asked: an engine can answer
        # from memory even when told to search.
        "webSearch": bool(result.get("web_search")),
        "text": text,
        "citations": list(cited.values()),
        "cost": float(task.get("cost") or 0),
    }


def _overview_text(item: dict) -> tuple[str, list[dict]]:
    """The answer in a Google AI Overview or AI Mode item, and what it cites."""
    cited: dict[str, dict] = {}
    _citations(item.get("references"), cited)
    parts: list[str] = []
    for element in item.get("items") or []:
        if "paid" in str(element.get("type") or ""):
            continue  # an advert beside the answer is not part of it
        text = element.get("markdown") or element.get("text") or ""
        if element.get("title") and not element.get("markdown"):
            text = f"{element['title']}\n{text}"
        # An expanded element holds its answer in components.
        for component in element.get("components") or []:
            if not element.get("markdown") and (component.get("markdown") or component.get("text")):
                body = component.get("markdown") or component.get("text")
                if component.get("title") and not component.get("markdown"):
                    body = f"{component['title']}\n{body}"  # what the part is about
                text += "\n\n" + body
            _citations(component.get("references"), cited)
        if text.strip():
            parts.append(text.strip())
        _citations(element.get("references"), cited)
    # Google's own whole-answer text can carry the adverts too.
    # The answer's own parts first: they are what is read above, with adverts
    # left out. Google's whole-answer text is used only when they hold none.
    # It may hold an advert left out above, so it is not used when there was one.
    adverts = any("paid" in str(e.get("type") or "") for e in item.get("items") or [])
    text = "\n\n".join(parts) or ("" if adverts else item.get("markdown")) or ""
    return text.strip(), list(cited.values())


def overview_sample(item: dict | None) -> dict | None:
    """The AI Overview from a search, as a sample. It cost nothing beyond the search."""
    if not item:
        return None
    text, cited = _overview_text(item)
    if not text:
        return None
    return {
        "id": "ai_overview",
        "source": "ai_overview",
        "label": "AI Overview",
        "model": None,
        "webSearch": True,
        "text": text,
        "citations": cited,
        "cost": 0.0,
    }


def _ai_mode_sample(task: dict) -> dict | None:
    items = ((task.get("result") or [None])[0] or {}).get("items") or []
    item = next((i for i in items if i.get("type") == "ai_overview"), None)
    if item is None:
        return None
    text, cited = _overview_text(item)
    if not text:
        return None
    return {
        "id": "ai_mode",
        "source": "ai_mode",
        "label": "AI Mode",
        "model": None,
        "webSearch": True,
        "text": text,
        "citations": cited,
        "cost": float(task.get("cost") or 0),
    }


# ---- Facts -----------------------------------------------------------------

MIN_WORDS = 4
MAX_WORDS = 40
# Two sentences say the same thing when their content words, less the
# keyword's, overlap this much (Dice coefficient).
SAME_FACT = 0.5
# Abbreviations whose full stop never ends a sentence. "etc." often does, so it
# is not here; "no.", "approx." and "st." are guarded only where they abbreviate
# (see _ABBREVIATION).
_ABBREVIATIONS = ("e.g.", "i.e.", "vs.", "dr.", "mr.", "mrs.", "u.s.")
# Chat around the answer, never a claim.
_FILLER = re.compile(
    r"^(sure|certainly|of course|great question|i hope|i'm|i am|let me|here are|here's|here is|"
    r"feel free|if you have any|these steps|this guide|following these)\b",
    re.I,
)
# A summing-up opener: the sentence after it is often the answer's main claim.
_LEAD_IN = re.compile(r"^(in summary|in short|in conclusion|overall|to summarise|to summarize)\s*,?\s*", re.I)
_EDGE_DASH = re.compile(r"^(?:[\s–—]|-(?![$€£¥]?\d))+|[\s\-–—]+$")
_LIST_MARK = re.compile(r"^\s*(?:[-*•+]|\d{1,2}[.)])\s+")
_LINK = re.compile(r"\[([^\]]*)\]\((?:[^()]|\([^)]*\))*\)")
_CITE = re.compile(r"\[\d+(?:[,\s]+\d+)*\]|【[^】]*】|\[\^?\d+\]")
_URL = re.compile(r"https?://\S+")
# A decimal stays one number: "1.5 litres" is not "1" and "5".
# A currency and a percentage stay with their number: "$250" is not "€250".
# A minus sign stays too, but not the dash of a range ("3-4").
_WORD = re.compile(r"(?<![a-z0-9])-?[$€£¥]?\d+(?:[.,]\d+)*%?|[a-z0-9]+(?:'[a-z]+)?")


# Google's AI answers mark the quoted passage and name their sources inline:
# "` [Highlight start] flush the channels [Highlight end] `" and
# "...heights.\u2060NRMA Insurance +1[[1]](https://...)".
_HIGHLIGHT = re.compile(r"`?\s*\[Highlight (?:start|end)\]\s*`?")
_SOURCE_LABEL = re.compile(r"\u2060[^\u2060\[\n]*")
_NUMBERED_LINK = re.compile(r"\[\[\d+\]\]\((?:[^()]|\([^)]*\))*\)")


def _plain(line: str) -> str:
    line = _HIGHLIGHT.sub(" ", line)
    line = _SOURCE_LABEL.sub("", line)
    line = _NUMBERED_LINK.sub("", line)
    line = _LINK.sub(r"\1", line)
    line = _CITE.sub("", line)
    line = _URL.sub("", line)
    line = re.sub(r"[*_`]{1,3}", "", line)
    line = re.sub(r"\s+", " ", line).strip()
    # A citation taken out leaves its space behind.
    return re.sub(r"\s+([.,;:!?])", r"\1", line)


_ABBREVIATION = re.compile(
    # Only as a word of its own: "st." must not match the end of "first." or "1st.".
    r"(?<![A-Za-z0-9])(?:"
    + "|".join(re.escape(a) for a in _ABBREVIATIONS)
    # "No. 5", "approx. 20 litres" and "St Kilda" as "St. Kilda", but "Say no. Then".
    + r"|(?:no|approx)\.(?=\s+\d)|st\.(?=\s+[A-Z][a-z])"
    + ")",
    re.I,
)


def _sentences(text: str) -> list[str]:
    """Sentences, split after . ! or ? and a capital, with common abbreviations left whole."""
    # The full stops in an abbreviation are hidden while splitting, as written.
    guarded = _ABBREVIATION.sub(lambda m: m.group(0).replace(".", "\x00"), text)
    parts = re.split(r"(?<=[.!?])\s+(?=[\"“(A-Z0-9])", guarded)
    out = []
    for part in parts:
        part = part.replace("\x00", ".")
        out += [p.strip() for p in part.split("; ") if p.strip()]
    return out


def claims(text: str) -> list[str]:
    """The answer's sentences and list items that read as claims.

    Headings, questions, lead-ins ending in a colon, table rows, chat filler
    and anything very short or very long are left out.
    """
    out: list[str] = []
    for raw in text.splitlines():
        if (
            not raw.strip()
            or raw.lstrip().startswith(("#", "|"))
            # A quote, but not "> 5 litres", which is a bound.
            or re.match(r"\s*>(?!=?\s*-?[$€£¥]?\d)", raw)
            or re.fullmatch(r"\s*[-=*_]{3,}\s*", raw)
        ):
            continue
        item = _LIST_MARK.sub("", raw).strip()
        line = _plain(item)
        # A bold label on its own line ("**Tools**") is a heading by another
        # name. A bold sentence ("**Always wear gloves.**") is still a claim.
        bold = item.startswith(("**", "__")) and item.endswith(("**", "__"))
        if not line or (bold and not line.endswith((".", "!"))):
            continue
        for s in _sentences(line):
            # A dash left from a list is trimmed, but not a minus: "-5 degrees".
            s = _LEAD_IN.sub("", _EDGE_DASH.sub("", s.strip()))
            words = s.split()
            if not MIN_WORDS <= len(words) <= MAX_WORDS:
                continue
            if s.endswith(("?", ":")) or _FILLER.match(s):
                continue
            if not s.endswith((".", "!")):
                s += "."
            out.append(s[0].upper() + s[1:])
    return out


def _stem(word: str) -> str:
    word = word.removesuffix("'s")
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4 and not word.endswith("ss"):
            return word[: -len(suffix)]
    return word


# Words in nearly every piece of advice, which say nothing about which claim it is.
_WEAK = frozenset(
    {"need", "use", "make", "help", "ensure", "important", "way", "good", "best", "sure", "time"}
)
# Words that give a quantity. Two sentences giving different quantities are
# different claims, however much else they share ("twice a year" and "three or
# four times a year").
_QUANTITIES = frozenset(
    {
        "once",
        "twice",
        "thrice",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "dozen",
        "hundred",
        "thousand",
        "half",
        "quarter",
    }
)


# Number words as digits, so "twice" and "2 times" give the same quantity.
_NUMBERS = {
    "once": "1",
    "one": "1",
    "twice": "2",
    "two": "2",
    "thrice": "3",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "eleven": "11",
    "twelve": "12",
    "dozen": "12",
}


def _weak(word: str) -> bool:
    """A weak word in any of its forms: "uses", "using", "ensured"."""
    forms = {
        word,
        word.removesuffix("s"),
        word.removesuffix("es"),
        word.removesuffix("ed"),
        word.removesuffix("d"),
    }
    if word.endswith("ing"):
        forms |= {word[:-3], word[:-3] + "e"}
    return not forms.isdisjoint(_WEAK)


# A sentence that says not to do something is never the same claim as one
# that says to do it, however many words they share.
_NEGATIONS = frozenset(
    {"not", "never", "no", "nor", "none", "cannot", "without", "avoid", "don't", "doesn't"}
)
_NEGATED = "~not"


def _negation(found: list[str], i: int) -> bool:
    w = found[i]
    if w == "no" and i + 1 < len(found) and found[i + 1] in {"more", "less", "fewer"}:
        return False  # "no more than 5 litres" is a bound, like "at most"
    return w in _NEGATIONS or w.endswith("n't")


# Words that say the opposite of each other without a "not". Each word maps
# to its pair and its side of it.
_OPPOSITE_PAIRS = (
    ("safe", "unsafe"),
    ("safe", "dangerous"),
    ("necessary", "unnecessary"),
    ("effective", "ineffective"),
    ("suitable", "unsuitable"),
    ("advisable", "inadvisable"),
    ("possible", "impossible"),
    ("legal", "illegal"),
    ("likely", "unlikely"),
    ("common", "uncommon"),
    ("healthy", "unhealthy"),
    ("easy", "difficult"),
    ("easy", "hard"),
    ("allowed", "prohibited"),
    ("permitted", "prohibited"),
    ("recommended", "discouraged"),
    ("required", "optional"),
)
_OPPOSITES: dict[str, list[str]] = {}
for _at, (_yes, _no) in enumerate(_OPPOSITE_PAIRS):
    _OPPOSITES.setdefault(_yes, []).append(f"{_at}y")
    _OPPOSITES.setdefault(_no, []).append(f"{_at}n")


# Words between a number and what it counts: "2 times a year", "3 or 4 months".
_COUNT_FILLER = frozenset({"a", "an", "per", "times", "time", "or", "to", "and", "x", "every", "each"})


_DIGIT = re.compile(r"-?[$€£¥]?\d")


def _number(word: str) -> str | None:
    return _NUMBERS.get(word) or (word if _DIGIT.match(word) or word in _QUANTITIES else None)


# "at least 5" and "at most 5" are different amounts.
_BOUNDS = (
    (("no", "more", "than"), "<="),
    (("no", "less", "than"), ">="),
    (("no", "fewer", "than"), ">="),
    (("at", "least"), ">="),
    (("at", "most"), "<="),
    (("more", "than"), ">"),
    (("less", "than"), "<"),
    (("fewer", "than"), "<"),
    (("up", "to"), "<="),
    (("minimum",), ">="),
    (("maximum",), "<="),
    (("over",), ">"),
    (("above",), ">"),
    (("under",), "<"),
    (("below",), "<"),
)
_BOUND_WORDS = frozenset(w for words, _ in _BOUNDS for w in words)


def _bound(before: list[str]) -> str:
    for words, sign in _BOUNDS:
        if tuple(before[-len(words) :]) == words:
            return sign
    return ""


def _joined(found: list[str], i: int) -> str:
    """ "~" when the amount at i starts a range with the next one, "|" when
    they are alternatives, "" when neither."""
    if i + 2 >= len(found) or _number(found[i + 2]) is None:
        return ""
    word = found[i + 1]
    if word == "to" or (word == "and" and i > 0 and found[i - 1] in {"between", "from"}):
        return "~" + (_number(found[i + 2]) or "")
    if word == "or":
        return "|" + (_number(found[i + 2]) or "")
    return ""


def _quantity_marks(found: list[str]) -> set[str]:
    """Each quantity with what it counts ("#2:week"), and the words that follow
    ("@2:week=deck"): "2 weeks" is not "2 months", and "5 litres for the deck"
    is not "5 litres for the fence"."""
    marks: set[str] = set()
    first = True
    for i, word in enumerate(found):
        n = _number(word)
        if n is None:
            continue
        # And what has the first amount, from the words before it: "the deck
        # needs 5 litres" is not "the fence needs 5 litres". A later amount's
        # words before it are the earlier amount's words after it.
        before = []
        if first:
            before = [
                _stem(w) for w in found[:i] if w not in STOP_WORDS and w not in _BOUND_WORDS and not _weak(w)
            ][-2:]
            first = False
        n = _bound(found[:i]) + n
        # Up to the next amount: in "5 litres to the deck and 10 litres to the
        # fence", the deck is the 5 litres' and the fence the 10's.
        rest = []
        for w in found[i + 1 : i + 10]:
            if _number(w) is not None:
                break
            if w not in _COUNT_FILLER:
                rest.append(w)
        unit = _stem(rest[0]) if rest else ""
        marks.add(f"#{n}:{unit}")
        # How it joins the next amount: "between 2 and 4" allows 3, "2 or 4"
        # does not.
        joined = _joined(found, i)
        if joined:
            marks.add(f"#{n}{joined}")
        after = [_stem(w) for w in rest[1:] if w not in STOP_WORDS][:3]
        if after or before:
            # Which side each word is on is kept: "sand the deck, then 5
            # litres on the fence" is not "sand the fence, then 5 litres on
            # the deck".
            marks.add(f"@{n}:{unit}=" + ",".join(sorted(set(after))) + "|" + ",".join(sorted(set(before))))
    return marks


# "½" and "¼" are amounts too: as decimals they are compared like any other.
_FRACTIONS = {"½": ".5", "¼": ".25", "¾": ".75", "⅓": ".33", "⅔": ".67", "⅛": ".125"}
_FRACTION = re.compile(r"(-?)(\d*)\s?([½¼¾⅓⅔⅛])")


def _decimal(match: re.Match[str]) -> str:
    # The sign stays: "-½" is "-0.5".
    return f" {match.group(1)}{match.group(2) or '0'}{_FRACTIONS[match.group(3)]}"


# "2–4 coats" is "2 to 4 coats". A minus after a space ("-4") is left alone.
_DASHED_RANGE = re.compile(r"(\d)\s?[-\u2013\u2014]\s?(\d)")


_POWERS = str.maketrans({"²": "2", "³": "3"})

# "≥ 20" is "at least 20", and so on, so the bound is compared like the words.
_SYMBOL_BOUNDS = {
    "≥": "at least",
    ">=": "at least",
    "≤": "at most",
    "<=": "at most",
    ">": "more than",
    "<": "less than",
}
_SYMBOL_BOUND = re.compile(r">=|<=|[≥≤<>]")


def _content(text: str, skip: frozenset[str]) -> frozenset[str]:
    text = _FRACTION.sub(_decimal, text.lower().replace("\u2019", "'").replace("\u2212", "-"))
    # "m²" is not "m³": the power stays part of the unit.
    text = text.translate(_POWERS)
    text = _DASHED_RANGE.sub(r"\1 to \2", text)
    text = _SYMBOL_BOUND.sub(lambda m: f" {_SYMBOL_BOUNDS[m.group(0)]} ", text)
    found = _WORD.findall(text)
    words = {
        _NUMBERS.get(w) or _stem(w)
        for w in found
        if (w not in STOP_WORDS or w in _QUANTITIES) and not _weak(w)
    }
    if any(_negation(found, i) for i in range(len(found))):
        words.add(_NEGATED)
        words |= _negated(found)
    words |= {f"~{side}" for w in found for side in _OPPOSITES.get(w, ())}
    words = {w for w in words if w not in skip and w not in _WEAK}
    return frozenset(words | _quantity_marks(found))


def _negated(found: list[str]) -> set[str]:
    """What each "not" is about ("!use" in "do not use bleach"): "do not use
    bleach on painted timber" is not "use bleach on painted timber, not bare"."""
    out: set[str] = set()
    for i in range(len(found)):
        if _negation(found, i):
            # The action and what it is done to or with: "do not mix bleach
            # with vinegar" is not "do not mix bleach with ammonia".
            after = [_stem(x) for x in found[i + 1 :] if x not in STOP_WORDS and x not in _NEGATIONS]
            # In order: "replace copper with aluminium" is not the reverse.
            out.add("!" + ",".join(dict.fromkeys(after[:3])))
    return out


def _quantities(words: frozenset[str]) -> frozenset[str]:
    return frozenset(w for w in words if w.startswith("#"))


def _bindings(words: frozenset[str]) -> dict[str, tuple[set[str], set[str]]]:
    """Each quantity's words after it and before it."""
    out: dict[str, tuple[set[str], set[str]]] = {}
    for w in words:
        if w.startswith("@"):
            # A quantity given twice ("5 litres for the deck and 5 litres
            # for the fence") keeps the words after each.
            quantity, sides = w[1:].split("=", 1)
            after, before = sides.split("|", 1)
            found = out.setdefault(quantity, (set(), set()))
            found[0].update(x for x in after.split(",") if x)
            found[1].update(x for x in before.split(",") if x)
    return out


def _bound_apart(a: tuple[set[str], set[str]], b: tuple[set[str], set[str]]) -> bool:
    """Whether one quantity is tied to different things in two sentences."""
    wa, wb = a[0] | a[1], b[0] | b[1]
    if wa and wb and wa - wb and wb - wa:
        return True
    # The same words on swapped sides: "the deck ... 5 litres ... the fence"
    # and "the fence ... 5 litres ... the deck". One word on either side
    # ("the deck needs 5 litres", "5 litres for the deck") is the same.
    crossed, back = a[1] & b[0], a[0] & b[1]
    return bool(crossed and back and crossed != back)


def _sides(words: frozenset[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for w in words:
        if w.startswith("~") and w != _NEGATED:
            out.setdefault(w[1:-1], set()).add(w[-1])
    return out


def _scopes(words: frozenset[str]) -> frozenset[str]:
    return frozenset(w for w in words if w.startswith("!"))


def _marks(words: frozenset[str]) -> frozenset[str]:
    return frozenset(w for w in words if w.startswith(("#", "@", "~", "!")))


def _conflict(a: frozenset[str], b: frozenset[str]) -> bool:
    """Different quantities ("every 2 or 3 months", "every 3 or 4 months"), or
    one sentence saying not to."""
    if (_NEGATED in a) != (_NEGATED in b) or _scopes(a) != _scopes(b):
        return True
    # "safe" and "unsafe": the same pair, different sides. A sentence with
    # both sides of a pair only matches one with both too.
    sides_a, sides_b = _sides(a), _sides(b)
    if any(sides_a[p] != sides_b[p] for p in sides_a.keys() & sides_b.keys()):
        return True
    qa, qb = _quantities(a), _quantities(b)
    if qa and qb and qa != qb:
        return True
    # The same amount of different things: each sentence ties it to a word
    # the other does not ("the wooden deck", "the wooden fence").
    ba, bb = _bindings(a), _bindings(b)
    return any(_bound_apart(ba[q], bb[q]) for q in ba.keys() & bb.keys())


def _same(a: frozenset[str], b: frozenset[str]) -> float:
    if _conflict(a, b):
        return 0.0
    # The marks agree by now; they are not words in common.
    a, b = a - _marks(a), b - _marks(b)
    shared = len(a & b)
    # One word in common is enough only when a sentence has just one to give.
    if shared < min(2, len(a), len(b)) or shared == 0:
        return 0.0
    return 2 * shared / (len(a) + len(b))


def _supported(group: list[tuple[str, str, frozenset[str]]]) -> list[tuple[str, str, frozenset[str]]]:
    """The sentences whose quantities at least two answers give, so a fact
    never states a number only one answer said."""
    by_quantities: dict[frozenset[str], set[str]] = {}
    for sid, _, words in group:
        by_quantities.setdefault(_quantities(words), set()).add(sid)
    return [
        m for m in group if not _quantities(m[2]) or len(by_quantities[_quantities(m[2])]) >= MIN_SAMPLES
    ] or group


def _backs(member: frozenset[str], claim: frozenset[str]) -> bool:
    """Whether a sentence says (nearly) all a claim does: "apply grout to the
    tiles" does not back "clean and dry the tiles before sealing". Up to a
    third of a claim's words may be missing, so answers worded differently
    still back each other; a claim of one or two words needs them all."""
    if _quantities(claim) - _quantities(member):
        return False  # a fact's amount is backed only by answers that give it
    missing = (claim - _marks(claim)) - (member - _marks(member))
    plain = claim - _marks(claim)
    return len(missing) <= max(1, len(plain) // 3) if len(plain) >= 3 else not missing


def _best_supported(
    candidates: list[tuple[str, str, frozenset[str]]], group: list[tuple[str, str, frozenset[str]]]
) -> tuple[str, set[str]] | None:
    """The sentence the most answers back in full, with those answers; the most
    central, then the shorter, on a tie. None when no sentence has two."""
    best: tuple[tuple[int, float, int], str, set[str]] | None = None
    for _, text, words in candidates:
        backing = {sid for sid, _, other in group if _backs(other, words)}
        likeness = sum(_same(words, other[2]) for other in candidates if other[2] is not words)
        rank = (len(backing), likeness, -len(text))
        if best is None or rank > best[0]:
            best = (rank, text, backing)
    if best is None or len(best[2]) < MIN_SAMPLES:
        return None
    return best[1], best[2]


def facts(samples: list[dict], keyword: str) -> list[dict]:
    """Sentences that at least two samples say, each with the samples that say it.

    Sentences are taken in sample order and each joins the group whose first
    sentence it is most like, unless it gives a different quantity from a
    sentence already in it, or starts its own. The order of samples is fixed,
    so the same answers always give the same facts. A group's fact is the
    sentence most like the others in it, the shorter on a tie.
    """
    skip = frozenset(_stem(w) for w in _WORD.findall(keyword.lower()))
    groups: list[list[tuple[str, str, frozenset[str]]]] = []
    for sample in samples:
        for sentence in claims(sample["text"]):
            words = _content(sentence, skip)
            if not words:
                continue  # says nothing beyond the keyword
            best, best_at = 0.0, -1
            for g, group in enumerate(groups):
                # A quantity that differs from any member's would make the
                # group's answers disagree, whatever its first sentence says.
                if any(_conflict(words, member[2]) for member in group):
                    continue
                score = _same(words, group[0][2])
                if score > best:
                    best, best_at = score, g
            entry = (sample["id"], sentence, words)
            if best >= SAME_FACT:
                groups[best_at].append(entry)
            else:
                groups.append([entry])
    order = {s["id"]: i for i, s in enumerate(samples)}
    source = {s["id"]: s["source"] for s in samples}
    kept = []
    for at, group in enumerate(groups):
        if len({sid for sid, _, _ in group}) < MIN_SAMPLES:
            continue
        # Answers that each say two close claims ("with a soft brush", "with
        # warm water") put both in one group: each is a fact if backed.
        candidates = _supported(group)
        while candidates:
            found = _best_supported(candidates, group)
            if found is None:
                break
            text, backing = found
            chosen = next(w for _, t, w in candidates if t == text)
            seen = sorted(backing, key=order.__getitem__)
            kept.append((-len(seen), at, text, seen))
            candidates = [c for c in candidates if not _backs(c[2], chosen) and not _backs(chosen, c[2])]
    kept.sort(key=lambda k: (k[0], k[1]))
    return [
        {
            "id": f"fact-{i + 1}",
            "text": text,
            "samples": seen,
            "sources": list(dict.fromkeys(source[s] for s in seen)),
        }
        for i, (_, _, text, seen) in enumerate(kept)
    ]


def summary(samples: list[dict], failed: list[dict], keyword: str, cost: float) -> dict:
    """The brief's `ai` section: the facts, the answers they came from, and what the answers cost."""
    return {
        "facts": facts(samples, keyword),
        "samples": samples,
        **({"failed": failed} if failed else {}),
        # What every request cost when it was bought, in US dollars, kept or
        # not. A brief built again from the cache costs nothing more, but
        # still shows it.
        "cost": round(cost, 6),
    }
