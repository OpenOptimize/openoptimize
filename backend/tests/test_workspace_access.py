"""Access per workspace, with owner, admin, member, viewer and guest roles (decision 0051).

The setting: one organisation with two workspaces, A and B, and a second organisation
with its own workspace. One login (a guest) belongs to both organisations.
"""

from __future__ import annotations

import ast
from datetime import timedelta
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.utils import timezone

from accounts import access
from accounts.models import (
    BriefAssignment,
    Invite,
    Membership,
    Organisation,
    ResetLink,
    User,
    Workspace,
    WorkspaceAccess,
    new_link_token,
)
from briefs import jobs, sample
from briefs.models import Brief, Draft, Job, ShareLink
from publicapi.models import ApiToken, Webhook, WebhookDelivery
from workspaces.removed import purge_suspended

from .helpers import DOC, OWNER, send
from .test_publicapi import bearer, sent  # noqa: F401 - a fixture
from .test_security import BODIES, NOBODY, PRIVATE, fill

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "a long enough passphrase"
BACKEND = Path(__file__).resolve().parents[1]


def _login(email: str) -> Client:
    client = Client(enforce_csrf_checks=True)
    response = send(client, "post", "/api/login", {"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.content
    return client


def _person(email: str, organisation: Organisation, role: str = "member", **access_rows) -> User:
    """A login in this organisation. `access_rows` maps a workspace to a role there."""
    user = User.objects.filter(email=email).first() or User.objects.create_user(email, PASSWORD, name=email)
    membership = Membership.objects.create(user=user, organisation=organisation, role=role)
    for workspace, workspace_role in access_rows.values():
        WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role=workspace_role)
    return user


def _brief(workspace: Workspace, keyword: str, by: User | None = None) -> Brief:
    brief = Brief.objects.create(workspace=workspace, keyword=keyword, country="AU", created_by=by)
    Draft.objects.create(workspace=workspace, brief=brief)
    return brief


def _assign(brief: Brief, user: User) -> None:
    membership = Membership.objects.get(user=user, organisation_id=brief.workspace.organisation_id)
    BriefAssignment.objects.create(workspace=brief.workspace, brief=brief, membership=membership)


@pytest.fixture
def place(client):
    """The organisation the first owner set up, a second workspace in it, someone in
    each role, and a second organisation that shares a guest with the first."""
    assert send(client, "post", "/api/setup", OWNER).status_code == 200
    a = Workspace.objects.get(name="My workspace")
    org = a.organisation
    b = Workspace.objects.create(organisation=org, name="Workspace B")
    other_org = Organisation.objects.create(name="Other organisation")
    elsewhere = Workspace.objects.create(organisation=other_org, name="Elsewhere")
    people = {
        "owner": User.objects.get(email="sam@example.com"),
        "admin": _person("ada@example.com", org, "admin"),
        "member": _person("mel@example.com", org, a=(a, "member")),
        "viewer": _person("vic@example.com", org, a=(a, "viewer")),
        "guest": _person("gus@example.com", org, a=(a, "guest")),
        "nobody": _person("nora@example.com", org),
        "other_owner": _person("olive@example.com", other_org, "owner"),
    }
    _person("gus@example.com", other_org, e=(elsewhere, "guest"))
    briefs = {
        "mine": _brief(a, "assigned to the guest"),
        "theirs": _brief(a, "not assigned"),
        "in_b": _brief(b, "in workspace b"),
        "elsewhere": _brief(elsewhere, "the other organisation's"),
    }
    _assign(briefs["mine"], people["guest"])
    _assign(briefs["elsewhere"], people["guest"])
    return {"a": a, "b": b, "elsewhere": elsewhere, "people": people, "briefs": briefs, "owner": client}


# --- roles ------------------------------------------------------------------


def test_each_role_is_what_its_rows_say(place):
    a, b = place["a"], place["b"]
    p = place["people"]
    assert [
        access.role_in(p[k].pk, a) for k in ("owner", "admin", "member", "viewer", "guest", "nobody")
    ] == [
        "owner",
        "admin",
        "member",
        "viewer",
        "guest",
        None,
    ]
    # Owners and admins reach every workspace of their organisation without a row.
    assert [access.role_in(p[k].pk, b) for k in ("owner", "admin", "member", "viewer", "guest")] == [
        "owner",
        "admin",
        None,
        None,
        None,
    ]
    assert access.role_in(p["owner"].pk, place["elsewhere"]) is None
    assert access.role_in(p["guest"].pk, place["elsewhere"]) == "guest"


def test_the_session_never_lands_in_a_workspace_without_access(place):
    mel = _login("mel@example.com")
    assert mel.get("/api/session").json()["workspace"]["name"] == "My workspace"
    assert send(mel, "post", "/api/session/workspace", {"workspace": str(place["b"].id)}).status_code == 404
    # A session that names B anyway (say, from before access to B ended) works in A instead.
    session = mel.session
    session[access.SESSION_KEY] = str(place["b"].id)
    session.save()
    assert mel.get("/api/session").json()["workspace"]["name"] == "My workspace"
    assert mel.get(f"/api/briefs/{place['briefs']['in_b'].id}").status_code == 404
    assert {b["keyword"] for b in mel.get("/api/briefs").json()["items"]} == {
        "assigned to the guest",
        "not assigned",
    }


def test_an_owner_switches_between_workspaces_of_their_organisation(place):
    owner = place["owner"]
    switched = send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    assert switched.json()["workspace"] == {"id": str(place["b"].id), "name": "Workspace B", "role": "owner"}
    assert [b["keyword"] for b in owner.get("/api/briefs").json()["items"]] == ["in workspace b"]
    assert (
        send(owner, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)}).status_code
        == 404
    )


