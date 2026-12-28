"""What AI engines say about a keyword, and the facts they repeat.

ChatGPT and Gemini are each asked the keyword a few times on their own
websites, through DataForSEO, the same account that pays for the searches: the
answers are what people see there, not what a model's API gives. Google's AI
Overview comes from the search already made and AI Mode from one more request.
Every answer is cached like a search, so a brief built again never pays twice.
See docs/decisions/0043.

The answers are split into sentences and list items on this machine, and a
sentence is kept as a fact only when at least two answers say much the same
thing. Nothing here scores a draft.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import re
import time
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property, lru_cache

import httpx
from spacy.lang.en.stop_words import STOP_WORDS

from . import areas, cache, meter, providers, serp, terms

log = logging.getLogger(__name__)

# DataForSEO gives a live request up to 120 seconds. A little longer here, so its
# own reply that it ran out of time, which says what it charged, still arrives.
TIMEOUT = 150


@dataclass(frozen=True)
class Engine:
    id: str
    label: str


# Asked on their own websites, where people use them. An engine whose website
# cannot be read is left out, never asked through its API (decision 0043).
ENGINES = (Engine("chat_gpt", "ChatGPT"), Engine("gemini", "Gemini"))
SAMPLES = 6
# A sentence is kept as a fact when this many answers say it.
MIN_SAMPLES = 2
# Every request of a brief at once, AI Mode's too, as one can take two minutes.
REQUESTS_AT_ONCE = len(ENGINES) * SAMPLES + 1
# A request that failed at no cost, on DataForSEO's side, is made once more.
TRIES = 2
RETRY_AFTER = 2.0


# A request DataForSEO turned down for good (a field it does not accept, a
# country AI Mode is not offered in) is not asked again for a day.
FAILED = "ai-failed"
FAILURE_KEPT_FOR = 24 * 60 * 60


class AnswerError(RuntimeError):
    def __init__(
        self,
        message: str,
        cost: float = 0.0,
        lasting: bool = False,
        maybe_charged: bool = False,
        passing: bool = False,
    ):
        super().__init__(message)
        self.cost = cost
        self.lasting = lasting
        self.maybe_charged = maybe_charged
        # A busy moment that cost nothing: worth asking again straight away.
        self.passing = passing and not (cost > 0 or lasting or maybe_charged)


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


def _passing(code: object) -> bool:
    """DataForSEO's own fault, not the request's or the account's."""
    return isinstance(code, int) and code >= 50000


def _post(source: str, body: dict, what: str, timeout: float = TIMEOUT) -> dict:
    provider = providers.get("answers")
    if not provider.ready():
        raise AnswerError("DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD are not set")
    try:
        reply = provider.ask(source, body, timeout=timeout)
        data = reply.json()
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        raise AnswerError(f"DataForSEO request failed: {type(e).__name__}", passing=True) from e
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
    tasks = data.get("tasks")
    task = tasks[0] if isinstance(tasks, list) and tasks and isinstance(tasks[0], dict) else None
    in_task = _money(task.get("cost")) if task else 0.0
    cost = max(reply.cost or 0.0, in_task)
    # Only a reply that says it cost nothing did.
    free = reply.cost == 0 and in_task == 0
    # DataForSEO charges for a task that ran even when the answer is no use.
    try:
        cache.record_spend(provider.name, cost, what, kind=meter.ANSWERS)
    except OSError as e:
        # The answer is paid for: losing it to a full tally would pay twice.
        log.warning("Could not record AI answer spend: %s", type(e).__name__)
    code = data.get("status_code")
    if code != 20000:
        raise AnswerError(_refused(code), cost, lasting=_lasting(code), passing=free and _passing(code))
    if task is None or not isinstance(task.get("status_code"), int):
        # Accepted, but without the task: it may have run and been charged.
        raise AnswerError("DataForSEO sent a reply that could not be read", cost, maybe_charged=True)
    code = task.get("status_code")
    if code != 20000:
        raise AnswerError(_refused(code), cost, lasting=_lasting(code), passing=free and _passing(code))
    return task


def _refused(code: object) -> str:
    # DataForSEO's own message can speak of the account, and the brief is
    # shared with writers: only the code is kept.
    return (
        f"DataForSEO refused the request (status {code})"
        if isinstance(code, int)
        else "DataForSEO refused the request"
    )


def _website_body(keyword: str, location: int, language: str) -> dict:
    # Searching is not forced: a person who types the keyword does not force it.
    return {
        "keyword": serp.request_keyword(keyword),
        "location_code": location,
        "language_code": language,
    }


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
# folder from growing, and a large one keeps a brief's own requests from waiting
# for each other.
_PAYING_LOCKS = 4096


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
            task = _asked(job)
    except AnswerError as e:
        # A refusal of what was asked, or one that was charged for, is not
        # asked again for a day: asking again would fail or pay again.
        if e.lasting or e.cost > 0 or e.maybe_charged:
            _remember_failure(job, str(e), e.cost)
        else:
            _forget_pending(job)
        return _Outcome(job.id, error=str(e), cost=e.cost)
    except _Stopped as e:
        _forget_pending(job)  # the first try cost nothing
        raise e.why from None
    except providers.NotCached:
        raise  # a fault in this code, not in the reply: never hidden as one
    except Exception as e:  # noqa: BLE001 - an odd reply must not cost the person their brief
        # Kept as pending: it may have run.
        return _Outcome(job.id, error=f"Unexpected error: {type(e).__name__}")
    cost = _money(task.get("cost"))
    if job.source != "ai_mode" and _empty(job, task):
        # Kept for a day, not for good: the website may answer another time.
        # Google having no AI Mode answer is an answer.
        _remember_failure(job, NO_ANSWER, cost)
        return _Outcome(job.id, error=NO_ANSWER, cost=cost)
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


NO_ANSWER = "Gave no answer"


class _Stopped(Exception):
    """The build no longer wants the answer: told apart from a failed request."""

    def __init__(self, why: BaseException):
        super().__init__(str(why))
        self.why = why


def _asked(job: _Job) -> dict:
    """The task, asked again once when the first try failed at no cost.

    A request that timed out is never repeated: it may have been charged for."""
    for tries_left in reversed(range(TRIES)):
        try:
            return _post(job.source, job.body, job.what)
        except AnswerError as e:
            if not (e.passing and tries_left):
                raise
        time.sleep(RETRY_AFTER)
        try:
            job.before_paying()
        except BaseException as e:
            raise _Stopped(e) from e
    raise AssertionError("unreachable")


def _empty(job: _Job, task: dict) -> bool:
    """A reply that holds no answer: no text, or no list of items at all."""
    try:
        return not _well_formed(task) or sample_from_task(job.id, task) is None
    except Exception:  # noqa: BLE001 - an odd reply is kept and named by `ask`
        return False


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
    # Asked, and there was no answer to give. Not a failure.
    unanswered: list[str] = field(default_factory=list)


def ask(
    keyword: str,
    country: str = "AU",
    language: str = "en",
    device: str = "desktop",
    before_paying: Callable[[], None] = lambda: None,
) -> Asked:
    """Every engine's answers to the keyword, and AI Mode's, cached or fresh.

    Without DataForSEO keys, only answers already in the cache are used. A
    request that fails is listed in `failed`; it is asked again next time unless
    DataForSEO refused it for what was asked. `before_paying` runs before each
    paid request and raises to stop.
    """
    keyword = _tidy(keyword)
    jobs: list[_Job] = []
    location = serp.LOCATIONS.get(country)
    for engine in ENGINES if location is not None else ():
        body = _website_body(keyword, location[0], language)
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
        elif outcome.task is not None and found is None and outcome.id != "ai_mode":
            asked.failed.append({"id": outcome.id, "error": NO_ANSWER})
        elif outcome.task is not None and found is None:
            # Google having no AI Mode answer for a search is not a failure.
            asked.unanswered.append(outcome.id)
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
    if sample_id == "ai_mode":
        return _ai_mode_sample(task)
    engine = next(e for e in ENGINES if sample_id.startswith(e.id + "-"))
    return _website_sample(sample_id, engine, task)


def _citations(annotations: list | None, seen: dict[str, dict]) -> None:
    for a in annotations or []:
        url = a.get("url") if isinstance(a, dict) else None
        if url and url not in seen:
            seen[url] = {"title": a.get("title") or "", "url": url}


def _asked_at(result: dict) -> dict:
    """When DataForSEO got the answer, as `{"asked": ...}`, or nothing when it does not say.

    A brief can be built from answers cached weeks before, so its own date is not theirs."""
    try:
        at = datetime.strptime(result.get("datetime") or "", "%Y-%m-%d %H:%M:%S %z")
    except (TypeError, ValueError):
        return {}
    return {"asked": at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}


# A link whose text is only a site's address: "[www.example.com](https://...)".
_SITE_LINK = re.compile(r"\[(?:[\w-]+\.)+[a-z]{2,}(?:\s*\+\d+)?\]\((?:[^()]|\([^)]*\))*\)", re.I)
_ONLY_SOURCES = re.compile(rf"\s*\(\s*(?:{_SITE_LINK.pattern}[\s,;]*)+\)", re.I)
_SOURCES_LINE = re.compile(r"\W*(?:sources?|references?)\W*:(.*)", re.I)
# Before a site's name, these make it part of the sentence: "compare them at example.com".
_LEADS_TO = frozenset(
    {"a", "an", "and", "app", "are", "as", "at", "browse", "by", "called", "check", "contact", "from", "in",
     "include", "includes", "including", "into", "is", "like", "named", "of", "on", "or", "platform",
     "portal", "search", "see", "site", "than", "the", "through", "to", "try", "use", "using", "via", "visit",
     "was", "website", "were", "with"}
)  # fmt: skip


def _is_source(before: str, after: str) -> bool:
    """Whether a site's link between these is where the words came from, not one of them.

    The websites put a source right against what it backs, or after its full
    stop. "Compare rooms on [Booking.com](...)" names the site, and keeps it.
    """
    # The full stop of "1." ends no sentence.
    before = _LIST_MARK.sub("", re.sub(r"^\s*#+\s+", "", before))
    # Bold and quotes that open just before the link belong to it.
    text = before.rstrip("*_\"'“‘")
    if text and not text[-1].isspace() and text[-1] not in "/([-–—":
        return True
    if re.match(r"[*_]*[\w$]", after):
        return True  # against what follows: "over [a.example](...)25 m²"
    text = text.rstrip()
    rest = _SITE_LINK.sub("", after).lstrip()
    if text.endswith((".", "!", "?")):
        return not rest[:1].islower()
    last = re.search(r"([\w'’]+)[%)]?$", text)
    ends = not rest.strip("*_ ") or rest[0] in ".!?" or (rest[0] in ",;" and re.search(r"\d[%)]?$", text))
    return bool(ends) and last is not None and last.group(1).lower() not in _LEADS_TO


def _without_sources(line: str) -> str:
    line = _ONLY_SOURCES.sub("", line)
    out, at = "", 0
    for link in _SITE_LINK.finditer(line):
        out += line[at : link.start()]
        at = link.end()
        if not _is_source(out, line[at:]):
            out += link.group(0)
        elif re.match(r"\w", line[at : at + 1]) and out[-1:].strip():
            out += " "
    return (out + line[at:]).rstrip()


# ChatGPT's page can end with a form about the reader: a question in bold or as a
# heading, then its options, ticked or not ("- [x] 3 to 4 people"). More parts can
# follow with only a label ("**Roof height**"), or the form can start with one.
_QUESTION = re.compile(r"\s*(?:#+\s.*\?\W*|\*\*.*\?\s*\*\*\s*)")
_BOLD_LABEL = re.compile(r"\s*\*\*[^*]+\*\*\s*")
_RULE = re.compile(r"\s*[-=*_]{3,}\s*")
_OFFER = re.compile(r"\b(?:tell me|let me|i['’]ll|i will|i can)\b", re.I)
_TICK_BOX = re.compile(r"\s*[-*+]\s+\[[ xX]\]\s")
_MARKED = re.compile(r"\s*(?:[-*•+#|>]|\d+\\?[.)]\s)")
_NEXT_PART = re.compile(r"\s*(?:#|\*\*|[-=*_]{3,}\s*$)")


def _is_option(line: str) -> bool:
    # An option is a few words with no full stop. One with a source is a claim.
    if len(line.split()) > 12 or "](" in line:
        return False
    if _TICK_BOX.match(line):
        return True
    return not _MARKED.match(line) and not line.rstrip("\"'”’)]*_ \t").endswith((".", "!", ":"))


def _is_form(label: str, below: list[str], in_form: bool) -> bool:
    """Whether a heading and the lines below it ask the reader to pick an option."""
    options = [line for line in below if line.strip()]
    if len(options) > 2 and _OFFER.search(options[-1]) and not _is_option(options[-1]):
        options.pop()  # "Tell me your answers and I will tailor the plan."
    if len(options) < 2 or not all(map(_is_option, options)):
        return False
    if _QUESTION.fullmatch(label):
        return True
    if not _BOLD_LABEL.fullmatch(label):
        return False
    # A checklist has tick boxes too, but none ticked for the reader.
    ticked = [bool(re.search(r"\[[xX]\]", line)) for line in options if _TICK_BOX.match(line)]
    if in_form and not any(re.search(r"[$€£¥]", line) for line in options):
        return True  # with prices it is the answer again: "Typical costs"
    return len(ticked) == len(options) and any(ticked) and not all(ticked)


