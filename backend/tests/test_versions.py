"""Reading an earlier version of a draft, naming it and putting it back. See docs/decisions/0128."""

import uuid

import pytest
from django.db import DatabaseError
from django.test import Client

from accounts.models import User, Workspace, WorkspaceAccess
from briefs import history
from briefs.models import Brief, Draft, DraftVersion, ShareLink, Upload

from .helpers import member_of, send
from .test_history import BASE, COMMON, Desk, doc, para

pytestmark = pytest.mark.django_db(transaction=True)

EVERYTHING = list(history.PARTS)


class Reader(Desk):
    @property
    def at(self) -> str:
        return f"/api/briefs/{self.id}/versions"

    def list(self, query: str = "") -> dict:
        answer = self.owner.get(f"{self.at}{query}")
        assert answer.status_code == 200, answer.content
        return answer.json()

    def read(self, version: str) -> dict:
        return self.owner.get(f"{self.at}/{version}").json()

    def restore(self, version: str, parts=None, revision=None):
        body = {
            "parts": EVERYTHING if parts is None else parts,
            "revision": self.draft.revision if revision is None else revision,
        }
        return send(self.owner, "post", f"{self.at}/{version}/restore", body)

    def two(self) -> str:
        """A draft with one version behind it, whose id this is."""
        self.save(BASE, seo_title="Old title", slug="old")
        self.age(minutes=11)
        self.save(COMMON, seo_title="New title", slug="new")
        [version] = self.list()["versions"]
        return version["id"]


@pytest.fixture
def desk(owner):
    return Reader(owner)


def person(role: str) -> Client:
    user = User.objects.create_user(f"{role}@example.com", "a long enough passphrase", name=role.title())
    membership = member_of(user, Workspace.objects.get().organisation)
    WorkspaceAccess.objects.filter(membership=membership).update(role=role)
    client = Client()
    client.force_login(user)
    return client


def test_the_list_says_when_who_and_what(desk):
    desk.save(BASE)
    send(desk.owner, "post", desk.at, {"name": "Ready for Jo", "revision": 1})
    desk.save(BASE, COMMON)
    desk.age(minutes=11)
    desk.save(BASE, COMMON, ["more"])
    listed = desk.list()
    automatic, named = listed["versions"]
    assert automatic["labels"] == [] and automatic["by"] == "Sam" and automatic["via"] == "app"
    [label] = named["labels"]
    assert (label["what"], label["name"], label["by"]) == ("named", "Ready for Jo", "Sam")
    assert listed["now"]["by"] == "Sam" and not listed["more"] and listed["filled_by"] is None
    assert [v["id"] for v in desk.list("?key=true")["versions"]] == [named["id"]]


def test_older_versions_come_a_page_at_a_time(desk, monkeypatch):
    monkeypatch.setattr("briefs.api.VERSIONS_SHOWN", 2)
    for n in range(6):
        desk.save([f"v{n}"])
        desk.age(minutes=11)
    every = [str(v.id) for v in reversed(desk.versions)]
    seen, query = [], ""
    while True:
        page = desk.list(query)
        seen += [v["id"] for v in page["versions"]]
        if not page["more"]:
            break
        query = f"?before={seen[-1]}"
    assert seen == every and len(every) == 5


