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

import os
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import httpx
from spacy.lang.en.stop_words import STOP_WORDS

from . import cache, serp

LLM_ENDPOINT = "https://api.dataforseo.com/v3/ai_optimization/{engine}/llm_responses/live"
AI_MODE_ENDPOINT = "https://api.dataforseo.com/v3/serp/google/ai_mode/live/advanced"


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


# Small, cheap models: a sample costs about a tenth of a US cent.
ENGINES = (
    Engine("chat_gpt", "ChatGPT", "gpt-4o-mini", {"web_search": True, "force_web_search": True}),
    # Perplexity's Sonar models always search; the request has no switch for it.
    Engine("perplexity", "Perplexity", "sonar"),
    Engine("gemini", "Gemini", "gemini-2.5-flash", {"web_search": True}, frozenset()),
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


class AnswerError(RuntimeError):
    pass


def _key(engine: Engine, keyword: str, country: str, n: int) -> str:
    return f"{engine.id}|{engine.model}|{keyword}|{country}|{n}"


def answer_key(engine_id: str, keyword: str, country: str, n: int) -> str:
    """The cache key of one sample, so a fixture can stand in for it."""
    engine = next(e for e in ENGINES if e.id == engine_id)
    return _key(engine, _tidy(keyword), country, n)


def ai_mode_key(keyword: str, country: str, language: str, device: str) -> str:
    return f"{_tidy(keyword)}|{country}|{language}|{device}"


def _tidy(keyword: str) -> str:
    return " ".join(keyword.split()).lower()


def _credentials() -> tuple[str, str] | None:
    login, password = os.environ.get("DATAFORSEO_LOGIN"), os.environ.get("DATAFORSEO_PASSWORD")
    return (login, password) if login and password else None


def _post(url: str, body: dict, what: str) -> dict:
    auth = _credentials()
    if auth is None:
        raise AnswerError("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are not set")
    try:
        data = httpx.post(url, json=[body], auth=auth, timeout=TIMEOUT).json()
    except (httpx.HTTPError, ValueError) as e:
        raise AnswerError(f"DataForSEO request failed: {type(e).__name__}") from e
    # DataForSEO charges for a task that ran even when the answer is no use.
    cache.record_spend("dataforseo", float(data.get("cost") or 0), what)
    if data.get("status_code") != 20000:
        raise AnswerError(f"DataForSEO: {data.get('status_message', 'unknown error')}")
    task = (data.get("tasks") or [{}])[0]
    if task.get("status_code") != 20000:
        raise AnswerError(f"DataForSEO: {task.get('status_message', 'unknown error')}")
    return task


def _llm_body(engine: Engine, keyword: str, country: str) -> dict:
    body: dict = {"user_prompt": keyword[:MAX_PROMPT], "model_name": engine.model, **engine.request}
    searches = engine.request.get("web_search") or engine.id == "perplexity"
    allowed = engine.countries is None or country in engine.countries
    if searches and allowed:
        body["web_search_country_iso_code"] = country
    return body


def _one(job: tuple) -> tuple[str, dict | None, str | None]:
    """One cached request. Returns its id, the task and any error."""
    sample_id, kind, key, url, body, what, cache_only, before_paying = job
    task = cache.get(kind, key)
    if task is not None:
        return sample_id, task, None
    if cache_only or _credentials() is None:
        return sample_id, None, None
    # Raises when the brief was deleted meanwhile, so nothing more is paid for.
    before_paying()
    try:
        task = _post(url, body, what)
    except AnswerError as e:
        return sample_id, None, str(e)
    cache.put(kind, key, task)
    return sample_id, task, None


@dataclass
class Asked:
    samples: list[dict]
    failed: list[dict]


def ask(
    keyword: str,
    country: str = "AU",
    language: str = "en",
    device: str = "desktop",
    cache_only: bool = False,
    before_paying: Callable[[], None] = lambda: None,
) -> Asked:
    """Every engine's answers to the keyword, and AI Mode's, cached or fresh.

    Without DataForSEO keys, or with `cache_only`, only answers already in the
    cache are used. A request that fails is listed in `failed` and not cached,
    so the next build tries it again. `before_paying` runs before each paid
    request and raises to stop.
    """
    keyword = _tidy(keyword)
    jobs: list[tuple] = []
    for engine in ENGINES:
        for n in range(1, SAMPLES + 1):
            jobs.append(
                (
                    f"{engine.id}-{n}",
                    "ai-answer",
                    _key(engine, keyword, country, n),
                    LLM_ENDPOINT.format(engine=engine.id),
                    _llm_body(engine, keyword, country),
                    f"ai answer: {engine.id} {n} ({keyword})",
                    cache_only,
                    before_paying,
                )
            )
    location = serp.LOCATIONS.get(country)
    if location is not None:
        mode_body = {
            "keyword": keyword,
            "location_code": location[0],
            "language_code": language,
            "device": device,
        }
        jobs.append(
            (
                "ai_mode",
                "ai-mode",
                ai_mode_key(keyword, country, language, device),
                AI_MODE_ENDPOINT,
                mode_body,
                f"ai mode: {keyword} ({country})",
                cache_only,
                before_paying,
            )
        )
    with ThreadPoolExecutor(max_workers=REQUESTS_AT_ONCE) as pool:
        done = list(pool.map(_one, jobs))
    samples: list[dict] = []
    failed: list[dict] = []
    for sample_id, task, error in done:
        if error is not None:
            failed.append({"id": sample_id, "error": error})
        elif task is not None:
            found = _ai_mode_sample(task) if sample_id == "ai_mode" else _llm_sample(sample_id, task)
            if found is not None:
                samples.append(found)
    return Asked(samples, failed)


def _citations(annotations: list | None, seen: dict[str, dict]) -> None:
    for a in annotations or []:
        url = (a or {}).get("url")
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
        for section in item.get("sections") or []:
            if section.get("text"):
                parts.append(section["text"])
            _citations(section.get("annotations"), cited)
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
        text = element.get("markdown") or element.get("text") or ""
        if element.get("title") and not element.get("markdown"):
            text = f"{element['title']}\n{text}"
        if text.strip():
            parts.append(text.strip())
        _citations(element.get("references"), cited)
    text = item.get("markdown") or "\n\n".join(parts)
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
_ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "approx.", "vs.", "dr.", "mr.", "mrs.", "st.", "no.", "u.s.")
_FILLER = re.compile(
    r"^(sure|certainly|of course|great question|i hope|i'm|i am|let me|here are|here's|here is|"
    r"in summary|in conclusion|overall|to summarise|to summarize|feel free|if you have any|"
    r"these steps|this guide|following these)\b",
    re.I,
)
_LIST_MARK = re.compile(r"^\s*(?:[-*•+]|\d{1,2}[.)])\s+")
_LINK = re.compile(r"\[([^\]]*)\]\((?:[^()]|\([^)]*\))*\)")
_CITE = re.compile(r"\[\d+(?:[,\s]+\d+)*\]|【[^】]*】|\[\^?\d+\]")
_URL = re.compile(r"https?://\S+")
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


