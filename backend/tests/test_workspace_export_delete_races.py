"""More edge cases for exporting and deleting a workspace (decision 0040): paid reads
that must not hang or pay after a delete, lock order against draft saves, sessions
that a sign-in stores while a delete runs, and credentials that formatting splits.

The concurrency tests use real threads, each with its own Postgres connection.
"""

import asyncio
import hashlib
import json
import re
import socket
import threading
import time

import httpx
import pytest
from django.conf import settings
from django.contrib.auth import authenticate, login
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.middleware import SessionMiddleware
from django.db import connection, transaction
from django.http import HttpRequest
from django.test import Client

from accounts import api as accounts_api
from accounts.models import Membership, User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Brief, Draft, Job, ShareLink, new_token
from engine import fetch
from workspaces import exports, redact
from workspaces.delete import delete_workspace, lock
from workspaces.models import WorkspaceExport
from workspaces.redact import Redactor

from .helpers import count_searches, send, work
from .sqlguard import LockOrder, Scope, watching
from .test_url_import import ORIGINAL, PAGE
from .test_url_import import web as _web
from .test_workspace_export_delete import PASSWORD, _export, _sign_in, start_export
from .test_workspace_export_delete import two_workspaces as _two_workspaces

two_workspaces = _two_workspaces
_REAL_LOOKUP = socket.getaddrinfo


@pytest.fixture
def web(_web_only, monkeypatch):
    """`test_url_import.web`, except that hosts it does not know, such as the database's
    (a name, not an address, in CI), are looked up for real: these tests' threads open
    database connections of their own while the page fetches are faked."""
    answers = _web_only[0]
    faked = fetch.socket.getaddrinfo

    def lookup(host, port, *args, **kwargs):
        if host in answers:
            return faked(host, port, **kwargs)
        return _REAL_LOOKUP(host, port, *args, **kwargs)

    monkeypatch.setattr(fetch.socket, "getaddrinfo", lookup)
    return _web_only


_web_only = _web

pytestmark = pytest.mark.django_db(transaction=True)


class Worker(threading.Thread):
    """`fn` on a thread of its own, with its own connection. Its result or its error is
    handed back by `outcome`, so a failure on the thread fails the test."""

    def __init__(self, fn) -> None:
        super().__init__(daemon=True)
        self.fn = fn
        self.pid: int | None = None
        self.value = None
        self.error: BaseException | None = None
        self.ready = threading.Event()

    def run(self) -> None:
        try:
            connection.ensure_connection()
            self.pid = connection.connection.info.backend_pid
            self.ready.set()
            self.value = self.fn()
        except BaseException as e:  # noqa: BLE001 - handed back to the test
            self.error = e
        finally:
            self.ready.set()
            connection.close()

    def outcome(self, timeout: float = 30):
        self.join(timeout)
        assert not self.is_alive(), "the thread did not finish"
        if self.error is not None:
            raise self.error
        return self.value


def blocked_by(waiter: Worker, holder_pid: int, timeout: float = 10) -> bool:
    """Wait until `waiter`'s connection waits on a lock that `holder_pid` holds, and say
    whether it does. Any other wait, or a wait on someone else, proves nothing."""
    assert waiter.ready.wait(timeout)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute("SELECT %s = ANY(pg_blocking_pids(%s))", [holder_pid, waiter.pid])
            if cursor.fetchone()[0]:
                return True
        if not waiter.is_alive():
            return False
        time.sleep(0.05)
    return False


def _delete(client: Client, workspace: Workspace):
    return send(
        client, "post", "/api/workspace/delete", {"workspace": str(workspace.id), "name": workspace.name}
    )


def hash_share_token(token: str) -> str:
    """How a share link token is looked up (decision 0042)."""
    return hashlib.sha256(token.encode()).hexdigest()


def _plain(text: str) -> str:
    """What a reader sees in Markdown: no escapes, no emphasis marks."""
    return re.sub(r"[\\*_`]", "", text)


# --- 1. a failed paid read never waits on its own lock ----------------------------


@pytest.mark.parametrize("failure", ["no key", "provider error", "timeout"])
def test_a_failed_paid_read_finishes_with_its_lock_already_held(web, monkeypatch, failure):
    _, requests, replies = web
    replies["/old"] = httpx.Response(503)
    if failure == "no key":
        monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    else:
        monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
        replies["/v2/scrape"] = (
            httpx.Response(500) if failure == "provider error" else httpx.ReadTimeout("too slow")
        )
    asked = []
    reader = Worker(lambda: fetch.fetch(ORIGINAL, before_paying=lambda: asked.append(True)))
    reader.start()
    got = reader.outcome(timeout=10)
    assert asked == [True]
    assert got.html is None and got.error
    # The failure is kept for the next build, as an unpaid read's is.
    assert fetch.cache.get("page", fetch.cache_key(ORIGINAL))["error"]


