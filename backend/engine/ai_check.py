"""Which of a brief's facts a text covers, as a small model labels them (decisions 0074, 0077).

The scorer writes the requests and reads the replies; this only sends them, through the same
account, cache and spend tally as every other paid call. The model never gives a number.

Unlike a search, what is sent holds a person's draft. The cache therefore keeps a hash of the
request, never the request itself, and drops a reply after a month.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import repeat

from . import answers, cache, meter, providers, scorer

log = logging.getLogger(__name__)

# The one model the trial tested. Another needs its own test (docs/methodology/ai-match-spike-4.md).
MODEL = "gemini-3.5-flash-lite"
KIND = "ai-check"
KEPT_FOR = 30 * 24 * 60 * 60
# A reply is a few short lines and comes in a second or two. Someone is waiting on it.
TIMEOUT = 30
REQUESTS_AT_ONCE = 8
# All the facts a few at a time, then twice more for each the model left out, on its own.
ROUNDS = 3


class CheckError(RuntimeError):
    """The model could not be asked, so nothing is known: never read as "missing"."""


@dataclass(frozen=True)
class _Reply:
    text: str = ""
    error: str | None = None


def ready() -> bool:
    return providers.get("answers").ready()


def _body(request: dict) -> dict:
    return {
        "user_prompt": request["prompt"],
        "model_name": MODEL,
        "system_message": request["system"],
        "message_chain": [{"role": "user", "message": m} for m in request["chain"]],
        "temperature": 0,
        "max_output_tokens": 200,
    }


def _text(task: dict) -> str:
    result = task.get("result")
    first = result[0] if isinstance(result, list) and result and isinstance(result[0], dict) else {}
    return "\n".join(
        section["text"]
        for item in first.get("items") or []
        if isinstance(item, dict) and item.get("type") == "message"
        for section in item.get("sections") or []
        if isinstance(section, dict) and isinstance(section.get("text"), str)
    )


# A fact's letter, its label, then line numbers: "A C 1, 3-5 and 7". As the scorer's `readReply` reads it.
_LINE = re.compile(r"\W*([A-Z])\W+([CXM])\b[^\d]*((?:\d+|[,\s–-]|and)*)")


def _marks(reply: str, lines: int) -> str:
    """A reply rewritten as letters and the numbers of lines it was shown, before it is used or
    kept. The model is asked for nothing else, but one that adds a comment could quote the draft in it."""
    kept = []
    for line in reply.split("\n"):
        if (found := _LINE.match(line)) is None:
            continue
        letter, label, numbers = found.groups()
        spans = [
            f"{first}-{min(int(last), lines)}" if last else first
            for first, last in re.findall(r"(\d+)(?:\s*[–-]\s*(\d+))?", numbers)
            if 1 <= int(first) <= lines
        ]
        kept.append(f"{letter} {label} {', '.join(spans)}".rstrip())
    return "\n".join(kept)


def _kept(key: str) -> str | None:
    try:
        found = cache.get(KIND, key, max_age=KEPT_FOR)
    except ValueError:
        return None  # half written: a new reply costs a small part of a cent
    return found if isinstance(found, str) else None


def _ask(request: dict, n: int, what: str) -> _Reply:
    body = _body(request)
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    key = f"check|{n}|{digest}"
    try:
        if (text := _kept(key)) is None:
            # Two people checking the same draft at once pay once.
            with cache.locked(answers._lock_path(key)):
                if (text := _kept(key)) is None:
                    return _buy(body, key, what, len(request["shown"]))
    except OSError as e:
        return _Reply(error=f"The answer cache could not be used: {type(e).__name__}")
    meter.hit(meter.ANSWERS, providers.choice("answers"), what)
    return _Reply(text)


def _buy(body: dict, key: str, what: str, lines: int) -> _Reply:
    for last in (False, True):
        try:
            with cache.missed(KIND, key):
                task = answers._post("check", body, what, timeout=TIMEOUT)
            break
        except answers.AnswerError as e:
            if last or not e.passing:
                return _Reply(error=str(e))
        time.sleep(answers.RETRY_AFTER)
    text = _marks(_text(task), lines)
    if not text.strip():
        # Nothing was said about any fact. Kept, it would stand as the answer for a month.
        return _Reply()
    try:
        cache.put(KIND, key, text, max_age=KEPT_FOR)
    except OSError as e:
        log.warning("Could not cache a check's reply: %s", type(e).__name__)
    return _Reply(text)


def labels(
    facts: list[str],
    text: dict,
    what: str,
    before_send: Callable[[], None] = lambda: None,
) -> dict[str, dict]:
    """A label for every fact, by its text: `{"label": ..., "quotes": [...]}`.

    `text` is `{"doc": ...}` or `{"blocks": ...}`. `before_send` runs on the caller's thread
    before each handful of requests is sent, and raises to stop. A fact the model answers for but never labels
    is missing. One it could not be asked about raises `CheckError`.
    """
    found: dict[str, dict] = {}
    left = list(dict.fromkeys(facts))
    errors: dict[str, str] = {}
    ask = meter.carry(_ask)
    for n in range(1, ROUNDS + 1):
        if not left:
            break
        requests = scorer.ai_requests(left, text, alone=n > 1)
        replies: list[_Reply] = []
        with ThreadPoolExecutor(REQUESTS_AT_ONCE) as pool:
            # A handful at a time, so a long check stops soon after it should and never goes quiet.
            for at in range(0, len(requests), REQUESTS_AT_ONCE):
                before_send()
                replies += pool.map(ask, requests[at : at + REQUESTS_AT_ONCE], repeat(n), repeat(what))
        if requests and all(r.error for r in replies):
            raise CheckError(replies[0].error)
        answered = [(r.text, q) for r, q in zip(replies, requests, strict=True) if r.error is None]
        for reply, request in zip(replies, requests, strict=True):
            for fact in request["facts"]:
                # Kept through later rounds: only a label settles a fact that once could not be asked about.
                if reply.error is not None:
                    errors[fact] = reply.error
        for (_, request), ticks in zip(answered, scorer.ai_read(answered), strict=True):
            for fact, tick in zip(request["facts"], ticks, strict=True):
                if tick is not None:
                    found[fact] = tick
        left = [f for f in left if f not in found]
    if failed := [errors[f] for f in left if f in errors]:
        raise CheckError(failed[0])
    if facts and not found:
        raise CheckError("The model labelled no fact at all")
    return {**found, **{f: {"label": "missing", "quotes": []} for f in left}}
