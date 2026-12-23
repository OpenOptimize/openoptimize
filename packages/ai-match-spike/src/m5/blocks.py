"""What each line of each test page is (heading, paragraph, list item), for scoring structure (#208).

    cd backend && uv run python ../packages/ai-match-spike/src/m5/blocks.py OUT

Reads only the cache: run it without provider keys and it cannot spend. OUT holds page text, so it goes
outside the repository. A page whose text no longer matches its committed hash stops the run. Throwaway code.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

here = Path(__file__).resolve()
sys.path.insert(0, str(here.parents[4] / "backend"))
sys.path.insert(0, str(here.parents[1]))

from page_text import SHOWN  # noqa: E402

from engine.extract import extract  # noqa: E402
from engine.fetch import fetch  # noqa: E402
from engine.serp import SerpError, search  # noqa: E402


def lines_of(url: str) -> list[dict]:
    got = fetch(url)
    if not got.html:
        raise SystemExit(f"{url}: not in the cache")
    blocks = extract(got.html, got.final_url or url).blocks
    rows = [{"type": b["type"], "text": " ".join(b["text"].split())} for b in blocks if b["type"] in SHOWN]
    return [r for r in rows if r["text"]]


def questions_of(keyword: str) -> list[str] | None:
    """What Google said people also ask, or None for a keyword searched before that was kept."""
    try:
        return search(keyword, "AU", ai_overview=True).questions
    except SerpError:
        return None


def main(out: str) -> None:
    pages, changed, questions = {}, [], {}
    for part in ("set3/tune", "set3/held-out", "set4/held-out"):
        for file in sorted((here.parents[2] / part).glob("*.json")):
            fixture = json.loads(file.read_text())
            questions[fixture["keyword"]] = questions_of(fixture["keyword"])
            for page in fixture["pages"]:
                rows = lines_of(page["url"])
                text = "\n".join(r["text"] for r in rows)
                if hashlib.sha256(text.encode()).hexdigest() != page["sha256"]:
                    changed.append(page["url"])
                pages[page["url"]] = rows
    Path(out).write_text(json.dumps({"pages": pages, "questions": questions}, ensure_ascii=False))
    if changed:
        raise SystemExit(f"text has changed: {changed}")
    print(len(pages), "pages,", sum(q is not None for q in questions.values()), "keywords with questions")


if __name__ == "__main__":
    main(sys.argv[1])