# --- 2. a delete takes decision 0038's rows in 0038's order ------------------------


def test_a_draft_save_and_a_workspace_delete_never_deadlock(owner, two_workspaces):
    a = two_workspaces["a"]
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    draft = Draft.objects.get(brief=brief)
    locked_brief, go_on = threading.Event(), threading.Event()

    def save() -> None:
        # The order a save takes: the brief, then its draft.
        with transaction.atomic():
            Brief.objects.select_for_update().filter(workspace=a, id=brief.id).values_list("id").first()
            locked_brief.set()
            assert go_on.wait(10)
            Draft.objects.select_for_update().filter(workspace=a, id=draft.id).values_list("id").first()

    saver = Worker(save)
    saver.start()
    assert locked_brief.wait(10)

    def delete() -> None:
        with transaction.atomic():
            delete_workspace(lock(a.id))

    deleter = Worker(delete)
    deleter.start()
    # The delete waits for the save's brief before it touches the draft.
    assert blocked_by(deleter, saver.pid)
    go_on.set()
    saver.outcome()
    deleter.outcome()
    assert not Workspace.objects.filter(id=a.id).exists()


# --- 3. a credential split by formatting is still found ---------------------------


def test_a_credential_split_by_formatting_is_redacted_in_json_and_markdown(owner, two_workspaces):
    a = two_workspaces["a"]
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    access = "oo_" + "A" * 40
    share = ShareLink.objects.create(workspace=a, brief=brief).token
    assert share
    paragraph = [
        {"type": "text", "text": "key " + access[:9]},
        {"type": "text", "text": access[9:] + " bold", "marks": [{"type": "bold"}]},
        {"type": "text", "text": " link " + share[:5]},
        {"type": "text", "text": share[5:20], "marks": [{"type": "italic"}]},
        {"type": "text", "text": share[20:] + " end"},
    ]
    Draft.objects.filter(brief=brief).update(
        doc={"type": "doc", "content": [{"type": "paragraph", "content": paragraph}]}
    )
    files, _ = _export(owner)

    drafts = json.loads(files["drafts.json"])
    stored = next(d for d in drafts if d["brief"] == str(brief.id))["doc"]
    visible = "".join(n["text"] for n in stored["content"][0]["content"])
    markdown = next(v for k, v in files.items() if k.startswith("drafts/") and str(brief.id) in k).decode()
    for text in (visible, _plain(markdown)):
        assert access not in text and access[3:] not in text
        assert share not in text
        assert text.count("redacted") == 2 and "end" in text
    # Each piece keeps its own formatting.
    assert any(n.get("marks") for n in stored["content"][0]["content"])


# --- 4. a short install key leaves the archive's structure alone ------------------


def test_a_short_install_key_never_breaks_the_archive(owner, two_workspaces, monkeypatch):
    a = two_workspaces["a"]
    monkeypatch.setenv("FIRECRAWL_API_KEY", "1234")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "65")
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    Draft.objects.filter(brief=brief).update(revision=1234, description="my key is 1234")
    files, _ = _export(owner)
    for name, data in files.items():
        if name.endswith(".json"):
            json.loads(data)  # every JSON file still parses
    drafts = json.loads(files["drafts.json"])
    mine = next(d for d in drafts if d["brief"] == str(brief.id))
    assert mine["revision"] == 1234
    assert mine["description"] == "my key is redacted"
    assert json.loads(files["workspace.json"])["score_split"]["coverage"] == 65
    # Images are still where the drafts point.
    images = json.loads(files["images.json"])
    assert images and all(image["file"] in files for image in images)


# --- 5. a sign-in in flight does not outlive the delete ---------------------------


