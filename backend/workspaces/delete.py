"""Permanently delete a workspace. See docs/decisions/0040.

Everything that belongs to the workspace goes: briefs, drafts, uploads, share links,
invites, reset links, access tokens, webhooks and their log, queued jobs and exports.
Shared cache files under `.cache/` are not workspace data and stay.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session

from accounts.models import Membership, Organisation, Workspace
from briefs.models import Brief, Draft, Job, ShareLink, Upload
from publicapi.models import ApiToken, Webhook, WebhookDelivery

from .models import ExportPart, WorkspaceExport
from .tenancy import tenant_models, user_fields, workspace_field

# Children before parents, so no delete has to load the rows of a large table to
# cascade from it. Any model not named here is still swept up after these.
ORDER = (
    WebhookDelivery,
    Webhook,
    ApiToken,
    Job,
    ExportPart,
    WorkspaceExport,
    ShareLink,
    Upload,
    Draft,
    Brief,
)


def people_touched(workspace: Workspace) -> set[UUID]:
    """Everyone the workspace's rows name: its members, and the authors of its rows."""
    found = set(
        Membership.objects.filter(organisation_id=workspace.organisation_id).values_list("user_id", flat=True)
    )
    for model in tenant_models():
        field = workspace_field(model)
        if field is None:
            continue
        for column in user_fields(model):
            found.update(
                model.objects.filter(**{field: workspace})
                .exclude(**{column: None})
                .values_list(column, flat=True)
                .distinct()
            )
    return found


def sign_out(user_ids: Iterable[UUID]) -> int:
    """End every session these people have, on any browser."""
    if settings.SESSION_ENGINE != "django.contrib.sessions.backends.db":
        return 0  # Other engines are not used; a deleted account's session ends with it anyway.
    wanted = {str(u) for u in user_ids}
    ended = [
        s.session_key for s in Session.objects.iterator() if s.get_decoded().get("_auth_user_id") in wanted
    ]
    Session.objects.filter(session_key__in=ended).delete()
    return len(ended)


def delete_workspace(workspace: Workspace) -> None:
    """Delete the workspace and everything in it. Call inside a transaction that holds
    the organisation's memberships, so nobody is added or removed meanwhile."""
    organisation_id = workspace.organisation_id
    people = people_touched(workspace)

    for model in ORDER:
        model.objects.filter(workspace=workspace).only("id").delete()
    for model in tenant_models():
        field = workspace_field(model)
        if field is not None:
            model.objects.filter(**{field: workspace}).delete()
    Workspace.objects.filter(id=workspace.id).delete()

    # Memberships belong to the organisation. Each holds one workspace in this release,
    # so with its last workspace gone, the organisation and its memberships go too.
    if not Workspace.objects.filter(organisation_id=organisation_id).exists():
        Membership.objects.filter(organisation_id=organisation_id).delete()
        Organisation.objects.filter(id=organisation_id).delete()

    sign_out(people)
    # An account goes only when it is left in no workspace at all.
    get_user_model().objects.filter(id__in=people, memberships__isnull=True).delete()
