"""Sends pack.ts's requests to a model, through the app's DataForSEO code and cache, or to a private Ollama.

    cd backend && uv run python ../packages/ai-match-spike/src/m4/ask.py REQUESTS OUT MODEL [TIME] [LIMIT]

MODEL is one of MODELS, or ollama:TAG@URL. TIME (1 or 2) is part of the cache key, so asking a second time
buys a second answer. REQUESTS and the cache hold page text and stay outside the repository; OUT holds only
labels, line numbers, cost and time. Throwaway spike code (#206).
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "backend"))

from engine import answers  # noqa: E402

# The ChatGPT models take no temperature, and need room for 1,024 tokens even when they do not reason much.
MODELS = {
    "gpt-6-luna": ("chat_gpt", {"max_output_tokens": 1024}),
    "gpt-5.4-nano": ("chat_gpt", {"max_output_tokens": 1024}),
    "gemini-3.5-flash-lite": ("gemini", {"temperature": 0, "max_output_tokens": 200}),
    "gemini-3.1-flash-lite": ("gemini", {"temperature": 0, "max_output_tokens": 200}),
    "claude-haiku-5-5": ("claude", {"temperature": 0, "max_output_tokens": 200}),
    "claude-sonnet-5-5": ("claude", {"max_output_tokens": 400}),
}
# The same limit as MESSAGE in pack.ts: DataForSEO refuses a message of 500 characters.
MESSAGE = 499
LABEL = {"C": "covered", "X": "contradicted", "M": "missing"}
LINE = re.compile(r"^\W*([A-Z])\W+([CXM])\b[^\d\n]*([\d,\s and–-]*)", re.M)


def text_of(task: dict) -> str:
    result = (task.get("result") or [{}])[0] or {}
    items = [i for i in result.get("items") or [] if i.get("type") == "message"]
    return "\n".join(s.get("text") or "" for i in items for s in i.get("sections") or [])


def read(text: str, request: dict) -> dict:
    """Each fact's label and draft sentences. A fact the model skipped is missing, and marked unread."""
    found = {}
    for name, label, lines in LINE.findall(text):
        i = ord(name) - 65
        if i < len(request["facts"]) and i not in found:
            at = []
            for first, last in re.findall(r"(\d+)(?:\s*[–-]\s*(\d+))?", lines):
                end = min(int(last or first), len(request["shown"]))
                at += [n for n in range(int(first), end + 1) if n not in at]
            found[i] = (LABEL[label], [request["shown"][n - 1] for n in at if 0 < n <= len(request["shown"])])
    out = {}
    for i, fact in enumerate(request["facts"]):
        label, at = found.get(i, ("missing", []))
        out[fact] = {"label": label, "at": at} | ({} if i in found else {"unread": True})
    return out


def body_of(request: dict, model: str) -> dict:
    # Every message is the person's: all three engines used here accept that.
    return {
        "user_prompt": request["prompt"],
        "model_name": model,
        "system_message": request["system"],
        "message_chain": [{"role": "user", "message": m} for m in request["chain"]],
        **MODELS[model][1],
    }


def paid(request: dict, model: str, n: int) -> dict:
    engine, body = MODELS[model][0], body_of(request, model)
    job = answers._Job(
        f"check-{n}",
        "ai-answer",
        answers._key(engine, n, body),
        engine,
        body,
        f"fact check: {model}",
        lambda: None,
    )
    start = time.monotonic()
    got = answers._one(job)
    took = time.monotonic() - start
    if got.task is None:
        return {"error": got.error, "cost": got.cost, "seconds": took, "text": ""}
    result = got.task["result"][0]
    return {
        "error": got.error,
        "cost": got.cost,
        "seconds": took,
        "text": text_of(got.task),
        "model": result.get("model_name"),
        "tokens": [result.get("input_tokens"), result.get("output_tokens")],
        "engine_cost": result.get("money_spent"),
    }


def size(message: str) -> int:
    """Its length as pack.ts counts it, where an emoji is two."""
    return len(message.encode("utf-16-le")) // 2


def one_fact(request: dict, i: int) -> dict:
    """The same lines with only one of the facts."""
    start = next(k for k, m in enumerate(request["chain"]) if m.startswith("FACTS"))
    lines = "\n".join(request["chain"][start:]).split("\n")[1:]
    message = "FACTS\nA: " + lines[i].split(": ", 1)[1]
    if size(message) > MESSAGE:
        while size(message) > MESSAGE - 1:
            message = message[:-1]
        message += "…"
    return request | {"facts": [request["facts"][i]], "chain": [*request["chain"][:start], message]}


