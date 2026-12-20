"""Still more edge cases for exporting and deleting a workspace (decision 0040):
credentials in places a document allows, short install keys beside the archive's own
names, reset links made at the same moment, sign-ins and imports that race a delete,
and what the SQL guards must catch.

The concurrency tests use real threads, each with its own Postgres connection.
"""

import asyncio
import contextlib
import json
import threading
import time
from datetime import timedelta

import httpx
import pytest
from django.contrib.sessions.middleware import SessionMiddleware
from django.db import connection, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from accounts import api as accounts_api
from accounts.models import Membership, ResetLink, User, Workspace, hold_workspace
from briefs import api as briefs_api
from briefs import jobs
from briefs.models import Brief, Draft, Job, ShareLink, Upload
from briefs.uploads import link_key
from engine import fetch
from publicapi.models import ApiToken
from workspaces.delete import delete_workspace, lock
from workspaces.redact import Redactor

from .helpers import remove as remove_from
from .helpers import send
from .sqlguard import LockOrder, Scope, watching
from .test_url_import import ORIGINAL, PAGE
from .test_workspace_export_delete import PASSWORD, _export, _sign_in
from .test_workspace_export_delete_races import Worker, _plain, _web_only
from .test_workspace_export_delete_races import two_workspaces as _two_workspaces
from .test_workspace_export_delete_races import web as _web

two_workspaces = _two_workspaces
web = _web
_web_only = _web_only

pytestmark = pytest.mark.django_db(transaction=True)


def _markdown(files: dict[str, bytes], brief: Brief) -> str:
    return next(v for k, v in files.items() if k.startswith("drafts/") and str(brief.id) in k).decode()


def _save(client, brief: Brief, doc: dict) -> None:
    revision = Draft.objects.get(brief=brief).revision
    saved = send(client, "put", f"/api/briefs/{brief.id}/draft", {"doc": doc, "revision": revision})
    assert saved.status_code == 200, saved.content


def _paragraph(*nodes: dict) -> dict:
    return {"type": "doc", "content": [{"type": "paragraph", "content": list(nodes)}]}


# --- 1. an install key shaped like an id is still a secret in prose ----------------


def test_an_install_key_shaped_like_an_id_is_redacted_in_prose(owner, two_workspaces, monkeypatch):
    key = "12345678-0123-4567-89ab-000000000000"
    monkeypatch.setenv("FIRECRAWL_API_KEY", key)
    brief = Brief.objects.filter(workspace=two_workspaces["a"], keyword="alpha keyword").get()
    _save(owner, brief, _paragraph({"type": "text", "text": f"My configured key is {key}"}))
    files, _ = _export(owner)
    assert key.encode() not in files["drafts.json"]
    assert key not in _markdown(files, brief)


# --- 2. credentials in a document's keys, or wrapped in other inline nodes ---------


