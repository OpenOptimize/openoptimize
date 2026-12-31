"""Shared writer links: revocation that cannot lose a race, the sidebar's origins, and
request limits. See SECURITY.md and docs/decisions/0014, 0028 and 0031."""

import threading

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from briefs import api as briefs_api
from briefs import uploads as briefs_uploads
from briefs.models import Brief, Draft, ShareLink, Upload

from .helpers import DOC, send
from .test_uploads import PNG

pytestmark = pytest.mark.django_db(transaction=True)

SIDEBAR = "https://n-abc123def456-0lu-script.googleusercontent.com"


def make_link(owner: Client, can_edit: bool = True, keyword: str = "sourdough starter") -> dict:
    made = send(owner, "post", "/api/briefs", {"keyword": keyword}).json()
    link = send(owner, "post", f"/api/briefs/{made['id']}/links", {"can_edit": can_edit}).json()
    return {"brief": made["id"], "id": link["id"], "token": link["token"]}


def save(client: Client, token: str, revision: int, **extra):
    return client.put(
        f"/api/shared/{token}/draft",
        data={"doc": DOC, "revision": revision},
        content_type="application/json",
        **extra,
    )


def upload(client: Client, token: str, **extra):
    return client.post(
        f"/api/shared/{token}/uploads",
        {"file": SimpleUploadedFile("gutter.png", PNG, content_type="image/png")},
        **extra,
    )


def revoke_after_lookup(monkeypatch, link_id: str) -> None:
    """The owner revokes the link just after a request has found it active."""
    found = briefs_api._link

    def then_revoked(*args) -> ShareLink:
        link = found(*args)
        ShareLink.objects.filter(id=link_id).update(revoked=timezone.now())
        return link

    monkeypatch.setattr(briefs_api, "_link", then_revoked)


# --- revocation takes effect at once ------------------------------------------------


def test_a_save_that_passed_the_link_check_is_refused_once_the_link_is_revoked(owner, monkeypatch):
    link = make_link(owner)
    revoke_after_lookup(monkeypatch, link["id"])

    response = save(Client(), link["token"], 0)

    assert response.status_code == 404
    assert response.json()["detail"] == "This link is no longer active"
    assert Draft.objects.get(brief_id=link["brief"]).revision == 0


def test_an_upload_that_passed_the_link_check_is_refused_once_the_link_is_revoked(owner, monkeypatch):
    link = make_link(owner)
    revoke_after_lookup(monkeypatch, link["id"])

    response = upload(Client(), link["token"])

    assert response.status_code == 404
    assert not Upload.objects.filter(brief_id=link["brief"]).exists()


