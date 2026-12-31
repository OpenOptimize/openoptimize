"""Keeps the draft a save replaces, so no save can lose much writing. See docs/decisions/0128.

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
from django.utils.dateparse import parse_datetime

from engine import scorer

from . import facts
from .models import (
    FEATURED_CHOSEN,
    FEATURED_FIRST,
    SOCIAL_FEATURED,
    Brief,
    Draft,
    DraftVersion,
    ShareLink,
    Upload,
)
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
# What a person selects to put back, and what each is made of.
PARTS = {
    "text": ("doc",),
    "seo_title": ("seo_title",),
    "description": ("description",),
    "slug": ("slug",),
    "excerpt": ("excerpt",),
    "featured": ("featured_mode", "featured_upload_id", "featured_alt"),
    "social": ("social_title", "social_description", "social_mode", "social_upload_id"),
    "facts": ("facts_ticked", "facts_missing"),
}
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


def mark(brief: Brief, draft: Draft, label: str, saver: Saver, name: str = "") -> None:
    """Keep the draft as it is now, with a label. Written by an update: marking is not an edit."""
    now = timezone.now()
    if _blank(draft) or not _room(draft, saver, now):
        return
    _keep(brief, draft, now, label, saver, name)
    draft.history_since, draft.history_lost = now, 0
    Draft.objects.in_workspace(brief.workspace).filter(id=draft.id).update(history_since=now, history_lost=0)


def keep_sent(brief: Brief, draft: Draft) -> DraftVersion | None:
    """Keep the draft a send to WordPress is about to use, as the send read it. It gets its label only
    once the send works (`mark_sent`)."""
    if _blank(draft):
        return None
    return _keep(brief, draft, timezone.now(), None, Saver(Via.APP))


def mark_sent(brief: Brief, version_id: str, saver: Saver) -> None:
    version = drafts_of(brief).filter(id=version_id).first()
    if version is None:
        return
    # The last send of the same text is the one to show.
    version.labels = [kept for kept in version.labels if kept["what"] != Label.SENT]
    version.labels.append(_label(Label.SENT, timezone.now(), saver))
    version.save(update_fields=["labels"])


def name_draft(brief: Brief, draft: Draft, name: str, saver: Saver) -> DraftVersion | None:
    """Keep the draft as it is now under this name. None when there is nothing in it."""
    if _blank(draft):
        return None
    mark(brief, draft, Label.NAMED, saver, name)
    return drafts_of(brief).first()


def rename(version: DraftVersion, name: str, saver: Saver) -> None:
    """Give a version one name, or take it away when blank."""
    version.labels = [kept for kept in version.labels if kept["what"] != Label.NAMED]
    if name:
        version.labels.append(_label(Label.NAMED, timezone.now(), saver, name))
    version.save(update_fields=["labels"])


def restore(
    brief: Brief, draft: Draft, version: DraftVersion, parts: list[str], saver: Saver
) -> DraftVersion:
    """Put these parts of a version into `draft`, for the caller to save, and keep what was there: an
    empty draft too, so an undo always has somewhere to go back to."""
    now = timezone.now()
    kept = _keep(brief, draft, now, Label.BEFORE_RESTORE, saver)
    old = held_in(brief, version)
    for part in parts:
        for name in PARTS[part]:
            setattr(draft, name, getattr(old, name))
    draft.history_since, draft.history_lost = now, 0
    draft.saved_at, draft.saved_via = now, saver.via
    draft.saved_by, draft.saved_by_name = saver.user_id, saver.name
    draft.saved_link = saver.link_id
    return kept


def held_in(brief: Brief, version: DraftVersion) -> Draft:
    """The version as a draft that is never saved, with only the facts the brief still has and only the
    images it still holds."""
    old = Draft(workspace_id=version.workspace_id, **{name: getattr(version, name) for name in RESTORED})
    old.facts_ticked = facts.ticked_of(brief.data, old.facts_ticked)
    old.facts_missing = facts.ticked_of(brief.data, old.facts_missing)
    chosen = {i for i in (old.featured_upload_id, old.social_upload_id) if i}
    if chosen:
        rows = Upload.objects.filter(workspace_id=version.workspace_id, brief_id=version.brief_id)
        chosen = set(rows.filter(id__in=chosen).values_list("id", flat=True))
    if old.featured_upload_id not in chosen:
        old.featured_upload_id = None
        old.featured_mode = FEATURED_FIRST if old.featured_mode == FEATURED_CHOSEN else old.featured_mode
    if old.social_upload_id not in chosen:
        old.social_upload_id, old.social_mode = None, SOCIAL_FEATURED
    return old


def brief_changed(brief: Brief, version: DraftVersion) -> bool:
    """Whether what the version was scored against is not what it would be scored against now."""
    return bool(version.brief_digest) and version.brief_digest != _digest(brief)


def shown_at(version: DraftVersion):
    """When the draft was like this, for the list: when it was last marked, or else when it was saved.
    Naming a version later doesn't move it, nor does a send that finds its post days afterward."""
    later = (Label.NAMED, Label.SENT)
    marks = [parse_datetime(kept["at"]) for kept in version.labels if kept["what"] not in later]
    return max([version.saved_at or version.created, *marks])


