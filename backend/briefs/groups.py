"""Folders and tags: how people group briefs by client, site or campaign (docs/decisions/0046).

A brief sits in at most one folder and can carry several tags. Both belong to one
workspace, and a brief only ever points at its own workspace's. Deleting a folder or a
tag never deletes a brief.

Locks follow docs/decisions/0038: workspace -> job -> folder -> tag -> brief -> share
links -> brief tags -> draft. A change that points a brief at a folder or tag holds that
folder or tag FOR KEY SHARE before it locks the brief, so a folder or tag being deleted
either finishes first (and the change is refused) or waits for the change to commit.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.db.models import Count
from django.db.models.functions import Lower
from django.http import HttpRequest
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from sites.api import refs as site_refs
from workspaces.delete import Mixed, check_constraints

from .models import GROUP_NAME_MAX, Brief, BriefTag, Folder, Tag

router = Router(auth=django_auth)

NOUN = {Folder: "folder", Tag: "tag"}


class GroupOut(Schema):
    id: UUID
    name: str


class SiteRef(GroupOut):
    # The site's host name, such as example.com, for the preview of a search result.
    host: str = ""


class GroupRow(GroupOut):
    # How many of the workspace's briefs are in the folder or carry the tag.
    briefs: int


class GroupIn(Schema):
    name: str = Field(min_length=1, max_length=GROUP_NAME_MAX)


def _workspace(request: HttpRequest, action: Action = Action.CHANGE) -> Workspace:
    """The request's workspace, if the person's role there allows `action` (decision 0051).
    The lists count every brief, so a guest, who sees only their own, doesn't get them."""
    return allowed(request, action).workspace


def _still(request: HttpRequest, workspace: Workspace) -> None:
    """Ask again inside the write's transaction, before any tenant row, with the person's
    membership held (see `access.held_can`)."""
    if not access.held_can(request.user.pk, Action.CHANGE, workspace):
        raise HttpError(403, refusal(Action.CHANGE))


def _name(raw: str) -> str:
    name = " ".join(raw.split())
    if not name:
        raise HttpError(400, "Enter a name")
    return name


def hold(model: type[Folder] | type[Tag], workspace_id, ids: Iterable[UUID]) -> set[UUID]:
    """Hold these folders or tags FOR KEY SHARE until the transaction ends, and return
    the ones that are this workspace's and still exist. Holders do not wait for each
    other; a rename waits for nobody; a delete waits for them, or they find it gone."""
    wanted = sorted({UUID(str(i)) for i in ids})
    if not wanted:
        return set()
    table = model._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT "{table}"."id" FROM "{table}" WHERE "{table}"."workspace_id" = %s '
            f'AND "{table}"."id" = ANY(%s) ORDER BY "{table}"."id" FOR KEY SHARE',
            [workspace_id, wanted],
        )
        return {UUID(str(row[0])) for row in cursor.fetchall()}


def hold_all(workspace_id, folder: UUID | None, tags: Iterable[UUID] | None) -> None:
    """Hold the folder and tags a brief is about to point at, or refuse (400)."""
    if folder is not None and not hold(Folder, workspace_id, [folder]):
        raise HttpError(400, "That folder no longer exists. Reload and try again.")
    if tags is not None:
        wanted = set(tags)
        if hold(Tag, workspace_id, wanted) != wanted:
            raise HttpError(400, "That tag no longer exists. Reload and try again.")


def set_tags(brief: Brief, tags: Iterable[UUID]) -> None:
    """Give the brief exactly these tags. The caller holds the tags and the brief."""
    wanted = list(dict.fromkeys(tags))
    rows = BriefTag.objects.in_workspace(brief.workspace_id)
    current = list(rows.select_for_update().filter(brief=brief).order_by("id").values_list("id", "tag_id"))
    drop = [link for link, tag in current if tag not in wanted]
    if drop:
        rows.filter(id__in=drop).delete()
    have = {tag for _, tag in current}
    new = [BriefTag(workspace_id=brief.workspace_id, brief=brief, tag_id=t) for t in wanted if t not in have]
    try:
        with transaction.atomic():
            BriefTag.objects.bulk_create(new)
    except IntegrityError as e:
        # Another workspace already holds this brief and tag together (only a bad import
        # makes that): refuse, and the whole change rolls back.
        raise HttpError(409, "Another workspace still uses this brief. Nothing was changed.") from e


