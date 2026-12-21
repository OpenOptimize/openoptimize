"""The writer's brief: instructions kept beside the draft, never scored and never in the draft."""

import json

import pytest
from django.test import Client

from accounts.models import Organisation, Workspace
from briefs.models import Brief, Draft, ShareLink
from engine import scorer

from .helpers import DOC, send, without_workspace_keys
from .test_api import make_ready_brief, offline_builder  # noqa: F401  (a fixture)

pytestmark = pytest.mark.django_db(transaction=True)

# Written to be as tempting to the scorer as it could be: the keyword, a heading and a table.
INSTRUCTIONS = {
    "type": "doc",
    "content": [
        {
            "type": "heading",
            "attrs": {"level": 2},
            "content": [{"type": "text", "text": "Sourdough starter"}],
        },
        {
            "type": "paragraph",
            "content": [{"type": "text", "text": "Audience: home bakers. Mention sourdough starter flour."}],
        },
        {
            "type": "table",
            "content": [
                {
                    "type": "tableRow",
                    "content": [
                        {
                            "type": "tableHeader",
                            "content": [
                                {"type": "paragraph", "content": [{"type": "text", "text": "Brief"}]}
                            ],
                        },
                        {
                            "type": "tableHeader",
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [{"type": "text", "text": "sourdough starter"}],
                                }
                            ],
                        },
                    ],
                }
            ],
        },
    ],
}
EMPTY = {"type": "doc", "content": [{"type": "paragraph"}]}


def put_writer_brief(client: Client, path: str, doc: dict, revision: int):
    return send(client, "put", path, {"doc": doc, "revision": revision})


def test_a_new_brief_has_an_empty_writers_brief(owner):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    assert made["writer_brief"] == {"doc": EMPTY, "revision": 0}


def test_owner_writes_the_writers_brief_and_a_stale_tab_is_refused(owner):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    path = f"/api/briefs/{made['id']}/writer-brief"
    saved = put_writer_brief(owner, path, INSTRUCTIONS, 0)
    assert saved.status_code == 200 and saved.json()["revision"] == 1
    assert owner.get(f"/api/briefs/{made['id']}").json()["writer_brief"] == {
        "doc": INSTRUCTIONS,
        "revision": 1,
    }
    assert put_writer_brief(owner, path, EMPTY, 0).status_code == 409
    assert put_writer_brief(owner, path, {"type": "nope"}, 1).status_code == 400


def test_writers_brief_has_a_size_limit(owner, settings):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    settings.MAX_DRAFT_BYTES = 50
    assert (
        put_writer_brief(owner, f"/api/briefs/{made['id']}/writer-brief", INSTRUCTIONS, 0).status_code == 413
    )


def test_score_is_identical_with_and_without_a_writers_brief(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    without = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0}).json()
    data_before = Brief.objects.get(id=brief_id).data

    assert put_writer_brief(owner, f"/api/briefs/{brief_id}/writer-brief", INSTRUCTIONS, 0).status_code == 200
    with_it = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 1}).json()
    assert (with_it["score"], with_it["words"], with_it["scorer"]) == (
        without["score"],
        without["words"],
        without["scorer"],
    )

    # The scorer reads the built brief and the draft. Neither holds the writer's brief.
    brief = Brief.objects.get(id=brief_id)
    assert brief.data == data_before
    assert "Audience" not in json.dumps(brief.data)
    assert scorer.score_doc(brief.data, DOC)["score"] == without["score"]
    # Saving the writer's brief does not rescore or touch the draft.
    draft = Draft.objects.get(brief_id=brief_id)
    assert draft.revision == 2 and draft.doc == DOC and draft.score == without["score"]


def test_the_draft_the_api_hands_out_never_carries_the_writers_brief(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    put_writer_brief(owner, f"/api/briefs/{brief_id}/writer-brief", INSTRUCTIONS, 0)
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"can_edit": True}).json()

    full = owner.get(f"/api/briefs/{brief_id}").json()
    shared = Client().get(f"/api/shared/{link['token']}").json()
    for body in (full, shared):
        assert body["draft"]["doc"] == DOC
        assert "Audience" not in json.dumps(body["draft"])
        assert "Audience" not in json.dumps(body["data"])
        assert body["writer_brief"]["doc"] == INSTRUCTIONS
    listed = json.dumps(owner.get("/api/briefs").json())
    assert "Audience" not in listed


