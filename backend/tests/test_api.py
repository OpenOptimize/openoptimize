"""The API end to end against Postgres, with the brief builder's network stubbed out."""

import json
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.test import Client, RequestFactory
from django.utils import timezone

from accounts import throttle
from accounts.models import Organisation, SignInAttempt, Workspace
from briefs import jobs
from briefs.models import Brief, Draft, Job, ShareLink
from engine import build as build_mod
from engine import scorer
from engine.fetch import Fetched

from .helpers import DOC, OWNER, send
from .pages import URLS, pages

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def offline_builder(monkeypatch):
    """Four canned pages stand in for the search and the web."""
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
        added=None,
        still_wanted=lambda: None,
        saved=None,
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
    listed = owner.get("/api/briefs").json()["items"]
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

    listed = owner.get("/api/briefs").json()["items"][0]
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
    assert [b["id"] for b in owner.get("/api/briefs").json()["items"]] == [made["id"]]
    assert send(owner, "post", f"/api/briefs/{theirs.id}/duplicate").status_code == 404
    assert send(owner, "patch", f"/api/briefs/{theirs.id}", {"title": "mine now"}).status_code == 404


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


def test_pages_can_be_chosen_between_the_search_and_the_build(owner, offline_builder, monkeypatch):
    found = [
        {
            "rank": i + 1,
            "url": u,
            "domain": f"site{i}.example",
            "title": f"T{i}",
            "note": None,
            "suggested": True,
            "choosable": True,
        }
        for i, u in enumerate(URLS)
    ]
    found.append({**found[0], "rank": 5, "url": "https://x.example/unresolved", "choosable": False})
    monkeypatch.setattr(
        build_mod,
        "find_pages",
        lambda keyword, country, language, device, also, **_: build_mod.Found(found, []),
    )
    made = send(
        owner,
        "post",
        "/api/briefs",
        {
            "keyword": "sourdough starter",
            "choose_pages": True,
            "also": [" Room  temperature ", "sourdough starter"],
        },
    )
    assert made.status_code == 201, made.content
    brief_id = made.json()["id"]
    assert made.json()["also"] == ["room temperature"] and made.json()["found"] == []

    early = send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": URLS[:3]})
    assert early.status_code == 409
    call_command("runworker", "--once")
    waiting = owner.get(f"/api/briefs/{brief_id}").json()
    assert waiting["status"] == "choosing" and len(waiting["found"]) == 5
    assert Job.objects.get().kind == "find_pages"

    for urls in (URLS[:2], [*URLS[:3], "https://elsewhere.example/"], [*URLS[:3], found[-1]["url"]]):
        assert send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": urls}).status_code == 400
    picked = send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": [*URLS[:3], URLS[0]]})
    assert picked.status_code == 200, picked.content
    assert picked.json()["status"] == "queued" and picked.json()["pages"] == URLS[:3]

    call_command("runworker", "--once")
    ready = owner.get(f"/api/briefs/{brief_id}").json()
    assert ready["status"] == "ready", ready["error"]
    assert len([c for c in ready["data"]["competitors"] if c["score"] is not None]) == 3
    # The keyword leads, then the "also cover" keyword.
    assert ready["data"]["terms"][0]["term"] == "sourdough starter"
    assert ready["data"]["terms"][1]["term"] == "room temperature" and ready["data"]["terms"][1]["added"]
    assert ready["found"] == []


def test_a_search_that_fails_can_be_tried_again(owner, monkeypatch):
    def no_results(keyword, country, language, device, also, **_):
        raise build_mod.BuildError("DataForSEO: no results")

    monkeypatch.setattr(build_mod, "find_pages", no_results)
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "choose_pages": True})
    brief_id = made.json()["id"]
    call_command("runworker", "--once")
    failed = owner.get(f"/api/briefs/{brief_id}").json()
    assert failed["status"] == "failed" and failed["error"] == "DataForSEO: no results"
    assert send(owner, "post", f"/api/briefs/{brief_id}/retry").json()["status"] == "queued"
    assert Job.objects.order_by("created").last().kind == "find_pages"


