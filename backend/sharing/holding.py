"""What every change here does first (decision 0040)."""

from __future__ import annotations

from django.http import HttpRequest
from ninja.errors import HttpError

from accounts import access
from accounts.access import Action
from accounts.api import refusal
from accounts.models import Workspace, hold_workspace


def held(request: HttpRequest, workspace: Workspace) -> None:
    """The workspace first, as every write, then whether they still may."""
    if not hold_workspace(workspace.id):
        raise HttpError(404, "Workspace not found")
    if not access.held_can(request.user.pk, Action.MANAGE, workspace):
        raise HttpError(403, refusal(Action.MANAGE))