def test_a_writer_brief_save_that_passed_the_check_is_refused_once_revoked(owner, monkeypatch):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    both = {"can_edit": True, "can_edit_brief": True}
    link = send(owner, "post", f"/api/briefs/{made['id']}/links", both).json()
    revoke_after_lookup(monkeypatch, link["id"])

    response = Client().put(
        f"/api/shared/{link['token']}/writer-brief",
        data={"doc": DOC, "revision": 0},
        content_type="application/json",
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "This link is no longer active"
    assert Brief.objects.get(id=made["id"]).writer_brief_revision == 0


def test_a_link_turned_view_only_after_lookup_cannot_save(owner, monkeypatch):
    link = make_link(owner)
    found = briefs_api._link

    def then_view_only(*args) -> ShareLink:
        found_link = found(*args)
        ShareLink.objects.filter(id=link["id"]).update(can_edit=False)
        return found_link

    monkeypatch.setattr(briefs_api, "_link", then_view_only)

    assert save(Client(), link["token"], 0).status_code == 403
    assert Draft.objects.get(brief_id=link["brief"]).revision == 0


def test_revoking_waits_for_a_save_already_writing_then_later_saves_are_refused(owner, monkeypatch):
    """A save in the middle of writing holds the link. The owner's revoke waits for it
    to finish, so once revoke answers, no earlier request can still land."""
    link = make_link(owner)
    Brief.objects.filter(id=link["brief"]).update(status=Brief.Status.READY, data={"terms": []})
    revoke_done = threading.Event()
    blocked_while_saving: list[bool] = []

    def revoke() -> None:
        try:
            ShareLink.objects.filter(id=link["id"]).update(revoked=timezone.now())
            revoke_done.set()
        finally:
            connection.close()

    def slow_score(data, doc, *seo):
        revoker = threading.Thread(target=revoke)
        revoker.start()
        # Give the revoke time to run. If it can finish now, nothing holds the link.
        revoke_done.wait(timeout=1.0)
        blocked_while_saving.append(not revoke_done.is_set())
        slow_score.revoker = revoker
        return {"score": 50, "words": 6, "scorer": "test"}

    monkeypatch.setattr(briefs_api.scorer, "score_doc", slow_score)

    writer = Client()
    assert save(writer, link["token"], 0).status_code == 200
    slow_score.revoker.join(timeout=5)

    assert blocked_while_saving == [True]
    assert revoke_done.is_set()
    assert save(writer, link["token"], 1).status_code == 404
    assert Draft.objects.get(brief_id=link["brief"]).revision == 1


# --- the Google Docs sidebar's origins ----------------------------------------------


@pytest.mark.parametrize(
    "origin",
    [
        "https://n-abc123def456-0lu-script.googleusercontent.com",
        "https://n-7wdm2lyqkzxnbxe3h5oqvjgrv4ce4fqyn4e5tsq-1lu-script.googleusercontent.com",
    ],
)
def test_the_apps_script_sandbox_origin_is_allowed(owner, origin):
    link = make_link(owner)
    got = Client().get(f"/api/shared/{link['token']}", HTTP_ORIGIN=origin)
    assert got.headers["Access-Control-Allow-Origin"] == origin


@pytest.mark.parametrize(
    "origin",
    [
        # Other Google-hosted content, not the Apps Script sandbox.
        "https://abc-dot-googledocs.usercontent.google.com",
        "https://lh3.googleusercontent.com",
        "https://doc-0s-docs.googleusercontent.com",
        "https://abc-script.googleusercontent.com",
        "https://n-abc123-script.googleusercontent.com",
        # Look-alikes.
        "https://n-abc123-0lu-script.googleusercontent.com.evil.example",
        "https://n-abc123-0lu-script.evil.googleusercontent.com",
        "https://n-abc_123-0lu-script.googleusercontent.com",
        "http://n-abc123-0lu-script.googleusercontent.com",
    ],
)
def test_other_google_hosted_origins_are_refused(owner, origin):
    link = make_link(owner)
    writer = Client()
    preflight = writer.options(
        f"/api/shared/{link['token']}/draft",
        HTTP_ORIGIN=origin,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="PUT",
        HTTP_ACCESS_CONTROL_REQUEST_PRIVATE_NETWORK="true",
    )
    assert preflight.status_code == 403
    assert "Access-Control-Allow-Private-Network" not in preflight.headers
    assert (
        "Access-Control-Allow-Origin"
        not in writer.get(f"/api/shared/{link['token']}", HTTP_ORIGIN=origin).headers
    )


def test_an_install_can_allow_exact_origins_only(owner, settings):
    settings.ADDON_APPS_SCRIPT_ORIGINS = False
    settings.ADDON_CORS_ORIGINS = ["https://n-mine0123-0lu-script.googleusercontent.com"]
    link = make_link(owner)
    writer = Client()

    refused = writer.get(f"/api/shared/{link['token']}", HTTP_ORIGIN=SIDEBAR)
    assert "Access-Control-Allow-Origin" not in refused.headers

    mine = "https://n-mine0123-0lu-script.googleusercontent.com"
    allowed = writer.get(f"/api/shared/{link['token']}", HTTP_ORIGIN=mine)
    assert allowed.headers["Access-Control-Allow-Origin"] == mine


def preflight(origin: str, token: str):
    return Client().options(
        f"/api/shared/{token}/draft",
        HTTP_ORIGIN=origin,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="PUT",
        HTTP_ACCESS_CONTROL_REQUEST_PRIVATE_NETWORK="true",
    )


def test_private_network_access_is_not_granted_unless_the_install_asks(owner):
    link = make_link(owner)
    answer = preflight(SIDEBAR, link["token"])
    assert answer.status_code == 204
    assert answer.headers["Access-Control-Allow-Origin"] == SIDEBAR
    assert "Access-Control-Allow-Private-Network" not in answer.headers


def test_private_network_access_can_be_turned_on_and_caches_see_it_varies(owner, settings):
    settings.ADDON_PRIVATE_NETWORK = True
    link = make_link(owner)
    answer = preflight(SIDEBAR, link["token"])
    assert answer.headers["Access-Control-Allow-Private-Network"] == "true"
    assert "Access-Control-Request-Private-Network" in answer.headers["Vary"]


# --- cache policy ---------------------------------------------------------------------

NO_STORE = "private, no-store"
REFUSED_ORIGIN = "https://evil.example"


def vary_of(response) -> set[str]:
    return {part.strip() for part in response.headers.get("Vary", "").split(",")}


@pytest.mark.parametrize("origin", [SIDEBAR, REFUSED_ORIGIN, None])
def test_a_shared_read_is_never_cached_and_always_varies_on_origin(owner, origin):
    link = make_link(owner)
    extra = {"HTTP_ORIGIN": origin} if origin else {}
    got = Client().get(f"/api/shared/{link['token']}", **extra)
    assert got.status_code == 200
    assert got.headers["Cache-Control"] == NO_STORE
    assert "Origin" in vary_of(got)


def test_a_view_only_link_reads_the_ai_answers_behind_the_facts(owner):
    """On purpose: a writer without an account can check a fact against what the answers said."""
    link = make_link(owner, can_edit=False)
    page = {"title": "Starters", "url": "https://bakery.example/starter"}
    answer = {"id": "ai_mode", "source": "ai_mode", "text": "Feed it daily.", "citations": [page]}
    fact = {"id": "fact-1", "text": "Feed it daily.", "samples": ["ai_mode"], "sources": ["ai_mode"]}
    Brief.objects.filter(id=link["brief"]).update(data={"ai": {"facts": [fact], "samples": [answer]}})
    assert Client().get(f"/api/shared/{link['token']}").json()["data"]["ai"]["samples"] == [answer]


@pytest.mark.parametrize("origin", [SIDEBAR, REFUSED_ORIGIN, None])
def test_a_shared_save_is_never_cached_and_always_varies_on_origin(owner, origin):
    link = make_link(owner)
    extra = {"HTTP_ORIGIN": origin} if origin else {}
    saved = save(Client(), link["token"], 0, **extra)
    assert saved.status_code == 200
    assert saved.headers["Cache-Control"] == NO_STORE
    assert "Origin" in vary_of(saved)


@pytest.mark.parametrize("origin", [SIDEBAR, REFUSED_ORIGIN, None])
def test_a_shared_link_that_does_not_work_is_never_cached_either(owner, origin):
    extra = {"HTTP_ORIGIN": origin} if origin else {}
    missing = Client().get("/api/shared/not-a-real-link", **extra)
    assert missing.status_code == 404
    assert missing.headers["Cache-Control"] == NO_STORE
    assert "Origin" in vary_of(missing)


def test_every_preflight_is_uncached_and_varies_on_origin(owner):
    link = make_link(owner)
    refused = preflight(REFUSED_ORIGIN, link["token"])
    allowed = preflight(SIDEBAR, link["token"])
    absent = Client().options(f"/api/shared/{link['token']}/draft")
    assert refused.status_code == 403 and allowed.status_code == 204
    for answer in (refused, allowed, absent):
        assert answer.headers["Cache-Control"] == NO_STORE
        assert "Origin" in vary_of(answer)


def test_an_upload_response_is_never_cached(owner):
    link = make_link(owner)
    made = upload(Client(), link["token"])
    assert made.status_code == 201
    assert made.headers["Cache-Control"] == NO_STORE


def test_a_shared_image_keeps_its_own_short_private_cache(owner):
    link = make_link(owner)
    writer = Client()
    made = upload(writer, link["token"]).json()
    got = writer.get(f"/api/shared/{link['token']}/uploads/{made['id']}")
    assert got.status_code == 200
    assert got.headers["Cache-Control"] == "private, max-age=300"


def test_a_refused_writer_brief_save_is_never_cached(owner):
    link = make_link(owner, can_edit=False)
    refused = Client().put(
        f"/api/shared/{link['token']}/writer-brief",
        data={"doc": DOC, "revision": 0},
        content_type="application/json",
    )
    assert refused.status_code == 403
    assert refused.headers["Cache-Control"] == NO_STORE


def test_other_api_routes_keep_their_own_cache_headers(owner):
    assert "no-store" not in owner.get("/api/briefs").headers.get("Cache-Control", "")


# --- request limits -----------------------------------------------------------------


def test_saves_through_one_link_are_limited_with_a_plain_message(owner, settings):
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "save": 3}
    link = make_link(owner)
    writer = Client()

    for revision in range(3):
        assert save(writer, link["token"], revision).status_code == 200
    refused = save(writer, link["token"], 3)

    assert refused.status_code == 429
    assert refused.json()["detail"].startswith("Too many changes through this link.")
    assert 1 <= int(refused.headers["Retry-After"]) <= settings.SHARED_LIMIT_WINDOW_SECONDS
    assert Draft.objects.get(brief_id=link["brief"]).revision == 3


