"""How a brief looks from outside the app: in the public API and in webhook bodies."""

from __future__ import annotations

from briefs import facts, groups
from briefs import properties as page_properties
from briefs.done import done_out
from briefs.models import FEATURED_NONE, SOCIAL_CHOSEN, Brief
from engine.targets import targets_out
from publishing import times
from publishing.models import Publication, PublishAttempt, SeoPlugin, default_settings
from publishing.send import FILING, SCHEDULED, Why, becomes, needs_leave, stands, status_for


def _weights_of(brief: Brief) -> dict | None:
    raw = brief.weights_data if hasattr(brief, "weights_data") else (brief.data or {}).get("weights")
    return raw if isinstance(raw, dict) else None


def bearer_properties(properties: dict | None) -> dict | None:
    """The properties with an uploaded featured or social image's address changed to the one a token
    can open: the app's own address needs a session, which a token does not have."""
    if properties is None:
        return None

    def mine(image: dict) -> dict:
        resolved = image["resolved"]
        if resolved is None or resolved["id"] is None:
            return image
        return {**image, "resolved": {**resolved, "url": f"/api/v1/uploads/{resolved['id']}"}}

    social = properties["social"]
    return {
        **properties,
        "featured": mine(properties["featured"]),
        "social": {**social, "image": mine(social["image"])},
    }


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
        "pages_added": brief.pages_added,
        # Only needed while pages are being picked.
        "found": brief.found if brief.status == Brief.Status.CHOOSING else [],
        "related": brief.related if brief.status == Brief.Status.CHOOSING else [],
        "terms": [_term(t) for t in data.get("terms", [])],
        "questions": data.get("questions", []),
        "words_guide": data.get("words"),
        "targets": targets_out(brief.data),
        # The facts AI answers repeat, and which the writer marked on the draft. A checklist, not a score.
        "facts": facts.facts_out(
            brief.data,
            [] if draft is None else draft.facts_ticked,
            [] if draft is None else draft.facts_ignored,
        ),
        # Named beside the facts so a short or empty list is not read as what every engine said.
        "unanswered_engines": facts.unanswered_of(brief.data),
        "data": brief.data,
        # The page's address and other fields saved with the draft. Never part of the score.
        "slug": "" if draft is None else draft.slug,
        "properties": None if draft is None else bearer_properties(page_properties.out(brief, draft, host)),
    }


# --- WordPress ----------------------------------------------------------------

CONFLICTS = {
    Why.CHANGED: "The post was changed in WordPress after it was last sent. Nothing was sent.",
    Why.UNSURE: "The post in WordPress may have been changed after it was last sent. Nothing was sent.",
    Why.TRASHED: "The post is in the Trash in WordPress. Nothing was sent.",
    Why.DELETED: "The post is no longer in WordPress. Nothing was sent.",
    Why.LIVE: "The post is live in WordPress, so updating it changes the page at once. Nothing was sent.",
    Why.EXISTS: "A post this draft may be meant for is already in WordPress. Nothing was sent.",
    Why.UNCHECKED: "OpenOptimize couldn't check whether this is already in WordPress. Nothing was sent.",
}


def _detail(why: str, row: Publication) -> str:
    if why == Why.LIVE and row.asks.get("moves"):
        return "Updating the post would change its address. Nothing was sent."
    if why == Why.UNCHECKED and (seen := row.asks.get("seen")):
        title = seen["title"] or "No title"
        return f"OpenOptimize found “{title}” in WordPress but couldn't read it. Nothing was sent."
    if why == Why.UNSURE and row.linked and row.sent_at is None:
        return "This is the first update of a post that was already in WordPress. Nothing was sent."
    return CONFLICTS[why]


