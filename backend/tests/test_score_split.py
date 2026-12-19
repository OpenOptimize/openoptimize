"""Workspace score split: permissions, validation, isolation, snapshotting and API responses."""

import threading
import time
from datetime import timedelta

import httpx
import pytest
from django.core.management import call_command
from django.db import OperationalError, connection, transaction
from django.test import Client
from ninja.errors import HttpError

from accounts.models import Membership, Organisation, User, Workspace
from briefs import api as briefs_api
from briefs import jobs, sample, signals
from briefs.models import Brief, Draft, Job
from engine import build as build_mod
from engine import scorer
from engine.fetch import Fetched
from publicapi import api as publicapi_api
from publicapi import webhooks
from publicapi.models import ApiToken, Webhook, WebhookDelivery

from .helpers import DOC, send
from .pages import URLS, pages

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def offline_builder(monkeypatch):
    """Four canned pages stand in for search and web fetches."""
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(build_mod, "fetch", lambda url, usable=None, **_: Fetched(url, url, "direct", None))
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html])
    real = build_mod.build

    def fake_build(
        keyword,
        country,
        language,
        device,
        progress,
        weights=None,
        only=None,
        also=None,
        add=None,
        off=None,
        still_wanted=lambda: None,
    ):
        return real(
            keyword,
            urls=only or URLS,
            weights=weights,
            also=also,
            add=add,
            off=off,
            progress=progress,
            still_wanted=still_wanted,
        )

    monkeypatch.setattr(build_mod, "build", fake_build)


def _signed_in_user(workspace: Workspace, email: str, role: str) -> Client:
    user = User.objects.create_user(email, "a long enough passphrase", name=email)
    Membership.objects.create(user=user, organisation=workspace.organisation, role=role)
    client = Client(enforce_csrf_checks=True)
    res = send(client, "post", "/api/login", {"email": email, "password": "a long enough passphrase"})
    assert res.status_code == 200, res.content
    return client


def _make_ready_brief(client: Client, keyword: str = "sourdough starter") -> str:
    made = send(client, "post", "/api/briefs", {"keyword": keyword, "country": "AU"})
    assert made.status_code == 201, made.content
    call_command("runworker", "--once")
    return made.json()["id"]


def test_default_split_and_owner_updates(owner):
    got = owner.get("/api/settings")
    assert got.status_code == 200
    assert got.json() == {
        "can_manage": True,
        "score_split": {"coverage": 65, "usage": 10, "structure": 25},
        "default_score_split": {"coverage": 65, "usage": 10, "structure": 25},
    }

    updated = send(
        owner,
        "put",
        "/api/settings",
        {"score_split": {"coverage": 85, "usage": 15, "structure": 0}},
    )
    assert updated.status_code == 200, updated.content
    assert updated.json()["score_split"] == {"coverage": 85, "usage": 15, "structure": 0}
    assert owner.get("/api/settings").json()["score_split"] == {
        "coverage": 85,
        "usage": 15,
        "structure": 0,
    }


def test_member_can_view_but_cannot_change_score_split(owner):
    workspace = Workspace.objects.get()
    send(
        owner,
        "put",
        "/api/settings",
        {"score_split": {"coverage": 75, "usage": 0, "structure": 25}},
    )
    member = _signed_in_user(workspace, "editor@example.com", Membership.Role.MEMBER)

    seen = member.get("/api/settings")
    assert seen.status_code == 200
    assert seen.json() == {
        "can_manage": False,
        "score_split": {"coverage": 75, "usage": 0, "structure": 25},
        "default_score_split": {"coverage": 65, "usage": 10, "structure": 25},
    }

    refused = send(
        member,
        "put",
        "/api/settings",
        {"score_split": {"coverage": 100, "usage": 0, "structure": 0}},
    )
    assert refused.status_code == 403
    workspace.refresh_from_db()
    assert workspace.score_split() == {"coverage": 75, "usage": 0, "structure": 25}


@pytest.mark.parametrize(
    ("split", "status"),
    [
        ({"coverage": 60, "usage": 10, "structure": 25}, 400),
        ({"coverage": 70, "usage": 20, "structure": 20}, 400),
        ({"coverage": 0, "usage": 0, "structure": 0}, 400),
        ({"coverage": 105, "usage": -5, "structure": 0}, 400),
        ({"coverage": -10, "usage": 60, "structure": 50}, 400),
        ({"coverage": 65.5, "usage": 9.5, "structure": 25}, 422),
        ({"coverage": True, "usage": 99, "structure": 0}, 422),
    ],
)
def test_score_split_must_be_whole_numbers_adding_to_100(owner, split, status):
    res = send(owner, "put", "/api/settings", {"score_split": split})
    assert res.status_code == status
    assert owner.get("/api/settings").json()["score_split"] == {
        "coverage": 65,
        "usage": 10,
        "structure": 25,
    }