def _ids(place) -> dict:
    """An id for each kind of path parameter, all in workspace A."""
    a, brief = place["a"], place["briefs"]["theirs"]
    link = ShareLink.objects.create(workspace=a, brief=brief, label="Writer")
    invite = Invite.objects.create(
        workspace=a,
        email="new@example.com",
        role="member",
        token_hash=new_link_token()[1],
        expires="2999-01-01T00:00:00Z",
    )
    token, _ = ApiToken.issue(a, "theirs", place["people"]["owner"])
    hook = Webhook.objects.create(
        workspace=a, url="https://receiver.example/", secret="test", created_by=place["people"]["owner"]
    )
    job = Job.objects.create(workspace=a, kind="import_page", payload={"brief_id": str(brief.id)})
    return {
        "brief_id": brief.id,
        "link_id": link.id,
        "user_id": place["people"]["member"].id,
        "invite_id": invite.id,
        "token_id": token.id,
        "hook_id": hook.id,
        "job_id": job.id,
        "upload_id": NOBODY,
        "export_id": NOBODY,
    }


def _unchanged(place, ids) -> None:
    brief = Brief.objects.get(id=ids["brief_id"])
    assert (brief.title, brief.status) == ("", "queued")
    assert ShareLink.objects.get(id=ids["link_id"]).revoked is None
    assert Invite.objects.get(id=ids["invite_id"]).revoked is None
    assert ApiToken.objects.get(id=ids["token_id"]).revoked is None
    assert Webhook.objects.get(id=ids["hook_id"]).revoked is None
    assert (
        Membership.objects.get(user=place["people"]["member"], organisation=place["a"].organisation).suspended
        is None
    )
    assert WorkspaceAccess.objects.get(membership__user=place["people"]["member"]).role == "member"
    assert Workspace.objects.filter(id=place["a"].id).exists()
    assert Brief.objects.filter(workspace=place["a"]).count() == 2
    assert (
        ShareLink.objects.count() == 1
        and not BriefAssignment.objects.filter(brief_id=ids["brief_id"]).exists()
    )


# Routes about the login itself, or about the install rather than a workspace, which
# anyone signed in may use whatever their role.
OWN_LOGIN = {
    ("GET", "/api/meta"),
    ("POST", "/api/logout"),
    ("PATCH", "/api/account"),
    ("POST", "/api/account/password"),
    ("GET", "/api/my-briefs"),
    ("POST", "/api/session/workspace"),
    ("POST", "/api/leave"),
}
# Valid bodies, so a refusal comes from the access check rather than from the schema.
SPLIT = {"score_split": {"coverage": 60, "usage": 15, "structure": 25}}
OWN_BODIES = {
    **BODIES,
    ("PATCH", "/api/briefs/{brief_id}"): {"title": "changed"},
    ("POST", "/api/briefs"): {"keyword": "a new keyword"},
    ("POST", "/api/invites"): {"email": "someone@example.com"},
    ("PUT", "/api/settings"): SPLIT,
}


