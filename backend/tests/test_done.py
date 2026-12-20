"""Marking a draft done (docs/decisions/0052): who may, what it shows, and that it never
touches the score, in the app, through share links and through the public API."""

import json

import pytest
from django.core.management import call_command
from django.test import Client
from ninja.errors import HttpError

from accounts.models import User, Workspace
from briefs import api as briefs_api
from briefs import done as briefs_done
from briefs import sample
from briefs.models import Brief, Draft
from publicapi.models import ApiToken, Webhook

from .helpers import DOC, OWNER, send
from .test_publicapi import bearer, make_workspace, sent  # noqa: F401
from .test_workspace_export_delete import _export

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def ready(owner):
    """The signed-in owner's workspace and its ready sample brief."""
    workspace = Workspace.objects.get()
    user = User.objects.get(email=OWNER["email"].lower())
    brief, _ = sample.install(workspace, user)
    return {"client": owner, "workspace": workspace, "user": user, "brief": brief}


def _mark(client: Client, brief: Brief, done: bool = True):
    return send(client, "put", f"/api/briefs/{brief.id}/done", {"done": done})


def _link(client: Client, brief: Brief, can_edit: bool = True, label: str = "") -> str:
    res = send(client, "post", f"/api/briefs/{brief.id}/links", {"can_edit": can_edit, "label": label})
    assert res.status_code == 201, res.content
    return res.json()["token"]


def _shared_mark(token: str, done: bool = True):
    return Client().put(f"/api/shared/{token}/done", data={"done": done}, content_type="application/json")


def _row(client: Client, brief: Brief, **params) -> dict | None:
    page = client.get("/api/briefs", params).json()
    return next((r for r in page["items"] if r["id"] == str(brief.id)), None)


# --- marking and undoing ------------------------------------------------------------


def test_marking_done_shows_who_and_when_and_undo_clears_it(ready):
    client, brief = ready["client"], ready["brief"]
    marked = _mark(client, brief)
    assert marked.status_code == 200, marked.content
    done = marked.json()["done"]
    assert done["by"] == OWNER["name"] and done["at"] and done["edited_since"] is False

    opened = client.get(f"/api/briefs/{brief.id}").json()
    assert opened["draft"]["done"]["by"] == OWNER["name"]

    undone = _mark(client, brief, done=False)
    assert undone.status_code == 200 and undone.json()["done"] is None
    assert client.get(f"/api/briefs/{brief.id}").json()["draft"]["done"] is None
    assert Draft.objects.get(brief=brief).done_by_name == ""


def test_marking_done_twice_keeps_the_first_time(ready):
    client, brief = ready["client"], ready["brief"]
    first = _mark(client, brief).json()["done"]
    again = _mark(client, brief).json()["done"]
    assert again["at"] == first["at"]


def test_done_changes_neither_the_score_nor_the_last_edit(ready):
    client, brief = ready["client"], ready["brief"]
    before = Draft.objects.get(brief=brief)
    _mark(client, brief)
    after = Draft.objects.get(brief=brief)
    assert (after.score, after.words, after.revision, after.updated) == (
        before.score,
        before.words,
        before.revision,
        before.updated,
    )


def test_a_brief_that_is_not_ready_cannot_be_marked_done(ready):
    client, brief = ready["client"], ready["brief"]
    Brief.objects.filter(id=brief.id).update(status=Brief.Status.BUILDING)
    res = _mark(client, brief)
    assert res.status_code == 409
    assert Draft.objects.get(brief=brief).done_at is None


def test_editing_after_done_keeps_it_done_but_says_edited_since(ready):
    client, brief = ready["client"], ready["brief"]
    _mark(client, brief)
    revision = Draft.objects.get(brief=brief).revision
    saved = send(client, "put", f"/api/briefs/{brief.id}/draft", {"doc": DOC, "revision": revision})
    assert saved.status_code == 200, saved.content

    done = client.get(f"/api/briefs/{brief.id}").json()["draft"]["done"]
    assert done is not None and done["edited_since"] is True
    assert _row(client, brief)["done"]["edited_since"] is True

    # Marking it again starts it from the edited draft.
    assert _mark(client, brief).json()["done"]["edited_since"] is False


