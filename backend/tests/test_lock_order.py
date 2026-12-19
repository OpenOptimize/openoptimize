"""Every transaction takes its row locks in the one order docs/decisions/0038 sets out.

The order, outermost first. A transaction may skip any step, but never goes back to an
earlier one once it holds a later one:

    workspace -> job -> brief -> share links -> draft -> uploads -> webhooks -> deliveries

The check watches the SQL each transaction sends. A row is locked by SELECT ... FOR UPDATE
(with or without NO KEY / OF), by UPDATE and by DELETE. The first time a transaction
touches a table it must not rank below a table it already holds. Touching a table it
already holds again is allowed: Django's cascade deletes rows the delete locked first.

It also checks that a request which locked a brief answers from inside that transaction: once
the lock is released, the request may not read the brief, its draft or its links again, because
a rebuild can publish in between and the answer would pair one brief with another's draft.
"""

from __future__ import annotations

import re
from datetime import timedelta

import httpx
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.signals import request_finished, request_started
from django.db import connection, transaction
from django.test import Client
from django.utils import timezone

from accounts.models import User, Workspace
from briefs import jobs
from briefs.models import Brief, Draft, Job
from engine import build as build_mod
from publicapi import webhooks
from publicapi.models import ApiToken, Webhook

from .helpers import DOC, send
from .pages import URLS
from .test_score_split import offline_builder  # noqa: F401 - a fixture
from .test_uploads import PNG

pytestmark = pytest.mark.django_db(transaction=True)

ORDER = [
    "accounts_workspace",
    "briefs_job",
    "briefs_brief",
    "briefs_sharelink",
    "briefs_draft",
    "briefs_upload",
    "publicapi_webhook",
    "publicapi_webhookdelivery",
]
RANK = {table: n for n, table in enumerate(ORDER)}
# What an answer about a brief is read from: once the brief's lock is gone, these may have moved on.
ANSWER_TABLES = {"briefs_brief", "briefs_draft", "briefs_sharelink"}

_WRITE = re.compile(r'^\s*(?:UPDATE|DELETE FROM)\s+"(\w+)"')
_LOCK = re.compile(r"\bFOR (?:NO KEY )?UPDATE\b(?: OF (?P<of>[^;]*?))?(?: SKIP LOCKED| NOWAIT)?\s*$")
_TABLES = re.compile(r'(?:FROM|JOIN)\s+"(\w+)"')


def locked_tables(sql: str) -> list[str]:
    """The ranked tables whose rows this statement locks."""
    if match := _WRITE.match(sql):
        tables = [match.group(1)]
    elif match := _LOCK.search(sql):
        tables = re.findall(r'"(\w+)"', match.group("of")) if match.group("of") else _TABLES.findall(sql)
    else:
        return []
    return sorted({t for t in tables if t in RANK}, key=RANK.__getitem__)


class LockOrder:
    """Watches one connection and notes every transaction that locks out of order."""

    def __init__(self) -> None:
        self.transaction = 0
        self.held: dict[int, list[str]] = {}
        self.broken: list[str] = []
        self.checked = 0
        # Within one request: whether a transaction that locked a brief has ended.
        self.in_request = False
        self.released = False
        self.late: list[str] = []

    def ended(self) -> None:
        """The outermost transaction has just ended, and its locks with it."""
        if self.in_request and "briefs_brief" in self.held.get(self.transaction, []):
            self.released = True

    def __call__(self, execute, sql, params, many, context):
        in_atomic = context["connection"].in_atomic_block
        if self.released and not in_atomic and sql.lstrip().upper().startswith("SELECT"):
            read = set(_TABLES.findall(sql)) & ANSWER_TABLES
            if read:
                self.late.append(f"{sorted(read)} read after the brief's lock was released: {sql[:160]}")
        tables = locked_tables(sql)
        if tables and in_atomic:
            held = self.held.setdefault(self.transaction, [])
            for table in tables:
                if table in held:
                    continue
                self.checked += 1
                above = [h for h in held if RANK[h] > RANK[table]]
                if above:
                    self.broken.append(f"{table} after {above}: {sql[:160]}")
                held.append(table)
        return execute(sql, params, many, context)