def _body(place, method: str, path: str):
    if method == "POST" and path in ("/api/workspace/delete", "/api/workspace/exports"):
        return {"workspace": str(place["a"].id), "name": "My workspace"}
    return OWN_BODIES.get((method, path))


@pytest.mark.parametrize(("method", "path"), [r for r in PRIVATE if r not in OWN_LOGIN])
def test_a_login_in_the_organisation_without_access_to_a_workspace_reaches_nothing(place, method, path):
    """The test that fails if a route asks whether someone is in the organisation, instead
    of asking `access` about the workspace: Nora is in it, with no workspace."""
    ids = _ids(place)
    nora = _login("nora@example.com")
    response = send(nora, method.lower(), fill(path, **ids), _body(place, method, path))
    assert response.status_code in (403, 404), (response.status_code, response.content[:200])
    _unchanged(place, ids)


@pytest.mark.parametrize(("method", "path"), [r for r in PRIVATE if r[0] != "GET" and r not in OWN_LOGIN])
def test_a_viewer_changes_nothing_through_the_app(place, method, path):
    ids = _ids(place)
    vic = _login("vic@example.com")
    response = send(vic, method.lower(), fill(path, **ids), _body(place, method, path))
    assert response.status_code in (403, 404), (response.status_code, response.content[:200])
    _unchanged(place, ids)


def test_a_viewer_reads_every_brief_but_not_links_or_people(place):
    vic = _login("vic@example.com")
    briefs = place["briefs"]
    assert vic.get("/api/session").json()["workspace"]["role"] == "viewer"
    assert {b["keyword"] for b in vic.get("/api/briefs").json()["items"]} == {
        "assigned to the guest",
        "not assigned",
    }
    assert vic.get(f"/api/briefs/{briefs['theirs'].id}").status_code == 200
    assert vic.get(f"/api/briefs/{briefs['theirs'].id}/links").status_code == 403
    assert vic.get("/api/links").status_code == 403
    assert vic.get("/api/people").status_code == 403


def test_a_guest_sees_and_changes_only_the_briefs_given_to_them(place):
    gus = _login("gus@example.com")
    briefs = place["briefs"]
    listed = gus.get("/api/briefs").json()
    assert [b["keyword"] for b in listed["items"]] == ["assigned to the guest"]
    assert listed["stats"]["briefs"] == 1
    assert gus.get(f"/api/briefs/{briefs['theirs'].id}").status_code == 404
    draft = {"doc": DOC, "revision": 0}
    assert send(gus, "put", f"/api/briefs/{briefs['mine'].id}/draft", draft).status_code == 200
    assert send(gus, "put", f"/api/briefs/{briefs['theirs'].id}/draft", draft).status_code == 404
    assert send(gus, "put", f"/api/briefs/{briefs['mine'].id}/writer-brief", draft).status_code == 200
    # Writing is all: settings, share links and new briefs are for members.
    assert send(gus, "patch", f"/api/briefs/{briefs['mine'].id}", {"title": "x"}).status_code == 403
    assert gus.get(f"/api/briefs/{briefs['mine'].id}/links").status_code == 403
    assert send(gus, "post", "/api/briefs", {"keyword": "new"}).status_code == 403
    assert gus.get("/api/people").status_code == 403


def test_a_guest_lists_their_briefs_in_every_organisation_and_opens_each(place):
    gus = _login("gus@example.com")
    mine = gus.get("/api/my-briefs").json()
    assert {(b["keyword"], b["workspace"], b["organisation"]) for b in mine} == {
        ("assigned to the guest", "My workspace", "My workspace"),
        ("the other organisation's", "Elsewhere", "Other organisation"),
    }
    elsewhere = place["briefs"]["elsewhere"]
    assert gus.get(f"/api/briefs/{elsewhere.id}").status_code == 404
    send(gus, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)})
    assert gus.get(f"/api/briefs/{elsewhere.id}").status_code == 200
    assert gus.get(f"/api/briefs/{place['briefs']['mine'].id}").status_code == 404


