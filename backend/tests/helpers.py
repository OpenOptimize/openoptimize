import json

from django.test import Client

OWNER = {"name": "Sam", "email": "Sam@Example.com", "password": "a long enough passphrase"}
DOC = {
    "type": "doc",
    "content": [
        {
            "type": "heading",
            "attrs": {"level": 1},
            "content": [{"type": "text", "text": "Sourdough starter"}],
        },
        {
            "type": "paragraph",
            "content": [{"type": "text", "text": "Feed the sourdough starter with flour."}],
        },
    ],
}


def send(client: Client, method: str, path: str, body: dict | None = None):
    client.get("/api/session")
    return getattr(client, method)(
        path,
        data=json.dumps(body) if body is not None else None,
        content_type="application/json",
        headers={"X-CSRFToken": client.cookies["csrftoken"].value},
    )


def member_of(user, organisation=None, role: str = "member", organisation_id=None):
    """A membership as 1.1 made it: an owner, or a member of every workspace of the
    organisation (decision 0051 gives members a row per workspace)."""
    from accounts.models import Membership, Workspace, WorkspaceAccess

    organisation_id = organisation_id or organisation.pk
    membership = Membership.objects.create(user=user, organisation_id=organisation_id, role=role)
    if role == "member":
        for workspace in Workspace.objects.filter(organisation_id=organisation_id).order_by("id"):
            WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role="member")
    return membership


def remove(user_id, organisation_id) -> None:
    """Remove a person from an organisation as the app does: the membership is suspended
    (decision 0051), with the locks taken in the order of decision 0040."""
    from django.db import transaction
    from django.utils import timezone

    from accounts import api
    from accounts.models import Membership, User, Workspace

    with transaction.atomic():
        api._lock_members(Workspace.objects.filter(organisation_id=organisation_id).order_by("id").first())
        membership = Membership.objects.get(user_id=user_id, organisation_id=organisation_id)
        user = User.objects.select_for_update().get(id=user_id)
        api.suspend(membership, user, timezone.now())
