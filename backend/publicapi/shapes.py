"""How a brief looks from outside the app: in the public API and in webhook bodies."""

from __future__ import annotations

from briefs.models import Brief


def summary(brief: Brief) -> dict:
    draft = getattr(brief, "draft", None)
    return {
        "id": brief.id,
        "keyword": brief.keyword,
        "title": brief.title,
        "country": brief.country,
        "language": brief.language,
        "device": brief.device,
        "status": brief.status,
        "progress": brief.progress,
        "error": brief.error,
        "target": brief.target,
        "score": None if draft is None else draft.score,
        "words": 0 if draft is None else draft.words,
        "created": brief.created,
        "updated": brief.updated if draft is None else max(brief.updated, draft.updated),
    }


def _term(term: dict) -> dict:
    return {key: term[key] for key in ("id", "term", "variants", "tier", "weight", "min", "max")}


def full(brief: Brief) -> dict:
    data = brief.data or {}
    return {
        **summary(brief),
        "also": brief.also,
        "pages": brief.pages,
        # Only needed while pages are being picked.
        "found": brief.found if brief.status == Brief.Status.CHOOSING else [],
        "terms": [_term(t) for t in data.get("terms", [])],
        "questions": data.get("questions", []),
        "words_guide": data.get("words"),
        "data": brief.data,
    }