def _plain(line: str) -> str:
    line = _LINK.sub(r"\1", line)
    line = _CITE.sub("", line)
    line = _URL.sub("", line)
    line = re.sub(r"[*_`]{1,3}", "", line)
    line = re.sub(r"\s+", " ", line).strip()
    # A citation taken out leaves its space behind.
    return re.sub(r"\s+([.,;:!?])", r"\1", line)


def _sentences(text: str) -> list[str]:
    """Sentences, split after . ! or ? and a capital, with common abbreviations left whole."""
    guarded = text
    for i, abbr in enumerate(_ABBREVIATIONS):
        guarded = re.sub(re.escape(abbr), f"\x00{i}\x00", guarded, flags=re.I)
    parts = re.split(r"(?<=[.!?])\s+(?=[\"“(A-Z0-9])", guarded)
    out = []
    for part in parts:
        for i, abbr in enumerate(_ABBREVIATIONS):
            part = part.replace(f"\x00{i}\x00", abbr)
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
            or raw.lstrip().startswith(("#", "|", ">"))
            or re.fullmatch(r"\s*[-=*_]{3,}\s*", raw)
        ):
            continue
        line = _plain(_LIST_MARK.sub("", raw))
        # A bold label on its own line ("**Tools**") is a heading by another name.
        if not line or (raw.strip().startswith(("**", "__")) and raw.strip().endswith(("**", "__"))):
            continue
        for s in _sentences(line):
            s = s.strip(" -–—")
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


def _content(text: str, skip: frozenset[str]) -> frozenset[str]:
    words = (_stem(w) for w in _WORD.findall(text.lower()) if w not in STOP_WORDS or w in _QUANTITIES)
    return frozenset(w for w in words if w not in skip and w not in _WEAK)


def _quantities(words: frozenset[str]) -> frozenset[str]:
    return frozenset(w for w in words if w in _QUANTITIES or w[0].isdigit())


def _same(a: frozenset[str], b: frozenset[str]) -> float:
    qa, qb = _quantities(a), _quantities(b)
    if qa and qb and not qa & qb:
        return 0.0
    shared = len(a & b)
    # One word in common is enough only when a sentence has just one to give.
    if shared < min(2, len(a), len(b)) or shared == 0:
        return 0.0
    return 2 * shared / (len(a) + len(b))


def _central(group: list[tuple[str, str, frozenset[str]]]) -> str:
    """The sentence most like the others in its group, the shorter on a tie."""

    def rank(member: tuple[str, str, frozenset[str]]) -> tuple[float, int]:
        return (-sum(_same(member[2], other[2]) for other in group if other is not member), len(member[1]))

    return min(group, key=rank)[1]


def facts(samples: list[dict], keyword: str) -> list[dict]:
    """Sentences that at least two samples say, each with the samples that say it.

    Sentences are taken in sample order and each joins the group whose first
    sentence it is most like, or starts its own. The order of samples is fixed,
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
        seen = sorted({sid for sid, _, _ in group}, key=order.__getitem__)
        if len(seen) < MIN_SAMPLES:
            continue
        text = _central(group)
        kept.append((-len(seen), at, text, seen))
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


def summary(samples: list[dict], failed: list[dict], keyword: str) -> dict:
    """The brief's `ai` section: the facts, the answers they came from, and what the answers cost."""
    return {
        "facts": facts(samples, keyword),
        "samples": samples,
        **({"failed": failed} if failed else {}),
        # What the answers cost when they were bought, in US dollars. A brief
        # built again from the cache costs nothing more, but still shows it.
        "cost": round(sum(s["cost"] for s in samples), 6),
    }
