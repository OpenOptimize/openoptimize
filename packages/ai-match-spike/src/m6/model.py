"""Asks a small model questions about a draft, through the app's answers cache and spend tally (#208).

The app no longer asks models (decision 0043), so this registers a test-only provider in the way providers.py
allows. It is not for reading how an engine answers a keyword: only for yes or no questions about a draft.
Throwaway code.
"""

from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "backend"))

from engine import answers, providers  # noqa: E402

URL = "https://api.dataforseo.com/v3/ai_optimization/gemini/llm_responses/live"
MODEL = "gemini-3.5-flash-lite"
MESSAGE = 499


class Model(providers.DataForSEO):
    def ask(self, source: str, task: dict, timeout: float) -> providers.Reply:
        return self._post(URL, task, timeout=timeout, kinds=providers.ANSWERS)


providers.register("answers", "model", Model)


def text_of(task: dict | None) -> str:
    result = ((task or {}).get("result") or [{}])[0] or {}
    items = [i for i in result.get("items") or [] if i.get("type") == "message"]
    return "\n".join(s.get("text") or "" for i in items for s in i.get("sections") or [])


def ask(request: dict) -> dict:
    """`request` has system, chain and prompt, and `n` to ask the same thing again."""
    sent = [request["system"], *request["chain"], request["prompt"]]
    if any(len(m.encode("utf-16-le")) // 2 > MESSAGE for m in sent[1:]) or len(request["chain"]) > 10:
        raise ValueError("a message is too long, or there are too many")
    body = {
        "user_prompt": request["prompt"],
        "model_name": MODEL,
        "system_message": request["system"],
        "message_chain": [{"role": "user", "message": m} for m in request["chain"]],
        "temperature": 0,
        "max_output_tokens": request.get("tokens", 200),
    }
    n = request.get("n", 1)
    job = answers._Job(
        f"model-{n}",
        "ai-answer",
        answers._key("gemini", n, body),
        "gemini",
        body,
        f"ai score test: {request.get('what', 'check')}",
        lambda: None,
    )
    got = answers._one(job)
    return {"text": text_of(got.task), "error": got.error, "cost": got.cost}


def main(source: str, out: str) -> None:
    os.environ["OPENOPTIMIZE_ANSWERS_PROVIDER"] = "model"
    todo = json.loads(Path(source).read_text())
    with ThreadPoolExecutor(answers.REQUESTS_AT_ONCE) as pool:
        done = list(pool.map(ask, todo))
    Path(out).write_text(json.dumps(done))
    errors = [d["error"] for d in done if d["error"]]
    print(
        len(done), "asked, US$", round(sum(d["cost"] for d in done), 4), "| errors:", errors[:3], len(errors)
    )


if __name__ == "__main__":
    main(*sys.argv[1:3])