def test_another_workspaces_setting_is_never_read_or_affected(owner, offline_builder):
    other_org = Organisation.objects.create(name="Other")
    other_ws = Workspace.objects.create(organisation=other_org, name="Other workspace")
    other_owner = _signed_in_user(other_ws, "other@example.com", Membership.Role.OWNER)

    assert (
        send(
            owner,
            "put",
            "/api/settings",
            {"score_split": {"coverage": 100, "usage": 0, "structure": 0}},
        ).status_code
        == 200
    )

    assert other_owner.get("/api/settings").json()["score_split"] == {
        "coverage": 65,
        "usage": 10,
        "structure": 25,
    }

    first_id = _make_ready_brief(owner, "sourdough starter")
    other_id = _make_ready_brief(other_owner, "sourdough starter")

    first = owner.get(f"/api/briefs/{first_id}").json()
    other = other_owner.get(f"/api/briefs/{other_id}").json()
    assert first["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    assert first["data"]["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    assert other["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}
    assert other["data"]["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}


def test_new_and_rebuilt_briefs_use_new_split_while_existing_briefs_keep_theirs(owner, offline_builder):
    # A draft with brief terms covered and SEO fields set, so coverage-only vs default scores clearly differ.
    draft_payload = {
        "doc": DOC,
        "seo_title": "How to make a sourdough starter at home today",
        "description": (
            "Learn how to make a sourdough starter with flour and water, feed it daily and bake "
            "great bread at home with this simple step by step guide."
        ),
    }
    before_id = _make_ready_brief(owner, "sourdough starter")
    saved_before = send(owner, "put", f"/api/briefs/{before_id}/draft", {**draft_payload, "revision": 0})
    assert saved_before.status_code == 200, saved_before.content
    score_before = saved_before.json()["score"]
    assert saved_before.json()["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}

    # Change the workspace split to coverage only.
    assert (
        send(
            owner,
            "put",
            "/api/settings",
            {"score_split": {"coverage": 100, "usage": 0, "structure": 0}},
        ).status_code
        == 200
    )

    # The brief built earlier keeps its original split and exact same score.
    existing = owner.get(f"/api/briefs/{before_id}").json()
    assert existing["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}
    assert existing["data"]["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}
    resaved = send(owner, "put", f"/api/briefs/{before_id}/draft", {**draft_payload, "revision": 1})
    assert resaved.status_code == 200
    assert resaved.json()["score"] == score_before
    assert resaved.json()["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}

    # A new brief built after the change stores the new split and scores the same draft differently.
    after_id = _make_ready_brief(owner, "sourdough starter")
    after = owner.get(f"/api/briefs/{after_id}").json()
    assert after["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    assert after["data"]["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    saved_after = send(owner, "put", f"/api/briefs/{after_id}/draft", {**draft_payload, "revision": 0})
    assert saved_after.status_code == 200
    assert saved_after.json()["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    assert saved_after.json()["score"] != score_before

    # Rebuilding the earlier brief picks up the workspace's new split and rescores its draft.
    rebuild = send(
        owner,
        "put",
        f"/api/briefs/{before_id}/terms",
        {"off": [], "added": ["rye flour"]},
    )
    assert rebuild.status_code == 200 and rebuild.json()["status"] == "queued"
    call_command("runworker", "--once")
    rebuilt = owner.get(f"/api/briefs/{before_id}").json()
    assert rebuilt["status"] == "ready"
    assert rebuilt["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    assert rebuilt["data"]["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}


def test_app_shared_and_public_api_return_weights_used(owner):
    workspace = Workspace.objects.get()
    user = User.objects.get(email="sam@example.com")
    assert (
        send(
            owner,
            "put",
            "/api/settings",
            {"score_split": {"coverage": 85, "usage": 15, "structure": 0}},
        ).status_code
        == 200
    )
    brief, _ = sample.install(workspace, user)
    expected = {"coverage": 0.85, "usage": 0.15, "structure": 0.0}

    listed = owner.get("/api/briefs").json()["items"]
    assert listed[0]["weights"] == expected

    detail = owner.get(f"/api/briefs/{brief.id}").json()
    assert detail["weights"] == expected

    link = send(owner, "post", f"/api/briefs/{brief.id}/links", {"can_edit": True}).json()
    writer = Client(enforce_csrf_checks=True)
    shared = writer.get(f"/api/shared/{link['token']}").json()
    assert shared["weights"] == expected
    assert shared["data"]["weights"] == expected

    _, secret = ApiToken.issue(workspace, "test token", user)
    headers = {"Authorization": f"Bearer {secret}"}
    v1_list = Client().get("/api/v1/briefs", headers=headers).json()["items"]
    assert v1_list[0]["weights"] == expected
    v1_brief = Client().get(f"/api/v1/briefs/{brief.id}", headers=headers).json()
    assert v1_brief["weights"] == expected
    v1_score = Client().post(
        f"/api/v1/briefs/{brief.id}/score",
        data='{"blocks": [{"type": "p", "text": "Clean gutters safely with a ladder."}]}',
        content_type="application/json",
        headers=headers,
    )
    assert v1_score.status_code == 200, v1_score.content
    assert v1_score.json()["weights"] == expected


def test_failed_rescore_after_rebuild_shows_no_score(owner, offline_builder, monkeypatch):
    workspace = Workspace.objects.get()
    user = User.objects.get(email="sam@example.com")
    brief_id = _make_ready_brief(owner)
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    assert saved.status_code == 200 and saved.json()["score"] is not None
    assert (
        send(
            owner, "put", "/api/settings", {"score_split": {"coverage": 100, "usage": 0, "structure": 0}}
        ).status_code
        == 200
    )
    rebuild = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["rye flour"]})
    assert rebuild.status_code == 200 and rebuild.json()["status"] == "queued"

    def times_out(*args, **kwargs):
        raise scorer.ScorerError("timed out")

    with monkeypatch.context() as m:
        m.setattr(scorer, "score_doc", times_out)
        call_command("runworker", "--once")

    coverage_only = {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    detail = owner.get(f"/api/briefs/{brief_id}").json()
    assert detail["status"] == "ready"
    assert detail["weights"] == coverage_only
    listed = next(b for b in owner.get("/api/briefs").json()["items"] if b["id"] == brief_id)
    assert listed["weights"] == coverage_only and listed["score"] is None

    _, secret = ApiToken.issue(workspace, "test token", user)
    v1 = Client().get(f"/api/v1/briefs/{brief_id}", headers={"Authorization": f"Bearer {secret}"}).json()
    assert v1["weights"] == coverage_only and v1["score"] is None

    # The next save scores the draft against the new weights.
    resaved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 1})
    assert resaved.status_code == 200, resaved.content
    assert resaved.json()["score"] is not None and resaved.json()["weights"] == coverage_only


COVERAGE_ONLY = {"coverage": 100, "usage": 0, "structure": 0}
SHORT_DOC = {
    "type": "doc",
    "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Flour."}]}],
}


def _brief_with_draft_then_coverage_only(owner: Client) -> str:
    """A ready brief with a scored draft, built at 65/10/25, in a workspace now on coverage only."""
    brief_id = _make_ready_brief(owner)
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    assert saved.status_code == 200 and saved.json()["score"] is not None
    assert send(owner, "put", "/api/settings", {"score_split": COVERAGE_ONLY}).status_code == 200
    return brief_id


def _rebuild(owner: Client, brief_id: str) -> None:
    queued = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["rye flour"]})
    assert queued.status_code == 200 and queued.json()["status"] == "queued"
    call_command("runworker", "--once")


