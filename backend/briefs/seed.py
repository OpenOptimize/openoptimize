"""Load a saved set of briefs into a workspace without building them again (decision 0056).

A seed file holds briefs as they were built, with their drafts. Loading one makes each
brief ready with its stored data: no job is queued, nothing is searched or fetched and
nothing is spent. Each draft is scored by the scorer, so its score matches this install.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts import access
from accounts.models import Workspace, hold_workspace
from engine import scorer
from engine.serp import LOCATIONS
from engine.targets import RANGES, problem_with, targets_of
from publishing import holds as publish_holds

from . import facts, uploads
from .models import (
    DESCRIPTION_MAX,
    GROUP_NAME_MAX,
    SEO_TITLE_MAX,
    Brief,
    BriefTag,
    Draft,
    DraftVersion,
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
    # Each brief left out, with why, in the seed's order.
    skipped: list[tuple[str, str]] = field(default_factory=list)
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
    problem = _doc_problem(value)
    if problem:
        raise SeedError(f"{what}: {problem}")
    return value


# What the draft and writer's brief editors hold (frontend/src/lib/draft-schema.ts: StarterKit,
# Highlight, the image and TableKit). The editor drops a document with anything else and opens
# empty, and the next save would replace the loaded text, so anything else is refused.
_NODES = {
    "doc", "paragraph", "text", "heading", "blockquote", "bulletList", "orderedList", "listItem",
    "codeBlock", "hardBreak", "horizontalRule", "image", "table", "tableRow", "tableHeader", "tableCell",
}  # fmt: skip
_MARKS = {"bold", "italic", "strike", "code", "link", "underline", "highlight"}


# An upload's address on any install, directly or through a share link.
_UPLOAD_PATH = re.compile(
    r"/api/(?:shared/[^/]+/)?uploads/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?:[/?#]|$)"
)


def _doc_problem(node) -> str | None:
    if not isinstance(node, dict) or node.get("type") not in _NODES:
        kind = node.get("type") if isinstance(node, dict) else node
        return f"the editor has no {kind!r} block"
    if node["type"] == "text" and not isinstance(node.get("text"), str):
        return "a piece of text has no text"
    marks = node.get("marks", [])
    if not isinstance(marks, list) or not all(isinstance(m, dict) and m.get("type") in _MARKS for m in marks):
        return "the editor has no such formatting"
    if node["type"] == "image":
        src = (node.get("attrs") or {}).get("src")
        # A seed carries no image files. An image uploaded to an install would point at an
        # upload this workspace does not have, or at one `--clear` is about to delete.
        if isinstance(src, str) and (uploads.used_in("", node) or _UPLOAD_PATH.search(src)):
            return "it shows an image uploaded to the app. A seed cannot carry them."
    content = node.get("content", [])
    if not isinstance(content, list):
        return "its content is not a list"
    for child in content:
        problem = _doc_problem(child)
        if problem:
            return problem
    return None


def _names(value, what: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(n, str) and n.strip() for n in value):
        raise SeedError(f"{what} must be a list of names")
    names = [n.strip() for n in value]
    for name in names:
        if len(name) > GROUP_NAME_MAX:
            raise SeedError(f"{what}: {name[:40]}… is longer than {GROUP_NAME_MAX} characters")
    # Names that differ only in case are matched later, by the database's own lower case.
    return list(dict.fromkeys(names))


def _strings(value, what: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise SeedError(f"{what} must be a list of text")
    return value


_NUMBER = (int, float)
_OPTIONAL = object()


def _is(value, kind) -> bool:
    """Whether the value has the kind the builder writes. True and False are not numbers."""
    if isinstance(value, bool):
        return kind is bool
    return isinstance(value, kind)


def _fits(value, shape) -> bool:
    """Whether a value fits a shape: a type or tuple of types, a dict of fields (a field
    shaped `(shape, _OPTIONAL)` may be left out), or a one-item list for a list of them."""
    if isinstance(shape, dict):
        return isinstance(value, dict) and all(
            (key not in value and isinstance(want, tuple) and want[-1] is _OPTIONAL)
            or _fits(value.get(key), want[0] if isinstance(want, tuple) and want[-1] is _OPTIONAL else want)
            for key, want in shape.items()
        )
    if isinstance(shape, list):
        return isinstance(value, list) and all(_fits(v, shape[0]) for v in value)
    return _is(value, shape)


# The parts of a built brief the scorer and the app read, as the builder writes them
# (packages/scorer/src/types.ts). The scorer turns some missing numbers into a null score
# rather than an error, and the app's panels read the evidence fields, so all are checked.
_TERM = {
    "id": str,
    "term": str,
    "variants": [str],
    "tier": str,
    "weight": _NUMBER,
    "min": _NUMBER,
    "max": _NUMBER,
    "uses": [_NUMBER],
    "usedBy": int,
    "inHeadings": int,
    "signals": {"prevalence": _NUMBER, "headings": _NUMBER, "specificity": _NUMBER, "relevance": _NUMBER},
    "tfidf": ({"tf": _NUMBER, "idf": _NUMBER, "share": _NUMBER}, _OPTIONAL),
}
_COMPETITOR = {
    "rank": int,
    "url": str,
    "domain": str,
    "title": str,
    "words": _NUMBER,
    "subheadings": _NUMBER,
    "excluded": (str, type(None)),
    "score": (int, type(None)),
    "description": (str, _OPTIONAL),
    "paragraphs": (_NUMBER, _OPTIONAL),
    "images": (_NUMBER, _OPTIONAL),
    "headings": ([{"level": int, "text": str}], _OPTIONAL),
    "keyword": (str, _OPTIONAL),
    "thin": (bool, _OPTIONAL),
    "added": (bool, _OPTIONAL),
    "reading": (
        {"sentences": _NUMBER, "average": _NUMBER, "long": _NUMBER, "grade": (_NUMBER, _OPTIONAL)},
        _OPTIONAL,
    ),
}
_SPAN = {"min": _NUMBER, "max": _NUMBER}
_BRIEF = {
    "schema": int,
    "builder": str,
    "fetchedAt": str,
    "locale": {"country": str, "language": str, "device": str},
    "keyword": str,
    "keywordTokens": [str],
    "weights": {"coverage": _NUMBER, "usage": _NUMBER, "structure": _NUMBER},
    "terms": [_TERM],
    "checks": [{"id": str, "kind": str}],
    "words": {"min": _NUMBER, "max": _NUMBER, "median": _NUMBER},
    "competitors": [_COMPETITOR],
    "questions": [str],
    "also": ([str], _OPTIONAL),
    "reading": ({"average": _SPAN, "long": _SPAN, "grade": (_SPAN, _OPTIONAL)}, _OPTIONAL),
}


def _terms_ok(data: dict) -> bool:
    if not _fits(data, _BRIEF):
        return False
    off = data.get("off", [])
    if not _fits(off, [{**_TERM, "at": int}]):
        return False
    # A term set aside goes back at its place in the full list, so places must be distinct
    # and inside it, or bringing one back fails.
    places = [t["at"] for t in off]
    size = len(data["terms"]) + len(off)
    return len(set(places)) == len(places) and all(0 <= at < size for at in places)


def _targets_ok(data: dict) -> bool:
    """Targets someone set (decision 0097): each must be one the app would take, with the ranking
    pages' own beside it to go back to."""
    if "goal" in data["words"] and not data["words"]["goal"]:
        return False
    changed = [c for c in data["checks"] if "original" in c]
    return all(
        RANGES.get(c["id"]) == c["kind"]
        and _fits(c, _SPAN)
        and (c["original"] is None or _fits(c["original"], {"min": _NUMBER, "max": (_NUMBER, _OPTIONAL)}))
        for c in changed
    ) and not problem_with(targets_of(data))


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
    facts_missing: list[str]
    facts_ignored: list[str]
    done: dict | None
    done_at: datetime | None


