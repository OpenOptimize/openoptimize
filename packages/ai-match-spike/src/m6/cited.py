"""The pages that rank in the top 30 for each keyword, and which AI answers cite them (#208).

    cd backend && uv run python ../packages/ai-match-spike/src/m6/cited.py PAGES

Writes set6/cited.json (addresses, ranks, hashes and who cites each) and PAGES (page text, outside the repo).
Costs one deeper search a keyword; pages go through the app's own fetch and cache. Throwaway code.
"""

from __future__ import annotations

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

here = Path(__file__).resolve()
sys.path.insert(0, str(here.parent))

from collect import ASKS, NOT_PAGES, answers, blocks_of, serp, text_of  # noqa: E402

DEPTH = 30
MIN_WORDS = 200


def key(url: str) -> str:
    """An address less its scheme, www, query and closing slash, so the same page matches."""
    at = urlsplit(url)
    host = at.netloc.lower().removeprefix("www.").removeprefix("m.")
    return host + (at.path.rstrip("/") or "/")


def ranking(keyword: str) -> list[dict]:
    top = serp.search(keyword, "AU", ai_overview=True)
    samples = answers.ask(keyword, "AU").samples + [
        s for s in [answers.overview_sample(top.ai_overview)] if s
    ]
    by: dict[str, dict[str, int]] = {}
    for s in samples:
        for address in {key(c["url"]) for c in s["citations"]}:
            who = by.setdefault(address, {})
            who[s["source"]] = who.get(s["source"], 0) + 1
    rows, seen = [], set()
    for r in serp.search(keyword, "AU", depth=DEPTH).results:
        if key(r.url) in seen:
            continue
        seen.add(key(r.url))
        rows.append({"keyword": keyword, "rank": r.rank, "url": r.url, "by": by.get(key(r.url), {})})
    return rows


def read(row: dict) -> tuple[dict, list[dict] | None]:
    if NOT_PAGES.search(urlsplit(row["url"]).netloc):
        return {**row, "left_out": "video or social"}, None
    try:
        text = text_of(row["url"])["text"]
        words = len((text or "").split())
        if words < MIN_WORDS:
            return {**row, "left_out": "could not be read" if not text else "under 200 words"}, None
        blocks = blocks_of(row["url"])
    except Exception as e:  # one bad page must not lose the rest
        return {**row, "left_out": f"could not be read: {type(e).__name__}"}, None
    sha = hashlib.sha256("\n".join(b["text"] for b in blocks).encode()).hexdigest()
    return {**row, "words": words, "sha256": sha}, blocks


def main(out: str) -> None:
    answers.SAMPLES = ASKS
    root = here.parents[2] / "set6"
    keywords = json.loads((root / "keywords.json").read_text())
    with ThreadPoolExecutor(5) as pool:
        rows = [r for found in pool.map(ranking, keywords["pilot"] + keywords["full"]) for r in found]
    with ThreadPoolExecutor(16) as pool:
        got = list(pool.map(read, rows))
    (root / "cited.json").write_text(json.dumps([r for r, _ in got], indent=1, ensure_ascii=False) + "\n")
    Path(out).write_text(json.dumps({r["url"]: b for r, b in got if b}, ensure_ascii=False))
    kept = [r for r, b in got if b]
    print(len(rows), "ranking,", len(kept), "read,", sum(bool(r["by"]) for r in kept), "of them cited")


if __name__ == "__main__":
    main(sys.argv[1])
