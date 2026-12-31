"""The AI answer facts as a checklist the writer marks (decision 0049): kept on the draft,
shared through links that can edit, returned by the public API, never part of the score."""

import json

import pytest
from django.test import Client

from accounts.models import Organisation, User, Workspace
from briefs import aicheck
from briefs.models import Brief, Draft, ShareLink
from publicapi.models import ApiToken

from .helpers import DOC, send
from .test_api import make_ready_brief, offline_builder  # noqa: F401  (a fixture)
from .test_workspace_export_delete import _export

pytestmark = pytest.mark.django_db(transaction=True)

FACTS = [
    {
        "id": "fact-1",
        "text": "Feed the starter twice a day.",
        "samples": ["c1", "p1", "g1"],
        "sources": ["chat_gpt", "perplexity", "gemini"],
    },
    {
        "id": "fact-2",
        "text": "Keep the starter at room temperature.",
        "samples": ["c2", "a1"],
        "sources": ["chat_gpt", "claude"],
    },
    {
        "id": "fact-3",
        "text": "Use unbleached flour.",
        "samples": ["p2", "o1"],
        "sources": ["perplexity", "ai_overview"],
    },
]


def _with_facts(brief_id: str, facts=FACTS) -> Brief:
    brief = Brief.objects.get(id=brief_id)
    brief.data = {**brief.data, "ai": {"facts": facts, "samples": [], "cost": 0}}
    brief.save(update_fields=["data"])
    return brief


def _tick(client: Client, path: str, fact: str, ticked: bool = True):
    return send(client, "put", path, {"fact": fact, "ticked": ticked})


def test_a_tick_is_saved_on_the_draft_and_comes_back_on_reload(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    path = f"/api/briefs/{brief_id}/draft/facts"
    assert owner.get(f"/api/briefs/{brief_id}").json()["draft"]["facts_ticked"] == []

    ticked = _tick(owner, path, FACTS[2]["text"])
    assert ticked.status_code == 200, ticked.content
    assert ticked.json() == {"facts_ticked": [FACTS[2]["text"]], "facts_missing": []}
    # In the brief's order, whatever order they were marked in.
    assert _tick(owner, path, FACTS[0]["text"]).json() == {
        "facts_ticked": [FACTS[0]["text"], FACTS[2]["text"]],
        "facts_missing": [],
    }
    # Marking twice is the same as once.
    assert _tick(owner, path, FACTS[0]["text"]).json()["facts_ticked"] == [FACTS[0]["text"], FACTS[2]["text"]]

    reloaded = owner.get(f"/api/briefs/{brief_id}").json()
    assert reloaded["draft"]["facts_ticked"] == [FACTS[0]["text"], FACTS[2]["text"]]

    assert _tick(owner, path, FACTS[0]["text"], ticked=False).json() == {
        "facts_ticked": [FACTS[2]["text"]],
        "facts_missing": [],
    }
    assert owner.get(f"/api/briefs/{brief_id}").json()["draft"]["facts_ticked"] == [FACTS[2]["text"]]


def test_a_tick_never_changes_the_score_revision_or_text(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0}).json()
    before = Draft.objects.get(brief_id=brief_id)
    for fact in FACTS:
        assert _tick(owner, f"/api/briefs/{brief_id}/draft/facts", fact["text"]).status_code == 200
    after = Draft.objects.get(brief_id=brief_id)
    assert (after.score, after.words, after.revision, after.doc) == (
        before.score,
        before.words,
        before.revision,
        before.doc,
    )
    assert after.score == saved["score"]
    # A save after marking is not refused as stale: a mark is not a revision.
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 1}).status_code == 200
    assert Draft.objects.get(brief_id=brief_id).facts_ticked == [f["text"] for f in FACTS]