@pytest.mark.parametrize(
    ("role", "allowed"), [("admin", True), ("member", True), ("viewer", False), ("guest", False)]
)
def test_only_people_who_can_change_the_brief_see_or_restore(desk, role, allowed):
    version = desk.two()
    client = person(role)
    if role == "guest":
        guest = User.objects.get(email="guest@example.com")
        assert send(desk.owner, "put", f"/api/briefs/{desk.id}/guests/{guest.id}", {}).status_code < 300
        assert client.get(f"/api/briefs/{desk.id}").status_code == 200
    before = desk.draft
    answers = [
        client.get(desk.at),
        client.get(f"{desk.at}/{version}"),
        send(client, "put", f"{desk.at}/{version}/name", {"name": "Mine"}),
        send(client, "post", desk.at, {"name": "Mine", "revision": before.revision}),
        send(
            client, "post", f"{desk.at}/{version}/restore", {"parts": ["text"], "revision": before.revision}
        ),
    ]
    if allowed:
        assert all(a.status_code in (200, 201) for a in answers), [a.content for a in answers]
        return
    assert {a.status_code for a in answers} == {403}
    assert b"start1" not in b"".join(a.content for a in answers)
    assert (desk.draft.doc, desk.draft.revision) == (before.doc, before.revision)
    assert desk.labels == [[]]


def test_nobody_else_can_reach_a_version(desk):
    version = desk.two()
    link = desk.link()
    assert Client().get(desk.at).status_code == 401
    assert Client().get(f"/api/shared/{link['token']}/versions").status_code == 404
    # One brief's version is not found under another, even for the same person.
    other = Reader(desk.owner)
    assert desk.owner.get(f"{other.at}/{version}").status_code == 404
    assert other.restore(version).status_code == 404
    # Nor by someone from outside the organisation.
    client = Client()
    client.force_login(User.objects.create_user("out@example.com", "a long enough passphrase"))
    assert client.get(desk.at).status_code in (401, 403, 404)


def test_a_restore_puts_everything_back_and_keeps_what_was_there(desk):
    version = desk.two()
    before = desk.draft
    answer = desk.restore(version)
    assert answer.status_code == 200, answer.content
    back = answer.json()
    now = desk.draft
    assert back["doc"] == now.doc == doc(BASE)
    assert (now.seo_title, now.slug, now.revision) == ("Old title", "old", before.revision + 1)
    assert back["revision"] == now.revision
    kept = desk.list()["versions"][0]
    assert kept["id"] == back["kept"]
    assert [label["what"] for label in kept["labels"]] == ["before_restore"]
    assert desk.read(back["kept"])["doc"] == doc(COMMON)
    # And back again.
    assert desk.restore(back["kept"]).status_code == 200
    assert (desk.draft.doc, desk.draft.slug) == (doc(COMMON), "new")


def test_only_the_parts_ticked_come_back(desk):
    version = desk.two()
    assert desk.restore(version, ["seo_title"]).status_code == 200
    draft = desk.draft
    assert (draft.doc, draft.seo_title, draft.slug) == (doc(COMMON), "Old title", "new")
    assert desk.restore(version, []).status_code == 422
    assert desk.restore(version, ["done_at"]).status_code == 422


def test_an_emptied_draft_can_be_put_back_and_the_restore_undone(desk):
    desk.save(BASE)
    desk.age(minutes=11)
    desk.save()
    [version] = desk.list()["versions"]
    back = desk.restore(version["id"]).json()
    assert back["doc"] == doc(BASE)
    assert desk.restore(back["kept"]).json()["doc"] == doc()


def test_a_draft_that_moved_or_cannot_be_kept_is_left_alone(desk, monkeypatch):
    version = desk.two()
    before = desk.draft
    assert desk.restore(version, revision=before.revision - 1).status_code == 409

    def fails(*_args, **_kwargs):
        raise DatabaseError("full")

    monkeypatch.setattr(history, "_keep", fails)
    desk.owner.raise_request_exception = False
    assert desk.restore(version).status_code == 500
    assert (desk.draft.doc, desk.draft.revision) == (before.doc, before.revision)
    assert len(desk.versions) == 1


def test_a_done_draft_shows_as_edited_since(desk):
    version = desk.two()
    Brief.objects.filter(id=desk.id).update(status=Brief.Status.READY)
    send(desk.owner, "put", f"/api/briefs/{desk.id}/done", {"done": True})
    assert desk.restore(version).json()["done"]["edited_since"] is True