def snapshot(brief: Brief) -> tuple[UUID | None, list[UUID], UUID | None]:
    """The brief's folder, tag ids and site as they are now, read in one statement so the
    three agree. Only this workspace's links are read."""
    with connection.cursor() as cursor:
        cursor.execute(
            'SELECT "b"."folder_id", COALESCE(array_agg("t"."tag_id" ORDER BY "t"."tag_id") '
            'FILTER (WHERE "t"."tag_id" IS NOT NULL), \'{}\'), "b"."site_id" '
            'FROM "briefs_brief" "b" LEFT JOIN "briefs_brieftag" "t" '
            'ON "t"."brief_id" = "b"."id" AND "t"."workspace_id" = "b"."workspace_id" '
            'WHERE "b"."workspace_id" = %s AND "b"."id" = %s GROUP BY "b"."folder_id", "b"."site_id"',
            [brief.workspace_id, brief.id],
        )
        row = cursor.fetchone()
    if row is None:
        return None, [], None
    return row[0], [UUID(str(t)) for t in row[1]], row[2]


def attach(briefs: list[Brief], workspace_id) -> None:
    """Read the folder, tags and site of a page of briefs in three queries, for `grouping`."""
    folder_ids = {b.folder_id for b in briefs if b.folder_id}
    folders = {
        row["id"]: row
        for row in Folder.objects.in_workspace(workspace_id).filter(id__in=folder_ids).values("id", "name")
    }
    tags: dict[UUID, list[dict]] = {b.id: [] for b in briefs}
    links = (
        BriefTag.objects.in_workspace(workspace_id)
        .filter(brief_id__in=list(tags), tag__workspace_id=workspace_id)
        .order_by(Lower("tag__name"), "tag_id")
        .values("brief_id", "tag_id", "tag__name")
    )
    for link in links:
        tags[link["brief_id"]].append({"id": link["tag_id"], "name": link["tag__name"]})
    sites = site_refs(workspace_id, (b.site_id for b in briefs))
    for brief in briefs:
        brief.__dict__["_grouping"] = {
            "folder": folders.get(brief.folder_id),
            "tags": tags[brief.id],
            "site": sites.get(brief.site_id),
        }


def grouping(brief: Brief) -> dict:
    """The brief's folder, tags and site, as `{"folder": {...} | None, "tags": [...],
    "site": {...} | None}`.

    Only the brief's own workspace's: a row that points elsewhere is never shown."""
    if "_grouping" not in brief.__dict__:
        attach([brief], brief.workspace_id)
    return brief.__dict__["_grouping"]


def _counts(model, workspace_id) -> dict[UUID, int]:
    if model is Folder:
        rows = Brief.objects.in_workspace(workspace_id).exclude(folder=None).values_list("folder_id")
    else:
        rows = (
            BriefTag.objects.in_workspace(workspace_id)
            .filter(brief__workspace_id=workspace_id, tag__workspace_id=workspace_id)
            .values_list("tag_id")
        )
    return dict(rows.order_by().annotate(n=Count("id")))


def listing(model, workspace_id) -> list[dict]:
    counts = _counts(model, workspace_id)
    rows = model.objects.in_workspace(workspace_id).order_by(Lower("name"), "id").values("id", "name")
    return [{**row, "briefs": counts.get(row["id"], 0)} for row in rows]


def _create(request: HttpRequest, model, payload: GroupIn) -> dict:
    workspace = _workspace(request)
    name = _name(payload.name)
    with transaction.atomic():
        # The new row points at the workspace, so the workspace is held first (decision 0040).
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        _still(request, workspace)
        try:
            with transaction.atomic():
                row = model.objects.create(workspace=workspace, name=name)
        except IntegrityError as e:
            raise HttpError(409, f"There is already a {NOUN[model]} called {name}") from e
    return {"id": row.id, "name": row.name, "briefs": 0}


