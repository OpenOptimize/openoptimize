"""Edge cases for exporting and deleting a workspace (decision 0040): odd documents,
pasted credentials, and work that runs at the same moment as an export or a delete.

The concurrency tests use real threads, each with its own Postgres connection, so
the locks and snapshots are Postgres's own.
"""

import io
import json
import threading
import time
import zipfile
from datetime import timedelta
from http.cookies import SimpleCookie

import httpx
import pytest
from django.contrib.auth import get_user
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.db import IntegrityError, connection, transaction
from django.http import HttpRequest
from django.test import Client
from django.utils import timezone

from accounts import api as accounts_api
from accounts.models import Invite, Membership, ResetLink, User, Workspace, hold_workspace, new_link_token
from briefs import jobs
from briefs.models import Brief, Draft, Job, ShareLink, Upload
from engine import build as engine_build
from engine import fetch, serp
from publicapi.models import ApiToken
from workspaces import archive, exports
from workspaces import delete as delete_module
from workspaces import markdown as markdown_module
from workspaces.delete import delete_workspace, lock
from workspaces.markdown import UNCONVERTED, to_markdown
from workspaces.models import ExportPart, WorkspaceExport

from .helpers import remove, send, without_workspace_keys
from .test_url_import import ORIGINAL, PAGE
from .test_url_import import web as _web
from .test_workspace_export_delete import PASSWORD, _export, _person, _sign_in, start_export
from .test_workspace_export_delete import two_workspaces as _two_workspaces

# The same two workspaces as the main tests, found by pytest under this name.
two_workspaces = _two_workspaces
web = _web

pytestmark = pytest.mark.django_db(transaction=True)


def _in_thread(fn):
    """Run `fn` on its own thread and database connection."""
    result: dict = {}

    def target():
        try:
            connection.ensure_connection()
            result["pid"] = connection.connection.info.backend_pid
            result["value"] = fn()
        except BaseException as e:  # noqa: BLE001 - handed back to the test
            result["error"] = e
        finally:
            connection.close()

    thread = threading.Thread(target=target)
    thread.start()
    return thread, result


def _waiting_on_a_lock(result: dict, holder: dict | None = None, timeout: float = 10) -> bool:
    """Wait until the connection of the thread `result` belongs to is blocked on a lock
    that `holder`'s connection holds (by default, the test's own), and say whether it is.
    Waiting on anything else, or on someone else, proves nothing about this order."""
    if holder is None:
        connection.ensure_connection()
        holder_pid = connection.connection.info.backend_pid
    else:
        deadline = time.monotonic() + timeout
        while holder.get("pid") is None and time.monotonic() < deadline:
            time.sleep(0.01)
        holder_pid = holder.get("pid")
        assert holder_pid is not None, holder
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pid = result.get("pid")
        if pid is not None:
            with connection.cursor() as cursor:
                # Inside a transaction, Postgres keeps showing the activity it first saw.
                cursor.execute("SELECT pg_stat_clear_snapshot()")
                cursor.execute("SELECT %s = ANY(pg_blocking_pids(%s))", [holder_pid, pid])
                if cursor.fetchone()[0]:
                    return True
        if "value" in result or "error" in result:
            return False
        time.sleep(0.05)
    return False


def live_sessions() -> list[str]:
    """The ids of the accounts whose stored sessions would still sign a browser in."""
    live = []
    for stored in Session.objects.all():
        request = HttpRequest()
        request.session = SessionStore(session_key=stored.session_key)
        user = get_user(request)
        if user.is_authenticated:
            live.append(str(user.pk))
    return live


def _finished(thread: threading.Thread, timeout: float = 30) -> None:
    thread.join(timeout)
    assert not thread.is_alive(), "the thread did not finish"


def _invite(workspace: Workspace, email: str, by: User, **extra) -> str:
    token, token_hash = new_link_token()
    Invite.objects.create(
        workspace=workspace,
        email=email,
        token_hash=token_hash,
        created_by=by,
        expires=timezone.now() + timedelta(days=7),
        **extra,
    )
    return token


def _accept(token: str):
    client = Client(enforce_csrf_checks=True)
    return send(client, "post", f"/api/access/invite/{token}", {"name": "Joiner", "password": PASSWORD})


