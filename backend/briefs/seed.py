"""Load a saved set of briefs into a workspace without building them again (decision 0056).

A seed file holds briefs as they were built, with their drafts. Loading one makes each
brief ready with its stored data: no job is queued, nothing is searched or fetched and
nothing is spent. Each draft is scored by the scorer, so its score matches this install.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts.models import Workspace, hold_workspace
from engine import scorer

from . import facts
from .models import (
    DESCRIPTION_MAX,
    GROUP_NAME_MAX,
    SEO_TITLE_MAX,
    Brief,
    BriefTag,
    Draft,
    Folder,
    Tag,
    empty_doc,
)


class SeedError(ValueError):
    """The file is not a seed this loader can read. Nothing has been written."""


@dataclass
class Loaded:
    added: list[tuple[Brief, int | None]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    cleared: int = 0


def _text(entry: dict, key: str, limit: int, default: str = "") -> str:
    value = entry.get(key, default)
    if value is None:
        value = default
    if not isinstance(value, str):
        raise SeedError(f"{key} must be text")
    if len(value) > limit:
        raise SeedError(f"{key} is longer than {limit} characters: {value[:40]}…")
    return value


def _doc(value, what: str) -> dict:
    if value is None:
        return empty_doc()
    if not isinstance(value, dict) or value.get("type") != "doc":
        raise SeedError(f"{what} is not an editor document")
    return value


def _names(value, what: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(n, str) and n.strip() for n in value):
        raise SeedError(f"{what} must be a list of names")
    names = [n.strip() for n in value]
    for name in names:
        if len(name) > GROUP_NAME_MAX:
            raise SeedError(f"{what}: {name[:40]}… is longer than {GROUP_NAME_MAX} characters")
    return list(dict.fromkeys(names))


@dataclass
class _Entry:
    keyword: str
    title: str
    country: str
    language: str
    device: str
    also: list
    target: int
    data: dict
    terms_added: list
    writer_brief: dict
    writer_brief_revision: int
    folder: str | None
    tags: list[str]
    doc: dict
    seo_title: str
    description: str
    revision: int
    facts_ticked: list[str]
    done: dict | None


def _entry(raw) -> _Entry:
    if not isinstance(raw, dict):
        raise SeedError("each brief must be an object")
    keyword = _text(raw, "keyword", 120).strip()
    if not keyword:
        raise SeedError("a brief has no keyword")
    data = raw.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("terms"), list):
        raise SeedError(f"{keyword}: the brief has no built data")
    country = _text(raw, "country", 2)
    if len(country) != 2:
        raise SeedError(f"{keyword}: country must be a two-letter code")
    target = raw.get("target", 80)
    if not isinstance(target, int) or not 0 <= target <= 100:
        raise SeedError(f"{keyword}: target must be a whole number from 0 to 100")
    writer = raw.get("writer_brief") or {}
    if not isinstance(writer, dict):
        raise SeedError(f"{keyword}: writer_brief must be an object")
    draft = raw.get("draft") or {}
    if not isinstance(draft, dict):
        raise SeedError(f"{keyword}: draft must be an object")
    revision = draft.get("revision", 0)
    if not isinstance(revision, int) or revision < 0:
        raise SeedError(f"{keyword}: the draft's revision must be a whole number")
    done = draft.get("done", raw.get("done"))
    if done is not None and not isinstance(done, dict):
        raise SeedError(f"{keyword}: done must be an object")
    folder = raw.get("folder")
    for key in ("also", "terms_added"):
        if not isinstance(raw.get(key) or [], list):
            raise SeedError(f"{keyword}: {key} must be a list")
    ticked = draft.get("facts_ticked") or []
    return _Entry(
        keyword=keyword,
        title=_text(raw, "title", 120),
        country=country.upper(),
        language=_text(raw, "language", 8, "en") or "en",
        device=_text(raw, "device", 8, "desktop") or "desktop",
        also=raw.get("also") or [],
        target=target,
        data=data,
        terms_added=raw.get("terms_added") or [],
        writer_brief=_doc(writer.get("doc"), f"{keyword}: the writer's brief"),
        writer_brief_revision=writer.get("revision", 0) if isinstance(writer.get("revision"), int) else 0,
        folder=_names([folder], "folder")[0] if folder else None,
        tags=_names(raw.get("tags"), "tags"),
        doc=_doc(draft.get("doc"), f"{keyword}: the draft"),
        seo_title=_text(draft, "seo_title", SEO_TITLE_MAX),
        description=_text(draft, "description", DESCRIPTION_MAX),
        revision=revision,
        # Kept only where they name a fact this brief has, as a save would keep them.
        facts_ticked=facts.ticked_of(data, ticked),
        done=done,
    )


def read(seed) -> list[_Entry]:
    """Every brief in the seed, checked before anything is written."""
    if not isinstance(seed, dict) or not isinstance(seed.get("briefs"), list):
        raise SeedError("The file has no list of briefs")
    return [_entry(raw) for raw in seed["briefs"]]


def _group(model, workspace: Workspace, name: str):
    """The folder or tag with this name, made if the workspace has none. Names match
    whatever their case, as the app's own unique rule does."""
    found = model.objects.in_workspace(workspace).filter(name__iexact=name).first()
    return found or model.objects.create(workspace=workspace, name=name)