def test_members_assign_and_unassign_guests(place):
    mel = _login("mel@example.com")
    gus = place["people"]["guest"]
    theirs = place["briefs"]["theirs"]
    listed = mel.get(f"/api/briefs/{theirs.id}/guests").json()
    assert listed == [{"id": str(gus.id), "name": gus.name, "email": gus.email, "assigned": False}]
    assert send(mel, "put", f"/api/briefs/{theirs.id}/guests/{gus.id}").json()[0]["assigned"] is True
    assert _login("gus@example.com").get(f"/api/briefs/{theirs.id}").status_code == 200
    # Only a guest can be assigned: a member already sees every brief.
    assert (
        send(mel, "put", f"/api/briefs/{theirs.id}/guests/{place['people']['viewer'].id}").status_code == 404
    )
    assert send(mel, "delete", f"/api/briefs/{theirs.id}/guests/{gus.id}").json()[0]["assigned"] is False
    assert _login("gus@example.com").get(f"/api/briefs/{theirs.id}").status_code == 404


def test_a_guest_images_are_their_briefs_only(place):
    from .test_uploads import PNG

    owner = place["owner"]
    theirs = place["briefs"]["theirs"]
    from django.core.files.uploadedfile import SimpleUploadedFile

    made = owner.post(
        f"/api/briefs/{theirs.id}/uploads",
        {"file": SimpleUploadedFile("a.png", PNG, content_type="image/png")},
        headers={"X-CSRFToken": owner.cookies["csrftoken"].value},
    )
    assert made.status_code == 201, made.content
    upload_id = made.json()["id"]
    assert owner.get(f"/api/uploads/{upload_id}").status_code == 200
    assert _login("vic@example.com").get(f"/api/uploads/{upload_id}").status_code == 200
    assert _login("gus@example.com").get(f"/api/uploads/{upload_id}").status_code == 404


# --- admins and owners ------------------------------------------------------


def test_an_admin_manages_people_but_not_owners(place):
    ada = _login("ada@example.com")
    sam = place["people"]["owner"]
    assert (
        send(ada, "post", "/api/invites", {"email": "new@example.com", "role": "viewer"}).status_code == 201
    )
    assert (
        send(ada, "post", "/api/invites", {"email": "boss@example.com", "role": "owner"}).status_code == 403
    )
    assert send(ada, "patch", f"/api/people/{sam.id}", {"role": "member"}).status_code == 403
    assert (
        send(ada, "patch", f"/api/people/{place['people']['member'].id}", {"role": "owner"}).status_code
        == 403
    )
    assert send(ada, "delete", f"/api/people/{sam.id}").status_code == 403
    assert send(ada, "post", f"/api/people/{sam.id}/reset-link").status_code == 403
    assert (
        send(
            ada, "post", "/api/workspace/delete", {"workspace": str(place["a"].id), "name": "My workspace"}
        ).status_code
        == 403
    )
    assert Membership.objects.get(user=sam).role == "owner"
    # Everything else an owner does, an admin does too.
    assert (
        send(ada, "patch", f"/api/people/{place['people']['member'].id}", {"role": "viewer"}).status_code
        == 200
    )
    assert send(ada, "post", f"/api/people/{place['people']['member'].id}/reset-link").status_code == 201
    assert send(ada, "post", "/api/workspace/exports", {"workspace": str(place["a"].id)}).status_code == 202
    assert (
        send(
            ada, "put", "/api/settings", {"score_split": {"coverage": 60, "usage": 15, "structure": 25}}
        ).status_code
        == 200
    )
    assert send(ada, "post", "/api/automation/tokens", {"name": "admin's"}).status_code == 201