def _without_forms(lines: list[str]) -> list[str]:
    """The lines less any form about the reader."""
    kept: list[str] = []
    at, in_form = 0, False
    while at < len(lines):
        end = at + 1
        if _QUESTION.fullmatch(lines[at]) or _BOLD_LABEL.fullmatch(lines[at]):
            while end < len(lines) and not _NEXT_PART.match(lines[end]):
                end += 1
            if _is_form(lines[at], lines[at + 1 : end], in_form):
                at, in_form = end, True
                continue
        if any(line.strip() and not _RULE.fullmatch(line) for line in lines[at:end]):
            in_form = False
        kept.extend(lines[at:end])
        at = end
    return kept


# Gemini writes a measure as LaTeX, "$25\text{ m}^2$", which its page shows as 25 m².
# A dollar sign before a number opens a price, and one after "AU" is a currency's:
# neither closes a formula.
_MATHS = re.compile(r"(?<!\\)(\$\$?)(?=\S)((?:\\.|[^$\\]){1,200})(?<=\S)(?<!AU)(?<!US)(?<!NZ)(?<!CA)\1(?!\d)")
_SYMBOLS = {
    "times": "×", "approx": "≈", "sim": "~", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "pm": "±",
    "circ": "°", "div": "÷", "rightarrow": "→", "to": "→", "cdot": "·", "quad": " ",
}  # fmt: skip
_POWER = re.compile(r"(?<=[a-z])\^(?:\{([23])\}|([23])(?!\d))")
# What is left when a formula could not be read.
_LATEX_LEFT = re.compile(r"\\[a-z]+\{|\\(?:frac|left|right|sqrt|sum|circ|times|approx)\b|\^\{")


def _power(m: re.Match[str]) -> str:
    return "²" if "2" in m.groups() else "³"