def test_only_a_fact_the_brief_has_can_be_ticked(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    path = f"/api/briefs/{brief_id}/draft/facts"
    # A brief with no facts (built before 0.8.0) has nothing to mark.
    assert _tick(owner, path, FACTS[0]["text"]).status_code == 409
    _with_facts(brief_id)
    assert _tick(owner, path, "Something no answer said.").status_code == 409
    assert _tick(owner, path, "x" * 2001).status_code == 422
    assert Draft.objects.get(brief_id=brief_id).facts_ticked == []


def test_a_rebuild_keeps_ticks_on_facts_it_keeps_and_drops_the_rest(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    path = f"/api/briefs/{brief_id}/draft/facts"
    _tick(owner, path, FACTS[0]["text"])
    _tick(owner, path, FACTS[1]["text"])
    # Renumbered, one fact gone: the mark follows the text, not the id.
    _with_facts(brief_id, [{**FACTS[0], "id": "fact-2"}, {**FACTS[2], "id": "fact-1"}])
    assert owner.get(f"/api/briefs/{brief_id}").json()["draft"]["facts_ticked"] == [FACTS[0]["text"]]
    # The next mark writes only marks the brief still has.
    _tick(owner, path, FACTS[2]["text"])
    assert Draft.objects.get(brief_id=brief_id).facts_ticked == [FACTS[0]["text"], FACTS[2]["text"]]


def test_a_tick_stays_in_its_workspace(owner):
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Brief.objects.create(
        workspace=other, keyword="theirs", country="AU", data={"ai": {"facts": FACTS}}
    )
    Draft.objects.create(workspace=other, brief=theirs)
    assert _tick(owner, f"/api/briefs/{theirs.id}/draft/facts", FACTS[0]["text"]).status_code == 404
    assert Draft.objects.get(brief=theirs).facts_ticked == []


def test_an_editing_link_ticks_and_a_view_only_link_only_sees(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    editing = send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": "Kim"}).json()
    viewing = send(
        owner, "post", f"/api/briefs/{brief_id}/links", {"label": "Client", "can_edit": False}
    ).json()
    writer = Client(enforce_csrf_checks=True)

    ticked = _tick(writer, f"/api/shared/{editing['token']}/draft/facts", FACTS[1]["text"])
    assert ticked.status_code == 200, ticked.content
    assert ticked.json() == {"facts_ticked": [FACTS[1]["text"]], "facts_missing": []}
    # The owner sees the writer's mark, and so does the view-only link.
    assert owner.get(f"/api/briefs/{brief_id}").json()["draft"]["facts_ticked"] == [FACTS[1]["text"]]
    seen = Client().get(f"/api/shared/{viewing['token']}").json()
    assert seen["draft"]["facts_ticked"] == [FACTS[1]["text"]]
    assert seen["can_edit"] is False

    refused = _tick(
        Client(enforce_csrf_checks=True), f"/api/shared/{viewing['token']}/draft/facts", FACTS[0]["text"]
    )
    assert refused.status_code == 403
    assert Draft.objects.get(brief_id=brief_id).facts_ticked == [FACTS[1]["text"]]


def test_a_link_made_view_only_or_revoked_ticks_nothing(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": "Kim"}).json()
    path = f"/api/shared/{link['token']}/draft/facts"
    ShareLink.objects.filter(id=link["id"]).update(can_edit=False)
    assert _tick(Client(enforce_csrf_checks=True), path, FACTS[0]["text"]).status_code == 403
    ShareLink.objects.filter(id=link["id"]).update(can_edit=True)
    assert send(owner, "delete", f"/api/links/{link['id']}").status_code == 204
    assert _tick(Client(enforce_csrf_checks=True), path, FACTS[0]["text"]).status_code == 404
    assert Draft.objects.get(brief_id=brief_id).facts_ticked == []


def test_the_view_only_check_happens_again_inside_the_write(owner, offline_builder, monkeypatch):  # noqa: F811
    """A link made view only after it was read, but before the write holds it, marks nothing."""
    from briefs import api as briefs_api

    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": "Kim"}).json()
    real = briefs_api._linked_brief

    def then_view_only(found):
        ShareLink.objects.filter(id=found.id).update(can_edit=False)
        return real(found)

    monkeypatch.setattr(briefs_api, "_linked_brief", then_view_only)
    refused = _tick(
        Client(enforce_csrf_checks=True), f"/api/shared/{link['token']}/draft/facts", FACTS[0]["text"]
    )
    assert refused.status_code == 403
    assert Draft.objects.get(brief_id=brief_id).facts_ticked == []


def test_a_duplicate_carries_the_ticks(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    _tick(owner, f"/api/briefs/{brief_id}/draft/facts", FACTS[1]["text"])
    copy = send(owner, "post", f"/api/briefs/{brief_id}/duplicate", {})
    assert copy.status_code == 201
    assert copy.json()["draft"]["facts_ticked"] == [FACTS[1]["text"]]
    # Each draft's marks are its own from then on.
    _tick(owner, f"/api/briefs/{copy.json()['id']}/draft/facts", FACTS[0]["text"])
    assert Draft.objects.get(brief_id=brief_id).facts_ticked == [FACTS[1]["text"]]


def test_the_workspace_export_holds_the_ticks(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    _tick(owner, f"/api/briefs/{brief_id}/draft/facts", FACTS[0]["text"])
    files, _ = _export(owner)
    drafts = json.loads(files["drafts.json"])
    assert [d["facts_ticked"] for d in drafts if d["brief"] == brief_id] == [[FACTS[0]["text"]]]


def test_the_public_api_returns_the_facts_and_the_same_ticks(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    _tick(owner, f"/api/briefs/{brief_id}/draft/facts", FACTS[1]["text"])
    _, secret = ApiToken.issue(Workspace.objects.get(), "t", User.objects.get(email="sam@example.com"))
    got = Client().get(f"/api/v1/briefs/{brief_id}", headers={"Authorization": f"Bearer {secret}"})
    assert got.status_code == 200
    assert got.json()["facts"] == [
        {
            "id": "fact-1",
            "text": FACTS[0]["text"],
            "sources": ["chat_gpt", "perplexity", "gemini"],
            "answers": 3,
            "ticked": False,
            "ignored": False,
        },
        {
            "id": "fact-2",
            "text": FACTS[1]["text"],
            "sources": ["chat_gpt", "claude"],
            "answers": 2,
            "ticked": True,
            "ignored": False,
        },
        {
            "id": "fact-3",
            "text": FACTS[2]["text"],
            "sources": ["perplexity", "ai_overview"],
            "answers": 2,
            "ticked": False,
            "ignored": False,
        },
    ]


def test_a_brief_without_facts_gives_an_empty_list(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _, secret = ApiToken.issue(Workspace.objects.get(), "t", User.objects.get(email="sam@example.com"))
    got = Client().get(f"/api/v1/briefs/{brief_id}", headers={"Authorization": f"Bearer {secret}"})
    assert got.json()["facts"] == []
    assert got.json()["unanswered_engines"] == []


@pytest.mark.parametrize(
    ("samples", "failed", "unanswered"),
    [
        # An engine with one answer in is not missing, however many of its other asks failed.
        (["chat_gpt-1"], ["chat_gpt-2", "gemini-1", "gemini-2", "ai_mode"], ["gemini", "ai_mode"]),
        ([], ["chat_gpt-1"], ["chat_gpt"]),
        (["chat_gpt-1", "ai_overview"], [], []),
    ],
)
def test_the_public_api_names_the_engines_that_gave_no_usable_answer(
    owner,
    offline_builder,  # noqa: F811
    samples,
    failed,
    unanswered,
):
    brief = Brief.objects.get(id=make_ready_brief(owner))
    ai = {"facts": [], "samples": [{"id": i} for i in samples], "cost": 0}
    if failed:
        ai["failed"] = [{"id": i, "error": "x"} for i in failed]
    brief.data = {**brief.data, "ai": ai}
    brief.save(update_fields=["data"])
    _, secret = ApiToken.issue(Workspace.objects.get(), "t", User.objects.get(email="sam@example.com"))
    got = Client().get(f"/api/v1/briefs/{brief.id}", headers={"Authorization": f"Bearer {secret}"})
    assert got.json()["unanswered_engines"] == unanswered


def _ignore(client: Client, path: str, wanted: list[str], ignored: bool = True):
    return send(client, "put", f"{path}/ignored", {"facts": wanted, "ignored": ignored})


def test_ignoring_a_fact_is_saved_and_changes_nothing_the_score_reads(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    brief = _with_facts(brief_id)
    path = f"/api/briefs/{brief_id}/draft/facts"
    texts = [f["text"] for f in FACTS]
    _tick(owner, path, texts[0])
    before = owner.get(f"/api/briefs/{brief_id}").json()["draft"]
    choices = aicheck.choices_of(brief.data, Draft.objects.get(brief_id=brief_id))

    # In the brief's order, whatever order they came in.
    got = _ignore(owner, path, [texts[2], texts[0]])
    assert got.status_code == 200, got.content
    assert got.json() == {"facts_ignored": [texts[0], texts[2]]}

    after = owner.get(f"/api/briefs/{brief_id}").json()["draft"]
    assert after.pop("facts_ignored") == [texts[0], texts[2]]
    assert before.pop("facts_ignored") == []
    before.pop("updated"), after.pop("updated")
    assert after == before
    assert aicheck.choices_of(brief.data, Draft.objects.get(brief_id=brief_id)) == choices

    # A mark made later leaves what was set aside alone.
    _tick(owner, path, texts[1])
    assert _ignore(owner, path, [texts[0]], False).json() == {"facts_ignored": [texts[2]]}


def test_only_a_fact_the_brief_has_can_be_ignored_and_a_rebuild_drops_the_rest(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    path = f"/api/briefs/{brief_id}/draft/facts"
    assert _ignore(owner, path, ["Not in this brief."]).status_code == 409
    _ignore(owner, path, [FACTS[0]["text"], FACTS[1]["text"]])
    _with_facts(brief_id, [{**FACTS[1], "id": "fact-1"}])
    assert owner.get(f"/api/briefs/{brief_id}").json()["draft"]["facts_ignored"] == [FACTS[1]["text"]]


def test_an_editing_link_ignores_and_a_view_only_link_only_sees(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"can_edit": True}).json()
    path = f"/api/shared/{link['token']}/draft/facts"
    assert _ignore(Client(), path, [FACTS[0]["text"]]).status_code == 200
    ShareLink.objects.update(can_edit=False)
    assert _ignore(Client(), path, [FACTS[1]["text"]]).status_code == 403
    seen = Client().get(f"/api/shared/{link['token']}").json()["draft"]
    assert seen["facts_ignored"] == [FACTS[0]["text"]]


def test_ignoring_stays_in_its_workspace(owner):
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Brief.objects.create(
        workspace=other, keyword="theirs", country="AU", data={"ai": {"facts": FACTS}}
    )
    Draft.objects.create(workspace=other, brief=theirs)
    assert _ignore(owner, f"/api/briefs/{theirs.id}/draft/facts", [FACTS[0]["text"]]).status_code == 404
    assert Draft.objects.get(brief=theirs).facts_ignored == []


def test_a_copy_an_export_and_the_public_api_carry_what_was_ignored(owner, offline_builder):  # noqa: F811
    brief_id = make_ready_brief(owner)
    _with_facts(brief_id)
    _ignore(owner, f"/api/briefs/{brief_id}/draft/facts", [FACTS[1]["text"]])
    copy = send(owner, "post", f"/api/briefs/{brief_id}/duplicate", {}).json()
    assert copy["draft"]["facts_ignored"] == [FACTS[1]["text"]]
    files, _ = _export(owner)
    drafts = json.loads(files["drafts.json"])
    assert [d["facts_ignored"] for d in drafts if d["brief"] == brief_id] == [[FACTS[1]["text"]]]
    _, secret = ApiToken.issue(Workspace.objects.get(), "t", User.objects.get(email="sam@example.com"))
    got = Client().get(f"/api/v1/briefs/{brief_id}", headers={"Authorization": f"Bearer {secret}"}).json()
    assert [f["ignored"] for f in got["facts"]] == [False, True, False]
