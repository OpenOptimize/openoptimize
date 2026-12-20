"""How a brief looks from outside the app: in the public API and in webhook bodies."""

from __future__ import annotations

from briefs import facts, groups
from briefs import properties as page_properties
from briefs.done import done_out
from briefs.models import Brief


def _weights_of(brief: Brief) -> dict | None:
    raw = brief.weights_data if hasattr(brief, "weights_data") else (brief.data or {}).get("weights")
    return raw if isinstance(raw, dict) else None


def bearer_properties(properties: dict | None) -> dict | None:
    """The properties with an uploaded featured image's address changed to the one a token can
    open: the app's own address needs a session, which a token does not have."""
    if properties is None:
        return None
    resolved = properties["featured"]["resolved"]
    if resolved is None or resolved["id"] is None:
        return properties
    mine = {**resolved, "url": f"/api/v1/uploads/{resolved['id']}"}
    return {**properties, "featured": {**properties["featured"], "resolved": mine}}


def _draft_of(brief: Brief):
    """The brief's draft, unless its row says another workspace owns it."""
    draft = getattr(brief, "draft", None)
    return draft if draft is not None and draft.workspace_id == brief.workspace_id else None


def summary(brief: Brief) -> dict:
    draft = _draft_of(brief)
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
        "weights": _weights_of(brief),
        "words": 0 if draft is None else draft.words,
        # Folder and tags; never the site, which stays out of the public API (decision 0053).
        **{k: v for k, v in groups.grouping(brief).items() if k != "site"},
        "done": done_out(draft),
        "created": brief.created,
        "updated": brief.updated if draft is None else max(brief.updated, draft.updated),
    }


def _term(term: dict) -> dict:
    return {key: term[key] for key in ("id", "term", "variants", "tier", "weight", "min", "max")}


def full(brief: Brief, host: str = "") -> dict:
    data = brief.data or {}
    draft = _draft_of(brief)
    return {
        **summary(brief),
        "also": brief.also,
        "pages": brief.pages,
        # Only needed while pages are being picked.
        "found": brief.found if brief.status == Brief.Status.CHOOSING else [],
        "terms": [_term(t) for t in data.get("terms", [])],
        "questions": data.get("questions", []),
        "words_guide": data.get("words"),
        # The facts AI answers repeat, and which the writer ticked on the draft. A checklist, not a score.
        "facts": facts.facts_out(brief.data, [] if draft is None else draft.facts_ticked),
        "data": brief.data,
        # The page's address and other fields saved with the draft. Never part of the score.
        "slug": "" if draft is None else draft.slug,
        "properties": None if draft is None else bearer_properties(page_properties.out(brief, draft, host)),
    }
