"""Read ranking pages the way the brief builder does, for the real-page test set (#203).

Run by `src/real.mjs` through the backend's environment:

    uv run --project backend python packages/ai-match-spike/src/page_text.py URL...

Prints one JSON object: each address with its main text (one block per line),
how it was read and any error. It goes through the builder's own fetch, so a
plain fetch is tried first, Firecrawl only when that fails, and every page is
cached under `.cache/`. Throwaway spike code.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))

from engine import cache  # noqa: E402
from engine.build import MIN_WORDS  # noqa: E402
from engine.extract import extract  # noqa: E402
from engine.fetch import cache_key, fetch  # noqa: E402

# Headings and list items carry no full stop, so a line break is the only
# boundary between them and the next block.
SHOWN = ("h1", "h2", "h3", "p", "li", "quote", "other")


def text_of(url: str) -> dict:
    got = fetch(url, usable=lambda html, u: extract(html, u).words >= MIN_WORDS)
    if not got.html:
        if not os.environ.get("FIRECRAWL_API_KEY"):
            # The builder remembers a failed read for good. Without a key the fallback was
            # never tried, so forget it: a later run with the key can still read the page.
            # The cache has no public remove on main, so delete the entry's file.
            cache._path("page", cache_key(url)).unlink(missing_ok=True)
        return {"text": None, "via": got.via, "error": got.error or "no page"}
    page = extract(got.html, got.final_url or url)
    lines = [" ".join(b["text"].split()) for b in page.blocks if b["type"] in SHOWN]
    return {"text": "\n".join(line for line in lines if line), "via": got.via, "error": None}


def main(urls: list[str]) -> None:
    json.dump({url: text_of(url) for url in urls}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main(sys.argv[1:])
