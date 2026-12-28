"""The AI search score of a draft: what is kept for it, and what the scorer is given (decision 0074).

Nothing here works out a number or matches text. The scorer does both; the model only labels facts.
The score itself is never stored: it is worked out from the labels, the writer's choices and the
draft whenever it is shown, so it cannot fall behind any of them.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from django.utils import timezone

from engine import ai_check, scorer
from engine.build import MIN_WORDS
from engine.extract import extract
from engine.fetch import fetch

from . import facts
from .models import Brief, Draft

log = logging.getLogger(__name__)

# How many ranking pages the average is worked out from (decision 0074).
PAGES = 5
# The scorer gives no average from fewer, so fewer are never paid for.
FEWEST_PAGES = 3
# When too few pages could be read for an average. A site that refuses today mostly refuses in an hour,
# and trying it at every check would keep the writer waiting each time.
READ_AGAIN_AFTER = timedelta(days=1)
CHOICES = ("covered", "missing")

NO_FACTS = "This brief has no facts to check. Rebuild it to collect what AI answers say."
FEW_FACTS = "This brief has too few facts for an AI search score, so there is nothing to check."
ENGLISH_ONLY = "The AI search score reads English only for now."
NO_TEXT = "Write something first, then check it."
NOT_READY = "This brief is not ready yet"


class _NotPaidFor(Exception):
    """A page would need a paid read. The average is not worth one."""


def choices_of(data: dict | None, draft: Draft) -> dict[str, str]:
    """The writer's say on each fact the brief has now."""
    return {
        **dict.fromkeys(facts.ticked_of(data, draft.facts_missing), "missing"),
        **dict.fromkeys(facts.ticked_of(data, draft.facts_ticked), "covered"),
    }


def check_of(brief: Brief, draft: Draft) -> dict | None:
    """The draft's last check, less any fact a rebuild has since dropped. None before the first,
    or when a rebuild kept none of the facts it was made with."""
    kept = draft.ai_check
    if not isinstance(kept, dict) or not isinstance(kept.get("ticks"), dict):
        return None
    ticks = {
        f["text"]: kept["ticks"][f["text"]] for f in facts.facts_of(brief.data) if f["text"] in kept["ticks"]
    }
    return {**kept, "ticks": ticks} if ticks else None


def out_of_date(brief: Brief, draft: Draft, checked: dict | None) -> bool:
    """Whether the draft was saved, or the brief gained a fact, since the check. A check labels
    every fact, so one with no label is new."""
    return checked is not None and (
        checked["revision"] != draft.revision
        or any(f["text"] not in checked["ticks"] for f in facts.facts_of(brief.data))
    )


def _input(brief: Brief, ticks: dict | None, choices: dict[str, str]) -> dict:
    samples = ((brief.data or {}).get("ai") or {}).get("samples")
    return {
        "keyword": brief.keyword,
        "language": brief.language,
        "facts": [
            {
                "text": f["text"],
                "samples": [s for s in f.get("samples") or [] if isinstance(s, str)],
                **({"about": f["about"]} if isinstance(f.get("about"), str) else {}),
            }
            for f in facts.facts_of(brief.data)
        ],
        "answers": len(samples) if isinstance(samples, list) else 0,
        "ticks": ticks,
        "choices": choices,
        "weights": brief.workspace.ai_split(),
    }


def score_of(brief: Brief, draft: Draft) -> dict:
    """The draft's AI search score as it stands."""
    checked = check_of(brief, draft)
    asked = _input(brief, checked["ticks"] if checked else None, choices_of(brief.data, draft))
    return scorer.ai_score(asked, {"doc": draft.doc})


def why_not(brief: Brief, draft: Draft) -> str | None:
    """Why a check of this draft would be paid for and tell the writer nothing, or None."""
    if brief.status != Brief.Status.READY or not brief.data:
        return NOT_READY
    if not draft.words:
        return NO_TEXT
    why = scorer.ai_score(_input(brief, None, {}), {"doc": draft.doc})["why"]
    return {"language": ENGLISH_ONLY, "no_facts": NO_FACTS, "few_facts": FEW_FACTS}.get(why)


