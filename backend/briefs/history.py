"""Keeps the draft a save replaces, so no save can lose much writing. See docs/decisions/0127.

A version is kept in the transaction of the write that makes it, with the brief held. If it can't
be stored the save fails with it, and the browser still has the typing."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from engine import scorer

from .models import Brief, Draft, DraftVersion, ShareLink
from .properties import images_in

log = logging.getLogger(__name__)

EVERY = timedelta(minutes=10)
# About two sentences: the most new writing that can go between two versions.
WORDS_LOST = 25
# How often a link's own text is kept once links have used up their room on the brief.
LINK_EVERY = timedelta(hours=1)
RUN = 5
# The rest of a version: who, when, its labels and its place in the indexes.
ROW = 1_000

# What a restore puts back. Images are ids and not keys: a version never holds a row of its own.
RESTORED = (
    "doc",
    "seo_title",
    "description",
    "slug",
    "excerpt",
    "featured_mode",
    "featured_upload_id",
    "featured_alt",
    "social_title",
    "social_description",
    "social_mode",
    "social_upload_id",
    "facts_ticked",
    "facts_missing",
)
_WRITTEN = ("seo_title", "description", "excerpt", "featured_alt", "social_title", "social_description")
_RECORDED = ("facts_ignored", "score", "words", "scorer")
_SAVED = ("saved_at", "saved_by", "saved_by_name", "saved_link", "saved_via")

Via = DraftVersion.Via
Label = DraftVersion.Label


@dataclass(frozen=True)
class Saver:
    """Who is writing, and how. Kept as text and plain ids, never as keys (decision 0052)."""

    via: str
    user_id: UUID | None = None
    name: str = ""
    link_id: UUID | None = None

    @classmethod
    def person(cls, user, via: str = Via.APP) -> Saver:
        return cls(via, user.pk, user.name or user.email) if user is not None else cls(via)

    @classmethod
    def link(cls, link: ShareLink, via: str = Via.LINK) -> Saver:
        return cls(via, name=link.label, link_id=link.id)

    def wrote(self, draft: Draft) -> bool:
        return (self.via, self.user_id, self.link_id) == (draft.saved_via, draft.saved_by, draft.saved_link)


def copy_of(draft: Draft) -> Draft:
    """The draft as it stands, to keep once a save has changed the one it was copied from."""
    names = [f.attname for f in Draft._meta.concrete_fields]
    return Draft(**{name: getattr(draft, name) for name in names})


def replacing(brief: Brief, before: Draft, draft: Draft, saver: Saver) -> None:
    """`draft` is about to be saved over `before`: keep `before` if it is due. Sets the history
    fields on `draft`, for the caller to save with the rest."""
    if fingerprint(before) == fingerprint(draft):
        return
    now = timezone.now()
    if _blank(before):
        if draft.history_since is None:
            draft.history_since = now
    elif _due(before, draft, saver, now) and _room(before, saver, now):
        label = None
        if saver.via != before.saved_via:
            label = {Via.DOCS: Label.BEFORE_DOCS, Via.API: Label.BEFORE_API}.get(saver.via)
        _keep(brief, before, now, label, saver)
        draft.history_since, draft.history_lost = now, 0
    draft.saved_at, draft.saved_via = now, saver.via
    draft.saved_by, draft.saved_by_name = saver.user_id, saver.name
    draft.saved_link = saver.link_id


def mark(brief: Brief, draft: Draft, label: str, saver: Saver) -> None:
    """Keep the draft as it is now, with a label. Written by an update: marking is not an edit."""
    now = timezone.now()
    if _blank(draft) or not _room(draft, saver, now):
        return
    _keep(brief, draft, now, label, saver)
    draft.history_since, draft.history_lost = now, 0
    Draft.objects.in_workspace(brief.workspace).filter(id=draft.id).update(history_since=now, history_lost=0)


def drafts_of(brief: Brief):
    """The versions of the draft itself, newest first."""
    return DraftVersion.objects.in_workspace(brief.workspace).filter(brief=brief).order_by("-created", "-id")


def fingerprint(draft: Draft) -> str:
    held = {name: getattr(draft, name) for name in RESTORED}
    return hashlib.sha256(_json(held).encode()).hexdigest()


def link_bytes(draft: Draft) -> int:
    """How much of the brief's history came through share links."""
    rows = DraftVersion.objects.filter(
        workspace_id=draft.workspace_id, brief_id=draft.brief_id, saved_link__isnull=False
    )
    return rows.aggregate(total=Sum("size"))["total"] or 0


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _size(draft: Draft) -> int:
    """What keeping the draft takes, near enough. Everything counts, not only the text: a link can
    change the properties and facts as often as it likes."""
    return ROW + len(_json([getattr(draft, name) for name in (*RESTORED, *_RECORDED)]).encode())