def test_save_that_read_the_brief_before_a_rebuild_scores_against_the_rebuilt_brief(owner, offline_builder):
    brief_id = _brief_with_draft_then_coverage_only(owner)
    # A save that loaded the brief, then waited while the rebuild published.
    stale = Brief.objects.select_related("workspace").get(id=brief_id)
    _rebuild(owner, brief_id)

    rebuilt = Brief.objects.get(id=brief_id)
    assert rebuilt.data["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    saved = briefs_api._save_draft(stale, briefs_api.DraftIn(doc=DOC, revision=1))
    expected = scorer.score_doc(rebuilt.data, DOC, rebuilt.draft.seo_title, rebuilt.draft.description)
    assert saved["score"] == expected["score"]
    assert saved["weights"] == rebuilt.data["weights"]
    draft = Draft.objects.get(brief_id=brief_id)
    assert (draft.score, draft.revision) == (expected["score"], 2)


def test_save_during_a_rebuild_waits_and_the_score_matches_the_saved_revision(
    owner, offline_builder, monkeypatch
):
    brief_id = _brief_with_draft_then_coverage_only(owner)
    real = scorer.score_doc
    calls: list[str] = []
    answers: dict[str, object] = {}

    def save_in_another_request() -> None:
        try:
            answers["save"] = send(
                owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": SHORT_DOC, "revision": 1}
            )
        finally:
            connection.close()

    saver = threading.Thread(target=save_in_another_request)

    def score_doc(*args, **kwargs):
        calls.append("score")
        if len(calls) == 1:
            # The rebuild is rescoring revision 1 and holds the brief. A save starts now.
            saver.start()
            time.sleep(0.5)
            answers["waited"] = saver.is_alive()
        return real(*args, **kwargs)

    monkeypatch.setattr(scorer, "score_doc", score_doc)
    _rebuild(owner, brief_id)
    saver.join(timeout=30)

    assert answers["waited"] is True, "the save went ahead while the rebuild held the brief"
    saved = answers["save"]
    assert saved.status_code == 200, saved.content
    brief = Brief.objects.get(id=brief_id)
    draft = Draft.objects.get(brief_id=brief_id)
    expected = real(brief.data, SHORT_DOC, draft.seo_title, draft.description)
    assert draft.revision == 2 and draft.doc == SHORT_DOC
    assert (draft.score, draft.words) == (expected["score"], expected["words"])
    assert saved.json()["score"] == expected["score"]
    assert saved.json()["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}


def test_leaving_a_term_out_answers_with_no_score_when_the_rescore_fails(owner, offline_builder, monkeypatch):
    brief_id = _make_ready_brief(owner)
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0}).status_code == 200
    # Terms are left out by their text, not their id.
    term = owner.get(f"/api/briefs/{brief_id}").json()["data"]["terms"][0]["term"]

    def times_out(*args, **kwargs):
        raise scorer.ScorerError("timed out")

    monkeypatch.setattr(scorer, "score_doc", times_out)
    left_out = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [term], "added": []})
    assert left_out.status_code == 200, left_out.content
    assert term not in [t["term"] for t in left_out.json()["data"]["terms"]]
    assert left_out.json()["score"] is None
    assert left_out.json()["draft"]["score"] is None
    assert owner.get(f"/api/briefs/{brief_id}").json()["score"] is None