@pytest.fixture
def lock_order(monkeypatch):
    watcher = LockOrder()
    real_enter = transaction.Atomic.__enter__
    real_exit = transaction.Atomic.__exit__

    def enter(self):
        if not transaction.get_connection(self.using).in_atomic_block:
            watcher.transaction += 1
        return real_enter(self)

    def exit(self, *exc):
        try:
            return real_exit(self, *exc)
        finally:
            if not transaction.get_connection(self.using).in_atomic_block:
                watcher.ended()

    def started(**kwargs):
        watcher.in_request, watcher.released = True, False

    def finished(**kwargs):
        watcher.in_request, watcher.released = False, False

    monkeypatch.setattr(transaction.Atomic, "__enter__", enter)
    monkeypatch.setattr(transaction.Atomic, "__exit__", exit)
    request_started.connect(started, weak=False)
    request_finished.connect(finished, weak=False)
    try:
        with connection.execute_wrapper(watcher):
            yield watcher
    finally:
        request_started.disconnect(started)
        request_finished.disconnect(finished)


def test_the_check_catches_a_lock_taken_out_of_order(owner, offline_builder, lock_order):  # noqa: F811
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    call_command("runworker", "--once")
    lock_order.broken.clear()
    with transaction.atomic():
        Draft.objects.select_for_update().get(brief_id=made.json()["id"])
        Brief.objects.select_for_update().get(id=made.json()["id"])
    assert len(lock_order.broken) == 1 and lock_order.broken[0].startswith(
        "briefs_brief after ['briefs_draft']"
    )


def _upload(client: Client, path: str):
    client.get("/api/session")
    return client.post(
        path,
        {"file": SimpleUploadedFile("gutter.png", PNG, content_type="image/png")},
        headers={"X-CSRFToken": client.cookies["csrftoken"].value},
    )


def test_every_path_locks_in_one_order(owner, offline_builder, lock_order, monkeypatch):  # noqa: F811
    workspace = Workspace.objects.get()
    user = User.objects.get(email="sam@example.com")
    hook = Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/hook",
        events=["brief.ready", "brief.failed", "brief.choosing"],
        secret="whsec_x",
        created_by=user,
    )
    outcomes = iter([httpx.Response(500), *[httpx.Response(200)] * 50])
    monkeypatch.setattr(webhooks, "_post", lambda url, body, headers, still_active: next(outcomes))

    def work() -> None:
        while jobs.run_next():
            pass

    # Builds, their settlement and webhook deliveries, a failed one retried.
    brief_id = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"}).json()[
        "id"
    ]
    work()
    Job.objects.filter(status=Job.Status.QUEUED).update(run_after=timezone.now() - timedelta(seconds=1))
    webhooks.WebhookDelivery.objects.update(next_attempt=timezone.now() - timedelta(seconds=1))
    work()

    # Saves, renames, terms, retries and page choices in the app.
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0}).status_code == 200
    assert send(owner, "patch", f"/api/briefs/{brief_id}", {"title": "Starter"}).status_code == 200
    term = owner.get(f"/api/briefs/{brief_id}").json()["data"]["terms"][0]["term"]
    assert (
        send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [term], "added": []}).status_code == 200
    )
    assert (
        send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["rye flour"]}).status_code
        == 200
    )
    work()
    assert send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": URLS[:3]}).status_code == 200
    work()
    Brief.objects.filter(id=brief_id).update(status=Brief.Status.FAILED)
    assert send(owner, "post", f"/api/briefs/{brief_id}/retry", {}).status_code == 200
    work()
    assert (
        send(owner, "put", f"/api/briefs/{brief_id}/writer-brief", {"doc": DOC, "revision": 0}).status_code
        == 200
    )
    assert _upload(owner, f"/api/briefs/{brief_id}/uploads").status_code == 201

    # A page search, its choice through the public API, and the build.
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
    monkeypatch.setattr(build_mod, "find_pages", lambda keyword, country, language, device, also, **_: found)
    chosen_id = send(
        owner, "post", "/api/briefs", {"keyword": "rye starter", "country": "AU", "choose_pages": True}
    ).json()["id"]
    work()
    _, secret = ApiToken.issue(workspace, "test token", user)
    picked = Client().post(
        f"/api/v1/briefs/{chosen_id}/pages",
        {"urls": URLS[:3]},
        content_type="application/json",
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert picked.status_code == 200, picked.content
    work()

    # Share links: a shared save, a shared upload, the writer's brief, then revoking.
    link = send(
        owner, "post", f"/api/briefs/{brief_id}/links", {"label": "For Kim", "can_edit_brief": True}
    ).json()
    writer = Client(enforce_csrf_checks=True)
    revision = Draft.objects.get(brief_id=brief_id).revision
    shared = send(writer, "put", f"/api/shared/{link['token']}/draft", {"doc": DOC, "revision": revision})
    assert shared.status_code == 200, shared.content
    assert (
        send(
            writer, "put", f"/api/shared/{link['token']}/writer-brief", {"doc": DOC, "revision": 1}
        ).status_code
        == 200
    )
    assert _upload(writer, f"/api/shared/{link['token']}/uploads").status_code == 201
    assert send(owner, "delete", f"/api/links/{link['id']}").status_code == 204

    # Recovery of several stale jobs at once, oldest first: a delivery, then a build, both out
    # of attempts. Failing the delivery must not leave its lock held while the build settles.
    webhooks.queue_event(workspace, "ping", None, only=hook)
    queued = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["spelt"]})
    assert queued.status_code == 200
    for job in Job.objects.filter(status=Job.Status.QUEUED):
        Job.objects.filter(id=job.id).update(
            status=Job.Status.RUNNING, attempts=jobs.MAX_ATTEMPTS, locked=timezone.now() - timedelta(days=1)
        )
    assert jobs.requeue_stale() >= 2

    # Turning the webhook off, then deleting a brief with its links, uploads and draft.
    assert send(owner, "delete", f"/api/automation/webhooks/{hook.id}").status_code == 204
    assert send(owner, "delete", f"/api/briefs/{brief_id}").status_code == 204

    assert lock_order.checked > 50, "the check saw too few locks to mean anything"
    assert lock_order.broken == [], "\n".join(lock_order.broken)
    assert lock_order.late == [], "\n".join(lock_order.late)