def _conflict(row: Publication) -> dict | None:
    """What the last send stopped at, with each choice as the body to send again with."""
    if not row.asks:
        return None
    why, version = row.asks["why"], row.asks.get("version", "")
    found = row.asks.get("found")
    now = found["status"] if found else stands(row)
    ends = becomes(status_for(row.settings, now) if found else _status(row), now)
    if why == Why.UNCHECKED:
        # There is no post yet, so it would have the status that was chosen.
        ends = _status(row)
    going = needs_leave(ends)
    live = {"live": True} if going else {}
    # Only what a token could do here.
    barred = going and not row.connection.tokens_publish_live
    if why == Why.LIVE:
        choices = [] if barred else [{"live": True}]
    elif why in (Why.CHANGED, Why.UNSURE, Why.EXISTS):
        barred = barred or bool(found and not found["can_update"])
        choices = [*([] if barred else [{"overwrite": version, **live}]), {"as_new": True}]
    elif why == Why.UNCHECKED:
        # The second tries the same again.
        choices = [{"as_new": True}, *([] if barred else [live])]
    else:
        choices = [{"as_new": True}]
    # What updating it would do, where that is one of the choices.
    updates = any(not choice.get("as_new") for choice in choices) and why != Why.UNCHECKED
    return {
        "why": why,
        "detail": _detail(why, row),
        "link": row.asks.get("link") or row.asks.get("seen", {}).get("link", ""),
        "keeps_versions": row.asks.get("keeps_versions", False),
        "found": found and {name: found[name] for name in ("id", "type", "title", "status", "slug", "by")},
        "moves": row.asks.get("moves") if updates else None,
        "status_change": {"was": now, "now": ends} if updates and ends != now else None,
        "replaces": _replaces(row) if updates else [],
        "choices": choices,
    }


def _status(row: Publication) -> str:
    return (default_settings() | row.settings)["status"]


def _replaces(row: Publication) -> list[str]:
    """What an update writes over: the title and text, and whatever else the draft has filled in."""
    draft, filing = _draft_of(row.brief), default_settings() | row.settings
    if draft is None:
        return []
    takes = row.connection.seo_plugin_used not in (SeoPlugin.NONE, SeoPlugin.SEO_FRAMEWORK)
    seo = {
        "seo_title": draft.seo_title,
        "description": draft.description,
        "social_title": draft.social_title,
        "social_description": draft.social_description,
        "social_image": draft.social_mode == SOCIAL_CHOSEN and draft.social_upload_id,
    }
    featured = page_properties.out(row.brief, draft, "")["featured"]["resolved"]
    rest = {
        "excerpt": draft.excerpt.strip()
        or (row.connection.description_as_excerpt and draft.description.strip()),
        "featured_image": draft.featured_mode != FEATURED_NONE and (featured or {}).get("id"),
        "categories": filing["categories"],
        "tags": filing["tags"],
    }
    return ["title", "content", *(name for name, value in ((seo if takes else {}) | rest).items() if value)]


def attempt_out(row: PublishAttempt) -> dict:
    if row.finished is None:
        status = "sending"
    elif row.asked:
        status = "conflict"
    else:
        status = "failed" if row.error else "sent"
    return {
        "id": row.id,
        "publication_id": row.publication_id,
        "action": row.action,
        "status": status,
        "post_status": row.post_status,
        "link": row.post_link,
        "error": _detail(row.asked, row.publication) if row.asked else row.error,
        "left_out": row.left_out,
        "created": row.created,
        "finished": row.finished,
    }


def publication_out(row: Publication) -> dict:
    post = None
    if row.sent:
        zone = row.connection.time_zone
        post = {
            "id": row.post_id,
            "status": (status := stands(row)),
            "link": row.post_link or "",
            # As on screen: none for a post that is no longer there.
            "slug": "" if status in ("trash", "deleted") else row.post_slug or "",
            "date": times.wall(row.post_date, zone) if row.post_date and status == SCHEDULED else None,
            "sent_at": row.sent_at,
        }
    filing = default_settings() | row.settings
    return {
        "id": row.id,
        "brief_id": row.brief_id,
        "connection_id": row.connection_id,
        "settings": {name: filing[name] for name in FILING},
        "sending": row.sending,
        "progress": row.progress,
        "conflict": _conflict(row),
        "post": post,
    }


def publication_event(attempt: PublishAttempt) -> dict:
    """What a webhook says about a send that is over."""
    row = attempt.publication
    status = stands(row)
    gone = status == Why.DELETED
    return {
        "id": str(row.id),
        "attempt_id": str(attempt.id),
        "brief_id": str(row.brief_id),
        "connection_id": str(row.connection_id),
        # The post as it now stands in WordPress: empty if there is none.
        "status": "" if gone else status,
        "link": "" if gone else row.post_link or "",
        "left_out": attempt.left_out,
        "error": _detail(attempt.asked, row) if attempt.asked else attempt.error,
    }
