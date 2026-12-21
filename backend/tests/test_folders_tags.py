"""Folders and tags for briefs (docs/decisions/0046). Above all: one workspace never sees,
uses or attaches another's, in the app or through the public API."""

import json

import pytest
from django.test import Client

from accounts.models import User, Workspace
from briefs import sample
from briefs.models import Brief, BriefTag, Folder, Tag
from publicapi.models import ApiToken

from .helpers import OWNER, send, without_workspace_keys
from .test_publicapi import bearer, make_workspace
from .test_workspace_export_delete import _export, _sign_in

pytestmark = pytest.mark.django_db(transaction=True)


def _brief(workspace: Workspace, keyword: str, **extra) -> Brief:
    user = User.objects.filter(email=OWNER["email"].lower()).first()
    brief, _ = sample.install(workspace, user)
    Brief.objects.filter(id=brief.id).update(keyword=keyword, title="", **extra)
    return Brief.objects.get(id=brief.id)


@pytest.fixture
def mine(owner):
    """The signed-in owner's workspace, with three briefs."""
    workspace = Workspace.objects.get()
    briefs = {k: _brief(workspace, k) for k in ("sourdough starter", "rye bread", "spelt loaf")}
    return {"client": owner, "workspace": workspace, "briefs": briefs}


@pytest.fixture
def theirs():
    """Another workspace: a signed-in owner, a brief, a folder and a tag, and an access token."""
    workspace, user = make_workspace("bravo@example.com")
    brief, _ = sample.install(workspace, user)
    folder = Folder.objects.create(workspace=workspace, name="Bravo client")
    tag = Tag.objects.create(workspace=workspace, name="Bravo campaign")
    Brief.objects.filter(id=brief.id).update(folder=folder)
    BriefTag.objects.create(workspace=workspace, brief=brief, tag=tag)
    _, secret = ApiToken.issue(workspace, "bravo token", user)
    return {
        "client": _sign_in("bravo@example.com"),
        "workspace": workspace,
        "brief": brief,
        "folder": folder,
        "tag": tag,
        "secret": secret,
    }


def _make(client: Client, kind: str, name: str) -> dict:
    res = send(client, "post", f"/api/{kind}", {"name": name})
    assert res.status_code == 201, res.content
    return res.json()


def _list(client: Client, **params) -> dict:
    res = client.get("/api/briefs", params)
    assert res.status_code == 200, res.content
    return res.json()


def _keywords(page: dict) -> set[str]:
    return {row["keyword"] for row in page["items"]}


# --- making, renaming and deleting ----------------------------------------------