def test_a_refused_request_stops_before_the_brief_or_draft_is_read(owner, settings):
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "read": 1, "save": 1}
    link = make_link(owner)
    writer = Client()
    assert writer.get(f"/api/shared/{link['token']}").status_code == 200
    assert save(writer, link["token"], 0).status_code == 200
    tables = (Brief._meta.db_table, Draft._meta.db_table)

    for request in (
        lambda: writer.get(f"/api/shared/{link['token']}"),
        lambda: save(writer, link["token"], 1),
    ):
        with CaptureQueriesContext(connection) as queries:
            assert request().status_code == 429
        read = [q["sql"] for q in queries if any(f'"{table}"' in q["sql"] for table in tables)]
        assert read == []


def test_the_limit_is_per_link(owner, settings):
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "save": 2}
    first, second = make_link(owner), make_link(owner, keyword="rye starter")
    writer = Client()

    assert [save(writer, first["token"], r).status_code for r in range(3)] == [200, 200, 429]
    assert save(writer, second["token"], 0).status_code == 200


def test_lookups_of_links_that_do_not_work_are_limited_per_address(owner, settings):
    settings.SHARED_MISSES_PER_ADDRESS = 3
    prober = Client()

    codes = [
        prober.get(f"/api/shared/not-a-token-{n}", REMOTE_ADDR="203.0.113.7").status_code for n in range(4)
    ]
    assert codes == [404, 404, 404, 429]
    refused = prober.get("/api/shared/not-a-token-9", REMOTE_ADDR="203.0.113.7")
    assert refused.json()["detail"].startswith("Too many tries with links that do not work.")
    assert "Retry-After" in refused.headers
    # A revoked link counts as a miss too, and says the same as an unknown one would.
    link = make_link(owner)
    ShareLink.objects.filter(id=link["id"]).update(revoked=timezone.now())
    assert prober.get(f"/api/shared/{link['token']}", REMOTE_ADDR="203.0.113.7").status_code == 429
    # Somewhere else is not held up.
    assert prober.get("/api/shared/not-a-token", REMOTE_ADDR="203.0.113.8").status_code == 404


