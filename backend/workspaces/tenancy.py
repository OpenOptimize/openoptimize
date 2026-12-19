"""Which models hold a workspace's data. Export and delete both start from this list."""

from __future__ import annotations

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import models

from accounts.models import Organisation, Workspace


def tenant_models() -> list[type[models.Model]]:
    """Every model whose rows belong to a workspace or to the organisation that holds it."""
    found = []
    for model in apps.get_models():
        if model in (Organisation, Workspace):
            found.append(model)
            continue
        if any(
            field.is_relation and field.related_model in (Organisation, Workspace)
            for field in model._meta.concrete_fields
        ):
            found.append(model)
    return found


def workspace_field(model: type[models.Model]) -> str | None:
    """The name of the model's foreign key to a workspace, if it has one."""
    for field in model._meta.concrete_fields:
        if field.is_relation and field.related_model is Workspace:
            return field.name
    return None


def user_fields(model: type[models.Model]) -> list[str]:
    """The column names of the model's foreign keys to an account."""
    user = get_user_model()
    return [f.attname for f in model._meta.concrete_fields if f.is_relation and f.related_model is user]