def test_a_member_changes_briefs_but_not_people_or_settings(place):
    mel = _login("mel@example.com")
    assert mel.get("/api/people").status_code == 200
    assert send(mel, "post", "/api/invites", {"email": "new@example.com"}).status_code == 403
    assert (
        send(
            mel, "put", "/api/settings", {"score_split": {"coverage": 60, "usage": 15, "structure": 25}}
        ).status_code
        == 403
    )
    assert send(mel, "post", "/api/automation/tokens", {"name": "mine"}).status_code == 403
    assert (
        send(mel, "patch", f"/api/briefs/{place['briefs']['theirs'].id}", {"title": "Mine"}).status_code
        == 200
    )


def test_changing_someones_role_changes_what_they_can_do_at_once(place):
    owner = place["owner"]
    mel_id = place["people"]["member"].id
    mel = _login("mel@example.com")
    theirs = place["briefs"]["theirs"]
    assert send(owner, "patch", f"/api/people/{mel_id}", {"role": "viewer"}).json()["role"] == "viewer"
    assert send(mel, "patch", f"/api/briefs/{theirs.id}", {"title": "x"}).status_code == 403
    assert send(owner, "patch", f"/api/people/{mel_id}", {"role": "guest"}).status_code == 200
    assert mel.get(f"/api/briefs/{theirs.id}").status_code == 404
    assert send(owner, "patch", f"/api/people/{mel_id}", {"role": "admin"}).status_code == 200
    assert mel.get(f"/api/briefs/{place['briefs']['in_b'].id}").status_code == 404  # still working in A
    assert send(mel, "post", "/api/session/workspace", {"workspace": str(place["b"].id)}).status_code == 200


def test_the_people_list_shows_each_persons_role_in_this_workspace(place):
    people = place["owner"].get("/api/people").json()
    assert {p["email"]: p["role"] for p in people["members"]} == {
        "sam@example.com": "owner",
        "ada@example.com": "admin",
        "mel@example.com": "member",
        "vic@example.com": "viewer",
        "gus@example.com": "guest",
    }
    assert (people["can_manage"], people["can_own"], people["my_role"]) == (True, True, "owner")


# --- reset links ------------------------------------------------------------


def test_no_reset_link_for_a_login_that_also_belongs_to_another_organisation(place):
    owner = place["owner"]
    gus = place["people"]["guest"]
    refused = send(owner, "post", f"/api/people/{gus.id}/reset-link")
    assert refused.status_code == 409
    assert "reset_link command" in refused.json()["detail"]
    olive = _login("olive@example.com")
    send(olive, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)})
    assert send(olive, "post", f"/api/people/{gus.id}/reset-link").status_code == 409
    assert not ResetLink.objects.exists()
    # The server's command still can.
    call_command("reset_link", "gus@example.com", stdout=StringIO())
    assert ResetLink.objects.filter(user=gus, created_by=None).count() == 1


def test_a_reset_link_made_in_the_app_stops_working_if_the_login_joins_another_organisation(place):
    owner = place["owner"]
    mel = place["people"]["member"]
    token = send(owner, "post", f"/api/people/{mel.id}/reset-link").json()["token"]
    assert Client().get(f"/api/access/reset/{token}").status_code == 200
    _person(
        "mel@example.com",
        Organisation.objects.get(name="Other organisation"),
        e=(place["elsewhere"], "viewer"),
    )
    assert Client().get(f"/api/access/reset/{token}").status_code == 404


def test_making_a_reset_link_ends_only_this_organisations_links(place):
    gus = place["people"]["guest"]
    other = ResetLink.objects.create(
        workspace=place["elsewhere"],
        user=gus,
        token_hash=new_link_token()[1],
        expires=timezone.now() + timedelta(hours=1),
    )
    mel = place["people"]["member"]
    send(place["owner"], "post", f"/api/people/{mel.id}/reset-link")
    send(place["owner"], "post", f"/api/people/{mel.id}/reset-link")
    assert ResetLink.objects.filter(user=mel, used__isnull=True).count() == 1
    other.refresh_from_db()
    assert other.used is None


# --- removing, restoring, leaving -------------------------------------------