def _sessions_of(user_id) -> int:
    return sum(1 for s in Session.objects.all() if s.get_decoded().get("_auth_user_id") == str(user_id))


def _delete(client: Client, workspace: Workspace, name: str | None = None):
    body = {"workspace": str(workspace.id), "name": workspace.name if name is None else name}
    return send(client, "post", "/api/workspace/delete", body)


# --- who keeps an account ---------------------------------------------------------


def test_an_account_another_workspace_still_names_is_kept(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    # Wrote in B and asked for an export there, was removed from B, then joined A.
    wanderer = _person(a, "wanderer@example.com")
    Brief.objects.create(workspace=b, keyword="by wanderer", country="AU", created_by=wanderer)
    export = WorkspaceExport.objects.create(
        workspace=b, requested_by=wanderer, status=WorkspaceExport.Status.READY
    )
    ExportPart.objects.create(workspace=b, export=export, number=0, data=b"part")

    assert _delete(owner, a).status_code == 204

    assert User.objects.filter(id=wanderer.id).exists()
    assert Brief.objects.get(keyword="by wanderer").created_by_id == wanderer.id
    assert ExportPart.objects.filter(export=export).exists()


def test_a_member_removed_before_writing_anything_does_not_block_setup(owner):
    a = Workspace.objects.get()
    sam = User.objects.get()
    removed = User.objects.create_user("removed@example.com", PASSWORD, name="Removed", is_active=False)
    _invite(a, "removed@example.com", sam, accepted=timezone.now(), accepted_by=removed)

    assert _delete(owner, a).status_code == 204

    assert not User.objects.exists()
    assert send(Client(enforce_csrf_checks=True), "get", "/api/session").json()["setup_needed"] is True


def test_an_invite_never_accepted_touches_nobody(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    # A's owner invited B's owner and someone with no workspace. Neither accepted.
    bravo = _sign_in("bravo@example.com")
    stranger = User.objects.create_user("stranger@example.com", PASSWORD, name="Stranger", is_active=False)
    _invite(a, "bravo@example.com", sam)
    _invite(a, "stranger@example.com", sam, revoked=timezone.now())
    _invite(a, "stranger@example.com", sam)
    Invite.objects.filter(email="stranger@example.com", revoked__isnull=True).update(
        expires=timezone.now() - timedelta(days=1)
    )

    assert _delete(owner, a).status_code == 204

    assert bravo.get("/api/session").json()["user"]["email"] == "bravo@example.com"
    assert User.objects.filter(id=stranger.id).exists()


def test_an_invite_accepted_elsewhere_during_a_delete_can_be_accepted_again(
    owner, two_workspaces, monkeypatch
):
    a, b = two_workspaces["a"], two_workspaces["b"]
    # Was in A only. Signed in, accepts an invite to B while A is being deleted (decision
    # 0051: a login accepts as itself). A's delete takes the login with it, so the accept
    # can't join a login that is gone; it says so, and the invite still works.
    wanderer = _person(a, "wanderer@example.com")
    # Made by B's owner: an invite ends with its maker's right to make it.
    token = _invite(b, "wanderer@example.com", two_workspaces["b_owner"])
    signed_in = _sign_in("wanderer@example.com")
    accepted: dict = {}
    real_still_needed = delete_module.still_needed

    def accept_meanwhile(user_ids):
        # After A has decided whom to look at, before it decides whom to keep.
        thread, result = _in_thread(lambda: send(signed_in, "post", f"/api/access/invite/{token}", {}))
        accepted.update(thread=thread, result=result)
        assert _waiting_on_a_lock(result), result  # waits for A's delete to finish
        return real_still_needed(user_ids)

    monkeypatch.setattr(delete_module, "still_needed", accept_meanwhile)
    with transaction.atomic():
        delete_workspace(lock(a.id))
    _finished(accepted["thread"])

    assert "error" not in accepted["result"], accepted["result"]
    refused = accepted["result"]["value"]
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Your login was deleted. Open the invite again to make a new one."
    assert not User.objects.filter(id=wanderer.id).exists()

    assert _accept(token).status_code == 200
    joined = User.objects.get(email="wanderer@example.com")
    assert (
        joined.is_active
        and Membership.objects.filter(user=joined, organisation_id=b.organisation_id).exists()
    )


def test_two_workspaces_deleted_at_once_leave_no_account_behind(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    both = _person(a, "both@example.com")
    _person(b, "both@example.com")
    bravo = _sign_in("bravo@example.com")

    with transaction.atomic():
        delete_workspace(lock(a.id))
        # B's delete starts before A's commits. It must see A's result, not what was before.
        other, result = _in_thread(lambda: _delete(bravo, b))
        assert _waiting_on_a_lock(result), result
    _finished(other)

    assert "error" not in result, result
    assert result["value"].status_code == 204
    assert not User.objects.filter(id=both.id).exists()
    assert not User.objects.exists()
    assert send(Client(enforce_csrf_checks=True), "get", "/api/session").json()["setup_needed"] is True


# --- which workspace is deleted --------------------------------------------------


def test_a_stale_tab_cannot_delete_another_workspace_with_the_same_name(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    Workspace.objects.filter(id=b.id).update(name=a.name)
    # A's delete dialog, sent from a browser now signed in to B.
    bravo = _sign_in("bravo@example.com")
    res = send(bravo, "post", "/api/workspace/delete", {"workspace": str(a.id), "name": a.name})
    assert res.status_code == 409
    assert Workspace.objects.filter(id__in=[a.id, b.id]).count() == 2


def test_a_row_in_another_workspace_tied_to_this_one_stops_the_delete(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    a_brief = two_workspaces["filled_a"]["brief"]
    with without_workspace_keys("briefs_sharelink"):
        # Rows that say they are B's but point at A's brief and A's export.
        stray = ShareLink.objects.create(workspace=b, brief=a_brief, label="stray")
        export = WorkspaceExport.objects.create(workspace=a, requested_by=two_workspaces["sam"])
        part = ExportPart.objects.create(workspace=b, export=export, number=0, data=b"x")
        counts = {m: m.objects.count() for m in (Brief, Draft, ShareLink, ExportPart, Workspace)}

        res = _delete(owner, a)

        assert res.status_code == 409
        assert "nothing was deleted" in res.json()["detail"]
        assert (
            ShareLink.objects.filter(id=stray.id).exists() and ExportPart.objects.filter(id=part.id).exists()
        )
        assert {m: m.objects.count() for m in counts} == counts


# --- odd documents -----------------------------------------------------------------


def _heading(level) -> dict:
    return {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": "x"}]}
        ],
    }


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (10_000, "###### x"),
        (0, "# x"),
        (-5, "# x"),
        (3.7, "### x"),
        ("4", "#### x"),
        ("abc", "## x"),
        (None, "## x"),
        ([1], "## x"),
        (True, "## x"),
    ],
)
def test_heading_levels_are_kept_between_one_and_six(level, expected):
    assert to_markdown(_heading(level)).strip() == expected


def test_a_malformed_document_still_gives_markdown():
    deep: dict = {"type": "paragraph", "content": [{"type": "text", "text": "x"}]}
    for _ in range(5_000):
        deep = {"type": "blockquote", "content": [deep]}
    item = {
        "type": "listItem",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": "a"}]}],
    }
    odd = [
        {"type": "doc", "content": [deep]},
        {"type": "doc", "content": "not a list"},
        {"type": "doc", "content": [{"type": "orderedList", "attrs": {"start": "x"}, "content": [item]}]},
        {"type": "doc", "content": [{"type": "orderedList", "attrs": {"start": 10**12}, "content": [item]}]},
        {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": 5}]}]},
    ]
    for doc in odd:
        markdown = to_markdown(doc)
        assert isinstance(markdown, str) and len(markdown) < 100_000


def test_an_odd_draft_does_not_stop_the_export(owner, two_workspaces):
    Draft.objects.filter(workspace=two_workspaces["a"]).update(doc=_heading(10**9))
    files, _ = _export(owner)
    assert any(name.startswith("drafts/") and b"###### x" in data for name, data in files.items())


def test_nested_inline_nodes_are_escaped_once():
    text = {"type": "text", "text": "a\\b"}
    node: dict = text
    for _ in range(18):
        node = {"type": "span", "content": [node]}
    doc = {"type": "doc", "content": [{"type": "paragraph", "content": [node]}]}
    assert to_markdown(doc).strip() == "a\\\\b"


def test_deep_nesting_gives_the_note_not_a_huge_file():
    node: dict = {"type": "text", "text": "x\\" * 100}
    for _ in range(200):
        node = {"type": "span", "content": [node, node]}
    doc = {"type": "doc", "content": [{"type": "paragraph", "content": [node]}]}
    assert to_markdown(doc).strip() == UNCONVERTED


def test_a_ragged_table_grows_with_its_cells_not_its_widest_row():
    cell = {
        "type": "tableCell",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": "c"}]}],
    }
    narrow = {"type": "tableRow", "content": [cell]}
    wide = {"type": "tableRow", "content": [cell] * 2_000}
    doc = {"type": "doc", "content": [{"type": "table", "content": [wide] + [narrow] * 2_000}]}
    source = len(json.dumps(doc))
    markdown = to_markdown(doc)
    assert len(markdown) < source
    assert markdown.count("\n") >= 2_000


def test_a_mark_repeated_thousands_of_times_is_written_once():
    text = {"type": "text", "text": "x", "marks": [{"type": "bold"}] * 50_000}
    doc = {"type": "doc", "content": [{"type": "paragraph", "content": [text]}]}
    assert to_markdown(doc).strip() == "**x**"


def test_a_very_long_document_gives_the_note(monkeypatch):
    monkeypatch.setattr(markdown_module, "MAX_OUTPUT", 1_000)
    para = {"type": "paragraph", "content": [{"type": "text", "text": "word " * 100}]}
    assert to_markdown({"type": "doc", "content": [para] * 50}).strip() == UNCONVERTED


def test_an_archive_entry_past_the_zip_size_limit_is_still_written(owner, two_workspaces, monkeypatch):
    # The real limit is 2 GiB. Lowered, so a test can pass it.
    monkeypatch.setattr(zipfile, "ZIP64_LIMIT", 100)
    files, _ = _export(owner)
    assert len(files["drafts.json"]) > 100


# --- exports at the same moment ---------------------------------------------------


def test_two_export_requests_at_once_queue_one_export(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    ready = threading.Barrier(2)

    def ask():
        ready.wait()
        return exports.start(Workspace.objects.get(id=a.id), User.objects.get(id=sam.id))

    runs = [_in_thread(ask) for _ in range(2)]
    for thread, _ in runs:
        _finished(thread, 20)
    assert all("error" not in result for _, result in runs), runs
    assert len({result["value"].id for _, result in runs}) == 1
    assert Job.objects.filter(kind=exports.JOB_KIND).count() == 1


def test_the_database_allows_one_export_in_progress_per_person(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    WorkspaceExport.objects.create(workspace=a, requested_by=sam)
    with pytest.raises(IntegrityError), transaction.atomic():
        hold_workspace(a.id)
        WorkspaceExport.objects.create(workspace=a, requested_by=sam, status=WorkspaceExport.Status.BUILDING)


def test_a_slow_export_is_not_handed_to_a_second_worker(owner, two_workspaces, monkeypatch):
    asked = start_export(owner)
    assert asked.status_code == 202
    started, release = threading.Event(), threading.Event()
    real_write = archive.write

    def slow_write(*args, **kwargs):
        started.set()
        assert release.wait(20)
        return real_write(*args, **kwargs)

    monkeypatch.setattr(exports.archive, "write", slow_write)
    monkeypatch.setattr(jobs, "STALE_AFTER", timedelta(0))
    worker, result = _in_thread(jobs.run_next)
    try:
        assert started.wait(20)
        # Long past the time a job is taken for lost, but its worker is still on it.
        assert jobs.requeue_stale() == 0
    finally:
        release.set()
        _finished(worker)
    assert "error" not in result, result
    job = Job.objects.get(kind=exports.JOB_KIND)
    assert (job.status, job.attempts) == (Job.Status.DONE, 1)
    assert WorkspaceExport.objects.get(id=asked.json()["id"]).status == WorkspaceExport.Status.READY


def test_an_attempt_that_lost_its_job_changes_nothing(owner, two_workspaces):
    asked = start_export(owner)
    assert asked.status_code == 202
    job = jobs.claim()
    # Given up on and handed to another worker meanwhile.
    Job.objects.filter(id=job.id).update(attempts=job.attempts + 1)
    jobs.run(job)
    assert WorkspaceExport.objects.get(id=asked.json()["id"]).status == WorkspaceExport.Status.QUEUED
    assert not ExportPart.objects.filter(export_id=asked.json()["id"]).exists()
    assert Job.objects.get(id=job.id).status == Job.Status.RUNNING


@pytest.mark.parametrize("change", ["demoted", "removed"])
def test_an_owner_demoted_while_asking_gets_no_export(owner, two_workspaces, change):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    # Passed the owner check, then another owner changed this one before the lock.
    before = WorkspaceExport.objects.count()
    mine = Membership.objects.filter(user=sam, organisation_id=a.organisation_id)
    if change == "demoted":
        mine.update(role=Membership.Role.MEMBER)
    else:
        remove(sam.id, a.organisation_id)
    with pytest.raises(exports.NotOwner):
        exports.start(Workspace.objects.get(id=a.id), User.objects.get(id=sam.id))
    assert WorkspaceExport.objects.count() == before
    assert not Job.objects.filter(kind=exports.JOB_KIND).exists()


def test_an_old_archive_purged_during_a_new_export_does_not_fail_it(owner, two_workspaces, monkeypatch):
    first, _ = _export(owner)
    old = WorkspaceExport.objects.get(status=WorkspaceExport.Status.READY)
    asked = start_export(owner)
    started, release = threading.Event(), threading.Event()
    real_write = archive.write

    def slow_write(*args, **kwargs):
        started.set()
        assert release.wait(20)
        return real_write(*args, **kwargs)

    monkeypatch.setattr(exports.archive, "write", slow_write)
    worker, result = _in_thread(jobs.run_next)
    try:
        assert started.wait(20)
        # The old archive's time runs out, and the list page purges it.
        WorkspaceExport.objects.filter(id=old.id).update(expires=timezone.now() - timedelta(minutes=1))
        assert owner.get("/api/workspace/exports").status_code == 200
        assert not WorkspaceExport.objects.filter(id=old.id).exists()
    finally:
        release.set()
        _finished(worker)
    assert "error" not in result, result
    assert WorkspaceExport.objects.get(id=asked.json()["id"]).status == WorkspaceExport.Status.READY


def test_an_export_reads_every_table_at_one_moment(owner, two_workspaces, monkeypatch):
    a = two_workspaces["a"]
    upload = two_workspaces["filled_a"]["upload"]
    real_close = archive._JsonList.close

    def change_between_reads(self):
        real_close(self)
        # Someone edits the workspace while the export is half written.
        if self.path.endswith("/images.json"):
            change = lambda: Upload.objects.filter(id=upload.id).delete()  # noqa: E731
        elif self.path.endswith("/drafts.json"):
            change = lambda: Draft.objects.filter(workspace=a).update(seo_title="changed")  # noqa: E731
        else:
            return
        thread, result = _in_thread(change)
        # Done and committed before the export reads on.
        _finished(thread, 20)
        assert "error" not in result, result

    monkeypatch.setattr(archive._JsonList, "close", change_between_reads)
    files, _ = _export(owner)

    assert not Upload.objects.filter(id=upload.id).exists()
    assert f"images/{upload.id}.png" in files
    assert Draft.objects.get(workspace=a).seo_title == "changed"
    markdown = next(d for n, d in files.items() if n.startswith("drafts/")).decode()
    assert b'"alpha title"' in files["drafts.json"] and 'title: "alpha title"' in markdown


def test_a_download_under_way_is_sent_whole_when_its_parts_are_deleted(owner, two_workspaces, monkeypatch):
    monkeypatch.setattr(exports, "PART_SIZE", 64)
    _, export_id = _export(owner)
    size = WorkspaceExport.objects.get(id=export_id).size
    stream = iter(owner.get(f"/api/workspace/exports/{export_id}/download").streaming_content)
    first = next(stream)

    thread, result = _in_thread(lambda: ExportPart.objects.filter(export_id=export_id).delete())
    _finished(thread, 20)
    assert result["value"][0] > 1

    body = first + b"".join(stream)
    assert len(body) == size
    with zipfile.ZipFile(io.BytesIO(body)) as zipped:
        assert zipped.testzip() is None


def test_a_download_allowed_is_sent_whole_even_if_purged_before_its_first_byte(
    owner, two_workspaces, monkeypatch
):
    monkeypatch.setattr(exports, "PART_SIZE", 64)
    _, export_id = _export(owner)
    size = WorkspaceExport.objects.get(id=export_id).size
    response = owner.get(f"/api/workspace/exports/{export_id}/download")
    assert response.status_code == 200
    # Purged after the download was allowed, before a byte was sent.
    thread, result = _in_thread(lambda: WorkspaceExport.objects.filter(id=export_id).delete())
    _finished(thread, 20)
    assert "error" not in result, result

    body = b"".join(response.streaming_content)
    assert len(body) == size
    with zipfile.ZipFile(io.BytesIO(body)) as zipped:
        assert zipped.testzip() is None


def test_a_download_with_a_part_missing_fails_instead_of_ending_short(owner, two_workspaces, monkeypatch):
    monkeypatch.setattr(exports, "PART_SIZE", 64)
    _, export_id = _export(owner)
    ExportPart.objects.filter(export_id=export_id, number=1).delete()
    response = owner.get(f"/api/workspace/exports/{export_id}/download")
    with pytest.raises(exports.Incomplete):
        b"".join(response.streaming_content)


# --- work running when the workspace goes ------------------------------------------


@pytest.mark.parametrize("deleted", ["brief", "workspace"])
def test_a_build_starts_no_search_once_its_brief_is_deleted(owner, two_workspaces, monkeypatch, deleted):
    a = two_workspaces["a"]
    brief = two_workspaces["filled_a"]["brief"]
    # Five keywords: four searches at once, the fifth when one of them is done.
    Brief.objects.filter(id=brief.id).update(also=["one", "two", "three", "four"])
    Job.objects.filter(workspace=a).update(run_after=timezone.now())
    searched: list[str] = []
    four, release = threading.Barrier(5), threading.Event()

    def search(keyword, *args, **kwargs):
        searched.append(keyword)
        if len(searched) <= 4:
            four.wait(20)
            assert release.wait(20)
        return serp.Serp(keyword, "AU", "en", "desktop", [], [], [], cached=False)

    monkeypatch.setattr(engine_build.serp, "search", search)
    worker, result = _in_thread(jobs.run_next)
    four.wait(20)
    # Deleted from another tab while the first four searches run.
    if deleted == "brief":
        # Through the app, which locks in decision 0038's order before it deletes.
        assert send(owner, "delete", f"/api/briefs/{brief.id}").status_code == 204
    else:
        with transaction.atomic():
            delete_workspace(lock(a.id))
    release.set()
    _finished(worker)

    assert "error" not in result, result
    assert len(searched) == 4
    assert not Job.objects.filter(workspace=a).exclude(status=Job.Status.DONE).exists()


def test_a_page_read_stops_before_paying_once_its_brief_is_deleted(web, monkeypatch):
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})

    def deleted():
        raise jobs.Gone

    with pytest.raises(jobs.Gone):
        fetch.fetch(ORIGINAL, before_paying=deleted)
    assert [r.url.path for r in requests] == ["/old"]
    # Still there: the same read goes on to pay as before.
    page = fetch.fetch(ORIGINAL, before_paying=lambda: None)
    assert (page.html, page.via) == (PAGE, "firecrawl")


def test_an_invite_accepted_while_its_workspace_is_deleted_makes_no_account(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    token = _invite(a, "late@example.com", sam)

    with transaction.atomic():
        workspace = lock(a.id)
        joiner, result = _in_thread(lambda: _accept(token))
        assert _waiting_on_a_lock(result), result  # waiting for the delete
        delete_workspace(workspace)
    _finished(joiner)

    assert "error" not in result, result
    assert result["value"].status_code == 404
    assert not User.objects.filter(email="late@example.com").exists()


def test_an_invite_accepted_just_before_a_delete_leaves_no_session(owner, two_workspaces, monkeypatch):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    token = _invite(a, "early@example.com", sam)
    signed_in, release = threading.Event(), threading.Event()
    real_login = accounts_api.login

    def slow_login(*args, **kwargs):
        real_login(*args, **kwargs)
        signed_in.set()
        assert release.wait(20)

    monkeypatch.setattr(accounts_api, "login", slow_login)
    joiner, joined = _in_thread(lambda: _accept(token))
    assert signed_in.wait(20)
    # The invite holds the workspace. The delete waits for it, then must end its session.
    deleter, deleted = _in_thread(lambda: _delete(owner, a))
    assert _waiting_on_a_lock(deleted, joined), deleted
    release.set()
    _finished(joiner)
    _finished(deleter)

    assert "error" not in joined and "error" not in deleted, (joined, deleted)
    assert deleted["value"].status_code == 204
    assert not User.objects.filter(email="early@example.com").exists()
    assert live_sessions() == []


def test_a_token_made_during_a_delete_does_not_deadlock_it(owner, two_workspaces, monkeypatch):
    a = two_workspaces["a"]
    holding, release = threading.Event(), threading.Event()
    real_issue = ApiToken.issue.__func__

    def slow_issue(cls, *args, **kwargs):
        # The owner check has taken its locks. The insert that follows needs the workspace.
        holding.set()
        assert release.wait(20)
        return real_issue(cls, *args, **kwargs)

    monkeypatch.setattr(ApiToken, "issue", classmethod(slow_issue))
    maker, made = _in_thread(lambda: send(owner, "post", "/api/automation/tokens", {"name": "late"}))
    assert holding.wait(20)
    # Its own client: two requests at once must not share one client's cookies.
    other = Client(enforce_csrf_checks=True)
    other.cookies = SimpleCookie(owner.cookies)
    deleter, deleted = _in_thread(lambda: _delete(other, a))
    assert _waiting_on_a_lock(deleted, made), deleted
    release.set()
    _finished(maker)
    _finished(deleter)

    assert "error" not in made and "error" not in deleted, (made, deleted)
    assert made["value"].status_code == 201, made["value"].content
    assert deleted["value"].status_code == 204, deleted["value"].content
    assert not Workspace.objects.filter(id=a.id).exists()
    assert not ApiToken.objects.filter(workspace_id=a.id).exists()


# --- links that must stop working --------------------------------------------------


def test_no_image_link_of_a_deleted_workspace_still_loads(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]

    # The address a copy carries, which loads without a session (decision 0041).
    def links(workspace):
        return [
            f"/api/uploads/{u}/{k}"
            for u, k in Upload.objects.filter(workspace=workspace).values_list("id", "key")
        ]

    mine, theirs = links(a), links(b)
    anyone = Client()
    assert mine and theirs
    assert all(anyone.get(link).status_code == 200 for link in mine + theirs)

    assert _delete(owner, a).status_code == 204

    assert all(anyone.get(link).status_code == 404 for link in mine)
    assert all(anyone.get(link).status_code == 200 for link in theirs)


def test_live_invite_and_reset_links_stop_working(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    member = _person(a, "member-reset@example.com")
    invite = _invite(a, "newcomer@example.com", sam)
    reset, reset_hash = new_link_token()
    ResetLink.objects.create(
        workspace=a,
        user=member,
        token_hash=reset_hash,
        created_by=sam,
        expires=timezone.now() + timedelta(hours=1),
    )
    anyone = Client()
    assert anyone.get(f"/api/access/invite/{invite}").status_code == 200
    assert anyone.get(f"/api/access/reset/{reset}").status_code == 200

    assert _delete(owner, a).status_code == 204

    assert anyone.get(f"/api/access/invite/{invite}").status_code == 404
    assert anyone.get(f"/api/access/reset/{reset}").status_code == 404
    assert _accept(invite).status_code == 404
    used = send(
        Client(enforce_csrf_checks=True), "post", f"/api/access/reset/{reset}", {"password": PASSWORD}
    )
    assert used.status_code == 404
    assert not User.objects.filter(email__in=["newcomer@example.com", "member-reset@example.com"]).exists()


def test_a_page_read_checks_again_after_waiting_for_the_paying_lock(web, monkeypatch):
    """The brief is deleted while the read waits for another read of the same address."""
    _, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    replies["/old"] = httpx.Response(503)
    replies["/v2/scrape"] = httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE}})
    deleted, waiting = threading.Event(), threading.Event()
    real_try = fetch.cache.try_lock

    def try_lock(handle):
        got = real_try(handle)
        if not got and threading.current_thread() is not threading.main_thread():
            waiting.set()  # the reader has tried the lock this test holds
        return got

    monkeypatch.setattr(fetch.cache, "try_lock", try_lock)

    def still_wanted():
        if deleted.is_set():
            raise jobs.Gone

    outcome: dict = {}

    def read():
        try:
            fetch.fetch(ORIGINAL, before_paying=still_wanted)
            outcome["value"] = "paid"
        except jobs.Gone:
            outcome["value"] = "stopped"
        except BaseException as e:  # noqa: BLE001 - handed back to the test
            outcome["error"] = e

    with fetch._holding_now(ORIGINAL):
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        assert waiting.wait(10), "the reader never reached the lock"
        deleted.set()
    _finished(reader)
    if "error" in outcome:
        raise outcome["error"]
    assert outcome["value"] == "stopped"
    assert "/v2/scrape" not in [r.url.path for r in requests]


def test_wrapped_result_links_are_not_converted_once_the_brief_is_deleted(monkeypatch):
    converted = []
    monkeypatch.setattr(serp, "_convert", lambda urls: converted.append(urls) or ({}, False))
    found = serp.Serp(
        "kw",
        "AU",
        "en",
        "desktop",
        [serp.SerpResult(1, "https://google.com/goto?url=x", "google.com", "", "")],
        [],
        [],
        False,
    )

    def deleted():
        raise jobs.Gone

    with pytest.raises(jobs.Gone):
        serp._resolve_links(found, "kw|AU|en|desktop|10", before_paying=deleted)
    assert converted == []


def test_trimming_text_takes_time_in_proportion_to_it():
    # A regular expression backtracking over inner spaces took minutes on this.
    text = "a" + " " * 200_000 + "b"
    started = time.monotonic()
    assert markdown_module._edges(f"  {text} ") == ("  ", text, " ")
    assert time.monotonic() - started < 1


def test_a_deeply_nested_draft_writes_json_about_its_own_size(owner, two_workspaces):
    a = two_workspaces["a"]
    nested: list = []
    for _ in range(400):
        nested = [nested]
    doc = {"type": "doc", "content": [{"type": "paragraph", "attrs": {"deep": nested}}]}
    Draft.objects.filter(workspace=a).update(doc=doc)
    files, _ = _export(owner)
    stored = len(json.dumps(doc, separators=(",", ":")))
    assert len(files["drafts.json"]) < 4 * stored + 10_000


@pytest.mark.parametrize(
    ("code", "expected"),
    [("a`<b>`", "`` a`<b>` ``"), ("``x", "``` ``x ```"), (" x ", "`  x  `"), ("a*b", "`a*b`")],
)
def test_inline_code_is_fenced_longer_than_the_backticks_inside(code, expected):
    text = {"type": "text", "text": code, "marks": [{"type": "code"}]}
    doc = {"type": "doc", "content": [{"type": "paragraph", "content": [text]}]}
    assert to_markdown(doc).strip() == expected


def test_a_code_block_and_a_table_cell_stay_whole():
    block = {"type": "codeBlock", "content": [{"type": "text", "text": "```\nx"}]}
    assert to_markdown({"type": "doc", "content": [block]}) == "````\n```\nx\n````\n"
    broken = [{"type": "text", "text": "a"}, {"type": "hardBreak"}, {"type": "text", "text": "b"}]
    cell = {"type": "tableCell", "content": [{"type": "paragraph", "content": broken}]}
    table = {"type": "table", "content": [{"type": "tableRow", "content": [cell]}]}
    assert to_markdown({"type": "doc", "content": [table]}) == "| a<br>b |\n| --- |\n"