def test_misses_from_a_shared_address_do_not_stop_writers_at_that_address(owner, settings):
    """One person at an office sends links that do not work until the office's address
    is refused for misses. Writers at the same office with working links continue."""
    settings.SHARED_MISSES_PER_ADDRESS = 2
    office = "203.0.113.7"
    first, second = make_link(owner), make_link(owner, keyword="rye starter")
    for n in range(5):
        Client().get(f"/api/shared/stale-{n}", REMOTE_ADDR=office)
    assert Client().get("/api/shared/stale-x", REMOTE_ADDR=office).status_code == 429

    for link in (first, second):
        writer = Client()
        assert writer.get(f"/api/shared/{link['token']}", REMOTE_ADDR=office).status_code == 200
        assert save(writer, link["token"], 0, REMOTE_ADDR=office).status_code == 200
        assert upload(writer, link["token"], REMOTE_ADDR=office).status_code == 201


def test_many_links_used_from_one_address_each_keep_their_own_budget(owner, settings):
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "read": 2}
    links = [make_link(owner, keyword=f"starter {n}") for n in range(4)]
    office = Client()

    codes = [
        office.get(f"/api/shared/{link['token']}", REMOTE_ADDR="203.0.113.7").status_code
        for link in links
        for _ in range(2)
    ]
    assert codes == [200] * 8


