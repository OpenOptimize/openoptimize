"""Edge cases for exporting and deleting a workspace (decision 0040): odd documents,
pasted credentials, and work that runs at the same moment as an export or a delete.

The concurrency tests use real threads, each with its own Postgres connection, so
the locks and snapshots are Postgres's own.
"""

import io
import threading
import time
import zipfile
from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.utils import timezone

from accounts.models import Invite, User, Workspace, new_link_token
from briefs import jobs
from briefs.models import Brief, Draft, Job, Upload
from workspaces import archive, exports
from workspaces.delete import delete_workspace, lock
from workspaces.markdown import to_markdown
from workspaces.models import ExportPart, WorkspaceExport

from .helpers import send
from .test_workspace_export_delete import PASSWORD, _export, _person, _sign_in
from .test_workspace_export_delete import two_workspaces as _two_workspaces

# The same two workspaces as the main tests, found by pytest under this name.
two_workspaces = _two_workspaces

pytestmark = pytest.mark.django_db(transaction=True)


def _in_thread(fn):
    """Run `fn` on its own thread and database connection."""
    result: dict = {}

    def target():
        try:
            result["value"] = fn()
        except BaseException as e:  # noqa: BLE001 - handed back to the test
            result["error"] = e
        finally:
            connection.close()

    thread = threading.Thread(target=target)
    thread.start()
    return thread, result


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
    User.objects.create_user("removed@example.com", PASSWORD, name="Removed", is_active=False)
    Invite.objects.create(
        workspace=a,
        email="removed@example.com",
        token_hash=new_link_token()[1],
        created_by=sam,
        expires=timezone.now() + timedelta(days=7),
        accepted=timezone.now(),
    )

    assert _delete(owner, a).status_code == 204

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


# --- exports at the same moment ---------------------------------------------------


def test_two_export_requests_at_once_queue_one_export(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    ready = threading.Barrier(2)

    def ask():
        ready.wait()
        return exports.start(Workspace.objects.get(id=a.id), User.objects.get(id=sam.id))

    runs = [_in_thread(ask) for _ in range(2)]
    for thread, _ in runs:
        thread.join(20)
    assert all("error" not in result for _, result in runs), runs
    assert len({result["value"].id for _, result in runs}) == 1
    assert Job.objects.filter(kind=exports.JOB_KIND).count() == 1


def test_the_database_allows_one_export_in_progress_per_person(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    WorkspaceExport.objects.create(workspace=a, requested_by=sam)
    with pytest.raises(IntegrityError), transaction.atomic():
        WorkspaceExport.objects.create(workspace=a, requested_by=sam, status=WorkspaceExport.Status.BUILDING)


def test_a_slow_export_is_not_handed_to_a_second_worker(owner, two_workspaces, monkeypatch):
    asked = send(owner, "post", "/api/workspace/exports")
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
        worker.join(30)
    assert "error" not in result, result
    job = Job.objects.get(kind=exports.JOB_KIND)
    assert (job.status, job.attempts) == (Job.Status.DONE, 1)
    assert WorkspaceExport.objects.get(id=asked.json()["id"]).status == WorkspaceExport.Status.READY


def test_an_attempt_that_lost_its_job_changes_nothing(owner, two_workspaces):
    asked = send(owner, "post", "/api/workspace/exports")
    assert asked.status_code == 202
    job = jobs.claim()
    # Given up on and handed to another worker meanwhile.
    Job.objects.filter(id=job.id).update(attempts=job.attempts + 1)
    jobs.run(job)
    assert WorkspaceExport.objects.get(id=asked.json()["id"]).status != WorkspaceExport.Status.READY
    assert not ExportPart.objects.filter(export_id=asked.json()["id"]).exists()
    assert Job.objects.get(id=job.id).status == Job.Status.RUNNING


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
        thread.join(20)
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
    thread.join(20)
    assert result["value"][0] > 1

    body = first + b"".join(stream)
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
def test_a_build_stops_once_its_brief_is_deleted(owner, two_workspaces, monkeypatch, deleted):
    a = two_workspaces["a"]
    Job.objects.filter(workspace=a).update(run_after=timezone.now())
    job = jobs.claim()
    assert job is not None and job.workspace_id == a.id
    searched = []

    def build(*args, progress, **kwargs):
        # Deleted from another tab after the worker read the brief.
        if deleted == "brief":
            Brief.objects.filter(id=job.payload["brief_id"]).delete()
        else:
            delete_workspace(Workspace.objects.get(id=a.id))
        progress("Searching")
        searched.append(args[0])
        return {}

    monkeypatch.setattr(jobs.engine_build, "build", build)
    jobs.run(job)
    assert searched == []
    assert not Job.objects.filter(id=job.id).exclude(status=Job.Status.DONE).exists()


def test_an_invite_accepted_while_its_workspace_is_deleted_makes_no_account(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    token, token_hash = new_link_token()
    Invite.objects.create(
        workspace=a,
        email="late@example.com",
        token_hash=token_hash,
        created_by=sam,
        expires=timezone.now() + timedelta(days=7),
    )

    def join():
        client = Client(enforce_csrf_checks=True)
        return send(client, "post", f"/api/access/invite/{token}", {"name": "Late", "password": PASSWORD})

    with transaction.atomic():
        workspace = lock(a.id)
        joiner, result = _in_thread(join)
        time.sleep(1)
        assert joiner.is_alive(), result  # waiting for the delete
        delete_workspace(workspace)
    joiner.join(20)

    assert "error" not in result, result
    assert result["value"].status_code == 404
    assert not User.objects.filter(email="late@example.com").exists()