def test_any_number_of_also_cover_keywords_is_accepted(owner):
    many = [f"keyword {i}" for i in range(12)]
    made = send(owner, "post", "/api/briefs", {"keyword": "x", "also": many})
    assert made.status_code == 201 and made.json()["also"] == many
    assert send(owner, "post", "/api/briefs", {"keyword": "x", "also": ["y" * 121]}).status_code == 400


def test_a_built_brief_can_change_its_pages_and_is_rebuilt(owner, offline_builder, monkeypatch):
    brief_id = make_ready_brief(owner)
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0}).json()
    before = owner.get(f"/api/briefs/{brief_id}").json()
    assert len(before["data"]["competitors"]) == 4

    for urls in (URLS[:2], [*URLS[:3], "https://elsewhere.example/"]):
        assert send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": urls}).status_code == 400
    picked = send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": URLS[1:]})
    assert picked.status_code == 200, picked.content
    assert picked.json()["status"] == "queued" and picked.json()["data"] is not None
    # Scored against the old brief until the rebuild lands.
    Draft.objects.update(score=1)
    call_command("runworker", "--once")
    after = owner.get(f"/api/briefs/{brief_id}").json()
    assert after["status"] == "ready" and after["pages"] == URLS[1:]
    assert [c["url"] for c in after["data"]["competitors"]] == URLS[1:]
    assert after["draft"]["revision"] == saved["revision"] and after["draft"]["score"] > 1

    # A rebuild that fails leaves the brief as it was, with the reason.
    def broken(*args, **kwargs):
        raise build_mod.BuildError("Only 2 of the ranking pages could be read. A brief needs at least 3.")

    monkeypatch.setattr(build_mod, "build", broken)
    again = [URLS[3], URLS[2], URLS[1]]
    assert send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": again}).status_code == 200
    call_command("runworker", "--once")
    kept = owner.get(f"/api/briefs/{brief_id}").json()
    assert kept["status"] == "ready" and kept["error"].startswith("Only 2")
    assert kept["pages"] == URLS[1:] and kept["data"] == after["data"]


def test_terms_can_be_left_out_and_brought_back(owner, offline_builder):
    brief_id = make_ready_brief(owner)
    send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    before = owner.get(f"/api/briefs/{brief_id}").json()
    names = [t["term"] for t in before["data"]["terms"]]
    gone = [names[0], names[2]]

    out = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": gone, "added": []})
    assert out.status_code == 200, out.content
    data = out.json()["data"]
    assert out.json()["status"] == "ready"
    assert [t["term"] for t in data["terms"]] == [n for n in names if n not in gone]
    assert [(t["term"], t["at"]) for t in data["off"]] == [(names[0], 0), (names[2], 2)]
    assert Brief.objects.get(id=brief_id).terms_off == gone

    # Bringing one back puts it where it was, and the brief is as it started when all are back.
    back = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [names[2]], "added": []}).json()
    assert [t["term"] for t in back["data"]["terms"]] == [n for n in names if n != names[2]]
    whole = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": []}).json()
    assert whole["data"] == before["data"]

    long = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": ["x" * 121], "added": []})
    assert long.status_code == 400


def test_adding_a_term_rebuilds_and_a_failed_rebuild_puts_it_back(owner, offline_builder, monkeypatch):
    brief_id = make_ready_brief(owner)
    seen = {}
    real = build_mod.build

    def spy(*args, **kwargs):
        seen.update(add=kwargs.get("add"), off=kwargs.get("off"))
        return real(*args, **kwargs)

    monkeypatch.setattr(build_mod, "build", spy)
    names = [t["term"] for t in owner.get(f"/api/briefs/{brief_id}").json()["data"]["terms"]]
    body = {"off": [names[1]], "added": ["  Rye  Flour ", "rye flour"]}
    queued = send(owner, "put", f"/api/briefs/{brief_id}/terms", body)
    assert queued.status_code == 200 and queued.json()["status"] == "queued"
    call_command("runworker", "--once")
    assert seen == {"add": ["rye flour"], "off": [names[1]]}
    after = owner.get(f"/api/briefs/{brief_id}").json()
    assert after["status"] == "ready" and after["terms_added"] == ["rye flour"]

    def broken(*args, **kwargs):
        raise build_mod.BuildError("The pages could not be read.")

    monkeypatch.setattr(build_mod, "build", broken)
    send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["rye flour", "spelt"]})
    call_command("runworker", "--once")
    kept = Brief.objects.get(id=brief_id)
    assert kept.status == "ready" and kept.error.startswith("The pages")
    assert kept.terms_added == ["rye flour"] and kept.terms_off == [names[1]]