def test_shared_links_read_the_writers_brief_and_write_it_only_when_allowed(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    put_writer_brief(owner, f"/api/briefs/{brief_id}/writer-brief", INSTRUCTIONS, 0)
    links = {
        "view": {"can_edit": False},
        "write": {"can_edit": True},
        "brief": {"can_edit": True, "can_edit_brief": True},
        # Editing the writer's brief is a step past writing the draft, never instead of it.
        "odd": {"can_edit": False, "can_edit_brief": True},
    }
    made = {k: send(owner, "post", f"/api/briefs/{brief_id}/links", v).json() for k, v in links.items()}
    assert made["view"]["can_edit_brief"] is False
    assert made["write"]["can_edit_brief"] is False
    assert made["brief"]["can_edit_brief"] is True
    assert made["odd"]["can_edit_brief"] is False

    writer = Client()
    for name, link in made.items():
        seen = writer.get(f"/api/shared/{link['token']}").json()
        assert seen["writer_brief"] == {"doc": INSTRUCTIONS, "revision": 1}
        assert seen["can_edit_brief"] is (name == "brief")

    def put(token: str, revision: int):
        return writer.put(
            f"/api/shared/{token}/writer-brief",
            data=json.dumps({"doc": EMPTY, "revision": revision}),
            content_type="application/json",
        )

    assert put(made["view"]["token"], 1).status_code == 403
    assert put(made["write"]["token"], 1).status_code == 403
    assert put(made["odd"]["token"], 1).status_code == 403
    assert put(made["brief"]["token"], 1).status_code == 200
    assert owner.get(f"/api/briefs/{brief_id}").json()["writer_brief"] == {"doc": EMPTY, "revision": 2}

    send(owner, "delete", f"/api/links/{made['brief']['id']}")
    assert put(made["brief"]["token"], 2).status_code == 404


def test_duplicate_copies_the_writers_brief(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    put_writer_brief(owner, f"/api/briefs/{brief_id}/writer-brief", INSTRUCTIONS, 0)
    copy = send(owner, "post", f"/api/briefs/{brief_id}/duplicate").json()
    assert copy["writer_brief"] == {"doc": INSTRUCTIONS, "revision": 0}
    # A copy, not a shared value: changing one leaves the other alone.
    put_writer_brief(owner, f"/api/briefs/{copy['id']}/writer-brief", EMPTY, 0)
    assert owner.get(f"/api/briefs/{brief_id}").json()["writer_brief"]["doc"] == INSTRUCTIONS


def test_another_workspace_cannot_read_or_write_the_writers_brief(owner):
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Brief.objects.create(workspace=other, keyword="theirs", country="AU", writer_brief=INSTRUCTIONS)
    Draft.objects.create(workspace=other, brief=theirs)
    ShareLink.objects.create(workspace=other, brief=theirs, can_edit_brief=True)

    assert put_writer_brief(owner, f"/api/briefs/{theirs.id}/writer-brief", EMPTY, 0).status_code == 404
    assert owner.get(f"/api/briefs/{theirs.id}").status_code == 404
    theirs.refresh_from_db()
    assert theirs.writer_brief == INSTRUCTIONS and theirs.writer_brief_revision == 0


def test_a_link_never_reaches_a_brief_in_another_workspace():
    # Links are made in their brief's workspace. A row that disagrees is treated as no link at all.
    mine = Workspace.objects.create(organisation=Organisation.objects.create(name="Mine"), name="Mine")
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Brief.objects.create(workspace=other, keyword="theirs", country="AU", writer_brief=INSTRUCTIONS)
    Draft.objects.create(workspace=other, brief=theirs)
    with without_workspace_keys("briefs_sharelink"):
        link = ShareLink.objects.create(workspace=mine, brief=theirs, can_edit=True, can_edit_brief=True)

        stranger = Client()
        assert stranger.get(f"/api/shared/{link.token}").status_code == 404
        put = stranger.put(
            f"/api/shared/{link.token}/writer-brief",
            data=json.dumps({"doc": EMPTY, "revision": 0}),
            content_type="application/json",
        )
        assert put.status_code == 404
        theirs.refresh_from_db()
        assert theirs.writer_brief == INSTRUCTIONS


def test_a_link_never_hands_out_a_draft_from_another_workspace():
    # The link and its brief agree, but the brief's draft row says another workspace. That draft stays hidden.
    mine = Workspace.objects.create(organisation=Organisation.objects.create(name="Mine"), name="Mine")
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    brief = Brief.objects.create(workspace=mine, keyword="mine", country="AU", writer_brief=INSTRUCTIONS)
    with without_workspace_keys("briefs_draft"):
        Draft.objects.create(workspace=other, brief=brief, doc=DOC)
        link = ShareLink.objects.create(workspace=mine, brief=brief, can_edit=True, can_edit_brief=True)

        stranger = Client()
        assert stranger.get(f"/api/shared/{link.token}").status_code == 404
        put = stranger.put(
            f"/api/shared/{link.token}/draft",
            data=json.dumps({"doc": DOC, "revision": 0}),
            content_type="application/json",
        )
        assert put.status_code == 404
