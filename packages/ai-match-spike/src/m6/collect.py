"""The facts and ranking pages for the new keywords, through the app's own code and cache (#208).

    cd backend && uv run python ../packages/ai-match-spike/src/m6/collect.py pilot|full PAGES

Writes set6/facts/*.json (facts, addresses and hashes) and PAGES (page text, outside the repository).
Each website is asked six times, not the app's three. Throwaway code.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

here = Path(__file__).resolve()
sys.path.insert(0, str(here.parents[4] / "backend"))
sys.path.insert(0, str(here.parents[1]))

from page_text import SHOWN, text_of  # noqa: E402

from engine import BUILDER_VERSION, answers, serp  # noqa: E402
from engine.extract import extract  # noqa: E402
from engine.fetch import fetch  # noqa: E402

ASKS = 6
PAGES = 5
NOT_PAGES = re.compile(
    r"(youtube|youtu\.be|facebook|instagram|tiktok|reddit|pinterest|quora|twitter|(?<![\w-])x\.com|linkedin|vimeo)\b",
    re.I,
)


def blocks_of(url: str) -> list[dict]:
    got = fetch(url)
    rows = [
        {"type": b["type"], "text": " ".join(b["text"].split())}
        for b in extract(got.html, got.final_url or url).blocks
        if b["type"] in SHOWN
    ]
    return [r for r in rows if r["text"]]


def one(keyword: str, texts: dict) -> dict:
    found = serp.search(keyword, "AU", ai_overview=True)
    asked = answers.ask(keyword, "AU")
    samples = [s for s in [answers.overview_sample(found.ai_overview)] if s] + sorted(
        asked.samples, key=lambda s: s["id"] != "ai_mode"
    )
    facts = answers.facts(samples, keyword, "AU")
    pages, passed = [], []
    for r in found.results:
        if len(pages) == PAGES:
            break
        if NOT_PAGES.search(r.domain):
            continue
        got = text_of(r.url)
        words = len((got["text"] or "").split())
        if not 200 <= words <= 3500:
            passed.append(f"{r.domain}: {words} words" if got["text"] else f"{r.domain}: could not be read")
            continue
        rows = blocks_of(r.url)
        text = "\n".join(b["text"] for b in rows)
        texts[r.url] = rows
        sha = hashlib.sha256(text.encode()).hexdigest()
        pages.append({"rank": r.rank, "url": r.url, "sha256": sha, "words": words})
    return {
        "keyword": keyword,
        "builder": BUILDER_VERSION,
        "answers": len(samples),
        "failed": [f["id"] for f in asked.failed],
        "answersCost": round(asked.cost, 4),
        "facts": [{k: f[k] for k in ("id", "text", "samples")} for f in facts],
        "pages": pages,
        "passedOver": passed,
    }


def main(part: str, out: str) -> None:
    answers.SAMPLES = ASKS
    root = here.parents[2] / "set6"
    (root / "facts").mkdir(exist_ok=True)
    lock = Lock()
    texts = json.loads(Path(out).read_text()) if Path(out).exists() else {}

    def save(keyword: str) -> None:
        mine: dict = {}
        got = one(keyword, mine)
        name = re.sub(r"[^a-z0-9]+", "-", keyword)
        (root / "facts" / f"{name}.json").write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n")
        with lock:
            texts.update(mine)
            Path(out).write_text(json.dumps(texts, ensure_ascii=False))
        line = f"{keyword}: {got['answers']} answers, {len(got['facts'])} facts, {len(got['pages'])} pages"
        print(line, got["failed"], got["passedOver"], flush=True)

    # Each keyword is mostly waiting on websites, so several are asked at once.
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(save, json.loads((root / "keywords.json").read_text())[part]))


if __name__ == "__main__":
    main(*sys.argv[1:3])
