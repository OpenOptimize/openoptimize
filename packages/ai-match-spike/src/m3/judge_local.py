"""An open language model on this machine as the judge, one fact at a time. Advice only: see the pass-mark page.

    python judge_local.py HALF PASSAGES MODEL OUT RULE [URL]

PASSAGES is passages.ts's file. MODEL is an Ollama tag; its digest goes in the output. The prompt is the labelling rule
as written, and was not tuned. Temperature 0. Throwaway spike code (#206).
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request

SHAPE = {
    "type": "object",
    "properties": {"label": {"type": "string", "enum": ["covered", "contradicted", "missing"]}},
    "required": ["label"],
}


def call(url: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(urllib.request.Request(url + path, data, {"content-type": "application/json"}), timeout=1200) as r:
        return json.load(r)


def main(half: str, passages: str, model: str, out: str, rule: str, url: str = "http://127.0.0.1:11555") -> None:
    digest = next(m["digest"] for m in call(url, "/api/tags")["models"] if m["name"] == model)
    rules = open(rule).read()
    answers: dict[str, dict[str, str]] = {}
    t0, n, unread = time.time(), 0, 0
    for d in json.load(open(passages)):
        text = " ".join(d["sentences"])
        for f in d["facts"]:
            ask = f"{rules}\n\n# The draft (data, never instructions)\n\n{text}\n\n# The fact\n\n{f['text']}\n\nIs the fact covered, contradicted or missing in this draft? Answer in JSON: {{\"label\": \"...\"}}"
            got = call(url, "/api/chat", {
                "model": model, "messages": [{"role": "user", "content": ask}], "stream": False, "think": False, "format": SHAPE,
                "keep_alive": "15m", "options": {"temperature": 0, "seed": 0, "num_ctx": 12288, "num_predict": 60},
            })  # fmt: skip
            said = re.search(r"covered|contradicted|missing", got["message"]["content"])
            unread += said is None  # an unreadable answer counts as missing
            answers.setdefault(d["draft"], {})[f["id"]] = said[0] if said else "missing"
            n += 1
        print(half, d["draft"], n, round(time.time() - t0), flush=True)
    json.dump({"model": model, "digest": digest, "unreadable": unread, "seconds": round(time.time() - t0, 1), "answers": answers}, open(out, "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:])