def _entry(raw) -> _Entry:
    if not isinstance(raw, dict):
        raise SeedError("each brief must be an object")
    keyword = _text(raw, "keyword", 120).strip()
    if not keyword:
        raise SeedError("a brief has no keyword")
    data = raw.get("data")
    if not isinstance(data, dict) or not _terms_ok(data) or not _targets_ok(data):
        raise SeedError(
            f"{keyword}: the brief has no built data, or it is not in the shape the builder writes"
        )
    country = _text(raw, "country", 2)
    if len(country) != 2:
        raise SeedError(f"{keyword}: country must be a two-letter code")
    target = raw.get("target", 80)
    if not isinstance(target, int) or isinstance(target, bool) or not 1 <= target <= 100:
        raise SeedError(f"{keyword}: target must be a whole number from 1 to 100")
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
    country = country.upper()
    language = (_text(raw, "language", 8, "en") or "en").lower()
    device = (_text(raw, "device", 8, "desktop") or "desktop").lower()
    # Imported here: the API module pulls in the whole app, which a plain seed read does not need.
    from .api import DEVICES, LANGUAGES

    if country not in LOCATIONS or language not in LANGUAGES or device not in DEVICES:
        raise SeedError(f"{keyword}: {country}, {language}, {device} is not a market the app offers")
    return _Entry(
        keyword=keyword,
        title=_text(raw, "title", 120),
        country=country,
        language=language,
        device=device,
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
        facts_missing=facts.ticked_of(
            data, _strings(draft.get("facts_missing") or [], f"{keyword}: facts_missing")
        ),
        facts_ignored=facts.ticked_of(
            data, _strings(draft.get("facts_ignored") or [], f"{keyword}: facts_ignored")
        ),
        done=done,
        done_at=_when(done, keyword) if done is not None else None,
    )