def _rename(request: HttpRequest, model, row_id: UUID, payload: GroupIn) -> dict:
    workspace = _workspace(request)
    name = _name(payload.name)
    with transaction.atomic():
        _still(request, workspace)
        # One rename of a workspace's folders (or tags) at a time. Two renames that swap names
        # would otherwise each wait in the unique index for the name the other still holds.
        with connection.cursor() as cursor:
            key = f"rename {model._meta.db_table} {workspace.id}"
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [key])
        # NO KEY UPDATE: a rename never waits for, or holds up, briefs being moved in.
        row = model.objects.in_workspace(workspace).select_for_update(no_key=True).filter(id=row_id).first()
        if row is None:
            raise HttpError(404, f"That {NOUN[model]} no longer exists")
        row.name = name
        try:
            with transaction.atomic():
                row.save(update_fields=["name"])
        except IntegrityError as e:
            raise HttpError(409, f"There is already a {NOUN[model]} called {name}") from e
    counts = _counts(model, workspace.id)
    return {"id": row.id, "name": row.name, "briefs": counts.get(row.id, 0)}


def _delete(request: HttpRequest, model, row_id: UUID) -> None:
    """Delete the folder or tag and keep every brief. Its briefs leave the folder, or
    lose the tag, in the same transaction."""
    workspace = _workspace(request)
    with transaction.atomic():
        _still(request, workspace)
        row = model.objects.in_workspace(workspace).select_for_update().filter(id=row_id).first()
        if row is None:
            raise HttpError(404, f"That {NOUN[model]} no longer exists")
        if model is Folder:
            briefs = Brief.objects.in_workspace(workspace)
            held = list(
                briefs.select_for_update().filter(folder=row).order_by("id").values_list("id", flat=True)
            )
            # `updated` stays: moving a brief out of a folder is not an edit to it.
            briefs.filter(id__in=held).update(folder=None)
        else:
            links = BriefTag.objects.in_workspace(workspace)
            held = list(links.select_for_update().filter(tag=row).order_by("id").values_list("id", flat=True))
            gone = links.filter(id__in=held)
            gone._raw_delete(gone.db)
        # Not through Django's cascade, which would follow the foreign key into any workspace.
        gone = model._base_manager.filter(workspace=workspace, id=row.id)
        gone._raw_delete(gone.db)
        # A row of another workspace still pointing at it (only a bad import makes one) would
        # fail the foreign key at commit. Check now and refuse, so nothing is deleted.
        try:
            check_constraints()
        except Mixed as e:
            message = f"Another workspace still uses this {NOUN[model]}. Nothing was deleted."
            raise HttpError(409, message) from e


@router.get("/folders", response=list[GroupRow])
def list_folders(request: HttpRequest):
    return listing(Folder, _workspace(request, Action.SEE_ALL).id)


@router.post("/folders", response={201: GroupRow})
def create_folder(request: HttpRequest, payload: GroupIn):
    return Status(201, _create(request, Folder, payload))


@router.patch("/folders/{folder_id}", response=GroupRow)
def rename_folder(request: HttpRequest, folder_id: UUID, payload: GroupIn):
    return _rename(request, Folder, folder_id, payload)


@router.delete("/folders/{folder_id}", response={204: None})
def delete_folder(request: HttpRequest, folder_id: UUID):
    _delete(request, Folder, folder_id)
    return Status(204, None)


@router.get("/tags", response=list[GroupRow])
def list_tags(request: HttpRequest):
    return listing(Tag, _workspace(request, Action.SEE_ALL).id)


@router.post("/tags", response={201: GroupRow})
def create_tag(request: HttpRequest, payload: GroupIn):
    return Status(201, _create(request, Tag, payload))


@router.patch("/tags/{tag_id}", response=GroupRow)
def rename_tag(request: HttpRequest, tag_id: UUID, payload: GroupIn):
    return _rename(request, Tag, tag_id, payload)


@router.delete("/tags/{tag_id}", response={204: None})
def delete_tag(request: HttpRequest, tag_id: UUID):
    _delete(request, Tag, tag_id)
    return Status(204, None)