def test_reads_saves_and_uploads_have_separate_budgets(owner, settings):
    settings.SHARED_LIMITS = {"read": 1, "save": 1, "upload": 1}
    link = make_link(owner)
    writer = Client()

    assert writer.get(f"/api/shared/{link['token']}").status_code == 200
    assert writer.get(f"/api/shared/{link['token']}").status_code == 429
    assert save(writer, link["token"], 0).status_code == 200
    assert save(writer, link["token"], 1).status_code == 429
    assert upload(writer, link["token"]).status_code == 201
    assert upload(writer, link["token"]).status_code == 429


def test_a_refused_request_tells_the_sidebar_when_to_try_again(owner, settings):
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "save": 1}
    link = make_link(owner)
    writer = Client()

    save(writer, link["token"], 0, HTTP_ORIGIN=SIDEBAR)
    refused = save(writer, link["token"], 1, HTTP_ORIGIN=SIDEBAR)

    assert refused.status_code == 429
    assert refused.headers["Access-Control-Allow-Origin"] == SIDEBAR
    assert "Retry-After" in refused.headers["Access-Control-Expose-Headers"]


def test_the_default_limits_leave_room_for_steady_autosave(owner):
    """The editor saves about a second after typing stops. A minute of that from one
    tab, plus the page loading, stays well inside the defaults."""
    link = make_link(owner)
    writer = Client()

    assert writer.get(f"/api/shared/{link['token']}").status_code == 200
    codes = {save(writer, link["token"], revision).status_code for revision in range(60)}
    assert codes == {200}


# --- the brief's image quota --------------------------------------------------------


def test_uploads_at_the_same_time_through_two_links_cannot_pass_the_brief_quota(owner, settings, monkeypatch):
    """Both uploads would fit alone but not together. Each holds its own link, so only
    a lock on the brief stops both from reading the old total and both landing."""
    settings.MAX_UPLOAD_BYTES_PER_BRIEF = len(PNG) * 3 // 2
    first = make_link(owner)
    second_id = send(owner, "post", f"/api/briefs/{first['brief']}/links", {"can_edit": True}).json()["token"]
    held = briefs_uploads._held
    codes: list[int] = []

    def other_upload() -> None:
        try:
            codes.append(upload(Client(), second_id).status_code)
        finally:
            connection.close()

    def slow_held(brief) -> int:
        total = held(brief)
        if not hasattr(slow_held, "other"):
            slow_held.other = threading.Thread(target=other_upload)
            slow_held.other.start()
            # If the other upload is not held back, it reads the same total and lands.
            slow_held.other.join(timeout=1.0)
        return total

    monkeypatch.setattr(briefs_uploads, "_held", slow_held)

    codes.append(upload(Client(), first["token"]).status_code)
    slow_held.other.join(timeout=5)

    assert sorted(codes) == [201, 413]
    assert Upload.objects.filter(brief_id=first["brief"]).count() == 1