def check(brief: Brief, text: dict, before_send: Callable[[], None]) -> dict[str, dict]:
    listed = [f["text"] for f in facts.facts_of(brief.data)]
    return ai_check.labels(listed, text, f"ai score check ({brief.keyword})", before_send)


# --- the ranking pages --------------------------------------------------------


def _ranking(brief: Brief) -> list[str]:
    """The main keyword's pages the brief was built from, best ranked first. Pages a person
    added have no rank, so they come last."""
    rows = (brief.data or {}).get("competitors")
    read = [
        c
        for c in (rows if isinstance(rows, list) else [])
        if isinstance(c, dict)
        and isinstance(c.get("url"), str)
        and c.get("excluded") is None
        and not c.get("thin")
        and c.get("keyword", brief.keyword) == brief.keyword
    ]
    return [c["url"] for c in sorted(read, key=lambda c: (bool(c.get("added")), c.get("rank") or 0))]


def made_from(brief: Brief) -> str:
    # The samples too: how many answers gave a fact decides its weight and what it is grouped with.
    asked = _input(brief, None, {})
    made = [ai_check.MODEL, _ranking(brief), *(asked[k] for k in ("keyword", "facts", "answers"))]
    return hashlib.sha256(json.dumps(made).encode()).hexdigest()


def pages_of(brief: Brief) -> list[dict] | None:
    """Each ranking page's parts, or None when they have not been checked for the facts the brief has now.
    Empty when there can be no average."""
    if brief.data and len(_ranking(brief)) < FEWEST_PAGES:
        return []
    kept = brief.ai_pages
    if not isinstance(kept, dict) or kept.get("for") != made_from(brief):
        return None
    if (again := kept.get("again")) and timezone.now() >= datetime.fromisoformat(again):
        return None
    return kept["pages"]


def fact_count(brief: Brief) -> int:
    return len(facts.facts_of(brief.data))


def pages_to_check(brief: Brief) -> int:
    return 0 if pages_of(brief) is not None else min(PAGES, len(_ranking(brief)))


def check_pages(brief: Brief, before_send: Callable[[], None], most: int = PAGES) -> dict | None:
    """The first few ranking pages checked as a draft is. One that cannot be read or checked is
    left out, and no more than `most` are paid for. None when failed checks left too few for an
    average, so the next check tries again. When unread pages did, that is kept for a day.
    `before_send` is also called before each page is read."""

    def never_pay() -> None:
        raise _NotPaidFor

    done: list[dict] = []
    tried = 0
    failed = unread = False
    # A few spare, for pages that cannot be read. More would keep the writer waiting for little.
    for url in _ranking(brief)[: 2 * PAGES]:
        if tried == most:
            break
        before_send()
        try:
            # The build read this page, so it nearly always comes from the cache.
            got = fetch(
                url,
                usable=lambda html, _, u=url: extract(html, u).words >= MIN_WORDS,
                before_paying=never_pay,
                strict=url in brief.pages_added,
            )
            page = extract(got.html, url) if got.html else None
        except (_NotPaidFor, OSError, ValueError):
            page = None
        if page is None:
            unread = True
            continue
        if page.words < MIN_WORDS:
            continue
        text = {"blocks": page.blocks}
        tried += 1
        try:
            result = scorer.ai_score(_input(brief, check(brief, text, before_send), {}), text)
        except (ai_check.CheckError, scorer.ScorerError) as e:
            log.warning("Could not check a ranking page: %s", e)
            failed = True
            continue
        done.append({"url": url, **{part: result[part] for part in ("coverage", "opening", "quotable")}})
    kept = {"for": made_from(brief), "pages": done}
    if (failed or unread) and scorer.ai_average(done) is None:
        return None if failed else {**kept, "again": (timezone.now() + READ_AGAIN_AFTER).isoformat()}
    return kept
