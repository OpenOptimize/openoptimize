"""Load a saved set of briefs into a workspace without building them again (decision 0056).

A seed file holds briefs as they were built, with their drafts. Loading one makes each
brief ready with its stored data: no job is queued, nothing is searched or fetched and
nothing is spent. Each draft is scored by the scorer, so its score matches this install.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from django.db import connection, transaction
from django.db.models import Q, Value
from django.db.models.functions import Lower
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
    ShareLink,
    Tag,
    Upload,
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
    names: dict[str, str] = {}
    for name in (n.strip() for n in value):
        if len(name) > GROUP_NAME_MAX:
            raise SeedError(f"{what}: {name[:40]}… is longer than {GROUP_NAME_MAX} characters")
        # Once each whatever the case: the app holds "Care" and "care" as one name.
        names.setdefault(name.lower(), name)
    return list(names.values())


def _strings(value, what: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise SeedError(f"{what} must be a list of text")
    return value


_NUMBER = (int, float)
# What the app and the scorer read from each term. The scorer turns a missing number into a
# null score rather than an error, and the evidence panel reads `uses`, so each is checked.
_TERM_FIELDS = {
    "id": str,
    "term": str,
    "tier": str,
    "weight": _NUMBER,
    "min": _NUMBER,
    "max": _NUMBER,
    "usedBy": int,
    "inHeadings": int,
}


def _term_ok(t) -> bool:
    return (
        isinstance(t, dict)
        and all(
            isinstance(t.get(k), kind) and not isinstance(t.get(k), bool) for k, kind in _TERM_FIELDS.items()
        )
        and isinstance(t.get("variants"), list)
        and all(isinstance(v, str) for v in t["variants"])
        and isinstance(t.get("uses"), list)
        and all(isinstance(u, _NUMBER) for u in t["uses"])
    )


def _terms_ok(data: dict) -> bool:
    terms, off = data.get("terms"), data.get("off", [])
    return (
        isinstance(terms, list)
        and all(_term_ok(t) for t in terms)
        and isinstance(off, list)
        and all(_term_ok(t) and isinstance(t.get("at"), int) for t in off)
        and all(isinstance(data.get(k), list) for k in ("checks", "competitors", "questions"))
    )


def _when(done: dict, keyword: str) -> datetime:
    at = done.get("at")
    if at is None:
        return timezone.now()
    try:
        parsed = parse_datetime(at) if isinstance(at, str) else None
    except ValueError:
        parsed = None
    if parsed is None:
        raise SeedError(f"{keyword}: done.at is not a date and time")
    return parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed, UTC)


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
    terms_off: list[str]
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
    done_at: datetime | None


def _entry(raw) -> _Entry:
    if not isinstance(raw, dict):
        raise SeedError("each brief must be an object")
    keyword = _text(raw, "keyword", 120).strip()
    if not keyword:
        raise SeedError("a brief has no keyword")
    data = raw.get("data")
    if not isinstance(data, dict) or not _terms_ok(data):
        raise SeedError(f"{keyword}: the brief has no built data, or its terms are not readable")
    country = _text(raw, "country", 2)
    if len(country) != 2:
        raise SeedError(f"{keyword}: country must be a two-letter code")
    target = raw.get("target", 80)
    if not isinstance(target, int) or isinstance(target, bool) or not 0 <= target <= 100:
        raise SeedError(f"{keyword}: target must be a whole number from 0 to 100")
    writer = raw.get("writer_brief") or {}
    if not isinstance(writer, dict):
        raise SeedError(f"{keyword}: writer_brief must be an object")
    draft = raw.get("draft") or {}
    if not isinstance(draft, dict):
        raise SeedError(f"{keyword}: draft must be an object")
    revision = draft.get("revision", 0)
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        raise SeedError(f"{keyword}: the draft's revision must be a whole number")
    done = draft.get("done", raw.get("done"))
    if done is not None and not isinstance(done, dict):
        raise SeedError(f"{keyword}: done must be an object")
    folder = raw.get("folder")
    if folder is not None and not isinstance(folder, str):
        raise SeedError(f"{keyword}: folder must be a name")
    ticked = draft.get("facts_ticked") or []
    writer_revision = writer.get("revision", 0)
    if not isinstance(writer_revision, int) or isinstance(writer_revision, bool) or writer_revision < 0:
        raise SeedError(f"{keyword}: the writer's brief revision must be a whole number")
    return _Entry(
        keyword=keyword,
        title=_text(raw, "title", 120),
        country=country.upper(),
        language=_text(raw, "language", 8, "en") or "en",
        device=_text(raw, "device", 8, "desktop") or "desktop",
        also=_strings(raw.get("also"), f"{keyword}: also"),
        target=target,
        data=data,
        terms_added=_strings(raw.get("terms_added"), f"{keyword}: terms_added"),
        # The terms set aside are kept by name on the brief too, so a rebuild leaves them out.
        terms_off=[t["term"] for t in data.get("off", [])],
        writer_brief=_doc(writer.get("doc"), f"{keyword}: the writer's brief"),
        writer_brief_revision=writer_revision,
        folder=_names([folder], f"{keyword}: folder")[0] if folder and folder.strip() else None,
        tags=_names(raw.get("tags"), f"{keyword}: tags"),
        doc=_doc(draft.get("doc"), f"{keyword}: the draft"),
        seo_title=_text(draft, "seo_title", SEO_TITLE_MAX),
        description=_text(draft, "description", DESCRIPTION_MAX),
        revision=revision,
        # Kept only where they name a fact this brief has, as a save would keep them.
        facts_ticked=facts.ticked_of(data, _strings(ticked, f"{keyword}: facts_ticked")),
        done=done,
        done_at=_when(done, keyword) if done is not None else None,
    )


def read(seed) -> list[_Entry]:
    """Every brief in the seed, checked before anything is written."""
    if not isinstance(seed, dict) or not isinstance(seed.get("briefs"), list):
        raise SeedError("The file has no list of briefs")
    return [_entry(raw) for raw in seed["briefs"]]


def _group(model, workspace: Workspace, name: str):
    """The folder or tag with this name, made if the workspace has none, and held so a
    delete of it waits for the load. Names match as the database's unique rule matches them.

    Held before any brief is touched: a folder or tag delete holds the group, then its
    briefs, so the load takes them in the same order.
    """
    found = (
        model.objects.in_workspace(workspace)
        .annotate(lowered=Lower("name"))
        .filter(lowered=Lower(Value(name)))
        .select_for_update(no_key=True)
        .first()
    )
    return found or model.objects.create(workspace=workspace, name=name)


def _score(entry: _Entry) -> dict | None:
    """The draft's score from the scorer. Every brief is put to the scorer, written or not,
    so a brief it cannot read stops the load instead of being saved as ready."""
    try:
        scored = scorer.score_doc(entry.data, entry.doc, entry.seo_title, entry.description)
    except scorer.ScorerError as error:
        raise SeedError(f"{entry.keyword}: the scorer cannot read this brief ({error})") from error
    if not isinstance(scored.get("score"), int):
        raise SeedError(f"{entry.keyword}: the scorer cannot score this brief")
    # Nobody wrote in it: it stays unscored and "Not started", as in the app.
    return scored if entry.revision > 0 else None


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


def _add(workspace: Workspace, entry: _Entry, scored: dict | None, groups: dict) -> Brief:
    folder = groups[Folder, entry.folder] if entry.folder else None
    # Two names may be the same tag to the database: link each tag once.
    tags = list({t.id: t for t in (groups[Tag, name] for name in entry.tags)}.values())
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
        terms_off=entry.terms_off,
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
    if entry.done is not None:
        draft.done_at = entry.done_at
        # Edited since done in the seed stays so: done at the revision before this one.
        edited = entry.done.get("edited_since") is True and entry.revision > 0
        draft.done_revision = entry.revision - 1 if edited else entry.revision
        by = entry.done.get("by")
        draft.done_by_name = by[:254] if isinstance(by, str) else ""
    draft.save()
    return brief


def _held(model, workspace: Workspace, **match) -> list[UUID]:
    rows = model.objects.in_workspace(workspace).select_for_update().filter(**match).order_by("id")
    return list(rows.values_list("id", flat=True))


def _clear(workspace: Workspace) -> int:
    """Delete every brief in the workspace, inside the load's transaction.

    Decision 0040 never lets a transaction go back to a table it has passed, so each table is
    locked for every brief at once, in decision 0038's order and in id order, before anything
    is deleted: briefs, share links, brief tags, drafts, uploads. A draft save or rebuild
    either finishes first or waits and finds its brief gone.
    """
    # Imported here: the API module pulls in the whole app, which a plain seed read does not need.
    from .api import held_elsewhere

    # Named by id, so every later statement names the same rows. A brief added after this
    # read is not cleared: it was not there when the load began.
    found = list(Brief.objects.in_workspace(workspace).values_list("id", flat=True))
    ids = _held(Brief, workspace, id__in=found)
    if not ids:
        return 0
    for brief_id in ids:
        # The cascade follows a foreign key into any workspace (only a bad import makes one).
        if held_elsewhere(workspace, brief_id):
            raise SeedError(f"Another workspace still uses this brief ({brief_id}). Nothing was deleted.")
    _held(ShareLink, workspace, brief_id__in=ids)
    # The tag links go in one statement as soon as they are held, as the app's delete does.
    tagged = _held(BriefTag, workspace, brief_id__in=ids)
    gone = BriefTag.objects.in_workspace(workspace).filter(id__in=tagged)
    gone._raw_delete(gone.db)
    _held(Draft, workspace, brief_id__in=ids)
    _held(Upload, workspace, brief_id__in=ids)
    Brief.objects.in_workspace(workspace).filter(id__in=ids).delete()
    return len(ids)


def load(workspace: Workspace, seed, *, clear_first: bool = False) -> Loaded:
    """Add the seed's briefs to the workspace, all or none. A brief it already has is
    skipped, so loading twice adds nothing the second time. `clear_first` deletes the
    workspace's briefs first, in the same transaction: a load that fails deletes nothing."""
    entries = read(seed)
    # Scored before the transaction: the scorer is a separate process and holds no lock.
    scores = [_score(entry) for entry in entries]
    result = Loaded()
    with transaction.atomic():
        # The workspace first (decision 0040, rule 1): a delete running now must not meet
        # these rows' commit-time locks after it holds the workspace.
        if not hold_workspace(workspace.id):
            raise Workspace.DoesNotExist
        # One load into a workspace at a time, so two never both find a brief missing and add
        # it twice, nor make the same new tags in different orders.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"load_seed {workspace.id}"])
        # Every folder and tag the briefs go into, held before any brief is locked below.
        wanted = sorted(
            {(Folder, e.folder) for e in entries if e.folder} | {(Tag, n) for e in entries for n in e.tags},
            key=lambda pair: (pair[0].__name__, pair[1]),
        )
        groups = {(model, name): _group(model, workspace, name) for model, name in wanted}
        if clear_first:
            result.cleared = _clear(workspace)
        # Oldest first, so the briefs list (newest first) shows them in the seed's order.
        for entry, scored in reversed(list(zip(entries, scores, strict=True))):
            if _exists(workspace, entry):
                result.skipped.append(entry.keyword)
                continue
            added = _add(workspace, entry, scored, groups)
            result.added.append((added, scored["score"] if scored else None))
    return result