def test_a_sole_owner_cannot_leave_or_be_removed_while_others_remain(place):
    owner = place["owner"]
    sam = place["people"]["owner"]
    assert send(owner, "post", "/api/leave").status_code == 409
    assert send(owner, "delete", f"/api/people/{sam.id}").status_code == 409
    ada = _login("ada@example.com")
    assert send(ada, "delete", f"/api/people/{sam.id}").status_code == 403
    assert Membership.objects.get(user=sam).suspended is None
    # With a second owner, either can go.
    assert (
        send(owner, "patch", f"/api/people/{place['people']['admin'].id}", {"role": "owner"}).status_code
        == 200
    )
    assert send(owner, "post", "/api/leave").status_code == 204
    assert owner.get("/api/session").json()["user"] is None


def test_removing_someone_suspends_them_and_restoring_brings_them_back(place):
    owner = place["owner"]
    mel = place["people"]["member"]
    session = _login("mel@example.com")
    assert send(owner, "delete", f"/api/people/{mel.id}").status_code == 204
    assert session.get("/api/briefs").status_code == 401
    people = owner.get("/api/people").json()
    assert "mel@example.com" not in {p["email"] for p in people["members"]}
    assert [p["email"] for p in people["removed"]] == ["mel@example.com"]
    mel.refresh_from_db()
    assert not mel.is_active
    # Their name stays on their work.
    assert Membership.objects.get(user=mel).suspended is not None
    restored = send(owner, "post", f"/api/people/{mel.id}/restore")
    assert restored.json()["role"] == "member"
    # The same password, but none of the old sessions.
    assert session.get("/api/briefs").status_code == 401
    assert _login("mel@example.com").get("/api/briefs").status_code == 200


def test_removing_someone_turns_off_what_they_made(place):
    owner = place["owner"]
    ada = place["people"]["admin"]
    token, secret = ApiToken.issue(place["a"], "ada's", ada)
    hook = Webhook.objects.create(
        workspace=place["a"], url="https://receiver.example/", secret="x", created_by=ada
    )
    assert send(owner, "delete", f"/api/people/{ada.id}").status_code == 204
    token.refresh_from_db()
    hook.refresh_from_db()
    assert token.revoked is not None and hook.revoked is not None
    assert Client().get("/api/v1/me", headers=bearer(secret)).status_code == 401


def test_an_admin_cannot_restore_an_owner(place):
    owner = place["owner"]
    ada = place["people"]["admin"]
    send(owner, "patch", f"/api/people/{ada.id}", {"role": "owner"})
    send(owner, "delete", f"/api/people/{ada.id}")
    send(owner, "patch", f"/api/people/{place['people']['member'].id}", {"role": "admin"})
    mel = _login("mel@example.com")
    assert send(mel, "post", f"/api/people/{ada.id}/restore").status_code == 403


def test_someone_removed_in_one_organisation_keeps_the_other(place):
    owner = place["owner"]
    gus = place["people"]["guest"]
    session = _login("gus@example.com")
    assert send(owner, "delete", f"/api/people/{gus.id}").status_code == 204
    gus.refresh_from_db()
    assert gus.is_active
    assert session.get("/api/session").json()["workspace"]["name"] == "Elsewhere"
    assert session.get(f"/api/briefs/{place['briefs']['mine'].id}").status_code == 404


def test_after_ninety_days_a_removal_is_final(place):
    owner = place["owner"]
    mel, vic = place["people"]["member"], place["people"]["viewer"]
    # Vic wrote a brief, so her login stays to keep her name on it.
    _brief(place["a"], "vic's", by=vic)
    for person in (mel, vic):
        send(owner, "delete", f"/api/people/{person.id}")
    Membership.objects.filter(user__in=[mel, vic]).update(suspended=timezone.now() - timedelta(days=91))
    assert send(owner, "post", f"/api/people/{mel.id}/restore").status_code == 404
    assert purge_suspended() == 2
    assert not Membership.objects.filter(user__in=[mel, vic]).exists()
    assert not WorkspaceAccess.objects.filter(membership__user__in=[mel, vic]).exists()
    assert not User.objects.filter(id=mel.id).exists()
    assert User.objects.get(id=vic.id).is_active is False
    assert purge_suspended() == 0


# --- invites ----------------------------------------------------------------