def test_a_sign_in_stored_after_the_delete_opens_the_other_workspace(owner, two_workspaces):
    a, shared = two_workspaces["a"], two_workspaces["shared"]
    # The sign-in has checked the password; its session is not stored yet.
    user = authenticate(None, username=shared.email, password=PASSWORD)
    assert user is not None
    with transaction.atomic():
        delete_workspace(lock(a.id))
    assert User.objects.filter(id=shared.id, is_active=True).exists()  # kept for B

    request = HttpRequest()
    request.session = SessionStore()
    login(request, user)
    request.session.save()
    late = Client()
    late.cookies[settings.SESSION_COOKIE_NAME] = request.session.session_key
    # Kept for B, and still signed in there: only people left with nowhere to work are
    # signed out (decision 0051).
    assert late.get("/api/session").json()["workspace"]["id"] == str(two_workspaces["b"].id)
    assert late.get("/api/briefs").status_code == 200
    # Signing in again afterwards works: the account is still B's.
    assert _sign_in(shared.email).get("/api/briefs").status_code == 200


# --- 6. the archive and its job are settled together ------------------------------


def test_a_failed_clean_up_after_an_export_leaves_it_and_its_job_done(owner, two_workspaces, monkeypatch):
    def broken(*args):
        raise RuntimeError("clean-up failed")

    monkeypatch.setattr(exports, "replace_older", broken)
    asked = start_export(owner)
    assert asked.status_code == 202
    jobs.run_next()
    export = WorkspaceExport.objects.get(id=asked.json()["id"])
    job = Job.objects.get(kind=exports.JOB_KIND)
    assert export.status == WorkspaceExport.Status.READY
    assert job.status == Job.Status.DONE


def test_an_archive_left_behind_by_a_failed_clean_up_goes_with_housekeeping(
    owner, two_workspaces, monkeypatch
):
    first = start_export(owner).json()
    jobs.run_next()
    monkeypatch.setattr(exports, "replace_older", lambda *args: 0)
    second = start_export(owner).json()
    jobs.run_next()
    assert WorkspaceExport.objects.filter(id=first["id"]).exists()
    exports.purge_expired()
    assert not WorkspaceExport.objects.filter(id=first["id"]).exists()
    assert WorkspaceExport.objects.get(id=second["id"]).status == WorkspaceExport.Status.READY


# --- 7. redaction costs the same however many links a workspace has ---------------


class _Compared(str):
    """A share link's hash that takes a step to compare, so a search through a list of
    them, which is one step to Python, is counted link by link."""

    __hash__ = str.__hash__

    def __eq__(self, other: object) -> bool:
        return str.__eq__(self, other)


def test_redaction_work_does_not_grow_with_the_number_of_share_links(monkeypatch):
    text = ("A sentence about sourdough starters and flour. " * 6000)[:250_000]
    token = new_token()
    text = text[:1000] + token + text[1000:]

    count_searches(monkeypatch, redact)

    def steps(count: int) -> int:
        hashes = [_Compared(hash_share_token(new_token().lower())) for _ in range(count)]
        hashes.append(_Compared(hash_share_token(token.lower())))
        redactor = Redactor(hashes)
        count_searches(monkeypatch, redactor)
        done, out = work(lambda: redactor.text(text))
        assert token not in out
        return done

    steps(10)  # so a pattern Python compiles once and keeps is ready before counting
    few, many = steps(10), steps(3000)
    # The same text is the same work. Two links could need one comparison more, if Python
    # happened to give their hashes the same number.
    assert many < few * 1.01, (few, many)


# --- 8. an import pays for nothing once its brief has gone ------------------------


def test_an_import_does_not_pay_once_its_workspace_is_deleted(owner, two_workspaces, web, monkeypatch):
    _, requests, replies = web
    a = two_workspaces["a"]
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    brief = Brief.objects.create(workspace=a, status=Brief.Status.READY, keyword="starter")
    Draft.objects.create(workspace=a, brief=brief)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})

    async def deleted_meanwhile(request):
        # The owner deletes the workspace while the plain read is under way.
        def delete():
            try:
                with transaction.atomic():
                    delete_workspace(lock(a.id))
            finally:
                connection.close()

        await asyncio.to_thread(delete)
        return httpx.Response(503)

    replies["/old"] = deleted_meanwhile
    started = send(owner, "post", f"/api/briefs/{brief.id}/draft/import", {"url": ORIGINAL})
    assert started.status_code == 202, started.content
    jobs.run_next()
    assert not Workspace.objects.filter(id=a.id).exists()
    assert "/v2/scrape" not in [r.url.path for r in requests]


# --- 9. a reset link for someone who has gone -------------------------------------


def test_a_reset_link_is_not_made_once_the_workspace_has_gone(owner, two_workspaces):
    a, member, sam = two_workspaces["a"], two_workspaces["member"], two_workspaces["sam"]
    stale_workspace, stale_member = Workspace.objects.get(id=a.id), User.objects.get(id=member.id)
    with transaction.atomic():
        delete_workspace(lock(a.id))
    assert accounts_api.make_reset_link(stale_member, stale_workspace, sam) is None


