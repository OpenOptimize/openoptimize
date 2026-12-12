"""The API end to end against Postgres, with the brief builder's network stubbed out."""

import json

import pytest
from django.core.management import call_command
from django.test import Client

from accounts.models import Organisation, Workspace
from briefs import jobs
from briefs.models import Brief, Draft, Job, ShareLink
from engine import build as build_mod
from engine.fetch import Fetched

from .pages import URLS, pages

pytestmark = pytest.mark.django_db(transaction=True)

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


@pytest.fixture
def client() -> Client:
    return Client(enforce_csrf_checks=True)


@pytest.fixture
def owner(client) -> Client:
    assert send(client, "post", "/api/setup", OWNER).status_code == 200
    return client


@pytest.fixture
def offline_builder(monkeypatch):
    """Four canned pages stand in for the search and the web."""
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(build_mod, "fetch", lambda url, usable=None: Fetched(url, url, "direct", None))
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html])
    real = build_mod.build
    monkeypatch.setattr(
        build_mod,
        "build",
        lambda keyword, country, language, device, progress: real(keyword, urls=URLS, progress=progress),
    )


def make_ready_brief(owner: Client) -> str:
    made = send(owner, "post", "/api/briefs", {"keyword": "  sourdough   starter ", "country": "AU"})
    assert made.status_code == 201, made.content
    call_command("runworker", "--once")
    return made.json()["id"]


def test_setup_works_once_and_signs_in(client):
    assert client.get("/api/session").json() == {"setup_needed": True, "user": None, "workspace": None}
    weak = send(client, "post", "/api/setup", {**OWNER, "password": "short"})
    assert weak.status_code == 400
    done = send(client, "post", "/api/setup", OWNER)
    assert done.json()["user"]["email"] == "sam@example.com"
    assert done.json()["workspace"]["name"] == "My workspace"
    assert send(Client(enforce_csrf_checks=True), "post", "/api/setup", OWNER).status_code == 409
    assert client.get("/api/session").json()["setup_needed"] is False


def test_sign_in_and_out(owner):
    assert send(owner, "post", "/api/logout").status_code == 204
    assert owner.get("/api/briefs").status_code == 401
    assert (
        send(owner, "post", "/api/login", {"email": OWNER["email"], "password": "wrong"}).status_code == 400
    )
    assert send(owner, "post", "/api/login", OWNER | {"email": "sam@example.com"}).status_code == 200
    assert owner.get("/api/briefs").status_code == 200


def test_writes_need_the_csrf_token(owner):
    blocked = owner.post("/api/briefs", data=json.dumps({"keyword": "x"}), content_type="application/json")
    assert blocked.status_code == 403
    fresh = Client(enforce_csrf_checks=True)
    assert (
        fresh.post("/api/login", data=json.dumps(OWNER), content_type="application/json").status_code == 403
    )


def test_brief_is_built_by_the_worker_then_scored_on_save(owner, offline_builder):
    made = send(owner, "post", "/api/briefs", {"keyword": "  sourdough   starter ", "country": "AU"})
    assert made.status_code == 201
    brief_id = made.json()["id"]
    assert made.json()["keyword"] == "sourdough starter"
    assert made.json()["status"] == "queued"
    assert made.json()["draft"]["revision"] == 0

    call_command("runworker", "--once")
    ready = owner.get(f"/api/briefs/{brief_id}").json()
    assert ready["status"] == "ready", ready["error"]
    assert ready["data"]["terms"]
    assert Job.objects.get().status == "done"

    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    assert saved.status_code == 200, saved.content
    body = saved.json()
    assert body["revision"] == 1
    assert body["words"] == 8
    assert 0 < body["score"] < 100
    assert body["scorer"]

    stale = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    assert stale.status_code == 409
    listed = owner.get("/api/briefs").json()
    assert [(b["keyword"], b["score"]) for b in listed] == [("sourdough starter", body["score"])]


def test_brief_input_is_checked(owner):
    assert send(owner, "post", "/api/briefs", {"keyword": "   "}).status_code == 400
    assert send(owner, "post", "/api/briefs", {"keyword": "x", "country": "ZZ"}).status_code == 400
    assert send(owner, "post", "/api/briefs", {"keyword": "x", "device": "fridge"}).status_code == 400
    assert (
        send(
            owner,
            "put",
            "/api/briefs/00000000-0000-0000-0000-000000000000/draft",
            {"doc": DOC, "revision": 0},
        ).status_code
        == 404
    )


def test_failed_build_says_why_and_can_be_retried(owner):
    # No search credentials in tests, so the real builder fails with its own message.
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"})
    call_command("runworker", "--once")
    failed = owner.get(f"/api/briefs/{made.json()['id']}").json()
    assert failed["status"] == "failed"
    assert "DATAFORSEO" in failed["error"]
    again = send(owner, "post", f"/api/briefs/{failed['id']}/retry")
    assert again.json()["status"] == "queued"
    assert send(owner, "post", f"/api/briefs/{failed['id']}/retry").status_code == 409