def test_an_invite_to_an_existing_login_asks_them_to_sign_in(place):
    olive = _login("olive@example.com")
    send(olive, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)})
    token = send(olive, "post", "/api/invites", {"email": "mel@example.com", "role": "viewer"}).json()[
        "token"
    ]
    preview = Client().get(f"/api/access/invite/{token}").json()
    assert (preview["has_login"], preview["signed_in"], preview["role"]) == (True, False, "viewer")
    stranger = Client(enforce_csrf_checks=True)
    refused = send(
        stranger, "post", f"/api/access/invite/{token}", {"name": "Not Mel", "password": "a new passphrase!"}
    )
    assert refused.status_code == 409
    assert User.objects.get(email="mel@example.com").check_password(PASSWORD)
    mel = _login("mel@example.com")
    accepted = send(mel, "post", f"/api/access/invite/{token}", {})
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["workspace"] == {
        "id": str(place["elsewhere"].id),
        "name": "Elsewhere",
        "role": "viewer",
    }
    # Still a member of the first organisation, and the password is untouched.
    assert access.role_in(place["people"]["member"].pk, place["a"]) == "member"
    assert User.objects.get(email="mel@example.com").check_password(PASSWORD)


def test_an_invite_gives_a_workspace_role(place):
    owner = place["owner"]
    for role in ("viewer", "guest", "admin"):
        token = send(owner, "post", "/api/invites", {"email": f"{role}@new.example", "role": role}).json()[
            "token"
        ]
        client = Client(enforce_csrf_checks=True)
        joined = send(
            client, "post", f"/api/access/invite/{token}", {"name": role, "password": "a new passphrase!"}
        )
        assert joined.json()["workspace"]["role"] == role


def test_someone_already_here_cannot_be_invited_again(place):
    owner = place["owner"]
    assert send(owner, "post", "/api/invites", {"email": "vic@example.com"}).status_code == 409
    # In the organisation but not this workspace: an invite gives them this one.
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    token = send(owner, "post", "/api/invites", {"email": "vic@example.com", "role": "member"}).json()[
        "token"
    ]
    vic = _login("vic@example.com")
    assert send(vic, "post", f"/api/access/invite/{token}", {}).json()["workspace"]["role"] == "member"
    assert access.role_in(place["people"]["viewer"].pk, place["a"]) == "viewer"


# --- tokens, webhooks and jobs ----------------------------------------------


def test_a_token_acts_as_its_maker_can_now(place):
    ada = place["people"]["admin"]
    _, secret = ApiToken.issue(place["a"], "ada's", ada)
    headers = bearer(secret)
    api = Client()
    owner = place["owner"]
    send(owner, "patch", f"/api/people/{ada.id}", {"role": "viewer"})
    assert api.get("/api/v1/briefs", headers=headers).json()["total"] == 2
    made = api.post("/api/v1/briefs", {"keyword": "new"}, content_type="application/json", headers=headers)
    assert made.status_code == 403
    send(owner, "patch", f"/api/people/{ada.id}", {"role": "guest"})
    assert api.get("/api/v1/briefs", headers=headers).json()["total"] == 0
    assert api.get(f"/api/v1/briefs/{place['briefs']['theirs'].id}", headers=headers).status_code == 404
    # Removing their access to the workspace ends the token (#212).
    WorkspaceAccess.objects.filter(membership__user=ada).delete()
    assert api.get("/api/v1/me", headers=headers).status_code == 401


def test_a_webhook_stops_when_its_maker_can_no_longer_see_every_brief(place, sent):  # noqa: F811
    ada = place["people"]["admin"]
    Webhook.objects.create(
        workspace=place["a"],
        url="https://receiver.example/",
        secret="x",
        events=["brief.ready"],
        created_by=ada,
    )
    send(place["owner"], "patch", f"/api/people/{ada.id}", {"role": "guest"})
    from publicapi import webhooks

    brief, _ = sample.install(place["a"], ada)
    webhooks.queue_event(place["a"], "brief.ready", brief)
    call_command("runworker", "--once")
    assert list(WebhookDelivery.objects.values_list("status", flat=True)) == ["failed"]
    assert sent == []