def test_facts_and_images_that_are_gone_are_left_out(desk):
    brief = Brief.objects.get(id=desk.id)
    here = Upload.objects.create(
        workspace=brief.workspace, brief=brief, name="a.png", kind="image/png", size=1, data=b"x"
    )
    desk.save(BASE)
    Brief.objects.filter(id=desk.id).update(data={"ai": {"facts": [{"id": "1", "text": "Kept fact"}]}})
    Draft.objects.filter(brief_id=desk.id).update(facts_ticked=["Kept fact", "Dropped fact"])
    desk.age(minutes=11)
    desk.save(COMMON)
    [version] = desk.versions
    assert desk.read(version.id)["facts_ticked"] == ["Kept fact"]
    for image, mode in ((here.id, "chosen"), (uuid.uuid4(), "first")):
        DraftVersion.objects.update(featured_mode="chosen", featured_upload_id=image)
        assert desk.read(version.id)["properties"]["featured"]["mode"] == mode
        assert desk.restore(version.id).status_code == 200
        assert desk.draft.featured_mode == mode


def test_a_restore_is_scored_and_a_changed_brief_is_noticed(desk, monkeypatch):
    seen = []

    def score_doc(_data, doc, *_meta):
        seen.append(doc)
        return {"score": 61, "words": 60, "scorer": "9.9.9"}

    monkeypatch.setattr("briefs.api.scorer.score_doc", score_doc)
    Brief.objects.filter(id=desk.id).update(data={"terms": []})
    version = desk.two()
    assert desk.read(version)["brief_changed"] is False
    Brief.objects.filter(id=desk.id).update(data={"terms": [], "words": {"min": 1}})
    assert desk.read(version)["brief_changed"] is True
    assert desk.restore(version).json()["score"] == 61
    assert seen[-1] == doc(BASE)


def test_naming_the_draft_a_version_and_taking_the_name_away(desk):
    assert send(desk.owner, "post", desk.at, {"name": "x", "revision": 0}).status_code == 400
    desk.save(BASE)
    assert send(desk.owner, "post", desk.at, {"name": "  ", "revision": 1}).status_code == 400
    assert send(desk.owner, "post", desk.at, {"name": "x", "revision": 0}).status_code == 409
    assert send(desk.owner, "post", desk.at, {"name": "y" * 81, "revision": 1}).status_code == 422
    made = send(desk.owner, "post", desk.at, {"name": "First", "revision": 1})
    assert made.status_code == 201
    # Naming the same text again renames it.
    again = send(desk.owner, "post", desk.at, {"name": "Second", "revision": 1}).json()
    assert again["id"] == made.json()["id"]
    assert [label["name"] for label in again["labels"]] == ["Second"]
    at = f"{desk.at}/{again['id']}/name"
    renamed = send(desk.owner, "put", at, {"name": "Third"}).json()
    assert [label["name"] for label in renamed["labels"]] == ["Third"]
    assert renamed["at"] == again["at"]
    assert send(desk.owner, "put", at, {"name": ""}).json()["labels"] == []


def test_links_that_used_up_their_room_are_named(desk, settings):
    settings.MAX_LINK_HISTORY_BYTES_PER_BRIEF = 3_000
    link = desk.link()
    ShareLink.objects.update(label="Client")
    for n in range(4):
        desk.save_link(link, [f"spam{n}x{m}" for m in range(40)])
    assert desk.list()["filled_by"] == "Client"


def test_a_key_in_an_old_version_is_never_shown_or_put_back(desk):
    link = desk.link()
    version = desk.two()
    held = {"type": "image", "attrs": {"src": f"https://x.example/{link['token']}/a.png", "alt": ""}}
    DraftVersion.objects.update(doc=doc(BASE, held))
    assert link["token"] not in str(desk.read(version))
    assert desk.restore(version).status_code == 200
    assert link["token"] not in str(desk.draft.doc)
    assert para(BASE) in desk.draft.doc["content"]
