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

from accounts.api import _lock_members, _owner
from accounts.models import Membership, Workspace, workspace_for

from . import exports
from .delete import delete_workspace
from .models import WorkspaceExport

router = Router(auth=django_auth)

GONE = "This export has expired or is not yours. Make a new one."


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
    # The name an owner types to confirm a delete.
    workspace: str
    exports: list[ExportOut]
    hours: int


class DeleteIn(Schema):
    name: str = Field(max_length=200)


@router.get("/workspace/exports", response=ExportsOut)
def list_exports(request: HttpRequest):
    """This owner's own exports. Another owner's archive is theirs alone."""
    workspace = _owner(request)
    exports.purge_expired(workspace)
    rows = WorkspaceExport.objects.in_workspace(workspace).filter(requested_by=request.user)
    return {"workspace": workspace.name, "exports": list(rows), "hours": settings.EXPORT_HOURS}


@router.post("/workspace/exports", response={202: ExportOut})
def start_export(request: HttpRequest):
    workspace = _owner(request)
    return Status(202, exports.start(workspace, request.user))


@router.get("/workspace/exports/{export_id}/download")
def download_export(request: HttpRequest, export_id: UUID):
    workspace = _owner(request)
    export = exports.downloadable(workspace, request.user, export_id)
    if export is None:
        raise HttpError(404, GONE)
    response = StreamingHttpResponse(exports.stream(export), content_type="application/zip")
    response["Content-Length"] = str(export.size)
    response["Content-Disposition"] = f'attachment; filename="{export.file_name}"'
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.post("/workspace/delete", response={204: None})
def delete(request: HttpRequest, payload: DeleteIn):
    """Delete the workspace for good. The owner types its name to confirm."""
    workspace = workspace_for(request.user)
    if workspace is None:
        raise HttpError(403, "This account has no workspace")
    with transaction.atomic():
        members = _lock_members(workspace)
        mine = next((m for m in members if m.user_id == request.user.id), None)
        if mine is None or mine.role != Membership.Role.OWNER:
            raise HttpError(403, "Only an owner can do that")
        workspace = Workspace.objects.select_for_update().get(id=workspace.id)
        if payload.name.strip() != workspace.name.strip():
            raise HttpError(400, "Type the workspace's name exactly as it is shown to delete it.")
        delete_workspace(workspace)
    logout(request)
    return Status(204, None)