def test_the_check_catches_an_answer_read_after_the_lock(owner, offline_builder, lock_order):  # noqa: F811
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    call_command("runworker", "--once")
    brief_id = made.json()["id"]
    request_started.send(sender=None)
    with transaction.atomic():
        brief = Brief.objects.select_for_update().get(id=brief_id)
    Draft.objects.filter(brief=brief).first()
    request_finished.send(sender=None)
    assert len(lock_order.late) == 1 and lock_order.late[0].startswith("['briefs_draft'] read after")


def test_a_workspace_delete_locks_in_one_order(owner, offline_builder, lock_order, monkeypatch):  # noqa: F811
    from briefs.models import ShareLink, Upload
    from publicapi.models import WebhookDelivery
    from workspaces.delete import delete_workspace, lock

    # The build below tells the webhook; it must never be looked up or sent for real.
    monkeypatch.setattr(webhooks, "_post", lambda url, body, headers, still_active: httpx.Response(200))

    def no_lookup(*args, **kwargs):
        raise AssertionError("a test looked up a real address")

    monkeypatch.setattr(webhooks.socket, "getaddrinfo", no_lookup)
    workspace = Workspace.objects.get()
    hook = Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/hook",
        events=["brief.ready"],
        secret="whsec_x",
        created_by=User.objects.get(email="sam@example.com"),
    )
    brief_id = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"}).json()[
        "id"
    ]
    call_command("runworker", "--once")
    ShareLink.objects.create(workspace=workspace, brief_id=brief_id)
    Upload.objects.create(
        workspace=workspace, brief_id=brief_id, name="a.png", kind="image/png", size=1, data=b"x"
    )
    WebhookDelivery.objects.create(workspace=workspace, webhook=hook, event="brief.ready", payload={})
    lock_order.broken.clear()
    lock_order.checked = 0

    with transaction.atomic():
        delete_workspace(lock(workspace.id))

    assert lock_order.checked >= 7, "the check saw too few locks to mean anything"
    assert lock_order.broken == [], "\n".join(lock_order.broken)