@pytest.mark.parametrize("kind", ["folders", "tags"])
def test_folders_and_tags_are_made_renamed_and_listed(mine, kind):
    client = mine["client"]
    made = _make(client, kind, "  Acme   Pty Ltd ")
    assert made["name"] == "Acme Pty Ltd" and made["briefs"] == 0
    _make(client, kind, "Bakery")

    # Names are unique in a workspace, whatever their case.
    assert send(client, "post", f"/api/{kind}", {"name": "acme pty ltd"}).status_code == 409
    assert send(client, "post", f"/api/{kind}", {"name": "   "}).status_code == 400
    assert send(client, "post", f"/api/{kind}", {"name": "x" * 61}).status_code == 422

    renamed = send(client, "patch", f"/api/{kind}/{made['id']}", {"name": "Acme"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Acme"
    # A change of case alone is fine; taking another's name is not.
    assert send(client, "patch", f"/api/{kind}/{made['id']}", {"name": "ACME"}).status_code == 200
    assert send(client, "patch", f"/api/{kind}/{made['id']}", {"name": "bakery"}).status_code == 409

    listed = client.get(f"/api/{kind}").json()
    assert [row["name"] for row in listed] == ["ACME", "Bakery"]


def test_a_brief_sits_in_one_folder_and_carries_several_tags(mine):
    client, brief = mine["client"], mine["briefs"]["sourdough starter"]
    acme, bakery = _make(client, "folders", "Acme"), _make(client, "folders", "Bakery")
    launch, evergreen = _make(client, "tags", "Launch"), _make(client, "tags", "Evergreen")
    before = Brief.objects.get(id=brief.id).updated

    res = send(
        client,
        "patch",
        f"/api/briefs/{brief.id}",
        {"folder": acme["id"], "tags": [launch["id"], evergreen["id"]]},
    )
    assert res.status_code == 200, res.content
    assert res.json()["folder"] == {"id": acme["id"], "name": "Acme"}
    assert [t["name"] for t in res.json()["tags"]] == ["Evergreen", "Launch"]
    # Filing is not an edit: the brief's "Last edited" stays.
    assert Brief.objects.get(id=brief.id).updated == before

    # Moving it puts it in the other folder, not both. Leaving `tags` out keeps them.
    res = send(client, "patch", f"/api/briefs/{brief.id}", {"folder": bakery["id"]})
    assert res.json()["folder"]["id"] == bakery["id"] and len(res.json()["tags"]) == 2
    # A rename leaves the folder and tags alone.
    res = send(client, "patch", f"/api/briefs/{brief.id}", {"title": "Starter guide"})
    assert res.json()["folder"]["id"] == bakery["id"] and len(res.json()["tags"]) == 2

    res = send(client, "patch", f"/api/briefs/{brief.id}", {"folder": None, "tags": [launch["id"]]})
    assert res.json()["folder"] is None and [t["name"] for t in res.json()["tags"]] == ["Launch"]

    counts = {row["name"]: row["briefs"] for row in client.get("/api/tags").json()}
    assert counts == {"Evergreen": 0, "Launch": 1}


def test_deleting_a_folder_or_tag_keeps_its_briefs(mine):
    client, briefs = mine["client"], mine["briefs"]
    acme, launch = _make(client, "folders", "Acme"), _make(client, "tags", "Launch")
    for brief in briefs.values():
        send(client, "patch", f"/api/briefs/{brief.id}", {"folder": acme["id"], "tags": [launch["id"]]})

    assert send(client, "delete", f"/api/folders/{acme['id']}").status_code == 204
    assert send(client, "delete", f"/api/tags/{launch['id']}").status_code == 204
    # Gone already: said so, like any other missing row.
    assert send(client, "delete", f"/api/tags/{launch['id']}").status_code == 404

    assert Brief.objects.filter(id__in=[b.id for b in briefs.values()], folder=None).count() == 3
    assert not BriefTag.objects.exists() and not Folder.objects.exists() and not Tag.objects.exists()
    page = _list(client)
    assert page["total"] == 3 and all(row["folder"] is None and row["tags"] == [] for row in page["items"])


def test_a_duplicate_keeps_the_folder_and_tags_and_a_delete_takes_its_tags(mine):
    client, brief = mine["client"], mine["briefs"]["rye bread"]
    acme, launch = _make(client, "folders", "Acme"), _make(client, "tags", "Launch")
    send(client, "patch", f"/api/briefs/{brief.id}", {"folder": acme["id"], "tags": [launch["id"]]})

    copy = send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).json()
    assert copy["folder"]["id"] == acme["id"] and [t["id"] for t in copy["tags"]] == [launch["id"]]

    assert send(client, "delete", f"/api/briefs/{brief.id}").status_code == 204
    assert list(BriefTag.objects.values_list("brief_id", flat=True)) == [Brief.objects.get(id=copy["id"]).id]


def test_a_new_brief_can_start_in_a_folder_with_tags(mine, monkeypatch):
    client = mine["client"]
    acme, launch = _make(client, "folders", "Acme"), _make(client, "tags", "Launch")
    res = send(
        client,
        "post",
        "/api/briefs",
        {"keyword": "wholemeal flour", "country": "AU", "folder": acme["id"], "tags": [launch["id"]]},
    )
    assert res.status_code == 201, res.content
    assert res.json()["folder"]["name"] == "Acme" and res.json()["tags"][0]["name"] == "Launch"


# --- the list's filters --------------------------------------------------------


def test_the_list_filters_by_folder_and_tag_with_search_and_state(mine):
    client, briefs = mine["client"], mine["briefs"]
    acme, launch = _make(client, "folders", "Acme"), _make(client, "tags", "Launch")
    send(client, "patch", f"/api/briefs/{briefs['sourdough starter'].id}", {"folder": acme["id"]})
    send(
        client,
        "patch",
        f"/api/briefs/{briefs['rye bread'].id}",
        {"folder": acme["id"], "tags": [launch["id"]]},
    )
    send(client, "patch", f"/api/briefs/{briefs['spelt loaf'].id}", {"tags": [launch["id"]]})
    Brief.objects.filter(id=briefs["rye bread"].id).update(status=Brief.Status.FAILED)

    assert _keywords(_list(client, folder=acme["id"])) == {"sourdough starter", "rye bread"}
    assert _keywords(_list(client, folder="none")) == {"spelt loaf"}
    assert _keywords(_list(client, tag=launch["id"])) == {"rye bread", "spelt loaf"}
    assert _keywords(_list(client, folder=acme["id"], tag=launch["id"])) == {"rye bread"}
    assert _keywords(_list(client, folder=acme["id"], q="sourdough")) == {"sourdough starter"}
    assert _keywords(_list(client, folder=acme["id"], state="ready")) == {"sourdough starter"}

    # The state tabs count within the folder and tag; the cards stay workspace-wide.
    page = _list(client, folder=acme["id"])
    assert page["counts"]["all"] == 2 and page["counts"]["failed"] == 1
    assert page["stats"]["briefs"] == 3

    row = next(r for r in _list(client, tag=launch["id"])["items"] if r["keyword"] == "rye bread")
    assert row["folder"]["name"] == "Acme" and [t["name"] for t in row["tags"]] == ["Launch"]

    assert client.get("/api/briefs", {"folder": "not-an-id"}).status_code == 400
    assert client.get("/api/briefs", {"tag": "not-an-id"}).status_code == 400


# --- one workspace never reaches another's -------------------------------------


def test_another_workspace_cannot_see_use_or_attach_folders_and_tags_in_the_app(mine, theirs):
    client = mine["client"]
    brief = mine["briefs"]["sourdough starter"]
    folder, tag = theirs["folder"], theirs["tag"]

    # Not listed, not renamed, not deleted.
    assert client.get("/api/folders").json() == [] and client.get("/api/tags").json() == []
    assert send(client, "patch", f"/api/folders/{folder.id}", {"name": "Mine now"}).status_code == 404
    assert send(client, "patch", f"/api/tags/{tag.id}", {"name": "Mine now"}).status_code == 404
    assert send(client, "delete", f"/api/folders/{folder.id}").status_code == 404
    assert send(client, "delete", f"/api/tags/{tag.id}").status_code == 404
    assert Folder.objects.get(id=folder.id).name == "Bravo client"
    assert Tag.objects.get(id=tag.id).name == "Bravo campaign"
    assert BriefTag.objects.filter(tag=tag).count() == 1
    assert Brief.objects.get(id=theirs["brief"].id).folder_id == folder.id

    # Not attached to one of mine, in a change or a new brief.
    assert send(client, "patch", f"/api/briefs/{brief.id}", {"folder": str(folder.id)}).status_code == 400
    assert send(client, "patch", f"/api/briefs/{brief.id}", {"tags": [str(tag.id)]}).status_code == 400
    made = send(client, "post", "/api/briefs", {"keyword": "x", "country": "AU", "folder": str(folder.id)})
    assert made.status_code == 400
    made = send(client, "post", "/api/briefs", {"keyword": "x", "country": "AU", "tags": [str(tag.id)]})
    assert made.status_code == 400
    assert (
        Brief.objects.get(id=brief.id).folder_id is None and not BriefTag.objects.filter(brief=brief).exists()
    )

    # Not a way in to their briefs: their folder and tag match nothing here.
    assert _list(client, folder=str(folder.id))["items"] == []
    assert _list(client, tag=str(tag.id))["items"] == []
    # And their brief, folder and tag are not mine to move.
    assert send(client, "patch", f"/api/briefs/{theirs['brief'].id}", {"folder": None}).status_code == 404
    stray = {"folder": "00000000-0000-0000-0000-000000000001"}
    assert send(client, "patch", f"/api/briefs/{theirs['brief'].id}", stray).status_code == 404

    # The other way round, their owner cannot reach mine.
    mine_folder = _make(client, "folders", "Alpha client")
    other = theirs["client"]
    assert [f["name"] for f in other.get("/api/folders").json()] == ["Bravo client"]
    assert send(other, "patch", f"/api/folders/{mine_folder['id']}", {"name": "x"}).status_code == 404
    res = send(other, "patch", f"/api/briefs/{theirs['brief'].id}", {"folder": mine_folder["id"]})
    assert res.status_code == 400


def test_a_row_tied_to_another_workspaces_folder_or_tag_is_never_shown(mine, theirs):
    """Even if a bad repair or import ties one of my briefs to their folder or tag."""
    brief = mine["briefs"]["rye bread"]
    Brief.objects.filter(id=brief.id).update(folder=theirs["folder"])
    BriefTag.objects.create(workspace=mine["workspace"], brief=brief, tag=theirs["tag"])
    row = next(r for r in _list(mine["client"])["items"] if r["keyword"] == "rye bread")
    assert row["folder"] is None and row["tags"] == []
    full = mine["client"].get(f"/api/briefs/{brief.id}").json()
    assert full["folder"] is None and full["tags"] == []

    # Shown as in no folder, it is found as in no folder; my tag never counts their brief.
    assert "rye bread" in _keywords(_list(mine["client"], folder="none"))
    with without_workspace_keys("briefs_brieftag"):
        launch = Tag.objects.create(workspace=mine["workspace"], name="Launch")
        # Kept: the export below must leave this link out too.
        BriefTag.objects.create(workspace=mine["workspace"], brief=theirs["brief"], tag=launch)
        assert mine["client"].get("/api/tags").json()[0]["briefs"] == 0

        # Their folder's and tag's ids match nothing of mine, in the app or the public API.
        me = User.objects.get(email=OWNER["email"].lower())
        _, secret = ApiToken.issue(mine["workspace"], "alpha token", me)
        for params in ({"folder": str(theirs["folder"].id)}, {"tag": str(theirs["tag"].id)}):
            assert _list(mine["client"], **params)["items"] == []
            assert Client().get("/api/v1/briefs", params, headers=bearer(secret)).json()["items"] == []

        # My export names neither.
        files, _ = _export(mine["client"])
        exported = next(b for b in json.loads(files["briefs.json"]) if b["id"] == str(brief.id))
        assert exported["folder"] is None and json.loads(files["brief-tags.json"]) == []
        for needle in (str(theirs["folder"].id), str(theirs["tag"].id)):
            assert all(needle.encode() not in data for data in files.values())

        # They cannot delete a folder or tag my rows still point at: refused, and nothing goes.
        for kind, row in (("folders", theirs["folder"]), ("tags", theirs["tag"])):
            res = send(theirs["client"], "delete", f"/api/{kind}/{row.id}")
            assert res.status_code == 409, res.content
        assert Folder.objects.filter(id=theirs["folder"].id).exists()
        assert Tag.objects.filter(id=theirs["tag"].id).exists()
        assert BriefTag.objects.filter(workspace=theirs["workspace"]).count() == 1


def test_filing_into_a_pair_another_workspace_holds_is_refused(mine, theirs):
    """A link of theirs on my brief and my tag (a bad import) makes filing a 409, not a 500."""
    brief = mine["briefs"]["rye bread"]
    acme, launch = _make(mine["client"], "folders", "Acme"), _make(mine["client"], "tags", "Launch")
    with without_workspace_keys("briefs_brieftag"):
        BriefTag.objects.create(workspace=theirs["workspace"], brief=brief, tag_id=launch["id"])
        change = {"folder": acme["id"], "tags": [launch["id"]]}
        res = send(mine["client"], "patch", f"/api/briefs/{brief.id}", change)
        assert res.status_code == 409, res.content
        # Nothing of the change stays, and their row is untouched.
        assert Brief.objects.get(id=brief.id).folder_id is None
        assert BriefTag.objects.filter(workspace=theirs["workspace"]).count() == 2


def test_a_brief_another_workspace_tags_is_not_deleted_through_that_tag(mine, theirs):
    """A delete never cascades into another workspace's tag links: it is refused instead."""
    brief = mine["briefs"]["rye bread"]
    with without_workspace_keys("briefs_brieftag"):
        BriefTag.objects.create(workspace=theirs["workspace"], brief=brief, tag=theirs["tag"])
        res = send(mine["client"], "delete", f"/api/briefs/{brief.id}")
        assert res.status_code == 409, res.content
        assert Brief.objects.filter(id=brief.id).exists()
        assert BriefTag.objects.filter(workspace=theirs["workspace"]).count() == 2


def test_another_workspace_cannot_see_use_or_attach_folders_and_tags_through_the_public_api(mine, theirs):
    workspace = mine["workspace"]
    acme = Folder.objects.create(workspace=workspace, name="Acme")
    launch = Tag.objects.create(workspace=workspace, name="Launch")
    brief = mine["briefs"]["spelt loaf"]
    Brief.objects.filter(id=brief.id).update(folder=acme)
    BriefTag.objects.create(workspace=workspace, brief=brief, tag=launch)
    api = Client()
    auth = bearer(theirs["secret"])

    folders = api.get("/api/v1/folders", headers=auth).json()
    assert [f["name"] for f in folders] == ["Bravo client"] and folders[0]["briefs"] == 1
    assert [t["name"] for t in api.get("/api/v1/tags", headers=auth).json()] == ["Bravo campaign"]

    # Their briefs show their own folder and tag, and my folder and tag find none of mine.
    listed = api.get("/api/v1/briefs", {"folder": str(theirs["folder"].id)}, headers=auth).json()
    assert [b["id"] for b in listed["items"]] == [str(theirs["brief"].id)]
    assert listed["items"][0]["folder"]["name"] == "Bravo client"
    assert listed["items"][0]["tags"] == [{"id": str(theirs["tag"].id), "name": "Bravo campaign"}]
    assert api.get("/api/v1/briefs", {"folder": str(acme.id)}, headers=auth).json()["items"] == []
    assert api.get("/api/v1/briefs", {"tag": str(launch.id)}, headers=auth).json()["items"] == []

    for extra in ({"folder": str(acme.id)}, {"tags": [str(launch.id)]}):
        made = api.post(
            "/api/v1/briefs",
            json.dumps({"keyword": "x", "country": "AU", **extra}),
            content_type="application/json",
            headers=auth,
        )
        assert made.status_code == 400, made.content
    assert not Brief.objects.filter(workspace=theirs["workspace"], keyword="x").exists()

    made = api.post(
        "/api/v1/briefs",
        json.dumps(
            {
                "keyword": "y",
                "country": "AU",
                "folder": str(theirs["folder"].id),
                "tags": [str(theirs["tag"].id)],
            }
        ),
        content_type="application/json",
        headers=auth,
    )
    assert made.status_code == 201, made.content
    assert (
        made.json()["folder"]["name"] == "Bravo client" and made.json()["tags"][0]["name"] == "Bravo campaign"
    )


# --- export and delete --------------------------------------------------------


def test_export_holds_folders_and_tags_and_delete_removes_them(mine, theirs):
    client, workspace = mine["client"], mine["workspace"]
    acme, launch = _make(client, "folders", "Acme"), _make(client, "tags", "Launch")
    brief = mine["briefs"]["sourdough starter"]
    send(client, "patch", f"/api/briefs/{brief.id}", {"folder": acme["id"], "tags": [launch["id"]]})

    files, _ = _export(client)
    assert [f["name"] for f in json.loads(files["folders.json"])] == ["Acme"]
    assert [t["name"] for t in json.loads(files["tags.json"])] == ["Launch"]
    assert json.loads(files["brief-tags.json"])[0] == {
        "id": json.loads(files["brief-tags.json"])[0]["id"],
        "brief": str(brief.id),
        "tag": launch["id"],
    }
    exported = next(b for b in json.loads(files["briefs.json"]) if b["id"] == str(brief.id))
    assert exported["folder"] == acme["id"]
    for needle in ("Bravo client", "Bravo campaign", str(theirs["folder"].id), str(theirs["tag"].id)):
        assert all(needle.encode() not in data for data in files.values())
    manifest = json.loads(files["manifest.json"])
    assert manifest["counts"]["folders"] == 1 and manifest["counts"]["brief_tags"] == 1

    name = workspace.name
    res = send(client, "post", "/api/workspace/delete", {"name": name, "workspace": str(workspace.id)})
    assert res.status_code == 204, res.content
    assert not Folder.objects.filter(workspace=workspace).exists()
    assert not Tag.objects.filter(workspace=workspace).exists()
    assert not BriefTag.objects.filter(workspace=workspace).exists()
    # The other workspace keeps all of its own.
    assert Folder.objects.filter(id=theirs["folder"].id).exists()
    assert BriefTag.objects.filter(workspace=theirs["workspace"]).count() == 1
