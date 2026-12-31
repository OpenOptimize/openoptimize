"""How each person arranged a site's Overview. Its figures come from the screens they lead to
(docs/decisions/0116 and 0226)."""

from __future__ import annotations

from typing import Annotated

from django.db import transaction
from django.http import HttpRequest
from ninja import Field, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import StringConstraints, field_validator

from accounts.access import Action
from accounts.api import allowed
from accounts.models import hold_workspace
from googledata.sites_api import GONE

from .models import OverviewLayout

router = Router(auth=django_auth)
# Far more than there are, so a new box needs no change here.
MOST = 40


class BoxSchema(Schema):
    name: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z-]{0,39}$")]
    shown: bool


class LayoutSchema(Schema):
    # Empty when this person hasn't chosen, or went back to how it was.
    boxes: list[BoxSchema] = Field(max_length=MOST)

    @field_validator("boxes")
    @classmethod
    def once_each(cls, boxes: list[BoxSchema]) -> list[BoxSchema]:
        if len({box.name for box in boxes}) != len(boxes):
            raise ValueError("Each box can be there once.")
        return boxes


@router.get("/overview-layout", response=LayoutSchema)
def layout(request: HttpRequest):
    workspace = allowed(request, Action.SEE_ALL).workspace
    own = OverviewLayout.objects.in_workspace(workspace).filter(user_id=request.user.pk).first()
    return {"boxes": own.boxes if own else []}


@router.put("/overview-layout", response=LayoutSchema)
def arrange(request: HttpRequest, payload: LayoutSchema):
    """Nobody else's screen changes."""
    workspace = allowed(request, Action.SEE_ALL).workspace
    boxes = payload.dict()["boxes"]
    own = OverviewLayout.objects.in_workspace(workspace)
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            raise HttpError(404, GONE)
        if boxes:
            own.update_or_create(
                user_id=request.user.pk, workspace_id=workspace.id, defaults={"boxes": boxes}
            )
        else:
            own.filter(user_id=request.user.pk).delete()
    return {"boxes": boxes}