def test_crashed_job_marks_the_brief_failed_without_leaking_detail(owner, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(build_mod, "build", boom)
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"})
    call_command("runworker", "--once")
    failed = owner.get(f"/api/briefs/{made.json()['id']}").json()
    assert failed["status"] == "failed"
    assert "secret" not in failed["error"]


def test_a_job_is_claimed_once_and_stale_jobs_come_back(owner):
    send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"})
    first = jobs.claim()
    assert first is not None and jobs.claim() is None
    Job.objects.filter(id=first.id).update(locked=first.locked - jobs.STALE_AFTER * 2)
    assert jobs.requeue_stale() == 1
    second = jobs.claim()
    assert second.id == first.id and second.attempts == 2
    Job.objects.filter(id=first.id).update(locked=first.locked - jobs.STALE_AFTER * 2)
    jobs.requeue_stale()
    assert Job.objects.get().status == "failed"
    assert Brief.objects.get().status == "failed"


def test_too_many_briefs_in_flight_is_refused(owner, settings):
    settings.MAX_BRIEFS_IN_FLIGHT = 1
    assert send(owner, "post", "/api/briefs", {"keyword": "one"}).status_code == 201
    assert send(owner, "post", "/api/briefs", {"keyword": "two"}).status_code == 429


def test_share_link_lets_a_writer_in_without_an_account(owner, offline_builder):
    brief_id = make_ready_brief(owner)
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": "For Kim"}).json()
    view = send(owner, "post", f"/api/briefs/{brief_id}/links", {"can_edit": False}).json()

    writer = Client(enforce_csrf_checks=True)
    seen = writer.get(f"/api/shared/{link['token']}")
    assert seen.status_code == 200
    assert seen.json()["keyword"] == "sourdough starter" and seen.json()["data"]["terms"]
    saved = writer.put(
        f"/api/shared/{link['token']}/draft",
        data=json.dumps({"doc": DOC, "revision": 0}),
        content_type="application/json",
    )
    assert saved.status_code == 200 and saved.json()["score"] > 0
    assert owner.get(f"/api/briefs/{brief_id}").json()["draft"]["revision"] == 1

    read_only = writer.put(
        f"/api/shared/{view['token']}/draft",
        data=json.dumps({"doc": DOC, "revision": 1}),
        content_type="application/json",
    )
    assert read_only.status_code == 403
    assert writer.get("/api/briefs").status_code == 401

    listed = owner.get("/api/briefs").json()[0]
    assert listed["shared_with"] == "Shared" and listed["target"] == 80
    everywhere = owner.get("/api/links").json()
    assert {row["keyword"] for row in everywhere} == {"sourdough starter"} and len(everywhere) == 2

    assert send(owner, "delete", f"/api/links/{link['id']}").status_code == 204
    assert writer.get(f"/api/shared/{link['token']}").status_code == 404
    assert [row["revoked"] is None for row in owner.get(f"/api/briefs/{brief_id}/links").json()] == [
        True,
        False,
    ]


def test_another_workspace_cannot_reach_a_brief_or_its_links(owner):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    other_org = Organisation.objects.create(name="Other")
    other = Workspace.objects.create(organisation=other_org, name="Other")
    theirs = Brief.objects.create(workspace=other, keyword="theirs", country="AU")
    Draft.objects.create(workspace=other, brief=theirs)
    their_link = ShareLink.objects.create(workspace=other, brief=theirs)

    assert owner.get(f"/api/briefs/{theirs.id}").status_code == 404
    assert (
        send(owner, "put", f"/api/briefs/{theirs.id}/draft", {"doc": DOC, "revision": 0}).status_code == 404
    )
    assert send(owner, "delete", f"/api/briefs/{theirs.id}").status_code == 404
    assert send(owner, "post", f"/api/briefs/{theirs.id}/links", {}).status_code == 404
    assert send(owner, "delete", f"/api/links/{their_link.id}").status_code == 404
    assert [b["id"] for b in owner.get("/api/briefs").json()] == [made["id"]]


def test_draft_must_be_a_document_of_sane_size(owner, settings):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    path = f"/api/briefs/{made['id']}/draft"
    assert send(owner, "put", path, {"doc": {"type": "nope"}, "revision": 0}).status_code == 400
    settings.MAX_DRAFT_BYTES = 50
    assert send(owner, "put", path, {"doc": DOC, "revision": 0}).status_code == 413
    settings.MAX_DRAFT_BYTES = 2_000_000
    # Not built yet: the words are kept, the score waits.
    kept = send(owner, "put", path, {"doc": DOC, "revision": 0}).json()
    assert kept["revision"] == 1 and kept["score"] is None


def test_target_can_be_changed_within_bounds(owner):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    assert send(owner, "patch", f"/api/briefs/{made['id']}", {"target": 70}).json()["target"] == 70
    assert send(owner, "patch", f"/api/briefs/{made['id']}", {"target": 0}).status_code == 422


def test_meta_reports_versions_and_missing_keys(owner):
    meta = owner.get("/api/meta").json()
    assert meta["builder"] and meta["scorer"]
    assert {"code": "AU", "name": "Australia"} in meta["markets"]
    assert meta["search_ready"] is False