def _as_shown(maths: re.Match[str]) -> str:
    text = maths.group(2)
    sum_ = re.fullmatch(r"[\w\s.,+=*/-]*[+=][\w\s.,+=*/-]*", text)
    if re.search(r"\s", text) and not sum_ and not re.search(r"\\[a-z]|\^", text):
        return maths.group(0)  # two prices in a sentence, not a formula
    text = re.sub(r"\\(?:text|mathrm|textbf|mathbf)\s*\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"(?<=\d)(?=\\[dt]?frac)", " ", text)
    text = re.sub(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"\1/\2", text)
    text = re.sub(r"\\([a-z]+)", lambda m: _SYMBOLS.get(m.group(1), m.group(0)), text)
    text = re.sub(r"\^\{?°\}?", "°", _POWER.sub(_power, text))
    return text.replace("{,}", ",").replace("\\,", " ").replace("\\ ", " ")


# A link and its address, wherever the text puts it.
_LINKED = re.compile(r"\[([^\[\]]*)\]\((https?://(?:[^()\s]|\([^()\s]*\))+)")


def _answer_only(text: str, cited: dict[str, dict] | None = None) -> str:
    """A website's answer less the sources and forms its page puts in it.

    A source taken out is still one the answer cites, and DataForSEO's own list
    does not always have it, so its page is added to `cited`."""
    cited = {} if cited is None else cited
    kept = []
    # The longest lines are not prose, and are slow to search.
    lines = [line for line in text.splitlines() if len(line) <= MAX_LINE]
    for line in _without_forms(lines):
        sources = _SOURCES_LINE.match(line)
        # "Sources: [One](...) and [Two](...)", but not "Source: rust starts under paint".
        if sources and not re.search(r"\w", re.sub(r"\band\b|\+\d+", "", _LINK.sub("", sources.group(1)))):
            left = None
        else:
            left = _without_sources(line)
        for name, url in _LINKED.findall(line):
            # The part after "#" only says where on the page.
            known = {u.partition("#")[0] for u in cited}
            if url not in (left or "") and url.partition("#")[0] not in known:
                # A link that only names its site has no title to give.
                title = "" if _SITE_LINK.fullmatch(f"[{name}]({url})") else _plain(name)
                _citations([{"title": title, "url": _ESCAPED.sub(r"\1", url)}], cited)
        if left is not None:
            kept.append(_POWER.sub(_power, _MATHS.sub(_as_shown, left)))
    return "\n".join(kept).strip()


# The parts of an engine's page that are its answer. Adverts, products, pictures
# and local businesses beside it are not.
_WEBSITE_PARTS = ("chat_gpt_text", "chat_gpt_table", "gemini_text", "gemini_table")


def _website_sample(sample_id: str, engine: Engine, task: dict) -> dict | None:
    """An answer read from the engine's website."""
    result = (task.get("result") or [None])[0] or {}
    parts = [
        item.get("markdown") or item.get("text")
        for item in result.get("items") or []
        if isinstance(item, dict) and item.get("type") in _WEBSITE_PARTS
    ]
    cited: dict[str, dict] = {}
    _citations(result.get("sources"), cited)
    # One part that cannot be read does not lose the rest of a paid answer.
    text = _answer_only("\n\n".join(p.strip() for p in parts if isinstance(p, str) and p.strip()), cited)
    if not text:
        return None
    return {
        "id": sample_id,
        "source": engine.id,
        "label": engine.label,
        # As the website names it, which may be no more exact than "gpt-6".
        "model": result.get("model") or None,
        # The reply has no field for it: a search leaves its queries or its pages.
        "webSearch": any(result.get(k) for k in ("sources", "search_results", "fan_out_queries")),
        "text": text,
        "citations": list(cited.values()),
        "cost": float(task.get("cost") or 0),
        **_asked_at(result),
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
    result = (task.get("result") or [None])[0] or {}
    items = result.get("items") or []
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
        **_asked_at(result),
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
    r"^(sure|certainly|of course|great question|i hope|i['’]m|i am|i can|i could|i will|i['’]ll|let me|"
    r"here are|here's|here is|feel free|if you have any|these steps|this guide|following these)\b",
    re.I,
)
# An offer to the reader, or a prompt written for them, and never in quotation marks. "Tell me about
# yourself" and "Tell me about a mistake: ..." are interview questions, "class I will" is a class, and
# "Help Me Grow" is a name.
_TO_READER = re.compile(
    r"(?:^|[,;:>→–—]\s*|\b[Pp]lease\s+)(?i:(?:please|just|then|and|so)\s+)?"
    r"(?:[Tt]ell me(?!\s+about\s+(?:yourself|a time|[^.:]{1,60}:\s))|[Ll]et me know|[Ss]end me|[Hh]elp me)\b"
    r"|\b[Yy]ou (?:(?:can|could|just|also|always) )*(?:tell|send|give|let|show) me\b"
    r"|^(?i:if you)\b(?:.*[^\w\s]\s*|.*\b(?!(?i:class|type|phase|grade|stage|group|category|level|part"
    r"|schedule|tier|division|title|war|act|chapter|section|article)\s)\w+\s+)"
    r"I(?: can| will| could|['’]ll|['’]d)\b"
    r"|\bto help me\b|^(?:This|That|It|These|Those)\b.{0,40}\b(?:will|can|could|would) help me\b"
)
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|(?<!\w)[‘'][^‘’']*[’'](?!\w)")
# A summing-up opener: the sentence after it is often the answer's main claim.
_LEAD_IN = re.compile(r"^(in summary|in short|in conclusion|overall|to summarise|to summarize)\s*,?\s*", re.I)
_EDGE_DASH = re.compile(r"^(?:[\s–—]|-(?![$€£¥]?\d))+")
_LIST_MARK = re.compile(r"^\s*(?:[-*•+▪✓✔☑✅]\ufe0f?|\d{1,2}\\?[.)])\s+(?:\[[ xX]\]\s+)?")
# A picture's caption is its page's title, never a claim.
_IMAGE = re.compile(r"!\[[^\[\]]*\]\((?:[^()]|\([^)]*\))*\)")
# Google's AI answers write a linked name twice: "the guide[the guide](https://...)".
_NAMED_TWICE = re.compile(r"(.{4,120})\[\1\](?=\()")
_LINK = re.compile(r"\[([^\[\]]*)\]\((?:[^()]|\([^)]*\))*\)")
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


_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")


def _plain(line: str) -> str:
    line = _HIGHLIGHT.sub(" ", line)
    line = _SOURCE_LABEL.sub("", line)
    line = _NUMBERED_LINK.sub("", line)
    line = _IMAGE.sub("", line)
    line = _NAMED_TWICE.sub(r"[\1]", line)
    line = _LINK.sub(r"\1", line)
    line = _CITE.sub("", line)
    line = _URL.sub("", line)
    line = re.sub(r"(?<!\\)[*_`]{1,3}", "", line)
    # Markdown puts a backslash before a mark it means as written: "\$4,000", "Tools\:".
    line = _ESCAPED.sub(r"\1", line)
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
        label = None
        for piece in (p.strip() for p in part.split("; ")):
            if not piece:
                continue
            own = _LABEL.match(piece)
            if own:
                label = own
            elif label and _STARTS_WITH_AMOUNT.match(piece):
                # "Equifax: 661 to 734 is good; 735 to 852 is very good": the
                # second band is Equifax's too.
                piece = f"{label.group(1)}: {piece}"
            out.append(piece)
    return out


# "Touch dry: 1 to 2 hours": what the rest of the line is about.
_LABEL = re.compile(r"^([^:.!?]{2,60}):\s+(?=\S)")
_STARTS_WITH_AMOUNT = re.compile(
    r"^(?:(?:about|around|roughly|approximately|up to|at least|at most|over|under|less than|more than)\s+)?"
    r"(?:[~<>≥≤]=?\s*)?(?:[-\u2212]?[$€£¥]?[\d½¼¾⅓⅔⅛]|(?:once|twice|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
    r"|half)\b)",
    re.I,
)
# A label that says what kind of remark follows, not what it is about.
_ASIDE = re.compile(
    r"^(?:(?:note|(?:pro[- ])?tip|hint|method|example|important|remember|step \d+)\s*:"
    r"|for (?:example|instance)\s*,)\s*",
    re.I,
)
# A lead-in or heading longer than this is a sentence, not a subject.
MAX_SUBJECT_WORDS = 8
MAX_LINE = 10_000


@dataclass(frozen=True)
class _Claim:
    text: str
    # The heading or parent item the text was given, in full, when the line
    # did not say what it was about itself. Empty when it needed none.
    about: str = ""
    # The line's own label means different things in this answer ("Touch dry"
    # under two kinds of paint) and no heading says which.
    unclear: bool = False
    # Every heading and parent item it sits under.
    parents: tuple[str, ...] = ()
    # The product or other thing a remark is about ("Excellent for driveways"
    # under a camera's name), and the remark without it.
    thing: str = ""
    remark: str = ""
    # The name of what it is about, less any side of it, whether the text was given
    # it or opens with it. Kept for the scorer; no two claims are matched by it.
    named: str = ""
    # The words of the answer it was read from, before a heading was put to them.
    own: str = ""
    # The headings and parent items put to them, if any.
    under: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Line:
    text: str
    # What the line sits under, nearest first: ("Drying times", "Oil-based paint").
    parents: tuple[str, ...]
    item: bool
    row: bool = False
    # Whether the heading above gives an amount other than a price, as in
    # "35 minutes – Small potatoes". What follows only describes that.
    timed: bool = False


def _only_links(text: str) -> bool:
    """Whether a line is links or pictures and nothing else."""
    rest = _LINK.sub("", _IMAGE.sub("", text))
    return rest != text and not re.search(r"\w", rest)


_PRICE = (
    r"(?:A|AU|US|NZ|CA)?[$€£¥]\s?\d[\d,.]*"
    r"(?:\s?(?:[-–—]|to)\s?(?:A|AU|US|NZ|CA)?[$€£¥]?\s?\d[\d,.]*)?\+?"
    r"(?:\s?(?:AUD|USD|NZD|CAD|GBP|EUR|approx\.?|rrp|each|inc\.? gst|(?:/|per |a )(?:month|mo|year|yr)))*"
)
# "Best overall: " or "Best budget pick - " before the name of what was picked.
_AWARD = re.compile(
    r"^(?:(?:the|our) )?(?:best|top|runner[- ]up|budget|premium|value|most|great|good|also)\b"
    r"(?:[^:]{0,60}:\s+|(?:[ -]\w+){0,3} (?:pick|overall|choice|value|budget|option)\s+[-–—]\s+)",
    re.I,
)
# The same after it: "Xero — best overall".
_AWARD_AFTER = re.compile(
    r"\s+[-–—]\s+(?:the )?(?:best|top|runner[- ]up|budget|premium|great|good|most)\b.*$", re.I
)
_PRICE_AFTER = re.compile(rf"(?:\s*[-–—:(]\s*|\s+)(?:(?:around|about|from)\s+)?{_PRICE}\)?$", re.I)
# "(or Acme Three)", but not the model in "Acme Cam (S340)".
_ASIDE_AFTER = re.compile(r"\s*\((?:or\b[^()]*|[^()\d]*|[^()]*\s[^()]*|(?:19|20)\d\d)\)\s*$")


def _picked(heading: str) -> str:
    """The thing a heading names, less the award or price it gives it: "Best
    Overall: Acme Two (or Acme Three)" is about the Acme Two."""
    name = _AWARD_AFTER.sub("", _AWARD.sub("", heading))
    return _ASIDE_AFTER.sub("", _PRICE_AFTER.sub("", name)).strip(" :")


def _subject(text: str) -> str:
    """A heading or parent item as the name of a thing, or "" when it is not one."""
    text = re.sub(r"^(?:\W*\d{1,2}[.)]\s+|\W+)", "", text).rstrip(" :")
    # "Oil-based / alkyd – common for trim" is about oil-based paint, but "Slow
    # cooker – high" is not about every slow cooker.
    name, _, remark = (x.strip() for x in re.sub(r"\s[-–—]\s", "\x00", text, count=1).partition("\x00"))
    text = name if len(remark.split()) > 2 and not _AWARD.match(text) else text.strip()
    if len(text.split()) > MAX_SUBJECT_WORDS:
        text = _picked(text)
    return text if 0 < len(text.split()) <= MAX_SUBJECT_WORDS and not text.endswith("?") else ""


_PRICE_HEADING = re.compile(
    rf"(?:(?:around|about|from|approx(?:imately|\.)?|rrp|price)\s*:?\s*)?{_PRICE}"
    r"|(?:premium|mid(?:dle)?|budget|lower|higher|entry)[\w -]{0,12} (?:price|pricing)(?: range)?",
    re.I,
)


# Units an amount can have. A letter after a number is not enough: "2024 update",
# "3M tape", "1st July" and "5G network" are not amounts.
_UNIT = (
    r"(?:(?:square|sq\.?|cubic)\s?)?(?:millimet|centimet|kilomet|met)(?:re|er)s?"
    r"|(?:square|sq\.?|cubic)\s?(?:feet|foot|ft|m)"
    r"|(?:mm|cm|km|m)[23²³]?|sqm|inch(?:es)?|feet|foot|ft[23²³]?|yards?|miles?"
    r"|seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|nights?|weeks?|months?|years?"
    r"|milligrams?|kilograms?|grams?|mg|kg|g|tonnes?|pounds?|lbs?|ounces?|oz"
    r"|millilit(?:re|er)s?|lit(?:re|er)s?|ml|l|cups?|tablespoons?|tbsp|teaspoons?|tsp|gallons?|pints?"
    r"|kwh|kw|watts?|w|volts?|v|amps?|dollars?|cents?|per\s?cent|percent"
    r"|degrees?|times|coats?|layers?|people|persons?|points?|grit"
    r"|calories?|kcal|kj|psi|hectares?|ha|acres?|gb|mb|tb|hp"
)
_COUNT = (
    r"(?:\d[\d,.]*\s?[½¼¾⅓⅔⅛]?|[½¼¾⅓⅔⅛]"
    r"|\b(?:half an?|an?|one|two|three|four|five|six|seven|eight|nine|ten|twelve)\b)"
)
_CURRENCY = r"(?:(?:\b(?:A(?:UD?)?|USD?|NZD?|CA?D?))?\s?[$€£¥]|\b(?:AUD|USD|NZD|CAD)\s?(?=\d))"
_SPAN = r"\s?(?:[-–—]|to\b|or\b|and\b)\s?"
# An amount that says what it counts: "35 minutes", "$400 to $900", "every 3 months".
_AMOUNT_ALONE = re.compile(
    r"(?:(?:about|around|roughly|approx(?:\.|imately)?|up to|at least|at most|over|under|less than"
    r"|more than|from|between|every|~|[<>≥≤]=?)\s*)?"
    rf"(?:[-−–]?{_CURRENCY}\s?\d[\d,.]*[km]?\+?(?:{_SPAN}(?:{_CURRENCY})?\s?\d[\d,.]*[km]?\+?)?"
    rf"|[-−–]?{_COUNT}(?:{_SPAN}[-−]?{_COUNT})?\+?\s?-?(?:°\s?[cf]?|%|(?:{_UNIT})(?![\w²³]))"
    r"|(?:once|twice)(?=\s+(?:an?|per|every|each)\b|\W*$))",
    re.I,
)
MAX_AMOUNT_WORDS = 8
_TABLE_RULE = re.compile(r"\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?")
_CELL_EDGE = re.compile(r"(?<!\\)\|")
_BREAK = re.compile(r"\s*<br\s*/?>\s*", re.I)
# "Two coats is best" is a remark, not an amount.
_SAYS_MORE = re.compile(r"\b(?:is|are|was|were|can|will|should|may|might|would|works?|gives?)\b", re.I)
# The numbers in a worked example are made up, so two answers that share them agree on nothing.
_EXAMPLE = re.compile(
    r"\b(?:examples?|scenario|suppose|imagine|say you|let['’]?s say|hypothetical\w*)\b", re.I
)
_OPENS_EXAMPLE = re.compile(
    r"\W*(?:(?:for|here['’]?s an?|here is an?|as an?|an?) )?(?:\w+ )?(?:examples?|scenarios?)\b"
    r"|\W*(?:suppose|imagine|say (?:you|an?)|let['’]?s say)\b"
    r"|.*\b(?:is|are) (?:just |only )?(?:an? )?(?:\w+ )?examples?\b",
    re.I,
)
# "Cost breakdown example", but not "Prices and examples".
_EXAMPLE_HEADING = re.compile(r".*\b(?:example|scenario)\s*(?:\d+\s*)?(?:[(:].*)?", re.I)
# Labels that do not say what an amount is for when they stand alone: "Total: $900".
_BARE_LABELS = frozenset(
    [
        "total",
        "subtotal",
        "cost",
        "costs",
        "price",
        "prices",
        "fee",
        "fees",
        "rate",
        "amount",
        "time",
        "duration",
        "estimate",
        "average",
        "typical",
        "minimum",
        "maximum",
        "overall",
        "range",
        "budget",
        "note",
        "tip",
    ]
)


def _amount(text: str) -> bool:
    # "3M tape" and "5G network" are names: metres and grams have a small letter.
    return (
        _AMOUNT_ALONE.match(text) is not None
        and len(text.split()) <= MAX_AMOUNT_WORDS
        and not re.match(r"\d+[MG]\b", text)
    )


def _only_amount(text: str) -> bool:
    """Whether a text is an amount and nothing more: "1 kg", but not "1 kg chicken"."""
    found = _AMOUNT_ALONE.match(text)
    return found is not None and not re.search(r"\w", _BRACKETS.sub("", text[found.end() :]))


def _table_rule(row: str) -> bool:
    return "-" in row and _TABLE_RULE.fullmatch(row.strip()) is not None


def _cells(row: str) -> list[str]:
    # A pipe in a link's address is not a cell's edge.
    row = _LINK.sub(lambda m: f"[{m[1]}]" + m[0][len(m[1]) + 2 :].replace("|", "%7C"), row.strip())
    row = _BREAK.sub(", ", row).removeprefix("|")
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [_plain(c.strip()) for c in _CELL_EDGE.split(row)]


def _table_row(row: list[str], heads: list[str]) -> list[str]:
    """The amounts a table's row gives, each as a labelled line: "Small potatoes:
    35 minutes". A wider table's column is named too. Cells of prose are left out:
    without their column they seldom read as a sentence."""
    while len(row) > len(heads) and not row[-1]:
        row = row[:-1]
    if len(row) < 2 or len(row) != len(heads) or _EXAMPLE.search(heads[0]):
        return []
    name = row[0].rstrip(" :.")
    if len(row) == 2 and _only_amount(name) and not re.search(r"\d", row[1]):
        row, name = [row[1], row[0]], row[1].strip("() :.")  # "| 35 minutes | Small potatoes |"
    if (
        not re.search(r"[^\W\d]", name)
        or _only_amount(name)
        or len(name.split()) > MAX_SUBJECT_WORDS
        or ":" in name
    ):
        return []
    out = []
    for head, cell in zip(heads[1:], row[1:], strict=True):
        if (
            _amount(cell)
            and not _EXAMPLE.search(head)
            and not _SAYS_MORE.search(_BRACKETS.sub(" ", cell).split(", ")[0])
        ):
            column = f", {_lower(head.rstrip(' :'))}" if len(row) > 2 and head else ""
            out.append(f"{name}{column}: {cell}")
    return out


def _amount_heading(text: str) -> str:
    """A heading that gives an amount, as a labelled line: "35 minutes – Small
    potatoes" says "Small potatoes: 35 minutes". "" for any other heading."""
    text = re.sub(r"^\W*\d{1,2}\\?[.)]\s+", "", text).strip(" :")
    # "35 – 40 minutes – Small": the dash inside the amount does not split it.
    parts = re.split(r"(?<!\d)\s+[-–—]\s+|\s+[-–—]\s+(?!\d)|:\s+", text)
    if len(parts) != 2 or parts[0].count("(") != parts[0].count(")"):
        return ""
    name, amount = parts if _amount(parts[1]) else reversed(parts)
    if re.match(r"\S+ (?i:day|night|week|month)s? in [A-Z]", amount):
        return ""  # "Two weeks in Japan: itinerary" is a title
    if not _amount(amount) or re.search(r"\d", name) or not 0 < len(name.split()) <= MAX_SUBJECT_WORDS:
        return ""
    return f"{name}: {amount}"


def _lines(text: str) -> list[_Line]:
    """The answer's lines of prose and list items, each with the headings and
    parent items it sits under. A table's rows and a heading are lines only when
    they give an amount. Quotes and lines that are only a link are not."""
    out: list[_Line] = []
    # Headings still open: (level, subject). A bold line is a level below any
    # "#" heading, and a lead-in ("You will need:") a level below that.
    sections: list[tuple[int, str]] = []
    listed = False  # whether a list item or a sentence has come since the last heading
    timed = False  # whether that heading gives an amount other than a price

    def under(level: int, subject: str) -> None:
        nonlocal listed, timed
        listed = timed = False
        while sections and sections[-1][0] >= level:
            sections.pop()
        sections.append((level, subject))
        open_items.clear()

    # Parent items still open: (indent, numbered, subject).
    open_items: list[tuple[int, bool, str]] = []
    # Half a character cannot be read or stored, and a line this long is not prose.
    text = text.encode("utf-8", "ignore").decode()
    raws = [r for r in text.splitlines() if r.strip() and len(r) <= MAX_LINE]
    raws = [re.sub(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+(?=\|)", "", r) for r in raws]  # a table in a list item

    def parents_of(items: tuple[tuple[int, bool, str], ...]) -> list[str]:
        found = [s for _, _, s in reversed(items) if s]
        for _, subject in reversed(sections):
            if not subject:
                break  # a heading that names nothing hides what the ones above it name
            found.append(subject)
        return found

    def only_price(heading: str) -> bool:
        # "Acme Two", then "$519.00" as a heading of its own: what follows is
        # still about the Acme Two. Further down it opens a group of its own.
        return bool(
            not listed and sections and sections[-1][1] and _PRICE_HEADING.fullmatch(heading.strip(" :"))
        )

    heads: list[str] = []  # the open table's columns
    lead_in = False  # whether the line just above calls what follows an example
    example_level = 0  # the level of the open heading that does
    for at, raw in enumerate(raws):
        opens = "|" in raw and at + 1 < len(raws) and "|" in raws[at + 1] and _table_rule(raws[at + 1])
        if opens or raw.lstrip().startswith("|") or (heads and "|" in raw):
            if opens:
                heads = _cells(raw)
                while len(heads) > 2 and not heads[-1]:
                    heads.pop()
            elif heads and not lead_in and not example_level and not _table_rule(raw):
                out += [
                    _Line(row, tuple(parents_of(())), True, True) for row in _table_row(_cells(raw), heads)
                ]
            continue
        heads = []
        text = raw.strip()
        level = len(text) - len(text.lstrip("#")) or (7 if _BOLD_LABEL.fullmatch(text) else 0)
        # "Prices and examples" is a page with examples on it, not all one example.
        words = re.sub(r"^[\W_]*(?:\d{1,2}\\?[.)]\s+)?", "", text).rstrip("*_# ")
        if level:
            says = bool(_OPENS_EXAMPLE.match(words) or _EXAMPLE_HEADING.fullmatch(words))
        else:
            says = _EXAMPLE.search(text) is not None
        if level and (says or level <= example_level):
            example_level = level if says else 0
        lead_in = says and (text.rstrip("*_ ").endswith(":") or _OPENS_EXAMPLE.match(text) is not None)
        if (
            not raw.strip()
            # A quote, but not "> 5 litres", which is a bound.
            or re.match(r"\s*>(?!=?\s*-?[$€£¥]?\d)", raw)
            or re.fullmatch(r"\s*[-=*_]{3,}\s*", raw)
        ):
            continue
        if raw.lstrip().startswith("#"):
            marks = raw.lstrip()
            if only_price(_plain(marks.lstrip(" #"))):
                continue
            if given := _amount_heading(_plain(marks.lstrip(" #"))):
                out.append(_Line(given, tuple(parents_of(())), True))
            under(len(marks) - len(marks.lstrip("#")), _subject(_plain(marks.lstrip(" #"))))
            timed = bool(given) and not _PRICE_AFTER.search(given)
            continue
        mark = _LIST_MARK.match(raw)
        item = _LIST_MARK.sub("", raw).strip()
        # A link on a line of its own is a page the answer points to, and its
        # text is that page's title.
        if _only_links(item):
            continue
        line = _plain(item)
        if not line:
            continue
        if mark:
            indent = len(raw) - len(raw.lstrip())
            numbered = raw.lstrip()[0].isdigit()
            # A bullet at a numbered item's own indent still belongs to it.
            while open_items and (
                open_items[-1][0] > indent
                or (open_items[-1][0] == indent and (numbered or not open_items[-1][1]))
            ):
                open_items.pop()
        # A bold label on its own line ("**Tools**") is a heading by another
        # name. A bold sentence ("**Always wear gloves.**") is still a claim.
        bold = item.startswith(("**", "__")) and item.endswith(("**", "__")) and not line.endswith((".", "!"))
        # "- **Touch dry: 1–2 hours**" is a claim in bold.
        if mark and bold and _LABEL.match(line):
            bold = False
        if bold or (line.endswith(":") and len(_sentences(line)) == 1):
            if bold and not mark and only_price(line):
                continue
            subject = "" if _FILLER.match(line) else _subject(line)
            if bold and (given := _amount_heading(line)):
                out.append(_Line(given, tuple(parents_of(tuple(open_items))), True))
            if mark:
                open_items.append((indent, numbered, subject))
            elif bold or subject:
                # "**Pros**" under "**Acme Two**" is part of what is said of it.
                part = bold and _PART.fullmatch(line.strip(" :")) is not None
                under(7 if bold and not part else 8, subject)
                timed = bold and bool(given) and not _PRICE_AFTER.search(given)
            continue
        if not mark:
            open_items.clear()
        above = tuple(open_items)
        # "1. Water-based paint" over deeper items names them, bold or not.
        below = raws[at + 1] if at + 1 < len(raws) else ""
        if (
            mark
            and _LIST_MARK.match(below)
            and len(below) - len(below.lstrip()) > indent
            and not line.endswith((".", "!", "?"))
        ):
            open_items.append((indent, numbered, _subject(line)))
        out.append(_Line(line, tuple(parents_of(above)), bool(mark), timed=timed))
        # "Brooks Australia" or "4.4/5 (5600 reviews)" can stand between a name and its price.
        listed = listed or bool(mark) or (line.endswith((".", "!")) and len(line.split()) > 4)
    return out


# A label for a remark about the thing in the heading above it.
_REMARK_LABEL = re.compile(
    r"(?:best|ideal|great|good|perfect|suitable|not ideal|not) for|why\b.*"
    r"|(?:the |key |main |potential |possible )*"
    r"(?:features?|drawbacks?|drawdowns?|downsides?|catch|trade-?offs?|pros?|cons?|strengths?"
    r"|weakness(?:es)?|highlights?|standouts?|verdict)",
    re.I,
)
_PRICE_LABEL = re.compile(
    r"(?:(?:indicative|starting|current|typical|approx(?:imate)?) )*(?:price|pricing)", re.I
)
# A heading over part of what is said of the thing above it, which adds nothing.
_PART = re.compile(
    r"(?:the |key |main |potential |possible |standout |top )*"
    r"(?:features?|highlights?|specs|specifications|drawbacks?|downsides?|pros?|cons?|strengths?|weakness(?:es)?"
    r"|limitations|advantages?|disadvantages?|benefits|pros (?:and|&) cons)"
    r"|why (?:we (?:like|love|chose|picked)|choose|buy|pick|it(?:'s| is)?(?: works| stands out| wins)?)"
    r"(?: it| this(?: one)?)?"
    r"|(?:what )?you(?:'ll)? get|it (?:has|offers|includes|comes with)|includes?",
    re.I,
)
# One that says which side of it: "Acme Two, battery life: excellent in winter".
_SIDE_OF_IT = re.compile(
    r"battery(?: life)?|performance|(?:image|picture|video|build|sound) quality|night vision|design|storage"
    r"|comfort|fit|durability|installation|setup|connectivity|app|cleaning|support|safety"
    r"|value(?: for money)?|rating",
    re.I,
)
# A heading over several things, or over a remark, which is not the name of one.
_NOT_A_THING = re.compile(
    r"(?:best|top|my|our|other|key|quick|final|how|what|why|when|where|which|who|if|for|things|also|more|bottom"
    r"|before|consider|important|general|good|great|common|popular|alternatives?|runners?|winner|budget|conclusion|recommended|editor|ideal"
    r"|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b.*"
    r"|.*\b(?:picks|recommendations?|options|choices|compared|comparison|summary|overview|features|tips|guide"
    r"|considerations|verdict|factors|notes?|mistakes|problems)"
    r"|.*\b(?:vs|versus|i|i'd|you|we)\b.*",
    re.I,
)
# Where a remark's own clause ends: "good if you overpronate" has no verb of its own.
_CLAUSE = re.compile(
    r"\b(?:if|when|where|who|that|which|because|while|unless|without|for (?:those|people|anyone))\b", re.I
)


def _remark(text: str) -> bool:
    """Whether a line says something of a thing it does not name: "Excellent for
    driveways", "Good if you overpronate", "360° pan and tilt", but not "Hot
    water works best" or "Clean the pan while warm"."""
    own = _CLAUSE.split(text, maxsplit=1)[0]
    found = _tagged(own)
    if not found or text.startswith("(") or any(tag in {"VBZ", "MD", "VBD"} for _, tag, _ in found):
        return False
    if _TOLD_TO.match(own):  # "Flush with hot water", though the model takes "flush" for how it is
        return False
    first = 1 if len(found) > 1 and found[0][1] == "RB" else 0  # "Particularly good for"
    if re.match(r"\W*\d", text):
        # "360° pan and tilt": the model takes "tilt" for a verb.
        return not any(pos == "AUX" or word in _LEANING for word, _, pos in found)
    if found[first][1] not in {"JJ", "JJR", "JJS", "RBS", "RBR", "VBN"} and found[first][0] not in _PRAISE:
        return False
    if any(tag == "VBP" for _, tag, _ in found):
        return False
    told = _tagged("you should " + own)
    return found[first][0] in _PRAISE or not (
        len(told) > 2 and told[2 + first :] and told[2 + first][1] == "VB"
    )


# How well a thing suits something. Two answers can say it in different words.
_PRAISE = frozenset(
    {
        "best", "better", "excellent", "good", "great", "handy", "ideal", "perfect", "strong", "suitable",
        "suited", "superb", "useful", "well-suited", "worth",
    }
)  # fmt: skip
_BLAME = frozenset(
    {
        "bad", "expensive", "inferior", "lacking", "lacks", "limited", "mediocre", "poor", "unsuitable",
        "weak", "worse", "worst",
    }
)  # fmt: skip
_FOR_IT = re.compile(
    r"(?:best|ideal|great|good|perfect|suitable) for|.*\b(?:pros?|strengths?|highlights?|standouts?)", re.I
)
_AGAINST_IT = re.compile(
    r"not (?:ideal )?for|.*\b(?:drawbacks?|drawdowns?|downsides?|catch|cons?|weakness(?:es)?)", re.I
)


def _tone(remark: str) -> str:
    """Whether a remark speaks for its thing or against it, as a mark that keeps
    "strong night vision" and "poor night vision" apart. "" for neither."""
    label = _LABEL.match(remark)
    if label and _AGAINST_IT.fullmatch(label.group(1)):
        return "~tone-"
    if label and _FOR_IT.fullmatch(label.group(1)):
        return "~tone+"
    said = re.findall(r"[a-z'’-]+", remark.lower())
    for before, word in zip(["", *said], said, strict=False):
        if word in _PRAISE or word in _BLAME:
            against = before in {"not", "never", "no", "less"} or before.endswith(("n't", "n’t"))
            return "~tone-" if (word in _BLAME) != against else "~tone+"
    return ""


_PRAISES = _PRAISE | {"choice", "option", "pick", "particularly", "appealing", "trying", "considering"}


_NUMBERED_PART = re.compile(r"^(?:option|method|step|way|part|phase)\s+\w{1,2}\s*:\s+", re.I)


def _thing(parents: tuple[str, ...], shared: frozenset[str]) -> str:
    """The thing a remark under these headings is about, or "" when none names
    one. ``shared`` holds headings used under more than one other: "Battery life"
    under each product."""
    side = ""
    for parent in parents:
        # A subject has lost its first "$": "200 to $400".
        if any(_PRICE_HEADING.fullmatch(x) for x in (parent, f"${parent}")):
            return ""  # a price band, over whatever costs that much
        if _PART.fullmatch(parent) or _amount(parent):
            continue
        if not side and (parent in shared or _SIDE_OF_IT.fullmatch(parent)):
            side = parent
            continue
        name = _picked(_NUMBERED_PART.sub("", parent))
        if not name or _NOT_A_THING.fullmatch(name):
            return ""
        return f"{name}, {_lower(side)}" if side else name
    return ""


def _finite(text: str) -> bool:
    """Whether a text has a verb that makes it a sentence."""
    return any(tag in {"VBZ", "VBP", "MD", "VBD"} for _, tag, _ in _tagged(text))


def _whole_name(thing: str) -> str:
    """A thing without a known side of it: "Acme Two" for "Acme Two, battery life".
    Any other heading stays, because in "Drying times, Oil-based paint" the second
    is the thing, and nothing says which is which."""
    name, _, side = thing.rpartition(", ")
    return name if name and (_SIDE_OF_IT.fullmatch(side) or _PART.fullmatch(side)) else thing


def _opens_with(said: str, thing: str) -> bool:
    """Whether a sentence opens with this whole name and no other: "The Acme A1 has ..."
    under "Acme A1", but not "Acme B2 has ...", "Acme has ..." or "Acme A1 and B2 have ..."."""
    said, thing = (re.sub(r"^(?:the|this)\s+", "", x, flags=re.I) for x in (said, thing))
    name = {w.lower() for w in re.findall(r"\w+", thing)}
    run: list[str] = []
    end = 0
    for m in re.finditer(r"\w+", said):
        if m[0].lower() not in name and not (m[0][0].isupper() or _DIGIT.search(m[0])):
            break
        run.append(m[0])
        end = m.end()
    if not run or {w.lower() for w in run} != name:
        return False
    if re.match(r"\s*(?:,|&|\+|/|and\b|or\b|vs\b)", said[end:]):
        return False
    # "Humidity slows drying" under "Humidity" names no product.
    return any(w[0].isupper() or _DIGIT.search(w) for w in run[1:]) or _tagged(said)[0][1] in {"NNP", "NNPS"}


def _names_itself(said: str, thing: str) -> bool:
    """Whether a remark opens with the thing's own name: "Acme includes ..."."""
    first, name = (
        re.findall(r"[\w'’]+", re.sub(r"^(?:the|this)\s+", "", x, flags=re.I)) for x in (said, thing)
    )
    return bool(first and name) and first[0].lower() == name[0].lower()


def _nameless(label: str, said: str) -> bool:
    """Whether a labelled remark means nothing without the thing's name: "Best
    for: sole traders", but not "Why it matters: Primer helps paint stick"."""
    if _PRICE_LABEL.fullmatch(label):
        return False
    found = _tagged(said)
    return (
        label.lower().endswith(" for")
        or not found
        or found[0][0] in _LEANING
        or not _finite(said)
        or _remark(said)
    )


def _read(text: str) -> list[_Claim]:
    """The answer's claims, each saying what it is about.

    A list item often leaves that to the heading above it: "Touch dry: 6 to 8
    hours" under "Oil-based paints". Such an item is given the heading.
    """
    lines = [(line, _pieces(line.text)) for line in _lines(text)]
    # Where each label is used. One used under more than one heading does not
    # say what it is about. An amount alone never does.
    under: dict[str, set[tuple[str, ...]]] = {}
    times: dict[tuple[str, tuple[str, ...]], int] = {}
    for line, pieces in lines:
        labels = [_LABEL.match(s) for s in pieces if line.item]
        for label in labels:
            under.setdefault(label.group(1).lower() if label else "", set()).add(line.parents)
        # Once a line: "Equifax: 661 to 734 is good; 735 to 852 is very good".
        # A list that gives a table's rows again is not a second use.
        # Nor is a sentence, which says what it is about.
        bare = [
            label.group(1).lower()
            for label, s in zip(labels, pieces, strict=False)
            if label and not line.row and not _finite(s[label.end() :])
        ]
        for used in set(bare):
            times[used, line.parents] = times.get((used, line.parents), 0) + 1
    # Two labels that both come round again are the same details of two things.
    # One alone can be two steps with one thing.
    again = Counter(at for (_, at), n in times.items() if n > 1)
    over: dict[str, set[tuple[str, ...]]] = {}
    for line, _ in lines:
        if len(line.parents) > 1:
            over.setdefault(line.parents[0], set()).add(line.parents[1:])
    # "Battery life" under each of two products, but not a product under both
    # "Top picks" and "Price comparison".
    shared = frozenset(
        parent
        for parent, above in over.items()
        if len({name for up in above if (name := _thing(up, frozenset()))}) > 1
    )
    out: list[_Claim] = []
    for line, pieces in lines:
        for s in pieces:
            if (
                s.endswith(("?", ":"))
                or _FILLER.match(s)
                or _TO_READER.search(_QUOTED.sub('""', s))
                or _LATEX_LEFT.search(s)
            ):
                continue
            own, under_it = s, ()
            label = _LABEL.match(s)
            about, unclear = "", False
            named = ""
            places = under.get(label.group(1).lower() if label else "", set())
            bare = label is None and _STARTS_WITH_AMOUNT.match(s) is not None
            if (
                line.item
                and (bare or (label and len(places) > 1))
                and not _has_verb(_BRACKETS.sub(" ", s[label.end() :] if label else s))
            ):
                needed = _telling(line.parents, places)
                about, unclear = ", ".join(needed), not needed
                under_it = tuple(needed)
                named = _whole_name(about)
                name = ", ".join([*needed[:1], *map(_lower, needed[1:])])
            # "Storage: card slot" twice under the same heading, or under none:
            # each is for a thing no heading named.
            elif (
                label
                and line.item
                and again[line.parents] > 1
                and times.get((label.group(1).lower(), line.parents), 0) > 1
            ):
                unclear = True
            thing = remark = ""
            if not about:
                said = s[label.end() :] if label else s
                labelled = label is not None and (
                    _REMARK_LABEL.fullmatch(label.group(1)) or _PRICE_LABEL.fullmatch(label.group(1))
                )
                # Prose that opens with a number ("Two thin coats last longer") is
                # a sentence, and what is under an amount describes the amount.
                # A price is only something else said of the product.
                loose = label is None and (line.item or not _STARTS_WITH_AMOUNT.match(s))
                if labelled or (loose and not line.timed and _remark(s)):
                    thing = _thing(line.parents, shared)
                    if thing and _names_itself(said, thing):
                        thing = ""
                    elif thing:
                        remark = s
                        under_it = (thing,)
                    elif label is None or _nameless(label.group(1), said):
                        unclear = True
            # "35 minutes – Small potatoes" over "Crisp edges": what is under the
            # amount only describes it.
            # An instruction there ("Cover the tray with foil") still stands.
            if (
                not about
                and line.parents
                and len(s.split()) <= 6
                and _amount_heading(line.parents[0])
                and not _instructs(s)
            ):
                unclear = True
            if about:
                s = f"{name}, {_lower(label.group(1))}: {s[label.end() :]}" if label else f"{name}: {s}"
            elif thing:
                s = f"{thing}, {_lower(label.group(1))}: {said}" if label else f"{thing}: {_uncapital(s)}"
            elif label and re.match(r"means?\b", s[label.end() :], re.I):
                s = f"{label.group(1)} {s[label.end()].lower()}{s[label.end() + 1 :]}"
            # "Interior walls: $400–$900" is short and says everything.
            priced = (
                label is not None and label.group(1).lower() not in _BARE_LABELS and _amount(s[label.end() :])
            )
            if not (2 if priced else MIN_WORDS) <= len(s.split()) <= MAX_WORDS:
                continue
            if not s.endswith((".", "!")):
                s += "."
            if thing:
                named = _whole_name(thing)
            elif not about and (heading := _thing(line.parents, shared)):
                heading = _whole_name(heading)
                named = heading if _opens_with(s[label.end() :] if label else s, heading) else ""
            text_of = s[0].upper() + s[1:]
            out.append(_Claim(text_of, about, unclear, line.parents, thing, remark, named, own, under_it))
    return out


def _pieces(line: str) -> list[str]:
    """A line's sentences, less what only introduces them."""
    # A dash left from a list is trimmed, but not a minus: "-5 degrees".
    found = (
        _ASIDE.sub("", _LEAD_IN.sub("", _EDGE_DASH.sub("", s).rstrip(" \t-–—"))) for s in _sentences(line)
    )
    return [s for s in found if s]


def _telling(parents: tuple[str, ...], places: set[tuple[str, ...]]) -> list[str]:
    """As many of a line's headings as tell it from the other places its label
    is used, outermost first: "Drying times" under each kind of paint also
    needs the paint."""
    others = [p for p in places if p != parents]
    for n in range(1, len(parents)):
        if not any(p[:n] == parents[:n] for p in others):
            return list(reversed(parents[:n]))
    return list(reversed(parents))


def _lower(label: str) -> str:
    """A label in the middle of a line: "Touch Dry" as "touch dry", "UV light" as it is."""
    return " ".join(w.lower() if w[1:].islower() or len(w) == 1 else w for w in label.split())


_PROPER = frozenset(
    {
        "American", "Android", "Apple", "Asian", "Australian", "Bluetooth", "British", "Canadian", "Chinese",
        "English", "European", "French", "German", "Google", "Italian", "Japanese",
    }
)  # fmt: skip


def _uncapital(text: str) -> str:
    first = text.split()[0]
    return text if not first[1:].islower() or first in _PROPER else text[0].lower() + text[1:]


def claims(text: str) -> list[str]:
    """The answer's sentences and list items that read as claims.

    Questions, lead-ins ending in a colon, links on a line of their own, chat
    filler and anything very short or very long are left out, and so are
    headings and table rows that give no amount.
    """
    return [c.text for c in _read(text)]


@lru_cache(maxsize=4096)
def _tagged(text: str) -> tuple[tuple[str, str, str], ...]:
    """Each word with its tag and part of speech, from the small English model
    the terms are read with: the same text always gets the same tags."""
    return tuple((t.lower_, t.tag_, t.pos_) for t in terms._nlp()(text) if not t.is_punct and not t.is_space)


# Instructions the model reads as names when a noun follows ("Place wheel chocks").
_DOING = (
    "add apply boil check chock clean clear coat cook cover dry fill flush heat keep measure mix place "
    "position pour press put remove rest rinse roast scoop scrub seal secure set soak spray store test "
    "tie truss use wash water wear wipe wrap"
)
# At the start, or after a comma: "For a whole chicken, roast at 180°C".
_TOLD_TO = re.compile(
    rf"(?:^|, )(?:then |\w+ly )?(?:{_DOING.replace(' ', '|')})\b"
    r"(?! (?:brush|bottle|can|gun|pad|cloth|time)\b)",  # "Scrub brush" is a thing
    re.I,
)
_AFTER_A_VERB = frozenset({"DET", "PRON", "ADP", "ADV", "ADJ", "SCONJ"})


_BRACKETS = re.compile(r"\([^()]*\)")


def _has_verb(text: str) -> bool:
    """Whether the text says or asks for something: "Humidity slows drying",
    "Flush with hot water", but not "Weight of the chicken" or "To remove the
    nuts"."""
    outside = " ".join(_BRACKETS.sub(" ", text).split())
    # "Paint thickness (thicker coats take longer)" says something in its brackets.
    if any(tag in {"VBZ", "VBP", "MD"} for _, tag, _ in _tagged(text)):
        return True
    found = _tagged(outside)
    if len(found) < 3:
        return len(found) == 2 and found[0][1] == "VB"  # "Exercise regularly"
    if any(
        tag == "VBD" or (tag == "VB" and (i == 0 or found[i - 1][0] != "to"))
        for i, (_, tag, _) in enumerate(found)
    ):
        return True
    if _TOLD_TO.search(outside) and found[1][0] != "of":
        return True
    # The model often reads an instruction's first word as a noun ("Chock the
    # wheel"). After "you should" it sees the verb.
    first = 1 if found[0][2] == "ADV" else 0  # "Fully unscrew the nuts"
    if found[first][0] in {"to", "for"} or found[first + 1][0] == "of":
        return False
    if found[first + 1][2] not in _AFTER_A_VERB:
        return False
    told = _tagged("you should " + " ".join(w for w, _, _ in found[first:]))
    return len(told) > 2 and told[2][1] == "VB"


def _instructs(text: str) -> bool:
    """Whether a short line says something, and does not only describe: "Coat
    potatoes in oil", but not "Slightly runny, creamy yolk", in which
    `_has_verb` takes "runny" for a verb."""
    tags = [tag for _, tag, _ in _tagged(text)]
    if any(t in {"VB", "VBP", "VBZ", "VBD", "MD"} for t in tags):
        return True
    describes = "," in text or (tags[:1] == ["RB"] and tags[1:2] in (["JJ"], ["VBN"]))
    return not describes and _has_verb(text)


# Words that point back at an earlier sentence.
_LEANING = frozenset({"this", "that", "these", "those", "it", "its", "they", "them", "their"})
# "It is important to ...", "it takes a week to cure": this "it" points at nothing.
_EXPLETIVE = re.compile(
    r"\b(?:it's|it is|it may be|it can be)\s+(?:\w+\s+){1,3}(?:to|that)\b|\bit takes\b.*\bto\b", re.I
)
# An opening that names nothing a later "it" could mean.
_PREAMBLE = re.compile(
    r"^(?:for (?:the )?(?:best|better|good) results?|in (?:most|many|some) cases|in general"
    r"|as a (?:general )?rule|for safety|to be safe)\s*,\s*",
    re.I,
)
# "Follow these steps": the steps are elsewhere.
_POINTS_ELSEWHERE = re.compile(
    r"\b(?:these|the following|the above) (?:steps|tips|methods|instructions)\b", re.I
)
_CONDITION = frozenset(
    {"if", "when", "once", "after", "before", "while", "until", "then", "but", "and", "so"}
)


def _stands(claim: _Claim) -> bool:
    """Whether a claim can be read on its own: it says what it is about, and
    says something about it."""
    if claim.unclear or claim.text.startswith("(") or " | " in claim.text:
        return False
    if _POINTS_ELSEWHERE.search(claim.text):
        return False
    if claim.about or claim.thing:
        return True
    label = _LABEL.match(claim.text)
    said = claim.text[label.end() :] if label else claim.text
    amount = any(_number(w) for w in _WORD.findall(_FRACTION.sub(_decimal, said.lower())))
    # A bare list entry ("Weight of the chicken"), unless it gives a labelled
    # amount ("Recoat time: 2 to 4 hours").
    if not _has_verb(said) and not (label and (amount or _has_verb(label.group(1)))):
        return False
    # "Let it rest: Tent the chicken with foil" names the chicken after its label.
    # "If it feels dry: Water it" does not.
    if (
        label
        and label.group(1).split()[0].lower() not in _CONDITION
        and _has_verb(said)
        and _names_first(said)
    ):
        return True
    return _names_first(claim.text)


def _names_first(text: str) -> bool:
    """Whether a claim names something before it uses a word that points back."""
    text = _EXPLETIVE.sub("there", _PREAMBLE.sub("", text.replace("\u2019", "'")))
    found = _tagged(text)
    for i, (word, tag, pos) in enumerate(found):
        if word in _LEANING and pos in {"PRON", "DET"}:
            return False
        # The first word is a verb more often than the model says, unless it is
        # a plural ("Tenants should tell their landlord").
        if pos in {"NOUN", "PROPN"} and (i > 0 or tag == "NNS"):
            return True
        if word not in _CONDITION and i > 6:
            break
    return True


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
    (("at", "or", "above"), ">="),
    (("at", "or", "below"), "<="),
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
_FRACTION = re.compile(r"(-?)(?<!\d)(\d*)\s?([½¼¾⅓⅔⅛])")


def _decimal(match: re.Match[str]) -> str:
    # The sign stays: "-½" is "-0.5".
    return f" {match.group(1)}{match.group(2) or '0'}{_FRACTIONS[match.group(3)]}"


# "2–4 coats" is "2 to 4 coats". A minus after a space ("-4") is left alone.
_DASHED_RANGE = re.compile(r"(\d)\s?[-\u2013\u2014]\s?([$€£¥]?\d)")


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


class _Words(frozenset[str]):
    """A claim's words and marks, with the text its amounts are read from."""

    text: str = ""
    skip: frozenset[str] = frozenset()

    def having(self, more: set[str]) -> _Words:
        out = _Words(self | more)
        out.text, out.skip = self.text, self.skip
        return out

    def less(self, words: frozenset[str]) -> _Words:
        out = _Words(self - words)
        out.text, out.skip = self.text, self.skip
        return out

    @cached_property
    def amounts(self) -> dict[str, list[list[_Span]]]:
        return _measures(_same_units(self.text))

    @cached_property
    def per(self) -> tuple[frozenset[str], frozenset[str]]:
        """What its amounts are for each of ("per room"), and whose dollars they are."""
        text = _same_units(self.text)
        return (
            frozenset(_stem(_singular(m)) for m in _PER.findall(text)),
            frozenset(m[0] for m in _WHOSE.findall(text)),
        )

    @cached_property
    def cases(self) -> tuple[tuple[bool, ...], ...]:
        return _cases(self.text)

    @cached_property
    def said(self) -> frozenset[str]:
        return _naming(self.text, self.skip)

    @cached_property
    def name(self) -> frozenset[str]:
        """What a labelled amount is for, less its brackets and the keyword's words."""
        return _named(self.text) - self.skip

    @cached_property
    def aside(self) -> frozenset[str]:
        """What a labelled amount's brackets say: "labour" in "Tiling (labour): $900"
        and in "Tiling: $900 (labour)"."""
        inside = " ".join(_BRACKETS.findall(self.text)) if self.name else ""
        found = {
            w
            for w in _WORD.findall(inside.lower())
            if (w not in STOP_WORDS or w == "full") and not _number(w)
        }
        return frozenset(_stem(w) for w in found if not re.fullmatch(_UNIT, w)) - self.skip - _BOUND_WORDS

    @cached_property
    def every(self) -> frozenset[str]:
        return frozenset(_stem(w) for w in _WORD.findall(self.text.lower()))

    @cached_property
    def tied(self) -> frozenset[str]:
        """The words an amount in a sentence belongs to: the two before it and,
        after "for", "to", "on" or "of", the two after it."""
        text = _same_units(self.text)
        found = _AMOUNT.search(re.sub(r"(\d),(?=\d{3}\b)", r"\1", text))
        if found is None:
            return frozenset()
        text = re.sub(r"(\d),(?=\d{3}\b)", r"\1", text)
        before = [w for w in _WORD.findall(text[: found.start()]) if _naming(w, self.skip)][-2:]
        after = re.match(r"\W*(?:for|to|on|of)\b([^.,;:()]*)", text[found.end() :])
        later = [w for w in _WORD.findall(after[1]) if _naming(w, self.skip)][:2] if after else []
        return _naming(" ".join(before + later), self.skip)


def _content(text: str, skip: frozenset[str]) -> _Words:
    said = text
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
    out = _Words(words | _quantity_marks(found))
    out.text, out.skip = said, skip
    return out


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
    return frozenset(w for w in words if w.startswith(("#", "@", "~", "!", "^", "&")))


def _conflict(a: frozenset[str], b: frozenset[str]) -> bool:
    """Different quantities ("every 2 or 3 months", "every 3 or 4 months"), or
    one sentence saying not to."""
    if (_NEGATED in a) != (_NEGATED in b) or _scopes(a) != _scopes(b):
        return True
    if _about_apart(a, b):
        return True
    # "safe" and "unsafe": the same pair, different sides. A sentence with
    # both sides of a pair only matches one with both too.
    sides_a, sides_b = _sides(a), _sides(b)
    if any(sides_a[p] != sides_b[p] for p in sides_a.keys() & sides_b.keys()):
        return True
    qa, qb = _quantities(a), _quantities(b)
    if qa and qb and qa != qb and not _close(a, b):
        return True
    # The same amount of different things: each sentence ties it to a word
    # the other does not ("the wooden deck", "the wooden fence").
    ba, bb = _bindings(a), _bindings(b)
    return any(_bound_apart(ba[q], bb[q]) for q in ba.keys() & bb.keys())


# A claim given its heading matches one that holds at least this much of the
# heading: "Oil-based / alkyd" and "oil-based paint".
SAME_SUBJECT = 2 / 3


def _things(words: frozenset[str]) -> frozenset[str]:
    """The words that name the thing a remark is about."""
    return frozenset(w[1:] for w in words if w.startswith("&"))


def _all_words(words: frozenset[str]) -> frozenset[str]:
    return _plain_words(words) | {w[1:] for w in words if w.startswith("^")}


def _about_apart(a: frozenset[str], b: frozenset[str]) -> bool:
    """Whether a claim that was given its heading is about something the other
    is not: the same hours for oil-based and for water-based paint."""
    ta, tb = _things(a), _things(b)
    if ta or tb:
        # A model is not its neighbour in the range, so every word counts.
        if ta and tb:
            return not (ta <= tb or tb <= ta)
        named, said = (ta, _all_words(b)) if ta else (tb, _all_words(a))
        missing = named - said
        return any(_DIGIT.search(w) for w in missing) or len(missing) > (1 - SAME_SUBJECT) * len(named)
    sa, sb = ({w[1:] for w in x if w.startswith("^")} for x in (a, b))
    if (sa and sb) and (sa <= sb or sb <= sa):
        return False
    return any(s and len(s & words) < SAME_SUBJECT * len(s) for s, words in ((sa, b), (sb, a)))


# Two ranges are close when what they share is at least this much of what they
# cover together: "$300 to $900" and "$350 to $900", not "4 to 5" and "5 to 6".
SAME_RANGE = 0.5
# An amount inside a range is close to it unless the range is so wide that its
# top is more than this many times its bottom.
WIDEST_RANGE = 2.0


# And no end of one range is more than this many times the other's: "$4,000 to
# $25,000" for any house is not "$12,000 to $25,000" for a whole one.
SAME_END = 1.5


# Nor is a number in a range of degrees close when the range is wider than this, if it
# is also too wide by its ends. Zero degrees is not none, so ends alone cannot tell.
WIDEST_DEGREES = 10.0


def _near(a: _Span, b: _Span, degrees: bool = False) -> bool:
    """Whether two answers can mean the same amount by these."""
    if math.isinf(a[1] - a[0]) or math.isinf(b[1] - b[0]):
        # "At least 5" is close to "5", and to nothing else.
        ends_a, ends_b = ([e for e in x if math.isfinite(e)] for x in (a, b))
        same_way = [math.isinf(e) for e in a] == [math.isinf(e) for e in b]
        return len({*ends_a, *ends_b}) == 1 and (same_way or a[0] == a[1] or b[0] == b[1])
    if a[0] == a[1] or b[0] == b[1]:
        (low, high), point = (b, a[0]) if a[0] == a[1] else (a, b[0])
        narrow = low == high or 0 < high <= WIDEST_RANGE * low or (degrees and high - low <= WIDEST_DEGREES)
        return low <= point <= high and narrow
    for x, y in zip(a, b, strict=True):
        if not degrees and x != y and (min(x, y) <= 0 or max(x, y) > SAME_END * min(x, y)):
            return False
    return min(a[1], b[1]) - max(a[0], b[0]) >= SAME_RANGE * (max(a[1], b[1]) - min(a[0], b[0]))


# Words that tell two cases apart. Close amounts for two of them ("$8,000 to $25,000"
# outside, "$15,000 to $25,000" inside and out) are not one amount.
_CASES = [
    [re.compile(rf"\b(?:{case})\b") for case in cases]
    for cases in (
        ("interiors?|inside|indoors?|internal", "exteriors?|outside|outdoors?|external"),
        ("single", "double", "triple", "multi"),
        ("small", "medium|average|standard", "large|big"),
        ("soft|runny", "medium", "hard|firm"),
        ("summer", "autumn|fall", "winter", "spring"),
        ("light|mild|minor", "moderate", "heavy|severe|major"),
        ("cold|cool", "warm", "hot"),
        ("thin", "thick"),
        ("fresh", "frozen", "dried"),
        ("new", "old|existing|established"),
        ("budget|cheap|basic", "mid-range", "premium|luxury|high-end"),
        ("before", "after"),
        ("adults?", "child(?:ren)?|kids?"),
    )
]


def _cases(text: str) -> tuple[tuple[bool, ...], ...]:
    text = text.lower()
    return tuple(tuple(bool(case.search(text)) for case in cases) for cases in _CASES)


def _other_case(a: _Words, b: _Words) -> bool:
    """Whether two claims each name a case, and not the same ones."""
    return any(x != y and any(x) and any(y) for x, y in zip(a.cases, b.cases, strict=True))


# One spelling for each unit of two words, so "square metres" is not "square feet",
# and "$5k" is $5,000.
_AREA = re.compile(r"\b(square|sq\.?|cubic)\s?(met(?:re|er)s?|m|feet|foot|ft)\b|\bsqm\b")
_SHORT = re.compile(r"([$€£¥]\s?)(\d+(?:\.\d+)?)([km])\b")


# "$60/hr", "$60 an hour" and "$60 per hour" are one rate.
_EACH = re.compile(
    r"(?:\s?/\s?|\s+per\s+|(?<=[\d+])\s+an?\s+|(?<=occasions)\s+an?\s+)"
    r"(hrs?|hours?|mins?|minutes?|days?|wks?|weeks?|months?|yrs?|years?)\b"
)
_PERIODS = {"hr": "hour", "hrs": "hour", "min": "minute", "wk": "week", "yr": "year"}


def _same_units(text: str) -> str:
    text = text.lower().translate(_POWERS)
    text = _AREA.sub(
        lambda m: (
            "m2" if m[1] is None else ("m" if m[2][0] == "m" else "ft") + ("3" if m[1] == "cubic" else "2")
        ),
        text,
    )
    text = re.sub(r"\b(au|us|nz|ca)d\s?(?=\d)", r"\1$", text)
    text = _SHORT.sub(lambda m: f"{m[1]}{float(m[2]) * (1e3 if m[3] == 'k' else 1e6):.0f}", text)
    text = re.sub(r"\bdegrees? (?:(c)(?:elsius)?|(f)(?:ahrenheit)?)\b", lambda m: f"°{m[1] or m[2]}", text)
    text = re.sub(r"\btimes\b", "occasions", text)  # not the time
    return _EACH.sub(lambda m: f" per {_PERIODS.get(m[1], m[1])}", text)


_PER = re.compile(r"(?:/\s?|\b(?:per|each|every)\s+|(?<=\d)\s+an?\s+)([a-z]+[23]?)")
_WHOSE = re.compile(r"\b(au|us|nz|ca|a)(?=d?\s?\$|d\b)")

# Words that say an amount follows, not what it is for.
_SAYS_AMOUNT = frozenset(
    _stem(w)
    for w in [
        "cost",
        "costs",
        "price",
        "prices",
        "charge",
        "charges",
        "range",
        "ranges",
        "typically",
        "usually",
        "generally",
        "normally",
        "often",
        "roughly",
        "around",
        "about",
        "average",
        "standard",
        "typical",
        "take",
        "takes",
        "start",
        "starts",
        "pay",
        "expect",
        "approximately",
        "between",
        "from",
        "only",
        "total",
        "fully",
        "completely",
        "full",
        "complete",
        "need",
        "needs",
        "last",
        "lasts",
        "sit",
        "sits",
        "most",
        "many",
    ]
)


def _naming(text: str, skip: frozenset[str]) -> frozenset[str]:
    """The words of a text that can say what an amount is for."""
    words = {_NUMBERS.get(w) or _stem(w) for w in _WORD.findall(text.lower()) if w not in STOP_WORDS}
    return frozenset(w for w in words if w not in skip and w not in _SAYS_AMOUNT and w not in _BOUND_WORDS)


def _other_aside(a: _Words, b: _Words) -> bool:
    """Whether two labels' brackets each say something the other claim does not:
    "(labour)" and "(materials)"."""
    return bool(a.aside and b.aside and a.aside - b.every and b.aside - a.every)


def _other_thing(a: _Words, b: _Words) -> bool:
    """Whether two claims' amounts are for different things: a deck and a fence.

    Two labelled amounts must each name what the other is about, in its label or
    after it. In sentences, the words an amount is tied to must not differ on
    both sides."""
    if a.per[0] != b.per[0] or (a.per[1] and b.per[1] and a.per[1] != b.per[1]):
        return True
    if a.name and b.name:
        return _other_aside(a, b) or not (a.name <= b.said and b.name <= a.said)
    ours, theirs = a.name or a.tied, b.name or b.tied
    return bool(ours - b.said and theirs - a.said)


def _close(a: frozenset[str], b: frozenset[str]) -> bool:
    """Whether two claims' amounts differ by no more than two answers' ranges do.

    Each amount is compared with its own. A plain number with no unit is a place
    on a scale ("661 to 734 is good"), so only the same one will do, and so is
    a choice of two ("2 or 4 weeks").
    """
    if not isinstance(a, _Words) or not isinstance(b, _Words):
        return False
    if not a.amounts or a.amounts.keys() != b.amounts.keys():
        return False
    for kind, ours in a.amounts.items():
        theirs = b.amounts[kind]
        if ours == theirs:
            continue
        if not kind or len(ours) != len(theirs):
            return False
        if any(
            len(x) != 1 or len(y) != 1 or not _near(x[0], y[0], kind == "temperature")
            for x, y in zip(ours, theirs, strict=True)
        ):
            return False
    return not _other_case(a, b) and not _other_thing(a, b)


def _one_number(span: _Span) -> bool:
    # 350°F is a degree either side of 176.7°C, and still one number.
    return span[0] == span[1] or abs(span[1] - span[0] - 2 * ROUNDED_DEGREES) < 1e-9


def _vaguer(member: frozenset[str], claim: frozenset[str]) -> bool:
    """Whether an answer gives a range or a bound where a claim gives one number:
    "30 to 60 minutes" does not say "1 hour", though "1 hour" does fit "30 to 60
    minutes"."""
    if not isinstance(member, _Words) or not isinstance(claim, _Words):
        return False
    return any(
        x[0][0] == x[0][1] and y[0][0] != y[0][1]
        if kind != "temperature"
        else _one_number(x[0]) and not _one_number(y[0])
        for kind, ours in claim.amounts.items()
        for x, y in zip(ours, member.amounts.get(kind, []), strict=False)
    )


def _plain_words(words: frozenset[str]) -> frozenset[str]:
    return words - _marks(words)


def _unnumbered(words: frozenset[str], marks: frozenset[str]) -> frozenset[str]:
    """A claim's words less its amounts and their units: "minutes" is not something
    two claims with different times have in common."""
    units = {m.partition(":")[2] for m in _quantities(marks)}
    return frozenset(w for w in words if _number(w) is None and w not in units)


def _same(a: frozenset[str], b: frozenset[str]) -> float:
    if _conflict(a, b):
        return 0.0
    # Close amounts are not the same numbers, so only the other words count.
    apart = bool(_quantities(a)) and bool(_quantities(b)) and _quantities(a) != _quantities(b)
    # The marks agree by now; they are not words in common.
    all_a, all_b = a, b
    a, b = _plain_words(a), _plain_words(b)
    if apart:
        a, b = _unnumbered(a, all_a), _unnumbered(b, all_b)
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
    plain, theirs = _plain_words(claim), _plain_words(member)
    if _quantities(claim) and _quantities(claim) != _quantities(member):
        # A fact's amount is backed only by answers that give it, or one close to it.
        if _vaguer(member, claim):
            return False
        if _quantities(claim) - _quantities(member):
            if not _close(claim, member):
                return False
            plain, theirs = _unnumbered(plain, claim), _unnumbered(theirs, member)
    missing = plain - theirs
    return len(missing) <= max(1, len(plain) // 3) if len(plain) >= 3 else not missing


def _best_supported(
    candidates: list[tuple[str, str, frozenset[str]]], group: list[tuple[str, str, frozenset[str]]]
) -> tuple[str, set[str]] | None:
    """The sentence the most answers back in full, with those answers; on a tie the
    one whose amounts most of them give exactly, then the most central, then the
    shorter. None when no sentence has two."""
    best: tuple[tuple[int, int, float, int], str, set[str]] | None = None
    for _, text, words in candidates:
        backing = {sid for sid, _, other in group if _backs(other, words)}
        likeness = sum(_same(words, other[2]) for other in candidates if other[2] is not words)
        exact = {sid for sid, _, other in group if _quantities(other) == _quantities(words)}
        rank = (len(backing), len(backing & exact), likeness, -len(text))
        if best is None or rank > best[0]:
            best = (rank, text, backing)
    if best is None or len(best[2]) < MIN_SAMPLES:
        return None
    return best[1], best[2]


def _closest(
    sample_id: str, text: str, claim: frozenset[str], group: list[tuple[str, str, frozenset[str]]]
) -> str:
    """The claim of one answer that says a fact: the fact itself where the answer
    gives it word for word, else the one most like it, and the first on a tie."""
    said = [m for m in group if m[0] == sample_id and _backs(m[2], claim)]
    return max(said, key=lambda m: (m[1] == text, _same(m[2], claim)))[1]


def _readable(text: str) -> str:
    """A whole answer without its markdown, to look for words in."""
    return "\n".join(_plain(line) for line in text.splitlines() if len(line) <= MAX_LINE)


def _quote(claim: _Claim, answer: str) -> dict:
    """What an answer said, for a reader to check. Words are `exact` only when the
    answer holds them: many facts are a heading and its bullet read together, and
    showing those as a quotation would put words in the answer's mouth. Then the
    bullet is given, with what it is `under`; a table's row, which has no such
    words, is given as it was read."""
    if claim.own and claim.own in answer:
        return {"text": claim.own, "exact": True, **({"under": list(claim.under)} if claim.under else {})}
    return {"text": claim.text, "exact": False}


# How long each unit of time is, in minutes, so "an hour" and "30 to 60 minutes" compare.
_MINUTES = {
    "second": 1 / 60, "sec": 1 / 60, "minute": 1, "min": 1, "hour": 60, "hr": 60,
    "day": 1440, "night": 1440, "week": 10080, "month": 43800, "year": 525600,
}  # fmt: skip
_SCALES = {"thousand": 1e3, "million": 1e6, "billion": 1e9}
_AMOUNT = re.compile(
    r"(?:(?P<bound>at or (?:above|below)|no (?:more|less|fewer) than|at least|at most|up to|more than"
    r"|less than|fewer than|over|above|under|below|minimum|maximum|between|from)\s+)?"
    r"(?P<money>[$€£¥])?(?P<lo>-?\d+(?:\.\d+)?)(?P<plus>\+)?"
    r"\s*(?P<lo_unit>(?!(?:to|or|and)\b)[a-z°%]+[23]?)?"
    r"(?:\s*(?P<join>to|or|and)\s+[$€£¥]?(?P<hi>-?\d+(?:\.\d+)?)\s*(?P<hi_unit>(?!(?:to|or|and)\b)[a-z°%]+[23]?)?)?"
)
_RATE = re.compile(r"\s*(?:/|per|an?|each|every|1)\s*(hour|day|night|week|month|year)\b")
_AT_LEAST = frozenset({"at or above", "at least", "no less than", "no fewer than", "minimum"})
_AT_MOST = frozenset({"at or below", "at most", "up to", "no more than", "maximum"})
_ABOVE = frozenset({"more than", "over", "above"})
_BELOW = frozenset({"less than", "fewer than", "under", "below"})


_Span = tuple[float, float]


def _singular(unit: str) -> str:
    return re.sub(r"(?<=ch)es$|(?<=\w)s$", "", unit)


def _measures(text: str) -> dict[str, list[list[_Span]]]:
    """Each kind of amount a claim gives, in order, each as the ranges it
    allows: {"time": [[(60, 120)]]}. "2 or 4 weeks" is one amount that allows
    two values, not the 3 between."""
    text = _FRACTION.sub(_decimal, text.lower().replace("\u2212", "-")).translate(_POWERS)
    text = _DASHED_RANGE.sub(r"\1 to \2", text)
    text = _SYMBOL_BOUND.sub(lambda m: f" {_SYMBOL_BOUNDS[m.group(0)]} ", text)
    text = re.sub(r"\b(?:an?|one) (?=hour|day|week|month|year|minute)", "1 ", text)
    text = re.sub(r"(\d),(?=\d{3}\b)", r"\1", text)
    text = re.sub(r"\b(" + "|".join(_NUMBERS) + r")\b", lambda m: _NUMBERS[m.group(1)], text)
    text = re.sub(r"\s*°\s*([cf])\b", r" °\1", text)

    out: dict[str, list[list[_Span]]] = {}
    for m in _AMOUNT.finditer(text):
        # A currency is the kind of amount, whatever it buys. "$12 per month" and
        # "$120 per year" are two prices for one thing.
        money = m["money"] or ""
        per = _RATE.match(text, m.end("hi") if m["hi"] else m.end("lo"))
        rate = f"/{per[1]}" if per else ""

        def read(number: str, unit: str | None, money: str = money, rate: str = rate) -> tuple[str, float]:
            unit = "" if unit is None or unit in _JOINING else _singular(unit)
            value = float(number) * _SCALES.get(unit, 1.0)
            if money:
                return money + rate, value
            if unit in _MINUTES:
                return "time", value * _MINUTES[unit]
            if unit == "°f":
                return "temperature", (value - 32) * 5 / 9
            return ("temperature" if unit == "°c" else "" if unit in _SCALES else unit), value

        name, lo = read(m["lo"], m["lo_unit"] or m["hi_unit"])
        spans = [(name, lo, lo)]
        if m["hi"]:
            last, hi = read(m["hi"], m["hi_unit"] or m["lo_unit"])
            if m["join"] == "to" or (m["join"] == "and" and m["bound"] in {"between", "from"}):
                spans = [(last, min(lo, hi), max(lo, hi))]
            elif m["join"] == "and" and name == last == "time" and m["lo_unit"] and hi < lo:
                spans = [(name, lo + hi, lo + hi)]  # "1 hour and 15 minutes" is one amount
            else:
                spans.append((last, hi, hi))
        given: dict[str, list[_Span]] = {}
        for kind, low, high in spans:
            if (
                "°f" in {m["lo_unit"], m["hi_unit"]}
                and not m["plus"]
                and m["bound"] in {None, "between", "from"}
            ):
                low, high = low - ROUNDED_DEGREES, high + ROUNDED_DEGREES
            # Only just past the number itself: "less than 40%" leaves out 40%.
            if m["bound"] in _AT_LEAST or m["plus"]:
                high = math.inf
            elif m["bound"] in _ABOVE:
                low, high = math.nextafter(low, math.inf), math.inf
            elif m["bound"] in _AT_MOST:
                low = -math.inf
            elif m["bound"] in _BELOW:
                low, high = -math.inf, math.nextafter(high, -math.inf)
            if m["join"] == "or":
                given.setdefault(kind, []).append((low, high))
            else:
                out.setdefault(kind, []).append([(low, high)])
        for kind, choices in given.items():
            out.setdefault(kind, []).append(choices)
    return out


# The engines round when they turn Fahrenheit into Celsius.
ROUNDED_DEGREES = 1.000001  # not a whole number, so "3 to 5°C" is not taken for one


def _overlap(a: _Span, b: _Span) -> bool:
    if a[0] <= b[1] and b[0] <= a[1]:
        return True
    # "Under 10 minutes" and "10 minutes" agree. "Under 40%" and "at least 40%" do not.
    return not (math.isinf(a[1] - a[0]) and math.isinf(b[1] - b[0])) and (
        math.isclose(a[0], b[1]) or math.isclose(b[0], a[1])
    )


_WORDS_ONLY = re.compile(r"[a-z]+")


def _agree(a: list[list[_Span]], b: list[list[_Span]], same_words: bool) -> bool:
    """Whether two claims' amounts of one kind can be the same ones."""

    def meet(x: list[_Span], y: list[_Span]) -> bool:
        return any(_overlap(p, q) for p in x for q in y)

    if len(a) != len(b):
        return any(meet(x, y) for x in a for y in b)
    # "20 g of coffee and 300 g of water": each amount is compared with its own.
    # In other words they may come in another order, so by size too.
    return all(map(meet, a, b)) or (not same_words and all(map(meet, sorted(a), sorted(b))))


def _amounts_disagree(a: str, b: str) -> bool:
    """Whether two claims give the same kinds of amount and exactly one kind
    differs. When two differ ("20 minutes a pound at 350°F", "13 minutes at
    425°F") one is the condition for the other, and both can be true."""
    ma, mb = _measures(a), _measures(b)
    if not ma or ma.keys() != mb.keys():
        return False
    same_words = _WORDS_ONLY.findall(a.lower()) == _WORDS_ONLY.findall(b.lower())
    return sum(not _agree(ma[name], mb[name], same_words) for name in ma) == 1


# Words that say nothing about which claim it is, when two are compared in full.
_JOINING = frozenset(
    {"a", "an", "the", "to", "of", "for", "in", "at", "is", "are", "be", "and", "or", "it", "its", "about"}
    | {"around", "roughly", "approximately", "take", "do", "does", "typically", "usually", "generally"}
)


_BOUND_BEFORE = re.compile(
    r"\b(?:" + "|".join(" ".join(words) for words, _ in _BOUNDS) + r")\s+(?=[$€£¥]?\d)"
)


def _root(word: str) -> str:
    # "Litre" and "litres" both end up as "litr".
    return _stem(word).removesuffix("e")


def _said(text: str) -> set[str]:
    """Every word of a claim but its amounts and joining words."""
    # "Less than 40%" and "at least 40%": the bound is part of the amount.
    text = _BOUND_BEFORE.sub(" ", _SYMBOL_BOUND.sub(" ", text.lower()))
    return {
        _root(w)
        for w in _WORD.findall(text)
        if w not in _JOINING | _NEGATIONS and _number(w) is None and _singular(w) not in _MINUTES
    }


_OPPOSITE_STEMS = frozenset(_root(w) for pair in _OPPOSITE_PAIRS for w in pair)

# An order of doing things, not opposite advice: "do not remove the nuts yet".
_NOT_YET = re.compile(r"\b(?:yet|until|before|first|completely|fully)\b", re.I)


def _disagreement(a: tuple[str, frozenset[str]], b: tuple[str, frozenset[str]]) -> str | None:
    """How two facts contradict each other: "amount", "advice" or None.

    Only when one says nothing the other does not, less the amounts: "water
    weekly in summer" and "water monthly in winter" are two facts.
    """
    (text_a, words_a), (text_b, words_b) = a, b
    if _about_apart(words_a, words_b):
        return None
    # "Good: 625 to 699" and "Very good: 700 to 799" are two bands of one scale.
    named = [m.group(1).lower() for m in (_LABEL.match(text_a), _LABEL.match(text_b)) if m]
    if len(named) == 2 and named[0] != named[1]:
        return None
    # Not the tone: "not suitable" is already against for its "not".
    sides_a, sides_b = ({k: v for k, v in _sides(w).items() if k != "tone"} for w in (words_a, words_b))
    opposite = any(not sides_a[p] & sides_b[p] for p in sides_a.keys() & sides_b.keys())
    pa, pb = _said(text_a), _said(text_b)
    if opposite:
        # "Safe" and "unsafe" are the disagreement, not a difference in subject.
        pa, pb = pa - _OPPOSITE_STEMS, pb - _OPPOSITE_STEMS
    if not (pa <= pb or pb <= pa) or 2 * min(len(pa), len(pb)) < max(len(pa), len(pb)):
        return None
    # A plain number is a place on a scale: "661 is good" and "735 is very
    # good" are two bands of it. Only the same band can have two numbers.
    # "Not safe" and "unsafe" agree, so two reversals cancel out.
    against = opposite != ((_NEGATED in words_a) != (_NEGATED in words_b))
    if _amounts_disagree(text_a, text_b):
        # "Safe for 2 hours" and "unsafe for 6 hours" are both true.
        return "amount" if not against and (pa == pb or "" not in _measures(text_a)) else None
    if len(pa & pb) < 2 or (pa != pb and any(_NOT_YET.search(t) for t in (text_a, text_b))):
        return None
    return "advice" if against else None


@dataclass(frozen=True)
class _Kept:
    text: str
    words: frozenset[str]
    seen: list[str]
    at: int
    # What each of those answers said (see `_quote`).
    quotes: dict[str, dict]


def _named(text: str) -> frozenset[str]:
    """What a line that is only a label and an amount is about, less its brackets:
    "Hard-boiled (firm yolk): 10 minutes" is about "hard-boiled"."""
    label = _LABEL.match(text)
    if label is None or not _amount(_BRACKETS.sub("", text[label.end() :]).strip(" .")):
        return frozenset()
    return _naming(_BRACKETS.sub(" ", label.group(1)), frozenset())


# Two remarks on one product are one fact when they share this much of their words.
SAME_REMARK = 0.6


def _again(fact: _Kept, better: _Kept, said: dict[str, set[str]]) -> bool:
    """Whether a fact gives a better-backed one again, with the same or a close
    amount. Two that one answer gives side by side are two things."""
    a, b = fact.words, better.words
    if not isinstance(a, _Words) or not isinstance(b, _Words) or said[fact.text] & said[better.text]:
        return False
    if _things(a) and _things(b):
        # The same drawback of one product in other words. What each "not" is
        # tied to may differ ("not built for heavy", "not built for complex").
        same = (
            not _about_apart(a, b)
            and (_NEGATED in a) == (_NEGATED in b)
            and _sides(a) == _sides(b)
            and _quantities(a) == _quantities(b)
        )
        ours, theirs = _plain_words(a), _plain_words(b)
        if same and 2 * len(ours & theirs) >= SAME_REMARK * (len(ours) + len(theirs)):
            return True
    ours, theirs = _quantities(a), _quantities(b)
    if not ours or not theirs or not (ours == theirs or _close(a, b)):
        return False
    if _other_case(a, b) or _other_aside(a, b):
        return False
    if _named(a.text) and _named(b.text):
        labels = [_naming(_LABEL.match(w.text).group(1), frozenset()) for w in (a, b)]  # type: ignore[union-attr]
        return _named(a.text) == _named(b.text) or labels[0] == labels[1]
    return not _conflict(a, b) and _backs(a, b) and _backs(b, a)


def _folded(kept: list[_Kept], said: dict[str, set[str]]) -> list[_Kept]:
    """The facts, less any that gives a better-backed one again: "$4,500 to
    $9,500" beside "$4,500 to $9,000" for one job."""
    out: list[_Kept] = []
    for k in sorted(kept, key=lambda k: (-len(k.seen), k.at)):
        if not any(_again(k, other, said) for other in out):
            out.append(k)
    return out


def _settled(kept: list[_Kept]) -> list[_Kept]:
    """The facts, less the ones that contradict each other (decision 0067).

    When different answers disagree, the claim more answers back stays; on a
    tie neither does, since the answers agree on nothing. When the same answer
    gives both amounts they are for two cases it did not name in the line, so
    a writer could not tell which to cover: neither stays, unless the answers
    that give only one of them outnumber all that give the other.
    """
    dropped: set[int] = set()
    for i, a in enumerate(kept):
        for j in range(i + 1, len(kept)):
            b = kept[j]
            how = _disagreement((a.text, a.words), (b.text, b.words))
            if how is None:
                continue
            if set(a.seen) & set(b.seen):
                if how == "amount":
                    if len(set(a.seen) - set(b.seen)) <= len(b.seen):
                        dropped.add(i)
                    if len(set(b.seen) - set(a.seen)) <= len(a.seen):
                        dropped.add(j)
                continue  # one answer giving a rule and its exception
            if len(a.seen) <= len(b.seen):
                dropped.add(i)
            if len(b.seen) <= len(a.seen):
                dropped.add(j)
    return [k for i, k in enumerate(kept) if i not in dropped]


def _bare(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


# Engines whose website answers as if it knew where the reader is.
GUESSES_THE_PLACE = frozenset({"chat_gpt", "gemini"})
# A claim that names this many states or regions compares them: "Victoria, NSW and
# the ACT have their own rebates" is not a guess at where the reader is.
COMPARES = 3


def _guesses(samples: list[dict], keyword: str, country: str, skip: frozenset[str]) -> set[tuple[str, int]]:
    """The claims, as (sample, place in it), about a place only a website brought up.

    A keyword that names no city can still get "In Melbourne, ..." from an
    engine that guesses where the reader is. Such a claim is set aside, unless
    a source that does not guess (AI Overview or AI Mode) says much the same
    about the same place: then it is about the topic, not the reader. Two
    websites can make the same guess, so they do not vouch for each other. The
    keyword's own state or city is never a guess.
    """
    asked = frozenset().union(*areas.named(keyword, country, typed=True))

    def places(claim: _Claim, title: str | None) -> frozenset[frozenset[int]]:
        in_claim = areas.named(claim.text, country)
        if any(p & asked for p in in_claim) or len(in_claim) >= COMPARES:
            return frozenset()
        above = claim.parents
        # "Solar battery costs in Sydney" at the top does not make its section on
        # a national rebate about Sydney. What is right under it still counts.
        if len(above) > 1 and above[-1] == title:
            above = above[:-1]
        return frozenset(p for p in in_claim | areas.named("\n".join(above), country) if not p & asked)

    suspects: list[tuple[str, int, _Claim, frozenset[frozenset[int]]]] = []
    others: list[tuple[_Claim, frozenset[frozenset[int]]]] = []
    for sample in samples:
        read = _read(sample["text"])
        # The answer's own title is the one heading everything with a heading is
        # under, with sections of its own. A lone heading is only a section.
        tops = {claim.parents[-1] for claim in read if claim.parents}
        sections = {claim.parents[-2] for claim in read if len(claim.parents) > 1}
        title = next(iter(tops)) if len(tops) == 1 and len(sections) > 1 else None
        for at, claim in enumerate(read):
            if not (found := places(claim, title)):
                continue
            if sample["source"] in GUESSES_THE_PLACE:
                suspects.append((sample["id"], at, claim, found))
            else:
                others.append((claim, found))
    return {
        (sample_id, at)
        for sample_id, at, claim, found in suspects
        if not any(
            found <= theirs and _same(_content(claim.text, skip), _content(other.text, skip)) >= SAME_FACT
            for other, theirs in others
        )
    }


def facts(samples: list[dict], keyword: str, country: str = "") -> list[dict]:
    """Sentences that at least two samples say, each with the samples that say it.

    Sentences are taken in sample order and each joins the group whose first
    sentence it is most like, unless it gives a different quantity from a
    sentence already in it, or starts its own. The order of samples is fixed,
    so the same answers always give the same facts. A group's fact is the
    sentence most like the others in it, the shorter on a tie. A sentence that
    cannot be read on its own can back a fact but is never one. Facts that
    contradict each other are settled last. A place in `country` that only
    ChatGPT or Gemini brought up is left out (see `_guesses`).
    """
    skip = frozenset(_stem(w) for w in _WORD.findall(keyword.lower()))
    titles = {_bare(str(c.get("title") or "")) for s in samples for c in s.get("citations") or []} - {""}
    guesses = _guesses(samples, keyword, country, skip)
    readable: dict[str, bool] = {}
    said: dict[str, set[str]] = {}  # the answers that give each claim word for word
    read_from: dict[tuple[str, str], _Claim] = {}
    things: dict[str, str] = {}  # the product or other thing each claim is about, where it has one
    groups: list[list[tuple[str, str, frozenset[str]]]] = []
    for sample in samples:
        for at, claim in enumerate(_read(sample["text"])):
            if _bare(_LABEL.sub("", claim.text)) in titles or _bare(claim.text) in titles:
                continue  # the title of a page the answers cite
            if (sample["id"], at) in guesses:
                continue
            words = _content(claim.remark or claim.text, skip)
            if claim.thing:
                # What is said is compared apart from what it is said of: two
                # remarks on one product are not alike for naming it.
                words = words.less(_PRAISES)
            if not words:
                continue  # says nothing beyond the keyword
            if claim.thing:
                named = _content(claim.thing, frozenset())
                tone = _tone(claim.remark)
                words = words.having({f"&{w}" for w in named - _marks(named)} | ({tone} if tone else set()))
            if claim.about:
                named = _content(claim.about, skip)
                words = words.having({f"^{w}" for w in named - _marks(named)})
            best, best_at = 0.0, -1
            for g, group in enumerate(groups):
                # A quantity that differs from any member's would make the
                # group's answers disagree, whatever its first sentence says.
                # An answer that gives two amounts means two things by them,
                # however close they are.
                if any(
                    _conflict(words, member[2])
                    or (
                        member[0] == sample["id"]
                        and _quantities(words) != _quantities(member[2])
                        and _close(words, member[2])
                    )
                    for member in group
                ):
                    continue
                score = _same(words, group[0][2])
                if score > best:
                    best, best_at = score, g
            # The same words read with a heading and without one: readable once is enough.
            readable[claim.text] = readable.get(claim.text, False) or _stands(claim)
            said.setdefault(claim.text, set()).add(sample["id"])
            read_from.setdefault((sample["id"], claim.text), claim)
            if claim.named:
                things.setdefault(claim.text, claim.named)
            entry = (sample["id"], claim.text, words)
            if best >= SAME_FACT:
                groups[best_at].append(entry)
            else:
                groups.append([entry])
    order = {s["id"]: i for i, s in enumerate(samples)}
    source = {s["id"]: s["source"] for s in samples}
    whole = {s["id"]: _readable(s["text"]) for s in samples}
    kept: list[_Kept] = []
    for at, group in enumerate(groups):
        if len({sid for sid, _, _ in group}) < MIN_SAMPLES:
            continue
        # Answers that each say two close claims ("with a soft brush", "with
        # warm water") put both in one group: each is a fact if backed.
        candidates = [m for m in _supported(group) if readable[m[1]]]
        while candidates:
            found = _best_supported(candidates, group)
            if found is None:
                break
            text, backing = found
            chosen = next(w for _, t, w in candidates if t == text)
            seen = sorted(backing, key=order.__getitem__)
            quotes = {
                sid: _quote(read_from[sid, _closest(sid, text, chosen, group)], whole[sid]) for sid in seen
            }
            kept.append(_Kept(text, chosen, seen, at, quotes))
            candidates = [c for c in candidates if not _backs(c[2], chosen) and not _backs(chosen, c[2])]
    kept = _settled(_folded(kept, said))
    kept.sort(key=lambda k: (-len(k.seen), k.at))
    return [
        {
            "id": f"fact-{i + 1}",
            "text": k.text,
            "samples": k.seen,
            "sources": list(dict.fromkeys(source[s] for s in k.seen)),
            # Evidence for a reader to check the fact by. Nothing scores against it.
            "quotes": k.quotes,
            # Kept apart from the text so the scorer need not guess which words are a name.
            **({"about": things[k.text]} if k.text in things else {}),
        }
        for i, k in enumerate(kept)
    ]


def summary(
    samples: list[dict],
    failed: list[dict],
    keyword: str,
    cost: float,
    country: str = "",
    unanswered: Sequence[str] = (),
) -> dict:
    """The brief's `ai` section: the facts, the answers they came from, and what the answers cost."""
    return {
        "facts": facts(samples, keyword, country),
        "samples": samples,
        **({"failed": failed} if failed else {}),
        **({"unanswered": list(unanswered)} if unanswered else {}),
        # What every request cost when it was bought, in US dollars, kept or
        # not. A brief built again from the cache costs nothing more, but
        # still shows it.
        "cost": round(cost, 6),
    }
