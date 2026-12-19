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