def _blocked_or_done(thread: threading.Thread) -> str:
    """Wait until the other request has finished or is waiting on a row lock in Postgres."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if not thread.is_alive():
            return "done"
        with connection.cursor() as cursor:
            # Inside a transaction Postgres keeps the first view of pg_stat_activity unless told not to.
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                "AND datname = current_database() AND pid <> pg_backend_pid()"
            )
            if cursor.fetchone()[0]:
                return "blocked"
        time.sleep(0.02)
    raise AssertionError("the other request neither finished nor waited")


def _in_a_thread(answers: dict, key: str, work) -> threading.Thread:
    def run() -> None:
        try:
            answers[key] = work()
        except Exception as e:  # noqa: BLE001 - the test reports it
            answers[key] = e
        finally:
            connection.close()

    return threading.Thread(target=run)


def test_deleting_a_brief_waits_for_a_write_holding_it_instead_of_deadlocking(owner, offline_builder):
    brief_id = _make_ready_brief(owner)
    assert Brief.objects.get(id=brief_id).status == Brief.Status.READY
    answers: dict[str, object] = {}
    deleter = _in_a_thread(answers, "delete", lambda: send(owner, "delete", f"/api/briefs/{brief_id}"))
    with transaction.atomic():
        # A save or rebuild that has locked the brief and is about to lock its draft.
        Brief.objects.select_for_update().get(id=brief_id)
        deleter.start()
        assert _blocked_or_done(deleter) == "blocked"
        try:
            Draft.objects.select_for_update().get(brief_id=brief_id)
        except OperationalError as e:
            pytest.fail(f"the delete took the draft before the brief and deadlocked: {e}")
    deleter.join(timeout=30)
    assert getattr(answers["delete"], "status_code", answers["delete"]) == 204
    assert not Brief.objects.filter(id=brief_id).exists()
    assert not Draft.objects.filter(brief_id=brief_id).exists()


def test_leaving_a_term_out_answers_with_a_score_and_weights_from_the_same_brief(
    owner, offline_builder, monkeypatch
):
    brief_id = _brief_with_draft_then_coverage_only(owner)
    term = owner.get(f"/api/briefs/{brief_id}").json()["data"]["terms"][0]["term"]
    answers: dict[str, object] = {}

    def rebuild_at_coverage_only():
        queued = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["rye flour"]})
        call_command("runworker", "--once")
        return queued

    rebuilder = _in_a_thread(answers, "rebuild", rebuild_at_coverage_only)
    real_rescore = jobs.rescore

    def rescore_then_race(brief):
        real_rescore(brief)
        # A rebuild is asked for, and runs, before the term change has answered.
        rebuilder.start()
        answers["race"] = _blocked_or_done(rebuilder)

    monkeypatch.setattr(jobs, "rescore", rescore_then_race)
    left_out = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [term], "added": []})
    monkeypatch.setattr(jobs, "rescore", real_rescore)
    rebuilder.join(timeout=60)

    assert answers["race"] == "blocked", "a rebuild published while the term change was answering"
    assert left_out.status_code == 200, left_out.content
    body = left_out.json()
    assert body["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}
    draft = body["draft"]
    expected = scorer.score_doc(body["data"], draft["doc"], draft["seo_title"], draft["description"])
    assert body["score"] == expected["score"]
    rebuilt = owner.get(f"/api/briefs/{brief_id}").json()
    assert rebuilt["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}


def test_a_listener_sees_the_score_read_with_the_brief_not_a_later_one(owner, offline_builder):
    brief_id = _make_ready_brief(owner)
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0}).status_code == 200
    loaded = Draft.objects.get(brief_id=brief_id).score
    assert loaded is not None
    seen: list[int | None] = []

    def listener(sender, brief, **kwargs):
        # Another build lands after the brief was read and before the listener reads the draft.
        Draft.objects.filter(brief_id=brief_id).update(score=loaded + 1)
        seen.append(brief.draft.score)

    signals.brief_settled.connect(listener, weak=False)
    try:
        job = jobs.enqueue(Workspace.objects.get(), "build_brief", {"brief_id": brief_id})
        jobs._settled(job)
    finally:
        signals.brief_settled.disconnect(listener)
    assert seen == [loaded]


def test_a_save_during_a_rebuild_that_fails_keeps_a_score_for_the_saved_revision(
    owner, offline_builder, monkeypatch
):
    brief_id = _brief_with_draft_then_coverage_only(owner)
    queued = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["rye flour"]})
    assert queued.status_code == 200 and queued.json()["status"] == "queued"
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": SHORT_DOC, "revision": 1})
    assert saved.status_code == 200, saved.content

    def fails(*args, **kwargs):
        raise build_mod.BuildError("The search failed")

    monkeypatch.setattr(build_mod, "build", fails)
    call_command("runworker", "--once")

    brief = Brief.objects.get(id=brief_id)
    assert brief.status == Brief.Status.READY and brief.error
    assert brief.data["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}
    draft = Draft.objects.get(brief_id=brief_id)
    expected = scorer.score_doc(brief.data, SHORT_DOC, draft.seo_title, draft.description)
    assert (draft.revision, draft.score, draft.words) == (2, expected["score"], expected["words"])
    assert saved.json()["score"] == expected["score"]


def test_the_list_says_whether_the_draft_was_ever_saved(owner, offline_builder):
    brief_id = _make_ready_brief(owner)

    def listed():
        return next(b for b in owner.get("/api/briefs").json()["items"] if b["id"] == brief_id)

    assert listed()["started"] is False
    empty = {"type": "doc", "content": []}
    meta = {"doc": empty, "revision": 0, "seo_title": "A title", "description": "A description"}
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", meta).status_code == 200
    assert listed()["started"] is True and listed()["words"] == 0


def test_a_link_made_while_a_brief_is_deleted_cannot_deadlock_the_delete(owner, offline_builder, monkeypatch):
    brief_id = _make_ready_brief(owner)
    answers: dict[str, object] = {}
    deleting, delete_go = threading.Event(), threading.Event()
    saving, save_go = threading.Event(), threading.Event()
    deleter = _in_a_thread(answers, "delete", lambda: send(owner, "delete", f"/api/briefs/{brief_id}"))
    manager = type(Brief.objects)
    real_in_workspace = manager.in_workspace
    brief_reads = []

    def in_workspace(self, workspace):
        if self.model is Brief and threading.current_thread() is deleter:
            brief_reads.append(1)
            if len(brief_reads) == 2:
                # The delete has looked the brief up and is about to lock it.
                deleting.set()
                delete_go.wait(30)
        return real_in_workspace(self, workspace)

    monkeypatch.setattr(manager, "in_workspace", in_workspace)
    deleter.start()
    assert deleting.wait(30)

    # A new link is made, and a save through it starts, while the delete is under way.
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": "For Kim"}).json()
    real_hold = briefs_api._hold

    def hold(held_link):
        real_hold(held_link)
        saving.set()
        save_go.wait(30)

    monkeypatch.setattr(briefs_api, "_hold", hold)
    writer = Client(enforce_csrf_checks=True)
    saver = _in_a_thread(
        answers,
        "save",
        lambda: send(writer, "put", f"/api/shared/{link['token']}/draft", {"doc": SHORT_DOC, "revision": 0}),
    )
    saver.start()
    assert saving.wait(30)

    delete_go.set()
    assert _blocked_or_done(deleter) == "blocked"
    save_go.set()
    saver.join(timeout=30)
    deleter.join(timeout=30)

    for key in ("save", "delete"):
        assert not isinstance(answers[key], Exception), f"the {key} failed: {answers[key]}"
    assert answers["save"].status_code == 200, answers["save"].content
    assert answers["delete"].status_code == 204
    assert not Brief.objects.filter(id=brief_id).exists()


def test_a_stalled_worker_publishes_nothing_once_its_job_was_run_again(owner, offline_builder, monkeypatch):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    brief_id = made.json()["id"]
    job = jobs.claim()
    building, go = threading.Event(), threading.Event()
    real_build = build_mod.build
    answers: dict[str, object] = {}

    def build(*args, **kwargs):
        if threading.current_thread() is stalled:
            building.set()
            go.wait(60)
        return real_build(*args, **kwargs)

    monkeypatch.setattr(build_mod, "build", build)
    stalled = _in_a_thread(answers, "run", lambda: jobs.run(job))
    stalled.start()
    assert building.wait(30)

    # The worker looks lost, so its job is put back and run again at the new split.
    Job.objects.filter(id=job.id).update(locked=job.locked - timedelta(days=1))
    assert jobs.requeue_stale() == 1
    assert send(owner, "put", "/api/settings", {"score_split": COVERAGE_ONLY}).status_code == 200
    call_command("runworker", "--once")
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": SHORT_DOC, "revision": 0})
    assert saved.status_code == 200, saved.content

    go.set()
    stalled.join(timeout=60)
    assert not isinstance(answers.get("run"), Exception), answers.get("run")

    brief = Brief.objects.get(id=brief_id)
    assert brief.data["weights"] == {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    draft = Draft.objects.get(brief_id=brief_id)
    expected = scorer.score_doc(brief.data, SHORT_DOC, draft.seo_title, draft.description)
    assert draft.score == expected["score"]
    finished = Job.objects.get(id=job.id)
    assert (finished.status, finished.attempts) == (Job.Status.DONE, 2)


def test_a_save_the_scorer_cannot_score_keeps_no_score_from_the_last_revision(
    owner, offline_builder, monkeypatch
):
    brief_id = _make_ready_brief(owner)
    first = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    assert first.status_code == 200 and first.json()["score"] is not None

    def times_out(*args, **kwargs):
        raise scorer.ScorerError("timed out")

    monkeypatch.setattr(scorer, "score_doc", times_out)
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": SHORT_DOC, "revision": 1})
    assert saved.status_code == 200, saved.content
    assert (saved.json()["score"], saved.json()["words"]) == (None, 0)
    draft = Draft.objects.get(brief_id=brief_id)
    assert (draft.revision, draft.score, draft.words, draft.doc) == (2, None, 0, SHORT_DOC)
    listed = next(b for b in owner.get("/api/briefs").json()["items"] if b["id"] == brief_id)
    assert listed["score"] is None and listed["started"] is True


@pytest.mark.parametrize("save", [briefs_api._save_draft, briefs_api._save_writer_brief])
def test_a_save_that_loses_to_a_delete_answers_not_found(owner, offline_builder, save):
    brief_id = _make_ready_brief(owner)
    # The save looked the brief up; the delete then finished first.
    stale = Brief.objects.select_related("workspace").get(id=brief_id)
    assert send(owner, "delete", f"/api/briefs/{brief_id}").status_code == 204
    with pytest.raises(HttpError) as refused:
        save(stale, briefs_api.DraftIn(doc=DOC, revision=0))
    assert refused.value.status_code == 404


def test_a_build_that_published_is_never_run_again(owner, offline_builder):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    brief_id = made.json()["id"]
    job = jobs.claim(("build_brief",))
    # The worker publishes the brief, then dies before it does anything else.
    jobs.build_brief(job)
    assert Brief.objects.get(id=brief_id).status == Brief.Status.READY
    Job.objects.filter(id=job.id).update(locked=job.locked - timedelta(days=1))
    assert jobs.requeue_stale() == 0
    assert Job.objects.get(id=job.id).status == Job.Status.DONE


def test_a_draft_saved_during_the_first_build_is_scored_when_it_publishes(owner, offline_builder):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    brief_id = made.json()["id"]
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": SHORT_DOC, "revision": 0})
    assert saved.status_code == 200 and saved.json()["score"] is None
    call_command("runworker", "--once")
    brief = Brief.objects.get(id=brief_id)
    draft = Draft.objects.get(brief_id=brief_id)
    expected = scorer.score_doc(brief.data, SHORT_DOC, draft.seo_title, draft.description)
    assert (draft.score, draft.words) == (expected["score"], expected["words"])


def test_an_untouched_draft_stays_unscored_after_the_first_build(owner, offline_builder):
    brief_id = _make_ready_brief(owner)
    draft = Draft.objects.get(brief_id=brief_id)
    assert (draft.revision, draft.score) == (0, None)


def _hook_and_delivery(owner: Client) -> tuple[WebhookDelivery, Job]:
    brief_id = _make_ready_brief(owner)
    workspace = Workspace.objects.get()
    Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/hook",
        events=["brief.ready"],
        secret="whsec_x",
        created_by=User.objects.get(email="sam@example.com"),
    )
    (delivery,) = webhooks.queue_event(workspace, "brief.ready", Brief.objects.get(id=brief_id))
    return delivery, jobs.claim((webhooks.JOB_KIND,))


def test_claiming_a_delivery_waits_for_stale_recovery_instead_of_deadlocking(owner, offline_builder):
    delivery, job = _hook_and_delivery(owner)
    answers: dict[str, object] = {}
    claimer = _in_a_thread(answers, "claim", lambda: webhooks._claim(job))
    with transaction.atomic():
        # Stale recovery holds the job, then fails its pending delivery.
        Job.objects.select_for_update().get(id=job.id)
        claimer.start()
        assert _blocked_or_done(claimer) == "blocked"
        try:
            webhooks.fail_delivery(job)
        except OperationalError as e:
            pytest.fail(f"the claim locked the delivery before the job and deadlocked: {e}")
    claimer.join(timeout=30)
    assert answers["claim"] is None
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.FAILED


def test_a_replaced_delivery_attempt_neither_keeps_sending_nor_records_success(
    owner, offline_builder, monkeypatch
):
    delivery, job = _hook_and_delivery(owner)
    seen: dict[str, object] = {}

    def post(url, body, headers, still_active):
        # The queue hands the job to another attempt before that attempt claims the delivery.
        Job.objects.filter(id=job.id).update(locked=job.locked - timedelta(days=1))
        assert jobs.requeue_stale((webhooks.JOB_KIND,)) == 1
        assert jobs.claim((webhooks.JOB_KIND,)).attempts == 2
        seen["active"] = still_active()
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", post)
    webhooks.deliver(job)
    assert seen["active"] is False
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.PENDING
    assert len(delivery.history) == 1


def _choosing(brief_id: str) -> dict:
    urls = [f"https://example.com/{n}" for n in range(3)]
    Brief.objects.filter(id=brief_id).update(
        status=Brief.Status.CHOOSING, found=[{"url": u, "choosable": True} for u in urls]
    )
    return {"urls": urls}


CHANGES = {
    "rename": lambda brief_id: ("patch", f"/api/briefs/{brief_id}", {"title": "A new name"}),
    "terms": lambda brief_id: ("put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": []}),
    "retry": lambda brief_id: (
        Brief.objects.filter(id=brief_id).update(status=Brief.Status.FAILED)
        and ("post", f"/api/briefs/{brief_id}/retry", {})
    ),
    "pages": lambda brief_id: ("post", f"/api/briefs/{brief_id}/pages", _choosing(brief_id)),
    "public pages": lambda brief_id: ("v1", f"/api/v1/briefs/{brief_id}/pages", _choosing(brief_id)),
}


def _change(owner: Client, method: str, path: str, body: dict):
    if method != "v1":
        return send(owner, method, path, body)
    workspace = Workspace.objects.get()
    _, secret = ApiToken.issue(workspace, "test token", User.objects.get(email="sam@example.com"))
    return Client().post(
        path, body, content_type="application/json", headers={"Authorization": f"Bearer {secret}"}
    )


@pytest.mark.parametrize("change", CHANGES)
def test_a_change_racing_a_delete_never_fails_with_a_server_error(
    owner, offline_builder, monkeypatch, change
):
    brief_id = _make_ready_brief(owner)
    method, path, body = CHANGES[change](brief_id)
    answers: dict[str, object] = {}
    deleter = _in_a_thread(answers, "delete", lambda: send(owner, "delete", f"/api/briefs/{brief_id}"))
    real = briefs_api._workspace_brief

    def read_then_delete(*args, **kwargs):
        found = real(*args, **kwargs)
        if threading.current_thread() is not deleter and "race" not in answers:
            # The change has read the brief. A delete starts now.
            deleter.start()
            answers["race"] = _blocked_or_done(deleter)
        return found

    monkeypatch.setattr(briefs_api, "_workspace_brief", read_then_delete)
    monkeypatch.setattr(publicapi_api, "_workspace_brief", read_then_delete)
    try:
        answered = _change(owner, method, path, body)
    except Exception as e:  # noqa: BLE001 - the test reports it
        pytest.fail(f"the {change} failed while a delete ran: {e!r}")
    finally:
        deleter.join(timeout=60)
    assert answers["race"] == "blocked", "the delete went ahead while the change held the brief"
    assert answered.status_code == 200, answered.content
    assert getattr(answers["delete"], "status_code", answers["delete"]) == 204
    assert not Brief.objects.filter(id=brief_id).exists()


def test_a_page_search_whose_results_are_visible_is_never_run_again(owner, monkeypatch):
    found = [
        {"url": u, "domain": "x", "title": "T", "note": None, "suggested": True, "choosable": True}
        for u in [f"https://example.com/{n}" for n in range(3)]
    ]
    monkeypatch.setattr(build_mod, "find_pages", lambda keyword, country, language, device, also, **_: found)
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "choose_pages": True})
    brief_id = made.json()["id"]
    job = jobs.claim(("find_pages",))
    # The search shows its results, then its worker dies before anything else.
    jobs.find_pages(job)
    assert Brief.objects.get(id=brief_id).status == Brief.Status.CHOOSING
    Job.objects.filter(id=job.id).update(locked=job.locked - timedelta(days=1))
    assert jobs.requeue_stale() == 0
    assert Job.objects.get(id=job.id).status == Job.Status.DONE


def test_a_build_and_its_webhook_delivery_are_written_together(owner, offline_builder):
    workspace = Workspace.objects.get()
    Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/hook",
        events=["brief.ready"],
        secret="whsec_x",
        created_by=User.objects.get(email="sam@example.com"),
    )
    send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    job = jobs.claim(("build_brief",))
    # The worker publishes, then dies before anything else: the delivery is already there.
    jobs.build_brief(job)
    assert list(WebhookDelivery.objects.values_list("event", flat=True)) == ["brief.ready"]


def test_giving_up_on_a_delivery_job_releases_a_claim_from_its_earlier_attempt(owner, offline_builder):
    delivery, job = _hook_and_delivery(owner)
    assert webhooks._claim(job) is not None  # attempt 1 claims the delivery, then stalls
    Job.objects.filter(id=job.id).update(locked=job.locked - timedelta(days=1))
    assert jobs.requeue_stale((webhooks.JOB_KIND,)) == 1
    second = jobs.claim((webhooks.JOB_KIND,))
    assert second.attempts == jobs.MAX_ATTEMPTS
    # Attempt 2 dies before it claims the delivery, and the queue gives up on the job.
    Job.objects.filter(id=job.id).update(locked=second.locked - timedelta(days=1))
    assert jobs.requeue_stale((webhooks.JOB_KIND,)) == 1
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.FAILED and delivery.claimed_by == ""


def test_a_rename_that_waited_for_a_build_answers_with_its_draft(owner, offline_builder):
    brief_id = _brief_with_draft_then_coverage_only(owner)
    answers: dict[str, object] = {}
    renamer = _in_a_thread(
        answers, "rename", lambda: send(owner, "patch", f"/api/briefs/{brief_id}", {"title": "Starter"})
    )
    with transaction.atomic():
        # A rebuild holds the brief while it publishes new weights and rescores the draft.
        brief = Brief.objects.select_for_update().get(id=brief_id)
        renamer.start()
        assert _blocked_or_done(renamer) == "blocked"
        data = {**brief.data, "weights": {"coverage": 1.0, "usage": 0.0, "structure": 0.0}}
        Brief.objects.filter(id=brief_id).update(data=data)
        Draft.objects.filter(brief_id=brief_id).update(score=77)
    renamer.join(timeout=30)
    body = answers["rename"].json()
    assert body["title"] == "Starter"
    assert (body["weights"], body["score"]) == ({"coverage": 1.0, "usage": 0.0, "structure": 0.0}, 77)


def test_an_untouched_draft_stays_unscored_after_a_term_change_and_a_rebuild(owner, offline_builder):
    brief_id = _make_ready_brief(owner)
    term = owner.get(f"/api/briefs/{brief_id}").json()["data"]["terms"][0]["term"]
    left_out = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [term], "added": []})
    assert left_out.status_code == 200 and left_out.json()["score"] is None
    _rebuild(owner, brief_id)
    draft = Draft.objects.get(brief_id=brief_id)
    assert (draft.revision, draft.score) == (0, None)
    listed = next(b for b in owner.get("/api/briefs").json()["items"] if b["id"] == brief_id)
    assert listed["score"] is None and listed["started"] is False


@pytest.mark.parametrize("change", list(CHANGES))
def test_a_change_answers_with_the_draft_that_goes_with_its_brief_while_a_rebuild_publishes(
    owner, offline_builder, monkeypatch, change
):
    brief_id = _brief_with_draft_then_coverage_only(owner)
    before = Draft.objects.get(brief_id=brief_id).score
    method, path, body = CHANGES[change](brief_id)
    rebuilt = {"coverage": 1.0, "usage": 0.0, "structure": 0.0}
    answers: dict[str, object] = {}

    def publish() -> None:
        # A rebuild publishes new weights and rescores the draft, under the brief's lock.
        with transaction.atomic():
            brief = Brief.objects.select_for_update().get(id=brief_id)
            Brief.objects.filter(id=brief_id).update(data={**brief.data, "weights": rebuilt})
            Draft.objects.filter(brief_id=brief_id).update(score=77)

    rebuilder = _in_a_thread(answers, "rebuild", publish)

    def racing(real):
        def answer(brief, *rest):
            if "race" not in answers:
                # The change is about to read its answer. A rebuild publishes now.
                rebuilder.start()
                answers["race"] = _blocked_or_done(rebuilder)
            return real(brief, *rest)

        return answer

    monkeypatch.setattr(briefs_api, "_full", racing(briefs_api._full))
    monkeypatch.setattr(publicapi_api, "full", racing(publicapi_api.full))
    answered = _change(owner, method, path, body)
    rebuilder.join(timeout=30)
    assert answered.status_code == 200, answered.content
    # The change still held the brief, so the rebuild waited for its answer.
    assert answers["race"] == "blocked"
    got = answered.json()
    assert (got["weights"], got["score"]) != (rebuilt, before)
    assert got["score"] != 77 or got["weights"] == rebuilt