def asked(request: dict, model: str, n: int) -> dict:
    """One answer, then each fact it left out asked about alone.

    Gemini charges for a blank answer to some requests, and gives a blank one again to the same request.
    """
    out = paid(request, model, n)
    out["labels"] = read(out.pop("text"), request)
    out["asked"] = 1
    for i, fact in enumerate(request["facts"]):
        if "unread" not in out["labels"][fact]:
            continue
        alone = one_fact(request, i)
        again = paid(alone, model, n)
        out["labels"] |= read(again["text"], alone)
        out["error"] = out["error"] or again["error"]
        out["asked"] += 1
        for k in ("cost", "seconds"):
            out[k] += again[k]
    return out


def shape(request: dict) -> dict:
    """The only answer Ollama may give: a label and line numbers for every fact. Small ones drift."""
    one = {
        "type": "object",
        "properties": {
            "label": {"enum": ["C", "X", "M"]},
            "lines": {"type": "array", "items": {"type": "integer"}, "maxItems": 4},
        },
        "required": ["label", "lines"],
    }
    names = [chr(65 + i) for i in range(len(request["facts"]))]
    return {"type": "object", "properties": dict.fromkeys(names, one), "required": names}


def local(request: dict, tag: str, url: str) -> dict:
    body = {
        "model": tag,
        "messages": [
            {"role": "system", "content": request["system"]},
            {"role": "user", "content": "\n".join(request["chain"]) + "\n\n" + request["prompt"]},
        ],
        "stream": False,
        "think": False,
        "format": shape(request),
        "options": {"temperature": 0, "seed": 1, "num_predict": 300, "num_ctx": 4096},
    }
    ask = urllib.request.Request(
        url + "/api/chat", json.dumps(body).encode(), {"content-type": "application/json"}
    )
    start = time.monotonic()
    with urllib.request.urlopen(ask, timeout=1800) as r:
        got = json.load(r)
    took = time.monotonic() - start
    text = got["message"]["content"]
    try:
        found = json.loads(text)
        text = "\n".join(f"{k} {v['label']} {','.join(map(str, v['lines']))}" for k, v in found.items())
    except (ValueError, KeyError, TypeError, AttributeError):
        pass  # Qwen 3.5 answers in plain lines whatever shape it is given, and those can be read as they are.
    if len(request["facts"]) == 1 and re.match(r"\s*[CXM]\b", text):
        text = "A " + text.strip()  # Qwen 3.5 4B often leaves the letter out; with one fact it can only be A.
    tokens = [got.get("prompt_eval_count"), got.get("eval_count")]
    return {"error": None, "cost": 0, "seconds": took, "text": text, "model": tag, "tokens": tokens}


def main(requests: str, out: str, model: str, n: str = "1", limit: str = "0") -> None:
    todo = json.loads(Path(requests).read_text())
    todo = todo[: int(limit)] if int(limit) else todo
    if model.startswith("ollama:"):
        tag, url = model.removeprefix("ollama:").split("@", 1)
        done = [local(r, tag, url) for r in todo]
    else:
        with ThreadPoolExecutor(answers.REQUESTS_AT_ONCE) as pool:
            done = list(pool.map(lambda r: asked(r, model, int(n)), todo))
    saved = []
    for r, d in zip(todo, done, strict=True):
        if "text" in d:
            d["labels"] = read(d.pop("text"), r)
        saved.append({"draft": r["draft"], **d})
    Path(out).write_text(json.dumps(saved, indent=1) + "\n")
    unread = sum("unread" in x for s in saved for x in s["labels"].values())
    failed = sorted({s["error"] for s in saved if s["error"]})
    secs = sorted(s["seconds"] for s in saved)
    print(
        model,
        len(saved),
        "requests,",
        sum(s.get("asked", 1) - 1 for s in saved),
        "asked again, US$",
        round(sum(s["cost"] for s in saved), 4),
        "unread",
        unread,
        "failed",
        sum(bool(s["error"]) for s in saved),
        failed,
        "median s",
        round(secs[len(secs) // 2], 1),
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