def test_someone_outside_the_workspace_cannot_mark_it(ready):
    other, _ = make_workspace("bravo@example.com")
    stranger = Client(enforce_csrf_checks=True)
    res = send(
        stranger, "post", "/api/login", {"email": "bravo@example.com", "password": "a long enough passphrase"}
    )
    assert res.status_code == 200
    assert _mark(stranger, ready["brief"]).status_code == 404
    assert Draft.objects.get(brief=ready["brief"]).done_at is None


def test_the_edit_check_lives_in_one_function(ready, monkeypatch):
    monkeypatch.setattr("briefs.api.can_edit_draft", lambda user_id, workspace: False)
    res = _mark(ready["client"], ready["brief"])
    assert res.status_code == 403
    assert Draft.objects.get(brief=ready["brief"]).done_at is None


# --- the briefs list ----------------------------------------------------------------


def test_the_done_tab_lists_done_briefs_which_stay_under_all(ready):
    client, brief = ready["client"], ready["brief"]
    page = client.get("/api/briefs").json()
    assert page["counts"]["done"] == 0
    assert _row(client, brief, state="done") is None

    _mark(client, brief)
    page = client.get("/api/briefs").json()
    assert page["counts"]["done"] == 1 and page["counts"]["all"] == 1
    assert _row(client, brief)["done"]["by"] == OWNER["name"]
    assert _row(client, brief, state="done") is not None
    assert _row(client, brief, state="ready") is not None

    _mark(client, brief, done=False)
    assert _row(client, brief, state="done") is None
    assert client.get("/api/briefs").json()["counts"]["done"] == 0


# --- share links ----------------------------------------------------------------------


def test_a_link_that_can_edit_marks_and_undoes(ready):
    client, brief = ready["client"], ready["brief"]
    token = _link(client, brief, label="Jo the writer")
    marked = _shared_mark(token)
    assert marked.status_code == 200, marked.content
    assert marked.json()["done"]["by"] == "Share link: Jo the writer"
    assert Client().get(f"/api/shared/{token}").json()["draft"]["done"]["by"] == "Share link: Jo the writer"
    assert client.get(f"/api/briefs/{brief.id}").json()["draft"]["done"]["by"] == "Share link: Jo the writer"

    assert _shared_mark(token, done=False).json()["done"] is None
    assert Draft.objects.get(brief=brief).done_at is None


def test_a_view_only_link_sees_done_but_cannot_change_it(ready):
    client, brief = ready["client"], ready["brief"]
    token = _link(client, brief, can_edit=False)
    _mark(client, brief)

    assert Client().get(f"/api/shared/{token}").json()["draft"]["done"]["by"] == OWNER["name"]
    assert _shared_mark(token, done=False).status_code == 403
    assert Draft.objects.get(brief=brief).done_at is not None


def test_a_link_never_sees_a_team_members_email(ready):
    client, brief = ready["client"], ready["brief"]
    User.objects.filter(id=ready["user"].id).update(name="")
    token = _link(client, brief, can_edit=False)
    _mark(client, brief)
    shown = Client().get(f"/api/shared/{token}").json()["draft"]["done"]["by"]
    assert shown == "Someone on the team"
    assert client.get(f"/api/briefs/{brief.id}").json()["draft"]["done"]["by"] == OWNER["email"].lower()


def test_a_revoked_link_cannot_mark_it(ready):
    client, brief = ready["client"], ready["brief"]
    token = _link(client, brief)
    link_id = client.get(f"/api/briefs/{brief.id}/links").json()[0]["id"]
    send(client, "delete", f"/api/links/{link_id}")
    assert _shared_mark(token).status_code == 404
    assert Draft.objects.get(brief=brief).done_at is None


# --- public API, webhooks and export ------------------------------------------------


def _put_done(c: Client, brief: Brief, secret: str, done: bool):
    url = f"/api/v1/briefs/{brief.id}/done"
    return c.put(url, data={"done": done}, content_type="application/json", headers=bearer(secret))


def test_the_public_api_reads_and_sets_done(ready):
    _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    brief = ready["brief"]
    c = Client()
    got = c.get(f"/api/v1/briefs/{brief.id}", headers=bearer(secret)).json()
    assert got["done"] is None

    put = c.put(
        f"/api/v1/briefs/{brief.id}/done",
        data={"done": True},
        content_type="application/json",
        headers=bearer(secret),
    )
    assert put.status_code == 200, put.content
    assert put.json()["done"]["by"] == OWNER["name"]
    listed = c.get("/api/v1/briefs", {"state": "done"}, headers=bearer(secret)).json()
    assert [b["id"] for b in listed["items"]] == [str(brief.id)]

    put = c.put(
        f"/api/v1/briefs/{brief.id}/done",
        data={"done": False},
        content_type="application/json",
        headers=bearer(secret),
    )
    assert put.json()["done"] is None
    assert c.get("/api/v1/briefs", {"state": "done"}, headers=bearer(secret)).json()["total"] == 0