def test_a_credential_used_as_a_document_key_is_redacted(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    _, access = ApiToken.issue(a, "pasted", sam)
    share = ShareLink.objects.create(workspace=a, brief=brief).token
    doc = _paragraph({"type": "text", "text": "hello"})
    doc["content"][0]["attrs"] = {access: "x", share: "y", "textAlign": "left"}
    _save(owner, brief, doc)
    files, _ = _export(owner)
    for secret in (access, share):
        assert secret.encode() not in files["drafts.json"]
        assert secret.lower().encode() not in files["drafts.json"].lower()
    stored = next(d for d in json.loads(files["drafts.json"]) if d["brief"] == str(brief.id))["doc"]
    # Both values are still there, under keys that no longer hold the secrets.
    assert sorted(stored["content"][0]["attrs"].values()) == ["left", "x", "y"]


def test_a_credential_split_into_a_nested_inline_node_is_redacted(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    _, access = ApiToken.issue(a, "pasted", sam)
    _save(
        owner,
        brief,
        _paragraph(
            {"type": "text", "text": "key " + access[:7]},
            {"type": "inline", "content": [{"type": "text", "text": access[7:] + " end"}]},
        ),
    )
    files, _ = _export(owner)
    assert access[7:].encode() not in files["drafts.json"]
    markdown = _plain(_markdown(files, brief))
    assert access not in markdown and access[3:] not in markdown
    assert "end" in markdown


# --- 6. a short install key leaves the app's own names alone -----------------------


def test_short_install_keys_never_change_paths_or_node_types(owner, two_workspaces, monkeypatch):
    monkeypatch.setenv("FIRECRAWL_API_KEY", "png")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "text")
    brief = Brief.objects.filter(workspace=two_workspaces["a"], keyword="alpha keyword").get()
    _save(owner, brief, _paragraph({"type": "text", "text": "Plain words in a paragraph."}))
    files, _ = _export(owner)
    images = json.loads(files["images.json"])
    assert images
    for image in images:
        assert image["file"] in files, image["file"]
        assert image["kind"].startswith("image/")
    stored = next(d for d in json.loads(files["drafts.json"]) if d["brief"] == str(brief.id))["doc"]
    assert stored["content"][0]["content"][0]["type"] == "text"
    assert "Plain words in a paragraph." in _markdown(files, brief)


# --- 7. redaction takes time in proportion to the document -------------------------


def test_redaction_time_grows_with_the_document_not_its_square():
    def doc(count: int) -> dict:
        nodes = []
        for n in range(count):
            nodes.append({"type": "text", "text": f"oo_{n:040d} ", "marks": [{"type": "bold"}]})
        return _paragraph(*nodes)

    redactor = Redactor()

    def timed(count: int) -> float:
        value = doc(count)
        start = time.perf_counter()
        out = redactor.deep(value)
        took = time.perf_counter() - start
        assert "oo_0" not in json.dumps(out)
        return took

    timed(500)  # warm up
    small, large = timed(1000), timed(8000)
    # Eight times the nodes: linear is about eight times as long, quadratic sixty-four.
    assert large < small * 20 + 0.05, (small, large)


# --- 3. two owners making reset links for each other at once -----------------------


def test_owners_making_reset_links_for_each_other_at_once_never_deadlock(owner, two_workspaces, monkeypatch):
    a, sam, member = two_workspaces["a"], two_workspaces["sam"], two_workspaces["member"]
    Membership.objects.filter(user=member).update(role=Membership.Role.OWNER)
    # Each pauses with its locks taken, right before its link goes in, until the other is
    # there too or a few seconds pass. Taken out of order, they would then wait on each other.
    meet = threading.Barrier(2, timeout=3)
    real = ResetLink.objects.create

    def create(**kwargs):
        with contextlib.suppress(threading.BrokenBarrierError):
            meet.wait()
        return real(**kwargs)

    monkeypatch.setattr(ResetLink.objects, "create", create)
    one = Worker(lambda: accounts_api.make_reset_link(member, Workspace.objects.get(id=a.id), sam))
    two = Worker(lambda: accounts_api.make_reset_link(sam, Workspace.objects.get(id=a.id), member))
    one.start()
    two.start()
    assert one.outcome() is not None
    assert two.outcome() is not None


# --- 4. an owner demoted while their reset link is made gets none -------------------


def test_an_owner_demoted_while_making_a_reset_link_gets_none(owner, two_workspaces, monkeypatch):
    a, sam, member = two_workspaces["a"], two_workspaces["sam"], two_workspaces["member"]
    Membership.objects.filter(user=member).update(role=Membership.Role.OWNER)
    asking = _sign_in(member.email)
    before = set(ResetLink.objects.filter(user=sam).values_list("id", flat=True))
    real = accounts_api.make_reset_link

    def demoted_first(user, workspace, created_by):
        # Another owner demotes them after the first check, as the app does it.
        with transaction.atomic():
            hold_workspace(a.id)
            list(
                Membership.objects.select_for_update()
                .filter(organisation_id=a.organisation_id)
                .order_by("id")
            )
            Membership.objects.filter(organisation_id=a.organisation_id, user=member).update(
                role=Membership.Role.MEMBER
            )
        return real(user, workspace, created_by)

    monkeypatch.setattr(accounts_api, "make_reset_link", demoted_first)
    made = send(asking, "post", f"/api/people/{sam.id}/reset-link", {})
    assert made.status_code == 403, made.content
    assert set(ResetLink.objects.filter(user=sam).values_list("id", flat=True)) == before


# --- 5. signing in while the account's workspace is deleted -------------------------


def test_a_sign_in_whose_account_is_deleted_meanwhile_is_refused_cleanly(owner, two_workspaces, monkeypatch):
    a, member = two_workspaces["a"], two_workspaces["member"]
    real = briefs_api.authenticate

    def deleted_after_the_password(request, **kwargs):
        user = real(request, **kwargs)
        with transaction.atomic():
            delete_workspace(lock(a.id))
        return user

    monkeypatch.setattr(briefs_api, "authenticate", deleted_after_the_password)
    client = _client()
    got = send(client, "post", "/api/login", {"email": member.email, "password": PASSWORD})
    assert got.status_code == 400, got.content
    assert not User.objects.filter(id=member.id).exists()
    assert client.get("/api/session").json()["user"] is None


def test_a_sign_in_a_delete_lands_in_keeps_its_session_in_the_other_workspace(
    owner, two_workspaces, monkeypatch
):
    a, shared = two_workspaces["a"], two_workspaces["shared"]
    client = _sign_in(shared.email)
    real = SessionMiddleware.process_response

    def delete_then_store(self, request, response):
        if request.path == "/api/login":
            with transaction.atomic():
                delete_workspace(lock(a.id))
        return real(self, request, response)

    monkeypatch.setattr(SessionMiddleware, "process_response", delete_then_store)
    got = send(client, "post", "/api/login", {"email": shared.email, "password": PASSWORD})
    assert got.status_code == 200, got.content
    monkeypatch.undo()
    # Still in B: nothing of theirs went, so the sign-in stands and opens B (decision 0051).
    assert client.get("/api/session").json()["workspace"]["id"] == str(two_workspaces["b"].id)
    # The account is still B's, and signing in again works.
    assert _sign_in(shared.email).get("/api/briefs").status_code == 200


def _client():
    from django.test import Client

    client = Client(enforce_csrf_checks=True)
    client.get("/api/session")
    return client


def test_a_session_from_before_the_epoch_existed_still_signs_in(owner, two_workspaces):
    """Sessions made before accounts had an epoch were hashed as Django hashes them, and
    must keep working until something raises it."""
    sam = User.objects.get(id=two_workspaces["sam"].id)
    # Django's own hash, as it stood before the epoch was added.
    django_hash = salted_hmac(
        "django.contrib.auth.models.AbstractBaseUser.get_session_auth_hash", sam.password, algorithm="sha256"
    ).hexdigest()
    assert sam.session_epoch == 0
    assert sam.get_session_auth_hash() == django_hash
    sam.session_epoch = 1
    assert sam.get_session_auth_hash() != django_hash


# --- 8. an import whose requester leaves, or whose workspace goes while it looks up --


def test_an_import_whose_requester_left_during_the_read_fails(owner, two_workspaces, web, monkeypatch):
    _, requests, replies = web
    a, member = two_workspaces["a"], two_workspaces["member"]
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    brief = Brief.objects.create(workspace=a, status=Brief.Status.READY, keyword="starter")
    Draft.objects.create(workspace=a, brief=brief)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})

    async def removed(request):
        # Removed from the workspace while the plain read runs, as the app removes someone.
        def remove():
            try:
                remove_from(member.id, a.organisation_id)
            finally:
                connection.close()

        await asyncio.to_thread(remove)
        return httpx.Response(503)

    replies["/old"] = removed
    started = send(_sign_in(member.email), "post", f"/api/briefs/{brief.id}/draft/import", {"url": ORIGINAL})
    assert started.status_code == 202, started.content
    jobs.run_next()
    job = Job.objects.get(id=started.json()["id"])
    assert (job.status, job.error) == (Job.Status.FAILED, jobs.NO_ACCESS)
    assert "/v2/scrape" not in [r.url.path for r in requests]


