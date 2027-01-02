"""Export and delete a workspace. Owners only. See docs/decisions/0040."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.contrib.auth import logout
from django.db import transaction
from django.http import HttpRequest, StreamingHttpResponse
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.api import _lock_members, allowed, refusal

from . import exports
from .delete import Mixed, delete_workspace, lock
from .models import WorkspaceExport

router = Router(auth=django_auth)

GONE = "This export has expired or is not yours. Make a new one."
STALE = "This page is out of date. Reload it and check which workspace you are deleting."
STALE_EXPORT = "This page is out of date. Reload it and check which workspace you are exporting."
MIXED = (
    "Some of this workspace's data is tied to another workspace, so nothing was deleted. "
    "Contact the person who runs this server."
)


class ExportOut(Schema):
    id: UUID
    status: str
    error: str
    file_name: str
    size: int
    created: datetime
    finished: datetime | None
    expires: datetime | None


class ExportsOut(Schema):
    # The name an owner types to confirm a delete, and the id the confirmation carries.
    workspace: str
    workspace_id: UUID
    exports: list[ExportOut]
    hours: int


class ExportIn(Schema):
    # The workspace the page was loaded for. A page left open after signing in to
    # another workspace must not export that one.
    workspace: UUID


class DeleteIn(Schema):
    # The workspace the owner was looking at. A tab left open from before signing in
    # to another workspace must not delete that one, even if the names match.
    workspace: UUID
    name: str = Field(max_length=200)


@router.get("/workspace/exports", response=ExportsOut)
def list_exports(request: HttpRequest):
    """This person's own exports. Another owner's or admin's archive is theirs alone."""
    workspace = allowed(request, Action.MANAGE).workspace
    exports.purge_expired(workspace)
    rows = WorkspaceExport.objects.in_workspace(workspace).filter(requested_by=request.user)
    return {
        "workspace": workspace.name,
        "workspace_id": workspace.id,
        "exports": list(rows),
        "hours": settings.EXPORT_HOURS,
    }


@router.post("/workspace/exports", response={202: ExportOut})
def start_export(request: HttpRequest, payload: ExportIn):
    workspace = allowed(request, Action.MANAGE).workspace
    if payload.workspace != workspace.id:
        raise HttpError(409, STALE_EXPORT)
    try:
        export = exports.start(workspace, request.user)
    except exports.NotOwner as e:
        raise HttpError(403, refusal(Action.MANAGE)) from e
    if export is None:
        raise HttpError(404, "This workspace has been deleted.")
    return Status(202, export)


@router.get("/workspace/exports/{export_id}/download")
def download_export(request: HttpRequest, export_id: UUID):
    workspace = allowed(request, Action.MANAGE).workspace
    found = exports.download(workspace, request.user, export_id)
    if found is None:
        raise HttpError(404, GONE)
    export, chunks = found
    response = StreamingHttpResponse(chunks, content_type="application/zip")
    response["Content-Length"] = str(export.size)
    response["Content-Disposition"] = f'attachment; filename="{export.file_name}"'
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.post("/workspace/delete", response={204: None})
def delete(request: HttpRequest, payload: DeleteIn):
    """Delete the workspace for good. The owner types its name to confirm."""
    workspace = allowed(request, Action.OWN).workspace
    if payload.workspace != workspace.id:
        raise HttpError(409, STALE)
    try:
        _delete(request, payload, workspace.id)
    except Mixed as e:
        raise HttpError(409, MIXED) from e
    # Signed out only with nowhere left to work; otherwise the app opens another workspace.
    if not access.workspaces_of(request.user.pk):
        logout(request)
    return Status(204, None)


def _delete(request: HttpRequest, payload: DeleteIn, workspace_id: UUID) -> None:
    with transaction.atomic():
        # The workspace first, then its members: the order every other lock on it takes.
        workspace = lock(workspace_id)
        if workspace is None:
            raise HttpError(409, STALE)
        members = _lock_members(workspace, siblings=False)
        mine = next((m for m in members if m.user_id == request.user.id), None)
        if not access.allows(access.role_of(mine, workspace), Action.OWN):
            raise HttpError(403, refusal(Action.OWN))
        if payload.name.strip() != workspace.name.strip():
            raise HttpError(400, "Type the workspace's name exactly as it is shown to delete it.")
        delete_workspace(workspace)