def test_a_build_queued_by_someone_since_made_a_viewer_fails(place):
    mel = _login("mel@example.com")
    made = send(mel, "post", "/api/briefs", {"keyword": "sourdough starter"})
    assert made.status_code == 201
    send(place["owner"], "patch", f"/api/people/{place['people']['member'].id}", {"role": "viewer"})
    job = Job.objects.get(payload__brief_id=made.json()["id"])
    assert jobs.run_next()
    job.refresh_from_db()
    assert (job.status, job.error) == ("failed", jobs.NO_ACCESS)


# --- the upgrade ------------------------------------------------------------

BEFORE = [("accounts", "0006_user_session_epoch")]


def _migrate(to=None) -> None:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(to or executor.loader.graph.leaf_nodes())


def test_an_upgraded_install_keeps_everyones_access_exactly_as_before():
    _migrate(BEFORE)
    try:
        with connection.cursor() as cursor:
            org, ws = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
            cursor.execute(
                "INSERT INTO accounts_organisation (id, name, created) VALUES (%s, 'Org', now())", [org]
            )
            cursor.execute(
                "INSERT INTO accounts_workspace (id, organisation_id, name, created, score_coverage,"
                " score_usage, score_structure) VALUES (%s, %s, 'Ws', now(), 65, 10, 25)",
                [ws, org],
            )
            people = {}
            for email, role in (
                ("o1@x.example", "owner"),
                ("o2@x.example", "owner"),
                ("m@x.example", "member"),
            ):
                user = User.objects.create_user(email, PASSWORD)
                people[email] = user
                cursor.execute(
                    "INSERT INTO accounts_membership (user_id, organisation_id, role, created)"
                    " VALUES (%s, %s, %s, now())",
                    [user.id, org, role],
                )
            gone = User.objects.create_user("gone@x.example", PASSWORD)
            User.objects.filter(id=gone.id).update(is_active=False)
    finally:
        _migrate()
    workspace = Workspace.objects.get(id=ws)
    assert {email: access.role_in(u.pk, workspace) for email, u in people.items()} == {
        "o1@x.example": "owner",
        "o2@x.example": "owner",
        "m@x.example": "member",
    }
    assert access.role_in(gone.pk, workspace) is None
    assert WorkspaceAccess.objects.count() == 1


def test_going_back_is_refused_once_someone_holds_a_role_11_does_not_have(place):
    with pytest.raises(RuntimeError, match="more access"):
        _migrate(BEFORE)
    _migrate()


# --- one place for access ---------------------------------------------------

# Modules that change memberships themselves, and why each may read them.
MAY_READ_MEMBERSHIPS = {
    "accounts/access.py": "the access function itself",
    "accounts/api.py": "invites, roles, removal and leaving change memberships, under lock",
    "accounts/models.py": "defines them",
    "accounts/setup.py": "makes the first owner",
    "workspaces/delete.py": "deletes them with the workspace",
    "workspaces/removed.py": "deletes them 90 days after a removal",
    "workspaces/archive.py": "writes people.json",
    "publicapi/tokens.py": "revokes a removed person's tokens",
    "publicapi/webhooks.py": "turns off a removed person's webhooks",
    "publicapi/apps.py": "connects those two",
}
NAMES = {"Membership", "WorkspaceAccess", "BriefAssignment", "memberships", "workspace_for"}


def test_only_the_access_function_decides_who_may_do_what():
    """A route, job, export or webhook that read memberships itself could let in someone
    who is in the organisation but not the workspace. Only these modules may."""
    offenders = []
    for path in sorted(BACKEND.glob("*/**/*.py")):
        relative = path.relative_to(BACKEND).as_posix()
        if (
            relative.startswith(("tests/", ".venv/"))
            or "/migrations/" in relative
            or relative in MAY_READ_MEMBERSHIPS
        ):
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            name = (
                node.id
                if isinstance(node, ast.Name)
                else node.attr
                if isinstance(node, ast.Attribute)
                else None
            )
            if name in NAMES:
                offenders.append(f"{relative}:{node.lineno} {name}")
            if isinstance(node, ast.alias) and node.name in NAMES:
                offenders.append(f"{relative}:{node.lineno} imports {node.name}")
    assert offenders == []