def test_an_import_pays_nothing_if_its_workspace_goes_while_addresses_are_looked_up(
    owner, two_workspaces, web, monkeypatch
):
    _, requests, replies = web
    a = two_workspaces["a"]
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    brief = Brief.objects.create(workspace=a, status=Brief.Status.READY, keyword="starter")
    Draft.objects.create(workspace=a, brief=brief)
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    looked_up = fetch.socket.getaddrinfo
    deleted = []

    def lookup(host, port, *args, **kwargs):
        if host == "api.firecrawl.dev" and not deleted:
            deleted.append(True)

            def delete():
                try:
                    with transaction.atomic():
                        delete_workspace(lock(a.id))
                finally:
                    connection.close()

            worker = threading.Thread(target=delete)
            worker.start()
            worker.join(10)
        return looked_up(host, port, *args, **kwargs)

    monkeypatch.setattr(fetch.socket, "getaddrinfo", lookup)
    started = send(owner, "post", f"/api/briefs/{brief.id}/draft/import", {"url": ORIGINAL})
    assert started.status_code == 202, started.content
    jobs.run_next()
    assert deleted and not Workspace.objects.filter(id=a.id).exists()
    assert "/v2/scrape" not in [r.url.path for r in requests]


# --- 9. stale jobs are recovered while an export holds their workspace -------------