def _done_at(done: dict) -> datetime:
    at = done.get("at")
    parsed = parse_datetime(at) if isinstance(at, str) else None
    return parsed or timezone.now()


def _score(entry: _Entry) -> dict | None:
    if entry.revision == 0:
        return None  # nobody wrote in it: it stays unscored and "Not started", as in the app
    try:
        return scorer.score_doc(entry.data, entry.doc, entry.seo_title, entry.description)
    except scorer.ScorerError:
        return None


def _exists(workspace: Workspace, entry: _Entry) -> bool:
    """Whether the workspace already has this brief: same keyword and market, and the same
    title or none. A load made before the seed carried titles left them blank, and loading
    the newer seed over it must not add the same briefs again."""
    return (
        Brief.objects.in_workspace(workspace)
        .filter(
            Q(title=entry.title) | Q(title=""),
            keyword=entry.keyword,
            country=entry.country,
            language=entry.language,
            device=entry.device,
        )
        .exists()
    )


def clear(workspace: Workspace) -> int:
    """Delete every brief in the workspace, one at a time, as the app deletes one."""
    # Imported here: the API module pulls in the whole app, which a plain seed read does not need.
    from .api import remove_brief

    ids: list[UUID] = list(Brief.objects.in_workspace(workspace).values_list("id", flat=True))
    for brief_id in ids:
        with transaction.atomic():
            if not hold_workspace(workspace.id):
                raise Workspace.DoesNotExist
            remove_brief(workspace, brief_id)
    return len(ids)


def load(workspace: Workspace, seed, *, clear_first: bool = False) -> Loaded:
    """Add the seed's briefs to the workspace. A brief it already has (same keyword, title
    and market) is skipped, so loading twice adds nothing the second time."""
    entries = read(seed)
    result = Loaded()
    if clear_first:
        result.cleared = clear(workspace)
    # Oldest first, so the briefs list (newest first) shows them in the seed's order.
    for entry in reversed(entries):
        if _exists(workspace, entry):
            result.skipped.append(entry.keyword)
            continue
        # Scored before the transaction: the scorer is a separate process and holds no lock.
        scored = _score(entry)
        with transaction.atomic():
            # The workspace first (decision 0040, rule 1): a delete running now must not meet
            # these rows' commit-time locks after it holds the workspace.
            if not hold_workspace(workspace.id):
                raise Workspace.DoesNotExist
            folder = _group(Folder, workspace, entry.folder) if entry.folder else None
            tags = [_group(Tag, workspace, name) for name in entry.tags]
            brief = Brief.objects.create(
                workspace=workspace,
                keyword=entry.keyword,
                title=entry.title,
                country=entry.country,
                language=entry.language,
                device=entry.device,
                status=Brief.Status.READY,
                data=entry.data,
                builder=str(entry.data.get("builder", ""))[:16],
                also=entry.also,
                terms_added=entry.terms_added,
                target=entry.target,
                folder=folder,
                writer_brief=entry.writer_brief,
                writer_brief_revision=entry.writer_brief_revision,
            )
            for tag in tags:
                BriefTag.objects.create(workspace=workspace, brief=brief, tag=tag)
            draft = Draft(
                workspace=workspace,
                brief=brief,
                doc=entry.doc,
                seo_title=entry.seo_title,
                description=entry.description,
                revision=entry.revision,
                facts_ticked=entry.facts_ticked,
            )
            if scored is not None:
                draft.score, draft.words, draft.scorer = scored["score"], scored["words"], scored["scorer"]
            if entry.done is not None and entry.revision > 0:
                draft.done_at = _done_at(entry.done)
                # Edited since done in the seed stays so: done at the revision before this one.
                edited = entry.done.get("edited_since") is True
                draft.done_revision = entry.revision - 1 if edited else entry.revision
                by = entry.done.get("by")
                draft.done_by_name = by[:254] if isinstance(by, str) else ""
            draft.save()
        result.added.append((brief, draft.score))
    return result