def _keep(brief: Brief, draft: Draft, now, label: str | None, saver: Saver) -> DraftVersion:
    labels = [{"what": label, "by": saver.name, "link": bool(saver.link_id), "at": now.isoformat()}]
    if label is None:
        labels = []
    print_ = fingerprint(draft)
    last = drafts_of(brief).defer("doc").first()
    if last is not None and last.fingerprint == print_:
        same = [kept for kept in last.labels if (kept["what"], kept["by"]) != (label, saver.name)]
        last.labels = same + labels if labels else last.labels
        last.last_revision = draft.revision
        last.save(update_fields=["labels", "last_revision"])
        return last
    data = brief.data or {}
    return DraftVersion.objects.create(
        workspace_id=draft.workspace_id,
        brief=brief,
        created=now,
        revision=draft.revision,
        last_revision=draft.revision,
        labels=labels,
        fingerprint=print_,
        size=_size(draft),
        builder=brief.builder,
        brief_digest=hashlib.sha256(_json(scorer.for_scoring(data)).encode()).hexdigest() if data else "",
        **{name: getattr(draft, name) for name in (*RESTORED, *_RECORDED, *_SAVED)},
    )


def _room(draft: Draft, saver: Saver, now) -> bool:
    """False when a link would fill the disk with its own text. Text last saved by anyone else is
    always kept, whoever is replacing it, so a link can't use up what protects the team's work."""
    if saver.link_id is None or draft.saved_link is None:
        return True
    if draft.history_since is not None and now - draft.history_since >= LINK_EVERY:
        return True
    return link_bytes(draft) + _size(draft) <= settings.MAX_LINK_HISTORY_BYTES_PER_BRIEF


def _blank(draft: Draft) -> bool:
    return not (
        draft.slug
        or draft.facts_ticked
        or draft.facts_missing
        or draft.featured_upload_id
        or draft.social_upload_id
        or any(text.strip() for text in _written(draft))
        or _images(draft)
    )


def _due(before: Draft, draft: Draft, saver: Saver, now) -> bool:
    # Null on a draft from before there was history: nothing of it has ever been kept.
    if before.history_since is None or now - before.history_since >= EVERY or not saver.wrote(before):
        return True
    try:
        lost, image = _lost(before, draft)
    except Exception:
        log.exception("Could not compare two drafts, so the earlier one is kept")
        return True
    draft.history_lost = before.history_lost + lost
    return image or draft.history_lost >= WORDS_LOST


def _lost(before: Draft, draft: Draft) -> tuple[int, bool]:
    """How many words of `before` are in neither the draft replacing it nor the last version, and
    whether an image is. A word is there when a run of five words with it in is there, so moved
    text counts as kept and common words don't hide a new paragraph being deleted."""
    words = list(_words(before))
    gone = _missing(words, list(_words(draft)))
    images = _images(before) - _images(draft)
    if not gone and not images:
        return 0, False
    last = drafts_of(Brief(id=before.brief_id, workspace_id=before.workspace_id)).first()
    if last is None:
        return len(gone), bool(images)
    return len(gone & _missing(words, list(_words(last)))), bool(images - _images(last))


def _missing(words: list[str], kept: list[str]) -> set[int]:
    """The places in `words` that no run found in `kept` covers."""
    run = min(RUN, len(words))
    if not run:
        return set()
    runs = {tuple(kept[i : i + run]) for i in range(len(kept) - run + 1)}
    missing = set(range(len(words)))
    for i in range(len(words) - run + 1):
        if tuple(words[i : i + run]) in runs:
            missing.difference_update(range(i, i + run))
    return missing


# Languages written without spaces: each character counts as a word there.
_UNSPACED = (
    "\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
    "\U00020000-\U0003ffff"
)
_WORD = re.compile(rf"[{_UNSPACED}]|[^\W{_UNSPACED}]+")


def _words(draft: Draft | DraftVersion) -> Iterator[str]:
    for text in _written(draft):
        for word in _WORD.finditer(text):
            yield word.group().casefold()


def _written(draft: Draft | DraftVersion) -> Iterator[str]:
    yield from (getattr(draft, name) for name in _WRITTEN)
    yield from _texts(draft.doc)


def _texts(doc: object) -> Iterator[str]:
    """The text of each block in document order, its marks joined up, and each image's words."""
    stack, line = [doc], []
    while stack:
        node = stack.pop()
        if node is None:
            yield "".join(line)
            line = []
        elif isinstance(node, dict):
            if node.get("type") == "text":
                line.append(str(node.get("text") or ""))
                continue
            attrs = node.get("attrs")
            if node.get("type") == "image" and isinstance(attrs, dict):
                yield " ".join(str(attrs[name]) for name in ("alt", "title") if attrs.get(name))
            content = node.get("content")
            if node.get("type") == "hardBreak":
                line.append("\n")
            elif isinstance(content, list):
                # The None after a block ends its line, and the one before it ends its parent's.
                stack.extend([None, *(child for child in reversed(content) if child is not None), None])


def _images(draft: Draft | DraftVersion) -> set[str]:
    return {attrs["src"] for attrs in images_in(draft.doc)}
