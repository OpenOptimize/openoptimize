"""The facts and ranking addresses for the third test set (#206), through the builder's own code and cache.

    cd backend && uv run python ../packages/ai-match-spike/src/m3/sample.py [--no-web] [--pages] KEYWORD...

`--all` returns every fact kept, not 16. Prints JSON. Costs money for a keyword not in the cache: about US$0.21 with web search asked for, US$0.04
without. `--pages` also returns the organic addresses, in rank order. Throwaway spike code.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "backend"))

from engine import BUILDER_VERSION, answers, serp  # noqa: E402

MOST_BACKED = 8
SPREAD = 8


def chosen(facts: list[dict]) -> list[dict]:
    """All of up to 16 facts; else the 8 most backed and 8 spaced evenly through the rest."""
    if len(facts) <= MOST_BACKED + SPREAD:
        return facts
    rest = facts[MOST_BACKED:]
    return facts[:MOST_BACKED] + [rest[(i * len(rest)) // SPREAD] for i in range(SPREAD)]


def main(args: list[str]) -> None:
    if "--no-web" in args:
        os.environ["OPENOPTIMIZE_AI_WEB_SEARCH"] = "false"
    out = []
    for keyword in (a for a in args if not a.startswith("--")):
        found = serp.search(keyword, "AU", ai_overview=True) if "--pages" in args else None
        asked = answers.ask(keyword, "AU")
        first = [s for s in [answers.overview_sample(found.ai_overview)] if s] if found else []
        samples = first + sorted(asked.samples, key=lambda s: s["id"] != "ai_mode")
        facts = answers.facts(samples, keyword)
        out.append(
            {
                "keyword": keyword,
                "builder": BUILDER_VERSION,
                "webSearch": answers.web_search(),
                "answers": len(samples),
                "factsKept": len(facts),
                "facts": [
                    {k: f[k] for k in ("id", "text", "samples")}
                    for f in (facts if "--all" in args else chosen(facts))
                ],
                "urls": [r.url for r in found.results] if found else [],
            }
        )
    json.dump(out, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main(sys.argv[1:])