def test_a_reset_link_is_not_made_for_someone_removed_meanwhile(owner, two_workspaces):
    a, b, shared = two_workspaces["a"], two_workspaces["b"], two_workspaces["shared"]
    # Still active (B has them), no longer in A: removed as the app removes someone.
    with transaction.atomic():
        assert hold_workspace(a.id)
        list(
            Membership.objects.select_for_update().filter(organisation_id=a.organisation_id).values_list("id")
        )
        User.objects.select_for_update().filter(id=shared.id).first()
        shared.memberships.filter(organisation_id=a.organisation_id).delete()
    assert accounts_api.make_reset_link(shared, Workspace.objects.get(id=a.id), None) is None
    assert accounts_api.make_reset_link(shared, Workspace.objects.get(id=b.id), None) is not None


# --- 10. a reset or invite response and a delete in either order -------------------


@pytest.mark.parametrize("when", ["before the response is stored", "after it is stored"])
def test_a_reset_and_a_delete_in_either_order(owner, two_workspaces, monkeypatch, when):
    a, member, sam = two_workspaces["a"], two_workspaces["member"], two_workspaces["sam"]
    token, _ = accounts_api.make_reset_link(member, a, sam)
    real = SessionMiddleware.process_response

    def delete_then_store(self, request, response):
        if request.path.startswith("/api/access/reset/") and request.method == "POST":
            with transaction.atomic():
                delete_workspace(lock(a.id))
        return real(self, request, response)

    if when == "before the response is stored":
        monkeypatch.setattr(SessionMiddleware, "process_response", delete_then_store)
    client = Client(enforce_csrf_checks=True)
    used = send(client, "post", f"/api/access/reset/{token}", {"password": PASSWORD + "x"})
    assert used.status_code == 200, used.content
    if when == "after it is stored":
        with transaction.atomic():
            delete_workspace(lock(a.id))
    assert not Workspace.objects.filter(id=a.id).exists()
    assert client.get("/api/session").json()["user"] is None


# --- 12. the guards catch what the review showed they missed ----------------------


def test_the_scope_check_catches_a_join_held_to_another_workspace(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    scope = Scope(a)
    with scope.watch():
        list(Draft.objects.filter(workspace=a, brief__workspace=b).select_related("brief"))
    assert len(scope.problems()) == 1
    fine = Scope(a)
    with fine.watch():
        list(Draft.objects.filter(workspace=a, brief__workspace=a).select_related("brief"))
    assert fine.problems() == []


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_knows_decision_0038s_order_within_step_four(owner, two_workspaces):
    a = two_workspaces["a"]
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        list(Draft.objects.select_for_update().filter(workspace=a).values_list("id"))
        list(Brief.objects.select_for_update().filter(workspace=a).values_list("id"))
    assert len(checker.problems) == 1


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_watches_other_threads_and_account_order(owner, two_workspaces):
    a = two_workspaces["a"]
    checker = LockOrder()

    def out_of_order() -> None:
        with transaction.atomic():
            list(Draft.objects.select_for_update().filter(workspace=a).values_list("id"))
            list(Brief.objects.select_for_update().filter(workspace=a).values_list("id"))

    with watching(checker):
        worker = Worker(out_of_order)
        worker.start()
        worker.outcome()
        with transaction.atomic():
            ids = list(User.objects.values_list("id", flat=True))
            list(User.objects.select_for_update().filter(id__in=ids).order_by("-email").values_list("id"))
    assert len(checker.problems) == 2


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_only_lets_a_step_be_taken_again_for_rows_it_holds(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        Workspace.objects.select_for_update().filter(id=a.id).first()
        list(Brief.objects.select_for_update().filter(workspace=a).values_list("id"))
        Workspace.objects.select_for_update().filter(id=b.id).first()  # another workspace, late
    assert len(checker.problems) == 1


def test_a_workspace_delete_passes_the_suite_wide_lock_order_check(owner, two_workspaces):
    # The autouse check (decision 0040, with 0038's order inside step 4) runs on this.
    with transaction.atomic():
        delete_workspace(lock(two_workspaces["a"].id))


def test_a_reset_link_made_under_the_lock_order_check(owner, two_workspaces):
    a, member, sam = two_workspaces["a"], two_workspaces["member"], two_workspaces["sam"]
    assert accounts_api.make_reset_link(member, a, sam) is not None