def test_the_public_api_cannot_mark_another_workspaces_brief(ready):
    other, person = make_workspace("bravo@example.com")
    _, secret = ApiToken.issue(other, "bravo", person)
    res = Client().put(
        f"/api/v1/briefs/{ready['brief'].id}/done",
        data={"done": True},
        content_type="application/json",
        headers=bearer(secret),
    )
    assert res.status_code == 404
    assert Draft.objects.get(brief=ready["brief"]).done_at is None


def test_marking_done_sends_a_draft_done_webhook_once(ready, sent):  # noqa: F811
    Webhook.objects.create(
        workspace=ready["workspace"],
        url="https://a.example.com/hook",
        events=["draft.done"],
        secret="whsec_x",
        created_by=ready["user"],
    )
    _mark(ready["client"], ready["brief"])
    _mark(ready["client"], ready["brief"])  # already done: nothing new to say
    _mark(ready["client"], ready["brief"], done=False)
    call_command("runworker", "--once")
    call_command("runworker", "--once")

    assert len(sent) == 1
    body = json.loads(sent[0]["body"])
    assert body["event"] == "draft.done"
    assert body["brief"]["id"] == str(ready["brief"].id)
    assert body["brief"]["done"]["by"] == OWNER["name"]


def test_the_export_carries_the_done_state(ready):
    _mark(ready["client"], ready["brief"])
    files, _ = _export(ready["client"])
    drafts = json.loads(files["drafts.json"])
    (row,) = [d for d in drafts if d["brief"] == str(ready["brief"].id)]
    assert row["done_at"] and row["done_by_name"] == OWNER["name"]
    assert row["done_revision"] == Draft.objects.get(brief=ready["brief"]).revision


def test_who_reads_the_name_the_label_or_a_plain_fallback(ready):
    draft = Draft.objects.get(brief=ready["brief"])
    draft.done_at = draft.updated
    draft.done_revision = draft.revision
    assert briefs_done.who(draft) == "Someone on the team"
    draft.done_by_name = "Sam Owner"
    assert briefs_done.who(draft) == "Sam Owner"
    assert briefs_done.who(draft, shared=True) == "Sam Owner"
    # A name that is an email address is not shown to a share link.
    draft.done_by_name = "sam@example.com"
    assert briefs_done.who(draft) == "sam@example.com"
    assert briefs_done.who(draft, shared=True) == "Someone on the team"
    draft.done_by_name = ""
    draft.done_by_link_label = "kim@example.com"
    assert briefs_done.who(draft) == "Share link: kim@example.com"
    assert briefs_done.who(draft, shared=True) == "A share link"
    draft.done_by_link_label = "Kim"
    assert briefs_done.who(draft) == "Share link: Kim"
    draft.done_by_link_label = ""
    assert briefs_done.who(draft) == "A share link"


def test_a_draft_that_moved_on_is_not_marked_at_a_revision_the_writer_did_not_see(ready):
    client, brief = ready["client"], ready["brief"]
    seen = Draft.objects.get(brief=brief).revision
    assert (
        send(client, "put", f"/api/briefs/{brief.id}/draft", {"doc": DOC, "revision": seen}).status_code
        == 200
    )
    stale = send(client, "put", f"/api/briefs/{brief.id}/done", {"done": True, "revision": seen})
    assert stale.status_code == 409
    assert Draft.objects.get(brief=brief).done_at is None
    current = Draft.objects.get(brief=brief).revision
    assert (
        send(client, "put", f"/api/briefs/{brief.id}/done", {"done": True, "revision": current}).status_code
        == 200
    )
    # Undoing needs no revision, and a stale one does not stop it.
    assert (
        send(client, "put", f"/api/briefs/{brief.id}/done", {"done": False, "revision": seen}).status_code
        == 200
    )


def test_a_write_asks_again_once_the_brief_is_held(ready):
    brief = ready["brief"]
    with pytest.raises(HttpError) as refused:
        briefs_api._set_done(brief, True, person=ready["user"], allowed=lambda: False)
    assert refused.value.status_code == 403
    assert Draft.objects.get(brief=brief).done_at is None