def sign_in(client: Client, email: str, password: str = "wrong", **extra):
    client.get("/api/session")
    return client.post(
        "/api/login",
        data=json.dumps({"email": email, "password": password}),
        content_type="application/json",
        headers={"X-CSRFToken": client.cookies["csrftoken"].value},
        **extra,
    )


def test_sign_in_is_locked_after_repeated_failures(owner):
    send(owner, "post", "/api/logout")
    for _ in range(5):
        assert sign_in(owner, OWNER["email"]).status_code == 400
    # The right password does not get through either, or the wait would mean nothing.
    locked = sign_in(owner, OWNER["email"], OWNER["password"])
    assert locked.status_code == 429
    assert locked.json()["detail"] == "Too many sign-in attempts. Try again in 15 minutes."
    assert owner.get("/api/session").json().get("user") is None

    # Refused attempts are not counted, so the wait runs down rather than starting again.
    SignInAttempt.objects.update(at=timezone.now() - timedelta(minutes=14, seconds=30))
    assert sign_in(owner, OWNER["email"]).json()["detail"] == (
        "Too many sign-in attempts. Try again in 1 minute."
    )
    SignInAttempt.objects.update(at=timezone.now() - timedelta(minutes=16))
    assert sign_in(owner, OWNER["email"], OWNER["password"]).status_code == 200
    assert not SignInAttempt.objects.exists()


def test_a_successful_sign_in_resets_the_count(owner):
    send(owner, "post", "/api/logout")
    for _ in range(4):
        assert sign_in(owner, OWNER["email"]).status_code == 400
    assert sign_in(owner, OWNER["email"], OWNER["password"]).status_code == 200
    send(owner, "post", "/api/logout")
    for _ in range(4):
        assert sign_in(owner, OWNER["email"]).status_code == 400
    assert sign_in(owner, OWNER["email"], OWNER["password"]).status_code == 200


def test_a_lockout_does_not_reach_other_emails_or_say_who_has_an_account(owner):
    send(owner, "post", "/api/logout")
    # An email with no account is treated exactly like one with.
    for _ in range(5):
        assert sign_in(owner, "nobody@example.com").json() == {
            "detail": "That email and password do not match"
        }
    assert sign_in(owner, "nobody@example.com").status_code == 429
    assert sign_in(owner, OWNER["email"], OWNER["password"]).status_code == 200


def test_sign_in_is_limited_per_address_across_emails(owner, settings):
    settings.SIGN_IN_ATTEMPTS_PER_ADDRESS = 6
    send(owner, "post", "/api/logout")
    for n in range(6):
        assert sign_in(owner, f"guess{n}@example.com", REMOTE_ADDR="203.0.113.9").status_code == 400
    assert sign_in(owner, "guess6@example.com", REMOTE_ADDR="203.0.113.9").status_code == 429
    assert sign_in(owner, OWNER["email"], OWNER["password"], REMOTE_ADDR="203.0.113.9").status_code == 429
    # Someone else, somewhere else, is not held up.
    assert sign_in(owner, OWNER["email"], OWNER["password"], REMOTE_ADDR="203.0.113.10").status_code == 200
    # And their success does not clear the count for the address that was guessing.
    send(owner, "post", "/api/logout")
    assert sign_in(owner, "guess7@example.com", REMOTE_ADDR="203.0.113.9").status_code == 429