def read(seed) -> list[_Entry]:
    """Every brief in the seed, checked before anything is written."""
    if not isinstance(seed, dict) or not isinstance(seed.get("briefs"), list):
        raise SeedError("The file has no list of briefs")
    return [_entry(raw) for raw in seed["briefs"]]


def _lowered(names: list[str]) -> list[str]:
    """Each name as the database lower-cases it, which is how its unique rule compares names."""
    if not names:
        return []
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT LOWER(name) FROM unnest(%s::text[]) WITH ORDINALITY AS t(name, n) ORDER BY n", [names]
        )
        return [row[0] for row in cursor.fetchall()]


def _make(model, workspace: Workspace, name: str):
    """A new folder or tag. One made in the app meanwhile, with the same name, is used instead:
    a create there does not take the rename lock, so it can get in first."""
    try:
        with transaction.atomic():
            return model.objects.create(workspace=workspace, name=name)
    except IntegrityError:
        made = (
            model.objects.in_workspace(workspace)
            .annotate(lowered=Lower("name"))
            .filter(lowered=_lowered([name])[0])
            .select_for_update(no_key=True)
            .first()
        )
        if made is None:
            raise
        return made


def _groups(model, workspace: Workspace, names: list[str]) -> dict[str, object]:
    """The folders or tags with these names, by name, made where the workspace has none.

    Takes the lock a rename takes first, so a rename and a load never wait on each other in a
    circle, then holds the existing rows in id order before making any: a folder or tag delete
    holds the group, then its briefs, and the load takes them in that order too.
    """
    if not names:
        return {}
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", [f"rename {model._meta.db_table} {workspace.id}"]
        )
    lowered = dict(zip(names, _lowered(names), strict=True))
    held = (
        model.objects.in_workspace(workspace)
        .annotate(lowered=Lower("name"))
        .filter(lowered__in=sorted(set(lowered.values())))
        .select_for_update(no_key=True)
        .order_by("id")
    )
    by_lowered = {row.lowered: row for row in held}
    for name in names:
        if lowered[name] not in by_lowered:
            by_lowered[lowered[name]] = _make(model, workspace, name)
    return {name: by_lowered[lowered[name]] for name in names}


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
            # A queued or failed brief for the same keyword is not the seed's brief.
            status=Brief.Status.READY,
            keyword=entry.keyword,
            country=entry.country,
            language=entry.language,
            device=entry.device,
        )
        .exists()
    )


