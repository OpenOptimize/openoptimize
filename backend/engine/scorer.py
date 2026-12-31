"""The only door to counting and scoring: the TypeScript scorer, run under Node."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any


class ScorerError(RuntimeError):
    pass


def _cli() -> str:
    override = os.environ.get("OPENOPTIMIZE_SCORER_CLI")
    if override:
        return override
    return str(Path(__file__).resolve().parents[2] / "packages" / "scorer" / "src" / "cli.ts")


def call(request: dict[str, Any]) -> Any:
    try:
        done = subprocess.run(
            [os.environ.get("NODE_BINARY", "node"), _cli()],
            input=json.dumps(request).encode("utf-8"),
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ScorerError(f"Could not run the scorer: {e}") from e
    if done.returncode != 0:
        raise ScorerError(done.stderr.decode("utf-8", "replace")[-500:] or "Scorer failed")
    return json.loads(done.stdout)


def version() -> dict[str, Any]:
    return call({"op": "version"})


def count(terms: list[dict], docs: list[list[dict]]) -> tuple[list[list[int]], list[int]]:
    """Uses of each term in each document, and each document's word count."""
    out = call({"op": "count", "terms": [{"variants": t["variants"]} for t in terms], "docs": docs})
    return out["counts"], out["words"]


def shapes(docs: list[list[dict]]) -> list[dict[str, int]]:
    """Subheadings, paragraphs and images in each document, as the scorer counts them in a draft."""
    return call({"op": "shape", "docs": docs})


def readings(docs: list[list[dict]]) -> list[dict[str, float]]:
    """Sentences in each document's prose, as the scorer measures a draft's: how many, their
    words, how many are long, the average words a sentence and the share that are long."""
    return call({"op": "reading", "docs": docs})


def chars(texts: list[str]) -> list[int]:
    """The length of each title or description, as the scorer counts the draft's."""
    return call({"op": "chars", "texts": texts})


def keys(texts: list[str]) -> list[str]:
    """Each text as the scorer matches it. Two texts with the same key count the same uses."""
    return call({"op": "keys", "texts": texts})


def for_scoring(brief: dict) -> dict:
    """The brief less its AI answers, Google's words and the words left out, which the scorer never
    reads and which are large."""
    return {k: v for k, v in brief.items() if k not in ("ai", "google", "dropped")}


def score_blocks(brief: dict, blocks: list[dict], title: str = "", description: str = "") -> dict:
    """Score a page's blocks, with the title and description a search showed for it."""
    return call(
        {
            "op": "score",
            "brief": for_scoring(brief),
            "blocks": blocks,
            "meta": {"title": title, "description": description},
        }
    )


def score_doc(brief: dict, doc: dict, title: str = "", description: str = "") -> dict:
    """Score a draft and its SEO title and meta description."""
    return call(
        {
            "op": "score",
            "brief": for_scoring(brief),
            "doc": doc,
            "meta": {"title": title, "description": description},
        }
    )


def readiness_doc(brief: dict, doc: dict, title: str = "", description: str = "") -> dict:
    """The draft's AI search tips: pass or fail checks with no number, never part of the score."""
    return call(
        {
            "op": "readiness",
            "brief": for_scoring(brief),
            "doc": doc,
            "meta": {"title": title, "description": description},
        }
    )


def ai_requests(facts: list[str], text: dict, alone: bool = False) -> list[dict]:
    """What to ask a small model about a draft (decision 0074). `text` holds its `doc` or `blocks`."""
    return call({"op": "ai_requests", "facts": facts, "alone": alone, **text})


def ai_read(replies: list[tuple[str, dict]]) -> list[list[dict | None]]:
    """The label each reply gives each of its request's facts, or None where it gives none."""
    return call(
        {
            "op": "ai_read",
            "replies": [
                {"reply": reply, "request": {"facts": asked["facts"], "shown": asked["shown"]}}
                for reply, asked in replies
            ],
        }
    )


def ai_score(ai: dict, text: dict) -> dict:
    """The AI search score, from labels already saved. Separate from the content score."""
    return call({"op": "ai_score", "ai": ai, **text})


def ai_average(pages: list[dict], weights: dict | None = None) -> dict | None:
    """The ranking pages' average AI search score, or None with too few pages to say."""
    return call({"op": "ai_average", "pages": pages, "weights": weights})


def address_keys(texts: list[str]) -> list[str | None]:
    """One spelling of each address, as links compare them, or None for one that leads to no page."""
    return call({"op": "address_keys", "addresses": texts})


def link_targets(brief: dict, pages: list[dict], own: list[str]) -> list[dict]:
    """The site's pages a draft from this brief could link to, the most relevant first."""
    return call({"op": "link_targets", "brief": for_scoring(brief), "pages": pages, "own": own})["targets"]


def links_in(targets: list[dict], doc: dict, skipped: list[str]) -> dict:
    """Each page a draft could link to, with every place for the link and its sentence."""
    return call({"op": "links_in", "targets": targets, "doc": doc, "options": {"dismissed": skipped}})


def add_link(targets: list[dict], doc: dict, skipped: list[str], address: str, place: str | None) -> dict:
    """The document with a link to a page put in it, or `refused` and why."""
    asked = {"op": "add_link", "targets": targets, "doc": doc, "address": address, "place": place}
    return call({**asked, "options": {"dismissed": skipped}})


def inbound_target(page: dict, site: list[dict]) -> dict | None:
    """The page with the words it could be linked by, or None when it has none."""
    return call({"op": "inbound_target", "page": page, "site": site})


def inbound_links(target: dict, pages: list[dict]) -> list[dict]:
    """Those of the pages that write one of the target's phrases, each with the sentence."""
    return call({"op": "inbound_links", "target": target, "pages": pages})