def test_a_stale_job_is_recovered_while_an_export_holds_its_workspace(owner, two_workspaces):
    a = two_workspaces["a"]
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    job = Job.objects.create(
        workspace=a, kind="import_page", payload={"brief_id": str(brief.id)}, status=Job.Status.RUNNING
    )
    Job.objects.filter(id=job.id).update(locked=timezone.now() - timedelta(days=1), attempts=1)
    holding, release = threading.Event(), threading.Event()

    def export_writing() -> None:
        # What an export does while it writes: the workspace held, key-shared.
        with transaction.atomic():
            assert hold_workspace(a.id)
            holding.set()
            assert release.wait(20)

    exporter = Worker(export_writing)
    exporter.start()
    assert holding.wait(10)
    try:
        moved = jobs.requeue_stale()
    finally:
        release.set()
        exporter.outcome()
    assert moved == 1
    assert Job.objects.get(id=job.id).status == Job.Status.QUEUED


# --- 10. what the SQL guards must catch ---------------------------------------------


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_catches_a_row_locked_after_a_later_step(owner, two_workspaces):
    a = two_workspaces["a"]
    first = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    second = Brief.objects.create(workspace=a, keyword="another", country="AU")
    draft = Draft.objects.get(brief=first)
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        Brief.objects.select_for_update().filter(workspace=a, id=first.id).values_list("id").first()
        Draft.objects.select_for_update().filter(workspace=a, id=draft.id).values_list("id").first()
        # A brief the transaction does not hold, after a draft: out of 0038's order.
        Brief.objects.select_for_update().filter(workspace=a, id=second.id).values_list("id").first()
    assert len(checker.problems) == 1


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_catches_accounts_out_of_order_across_statements(owner, two_workspaces):
    people = sorted([two_workspaces["sam"].id, two_workspaces["member"].id], key=str)
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        User.objects.select_for_update().filter(id=people[1]).values_list("id").first()
        User.objects.select_for_update().filter(id=people[0]).values_list("id").first()
    assert len(checker.problems) == 1
    fine = LockOrder()
    with watching(fine), transaction.atomic():
        User.objects.select_for_update().filter(id=people[0]).values_list("id").first()
        User.objects.select_for_update().filter(id=people[1]).values_list("id").first()
    assert fine.problems == []


def test_the_scope_check_catches_a_condition_an_or_bypasses(owner, two_workspaces):
    from django.db.models import Q

    a = two_workspaces["a"]
    scope = Scope(a)
    with scope.watch():
        list(Brief.objects.filter(Q(workspace=a) | Q(status=Brief.Status.READY)))
    assert len(scope.problems()) == 1
    fine = Scope(a)
    with fine.watch():
        list(Brief.objects.filter(Q(workspace=a) & (Q(status=Brief.Status.READY) | Q(keyword="x"))))
    assert fine.problems() == []


def test_the_scope_check_never_takes_an_organisation_for_a_workspace(owner, two_workspaces):
    a = two_workspaces["a"]
    scope = Scope(a)
    with scope.watch():
        list(Brief.objects.filter(workspace_id=a.organisation_id))
    assert len(scope.problems()) == 1


def test_the_scope_check_watches_other_threads(owner, two_workspaces):
    scope = Scope(two_workspaces["a"])
    with scope.watch():
        reader = Worker(lambda: list(Brief.objects.all()))
        reader.start()
        reader.outcome()
    assert len(scope.problems()) == 1


# --- an image's key or link key quoted in another brief's text is a secret ----------


def test_no_image_key_or_link_key_is_written_from_any_brief(owner, two_workspaces):
    x = Brief.objects.filter(workspace=two_workspaces["a"], keyword="alpha keyword").get()
    y_id = send(owner, "post", "/api/briefs", {"keyword": "another brief"}).json()["id"]
    y = Brief.objects.get(id=y_id)
    link = send(owner, "post", f"/api/briefs/{x.id}/links", {}).json()
    upload = Upload.objects.filter(brief=x).first()
    assert upload is not None
    link_id = ShareLink.objects.get(id=link["id"]).id
    by_link = link_key(upload.key, link_id)
    keyed = f"http://elsewhere.example/api/uploads/{upload.id}/{upload.key}"
    linked = f"http://elsewhere.example/api/uploads/{upload.id}/{link_id}/{by_link}"
    doc = _paragraph(
        {"type": "image", "attrs": {"src": keyed}},
        {"type": "text", "text": f"see {linked} and {keyed}"},
        {"type": "text", "text": "here", "marks": [{"type": "link", "attrs": {"href": linked}}]},
    )
    _save(owner, y, doc)
    revision = Brief.objects.get(id=y.id).writer_brief_revision
    send(owner, "put", f"/api/briefs/{y.id}/writer-brief", {"doc": doc, "revision": revision})
    files, _ = _export(owner)
    for name, data in files.items():
        for secret in (upload.key, by_link):
            for form in {secret, secret.replace("_", "\\_")}:
                assert form.encode() not in data, f"an image key was written to {name}"