def link_filling(brief: Brief, draft: Draft) -> str | None:
    """Once links have used up their room on the brief, the label of the one that used most."""
    rows = kept_of(brief).filter(saved_link__isnull=False).order_by()
    if link_bytes(draft) + _size(draft) <= settings.MAX_LINK_HISTORY_BYTES_PER_BRIEF or not rows.exists():
        return None
    most = rows.values("saved_link").annotate(total=Sum("size")).order_by("-total", "saved_link").first()
    return kept_of(brief).filter(saved_link=most["saved_link"]).values_list("saved_by_name", flat=True)[0]


def kept_of(brief: Brief):
    """Everything kept for the brief's draft, newest first."""
    return DraftVersion.objects.in_workspace(brief.workspace).filter(brief=brief).order_by("-created", "-id")


def drafts_of(brief: Brief):
    """The versions of the draft itself, newest first."""
    return kept_of(brief).filter(unsaved=False)


def fingerprint(draft: Draft) -> str:
    held = {name: getattr(draft, name) for name in RESTORED}
    return hashlib.sha256(_json(held).encode()).hexdigest()


def link_bytes(draft: Draft) -> int:
    """How much of the brief's history came through share links."""
    rows = DraftVersion.objects.filter(
        workspace_id=draft.workspace_id, brief_id=draft.brief_id, saved_link__isnull=False
    )
    return rows.aggregate(total=Sum("size"))["total"] or 0


def keep_unsaved(brief: Brief, draft: Draft, saver: Saver) -> DraftVersion | None:
    """Keep what a refused save would have written, which `draft` holds and nobody saves. A repeat is the
    one already kept. None when links have no room left: the browser still has it."""
    now = timezone.now()
    print_ = fingerprint(draft)
    kept = kept_of(brief).filter(
        unsaved=True, fingerprint=print_, saved_by=saver.user_id, saved_link=saver.link_id
    )
    if (repeat := kept.first()) is not None:
        return repeat
    if saver.link_id and link_bytes(draft) + _size(draft) > settings.MAX_LINK_HISTORY_BYTES_PER_BRIEF:
        return None
    draft.saved_at, draft.saved_via = now, saver.via
    draft.saved_by, draft.saved_by_name = saver.user_id, saver.name
    draft.saved_link = saver.link_id
    return _new(brief, draft, now, [_label(Label.UNSAVED, now, saver)], print_, unsaved=True)


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _size(draft: Draft) -> int:
    """What keeping the draft takes, near enough. Everything counts, not only the text: a link can
    change the properties and facts as often as it likes."""
    return ROW + len(_json([getattr(draft, name) for name in (*RESTORED, *_RECORDED)]).encode())


def _label(what: str, now, saver: Saver, name: str = "") -> dict:
    label = {"what": what, "by": saver.name, "link": bool(saver.link_id), "at": now.isoformat()}
    return label | {"name": name} if name else label


def _digest(brief: Brief) -> str:
    if not brief.data:
        return ""
    return hashlib.sha256(_json(scorer.for_scoring(brief.data)).encode()).hexdigest()


def _keep(brief: Brief, draft: Draft, now, label: str | None, saver: Saver, name: str = "") -> DraftVersion:
    labels = [_label(label, now, saver, name)] if label else []
    print_ = fingerprint(draft)
    last = drafts_of(brief).defer("doc").first()
    if last is not None and last.fingerprint == print_:
        # One name at a time, whoever gave it.
        same = [
            kept
            for kept in last.labels
            if kept["what"] != label or (label != Label.NAMED and kept["by"] != saver.name)
        ]
        last.labels = same + labels if labels else last.labels
        # A send may have read the draft before the save that made this.
        last.last_revision = max(last.last_revision, draft.revision)
        last.save(update_fields=["labels", "last_revision"])
        return last
    return _new(brief, draft, now, labels, print_)


def _new(
    brief: Brief, draft: Draft, now, labels: list[dict], print_: str, unsaved: bool = False
) -> DraftVersion:
    return DraftVersion.objects.create(
        workspace_id=draft.workspace_id,
        brief=brief,
        created=now,
        unsaved=unsaved,
        revision=draft.revision,
        last_revision=draft.revision,
        labels=labels,
        fingerprint=print_,
        size=_size(draft),
        builder=brief.builder,
        brief_digest=_digest(brief),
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