def _add(
    workspace: Workspace, entry: _Entry, scored: dict | None, folders: dict, tags_by_name: dict
) -> Brief:
    folder = folders[entry.folder] if entry.folder else None
    # Two names may be the same tag to the database: link each tag once.
    tags = list({t.id: t for t in (tags_by_name[name] for name in entry.tags)}.values())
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
        facts_missing=entry.facts_missing,
        facts_ignored=entry.facts_ignored,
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


def _clear(workspace: Workspace, only: list[UUID] | None = None) -> int:
    """Delete every brief in the workspace, or just those named in `only`, inside the caller's
    transaction.

    Decision 0040 never lets a transaction go back to a table it has passed, so each table is
    locked for every brief at once, in decision 0038's order and in id order, before anything
    is deleted: briefs, share links, brief tags, drafts, uploads, publications. A draft save or rebuild
    either finishes first or waits and finds its brief gone.
    """
    # Imported here: the API module pulls in the whole app, which a plain seed read does not need.
    from .api import held_elsewhere

    # Named by id, so every later statement names the same rows. A brief added after this
    # read is not cleared: it was not there when the load began.
    briefs = Brief.objects.in_workspace(workspace)
    if only is not None:
        briefs = briefs.filter(id__in=only)
    found = list(briefs.values_list("id", flat=True))
    ids = _held(Brief, workspace, id__in=found)
    if not ids:
        return 0
    # The cascade follows a foreign key into any workspace (only a bad import makes one).
    if held_elsewhere(workspace, ids):
        raise SeedError("Another workspace still uses one of these briefs. Nothing was deleted.")
    _held(ShareLink, workspace, brief_id__in=ids)
    # The tag links go in one statement as soon as they are held, as the app's delete does.
    tagged = _held(BriefTag, workspace, brief_id__in=ids)
    gone = BriefTag.objects.in_workspace(workspace).filter(id__in=tagged)
    gone._raw_delete(gone.db)
    _held(Draft, workspace, brief_id__in=ids)
    versions = _held(DraftVersion, workspace, brief_id__in=ids)
    gone = DraftVersion.objects.in_workspace(workspace).filter(id__in=versions)
    gone._raw_delete(gone.db)
    images = Upload.objects.in_workspace(workspace).filter(brief_id__in=ids)
    uploads = _held(Upload, workspace, id__in=list(images.values_list("id", flat=True)))
    publish_holds.hold_for_briefs(workspace, ids, uploads)
    access.hold_assignments(workspace, ids)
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
        # Decided before any lock below is taken: what goes in. A brief the workspace has
        # (unless it is being cleared) or one the seed has already named is left out.
        adding: list[tuple[_Entry, dict | None]] = []
        seen: set[tuple] = set()
        for entry, scored in zip(entries, scores, strict=True):
            key = (entry.keyword, entry.title, entry.country, entry.language, entry.device)
            if key in seen:
                result.skipped.append((entry.keyword, "the seed lists it more than once"))
                continue
            if not clear_first and _exists(workspace, entry):
                result.skipped.append((entry.keyword, "the workspace already has it"))
                continue
            seen.add(key)
            adding.append((entry, scored))
        # The folders and tags those briefs go into, and only those, before any brief.
        folders = _groups(Folder, workspace, list(dict.fromkeys(e.folder for e, _ in adding if e.folder)))
        tags = _groups(Tag, workspace, list(dict.fromkeys(n for e, _ in adding for n in e.tags)))
        if clear_first:
            result.cleared = _clear(workspace)
        # Oldest first, so the briefs list (newest first) shows them in the seed's order.
        for entry, scored in reversed(adding):
            added = _add(workspace, entry, scored, folders, tags)
            result.added.append((added, scored["score"] if scored else None))
        result.added.reverse()  # reported in the seed's order
    return result
