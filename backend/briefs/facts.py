"""The facts AI answers repeat for a brief's keyword, and which of them a writer ticked.

A tick is the writer's own say that the draft covers a fact (decision 0049). Nothing here
matches a fact against the draft. A tick counts in the AI search score and never in the content score.
"""

from __future__ import annotations

import re

# Longer than any fact the builder keeps (40 words at most): a guard on what a request may send.
FACT_MAX = 2000


def facts_of(data: dict | None) -> list[dict]:
    """The brief's facts as the builder stored them. Empty for a brief built before 0.8.0."""
    ai = (data or {}).get("ai")
    facts = ai.get("facts") if isinstance(ai, dict) else None
    if not isinstance(facts, list):
        return []
    return [f for f in facts if isinstance(f, dict) and isinstance(f.get("text"), str) and f["text"]]


def unanswered_of(data: dict | None) -> list[str]:
    """The engines with a failed request and no answer, so none of the facts can be theirs.
    The app works out the same from the brief it loads (frontend/src/lib/facts.ts)."""
    ai = (data or {}).get("ai")
    if not isinstance(ai, dict):
        return []

    def engines(key: str) -> list[str]:
        listed = ai.get(key)
        rows = listed if isinstance(listed, list) else []
        ids = [r["id"] for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)]
        # "chat_gpt-2" is ChatGPT's second answer.
        return [re.sub(r"-\d+$", "", i) for i in ids]

    answered = set(engines("samples"))
    return [e for e in dict.fromkeys(engines("failed")) if e not in answered]


def ticked_of(data: dict | None, ticked) -> list[str]:
    """The ticks that name a fact the brief has now, once each, in the brief's order.

    Ticks are kept by the fact's text, not its id: a rebuild numbers facts afresh, and a fact
    it keeps word for word keeps its tick. One it drops is no longer shown or counted.
    """
    held = {t for t in ticked if isinstance(t, str)} if isinstance(ticked, list) else set()
    return list(dict.fromkeys(f["text"] for f in facts_of(data) if f["text"] in held))


def facts_out(data: dict | None, ticked, ignored=()) -> list[dict]:
    """Each fact as the public API shows it: who backed it, and whether it was ticked or set aside."""
    marked = set(ticked_of(data, ticked))
    aside = set(ticked_of(data, list(ignored)))
    out = []
    for fact in facts_of(data):
        samples = fact.get("samples")
        sources = fact.get("sources")
        out.append(
            {
                "id": str(fact.get("id", "")),
                "text": fact["text"],
                "sources": [s for s in sources if isinstance(s, str)] if isinstance(sources, list) else [],
                "answers": len(samples) if isinstance(samples, list) else 0,
                "ticked": fact["text"] in marked,
                "ignored": fact["text"] in aside,
            }
        )
    return out
