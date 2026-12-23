"""Do pages that AI answers cite score higher on each part than pages that rank but are not? (#208, free)

    cd backend && uv run --with statsmodels python ../packages/ai-match-spike/src/m6/cited_stats.py

Pages are compared only inside their own keyword (conditional logistic regression), with rank allowed for.
statsmodels is BSD-3 and used only here.
"""

from __future__ import annotations

import json
import math
import warnings
from pathlib import Path

import numpy as np
from statsmodels.discrete.conditional_models import ConditionalLogit

warnings.filterwarnings("ignore")  # says which keywords had no contrast; the counts are in the write-up
rows = json.loads((Path(__file__).resolve().parents[2] / "set6" / "cited-parts.json").read_text())
CITABILITY = {"short": 0.85, "standsAlone": 0.85, "amounts": 0.25, "sources": 0.03, "subject": 0.6}
STRUCTURE = ["matching", "questions", "sections", "lists"]
OPENING = [f"{w}_{q}" for w in ("model", "rule") for q in ("answer", "specific", "start", "opening")]
WEBSITES, GOOGLE = {"chat_gpt", "gemini"}, {"ai_overview", "ai_mode"}


def odds(use: list[dict], part: str, cited, controls: list[str]) -> tuple[float, float, float] | None:
    """How the odds of being cited change for one standard deviation more of a part, and the 95% interval."""
    y = np.array([int(cited(r)) for r in use])
    x = np.array([float(r[part]) for r in use])
    if x.std() == 0:
        return None
    cols = [(x - x.mean()) / x.std()] + [np.log([r[c] for r in use]) for c in controls]
    fit = ConditionalLogit(y, np.column_stack(cols), groups=np.array([r["keyword"] for r in use])).fit(disp=0)
    b, se = fit.params[0], fit.bse[0]
    return math.exp(b), math.exp(b - 1.96 * se), math.exp(b + 1.96 * se)


def show(o: tuple[float, float, float] | None) -> str:
    return "never varies".ljust(18) if o is None else f"{o[0]:.2f} ({o[1]:.2f}-{o[2]:.2f})"


def needed(ratio: float, share: float) -> int:
    """Pages for an 80% chance of telling this ratio from none, at the 5% level."""
    return math.ceil((1.96 + 0.84) ** 2 / (share * (1 - share) * math.log(ratio) ** 2))


def cited(r: dict) -> bool:
    return bool(r["by"])


share = sum(map(cited, rows)) / len(rows)
print(len(rows), "pages,", sum(map(cited, rows)), f"cited ({share:.0%})")
print("pages needed for odds of 1.2, 1.3, 1.5:", [needed(o, share) for o in (1.2, 1.3, 1.5)])
print(
    "median rank: cited",
    np.median([r["rank"] for r in rows if cited(r)]),
    "not",
    np.median([r["rank"] for r in rows if not cited(r)]),
)
print(
    "median words: cited",
    np.median([r["words"] for r in rows if cited(r)]),
    "not",
    np.median([r["words"] for r in rows if not cited(r)]),
)
head = [
    "part",
    "cited",
    "not",
    "rank not allowed for",
    "rank allowed for",
    "and length",
    "top ten only",
    "ChatGPT, Gemini",
    "Google",
    "near full",
]
print(" | ".join(head))
kept = []
for part in [*CITABILITY, *STRUCTURE, *OPENING]:
    mean = [np.mean([r[part] for r in rows if cited(r) is c]) for c in (True, False)]
    plain, main, length = (odds(rows, part, cited, c) for c in ([], ["rank"], ["rank", "words"]))
    top = odds([r for r in rows if r["rank"] <= 10], part, cited, ["rank"])
    web = odds(rows, part, lambda r: bool(WEBSITES & set(r["by"])), ["rank"])
    google = odds(rows, part, lambda r: bool(GOOGLE & set(r["by"])), ["rank"])
    full = np.mean([r[part] >= 0.9 * CITABILITY[part] for r in rows]) if part in CITABILITY else None
    print(
        " | ".join(
            [
                part,
                f"{mean[0]:.2f}",
                f"{mean[1]:.2f}",
                *map(show, (plain, main, length, top, web, google)),
                "" if full is None else f"{full:.0%}",
            ]
        )
    )
    if part in CITABILITY and main and length and full < 0.9 and main[1] > 1 and length[0] > 1:
        kept.append(part)
print("Citability rules that earn points:", kept or "none")