def test_forwarded_address_is_only_believed_behind_a_declared_proxy(settings):
    def address(forwarded: str, remote: str = "10.0.0.2") -> str:
        request = RequestFactory().get("/", REMOTE_ADDR=remote, headers={"X-Forwarded-For": forwarded})
        return throttle.client_address(request)

    assert address("198.51.100.7") == "10.0.0.2"
    settings.TRUSTED_PROXIES = 1
    # Only the entry our own proxy added counts. Anything before it came from the sender.
    assert address("1.2.3.4, 198.51.100.7") == "198.51.100.7"
    assert address("") == "10.0.0.2"
    settings.TRUSTED_PROXIES = 2
    assert address("1.2.3.4, 198.51.100.7, 10.0.0.1") == "198.51.100.7"
    settings.TRUSTED_PROXIES = 1
    # A request that reached the app straight from the internet, past the proxy, is
    # not believed: the peer is not on a network a proxy of ours sits on.
    assert address("198.51.100.7", remote="203.0.113.5") == "203.0.113.5"
    assert address("198.51.100.7", remote="127.0.0.1") == "198.51.100.7"
    settings.TRUSTED_PROXY_NETWORKS = ["192.0.2.10/32"]
    assert address("198.51.100.7", remote="10.0.0.2") == "10.0.0.2"
    assert address("198.51.100.7", remote="192.0.2.10") == "198.51.100.7"
    settings.TRUSTED_PROXIES = 0
    assert address("", remote="2001:db8:1:2:3:4:5:6") == "2001:db8:1:2::/64"
    assert address("", remote="::ffff:192.0.2.1") == "192.0.2.1"
    assert address("", remote="") == "unknown"


def test_seo_title_and_description_are_saved_and_scored_like_the_browser(owner, offline_builder):
    brief_id = make_ready_brief(owner)
    path = f"/api/briefs/{brief_id}/draft"
    data = owner.get(f"/api/briefs/{brief_id}").json()["data"]
    assert {"keyword_in_seo_title", "description_length"} <= {c["kind"] for c in data["checks"]}
    plain = send(owner, "put", path, {"doc": DOC, "revision": 0}).json()

    title, description = "Sourdough starter: feed it well", "How to keep a sourdough starter. " * 4
    saved = send(
        owner, "put", path, {"doc": DOC, "revision": 1, "seo_title": title, "description": description}
    )
    assert saved.status_code == 200, saved.content
    # The stored score is the one the scorer gives the browser for the same draft and fields.
    expected = scorer.score_doc(data, DOC, title, description)
    assert saved.json()["score"] == expected["score"] > plain["score"]
    draft = owner.get(f"/api/briefs/{brief_id}").json()["draft"]
    assert (draft["seo_title"], draft["description"]) == (title, description)

    # A client that sends only the document keeps both fields, and their points.
    text_only = send(owner, "put", path, {"doc": DOC, "revision": 2}).json()
    assert text_only["score"] == expected["score"]
    assert Draft.objects.get(brief_id=brief_id).seo_title == title

    too_long = {"doc": DOC, "revision": 3, "seo_title": "x" * 301}
    assert send(owner, "put", path, too_long).status_code in (400, 422)


def test_a_brief_built_before_the_fields_scores_as_it_did(owner, offline_builder):
    brief_id = make_ready_brief(owner)
    brief = Brief.objects.get(id=brief_id)
    # As builder 0.5 left it: no SEO title or description checks, and the old split.
    brief.data["checks"] = [c for c in brief.data["checks"] if c["kind"] not in META_KINDS]
    brief.data["weights"] = {"coverage": 0.7, "usage": 0.2, "structure": 0.1}
    brief.save()
    with_fields = {"doc": DOC, "revision": 0, "seo_title": "Sourdough starter", "description": "Starter."}
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", with_fields).json()
    assert saved["score"] == scorer.score_doc(brief.data, DOC)["score"]


META_KINDS = {"keyword_in_seo_title", "seo_title_length", "keyword_in_description", "description_length"}
