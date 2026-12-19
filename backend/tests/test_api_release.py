"""Regression coverage for the public API and webhook release review."""

import asyncio
import json
import logging
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from queue import Queue
from threading import Event
from time import monotonic, sleep

import httpx
import pytest
from django.db import connection, connections
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import Membership, User, Workspace
from briefs import jobs
from briefs.models import Brief, Draft, Job
from publicapi import webhooks
from publicapi.models import ApiToken, Webhook, WebhookDelivery

from .helpers import send
from .test_publicapi import bearer

pytestmark = pytest.mark.django_db(transaction=True)
REAL_GETADDRINFO = socket.getaddrinfo


def _in_thread(action, pid=None):
    try:
        if pid is not None:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                pid.put(cursor.fetchone()[0])
        return action()
    finally:
        connections.close_all()


def _overlap(first, second, paused, resume):
    """Release the first request when the second has finished or is waiting on its DB lock."""
    pid = Queue()
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(_in_thread, first)
        try:
            assert paused.wait(5)
            b = pool.submit(_in_thread, second, pid)
            backend = pid.get(timeout=5)
            deadline = monotonic() + 5
            while not b.done():
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_blocking_pids(%s)", [backend])
                    if cursor.fetchone()[0]:
                        break
                assert monotonic() < deadline, "Second request neither finished nor waited for a lock"
                sleep(0.01)
        finally:
            resume.set()
        return a.result(timeout=5), b.result(timeout=5)


def test_token_issuance_and_membership_removal_share_a_postgres_lock(owner, monkeypatch):
    workspace = Workspace.objects.get()
    alex = User.objects.create_user("alex@example.com", "a long enough passphrase")
    Membership.objects.create(user=alex, organisation=workspace.organisation, role=Membership.Role.OWNER)
    maker = Client(enforce_csrf_checks=True)
    maker.force_login(alex)
    issue = ApiToken.issue
    paused, resume = Event(), Event()

    def pause_issue(*args):
        paused.set()
        assert resume.wait(10)
        return issue(*args)

    monkeypatch.setattr(ApiToken, "issue", pause_issue)
    made, removed = _overlap(
        lambda: send(maker, "post", "/api/automation/tokens", {"name": "CI"}),
        lambda: send(owner, "delete", f"/api/people/{alex.id}"),
        paused,
        resume,
    )
    assert (made.status_code, removed.status_code) == (201, 204)
    assert Client().get("/api/v1/me", headers=bearer(made.json()["secret"])).status_code == 401


@pytest.fixture
def delivery(owner, settings, monkeypatch):
    settings.WEBHOOKS_ALLOW_PRIVATE = False
    monkeypatch.setattr(
        webhooks.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, "", ("93.184.215.14", 443))],
    )
    workspace = Workspace.objects.get()
    hook = Webhook.objects.create(
        workspace=workspace,
        url="https://receiver.example:8443/secret-path?key=private-value",
        secret="test-secret",
        events=["brief.ready"],
        created_by=User.objects.get(email="sam@example.com"),
    )
    (delivery,) = webhooks.queue_event(workspace, "ping", None, only=hook)
    return delivery


def _transport(monkeypatch, sync_handler, async_handler=None):
    monkeypatch.setattr(
        httpx.Client,
        "_init_transport",
        lambda *a, **kw: httpx.MockTransport(sync_handler),
    )
    monkeypatch.setattr(
        httpx.AsyncClient,
        "_init_transport",
        lambda *a, **kw: httpx.MockTransport(async_handler or sync_handler),
    )


def test_webhook_connects_to_checked_address_with_original_tls_name(delivery, monkeypatch):
    seen = []

    def handler(request):
        seen.append(
            (
                request.url.host,
                request.url.port,
                request.headers["host"],
                request.extensions.get("sni_hostname"),
            )
        )
        return httpx.Response(302, headers={"Location": "https://elsewhere.example/"})

    _transport(monkeypatch, handler)
    assert jobs.run_next()
    assert seen == [("93.184.215.14", 8443, "receiver.example:8443", "receiver.example")]


def test_webhook_urls_are_absent_from_http_client_logs(delivery, monkeypatch, caplog):
    _transport(monkeypatch, lambda request: httpx.Response(204))
    with caplog.at_level(logging.DEBUG):
        assert jobs.run_next()
    assert "secret-path" not in caplog.text
    assert "private-value" not in caplog.text


def test_temporary_dns_failure_schedules_a_retry(delivery, monkeypatch):
    def temporary(*args, **kwargs):
        raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure")

    monkeypatch.setattr(webhooks.socket, "getaddrinfo", temporary)
    _transport(monkeypatch, lambda request: pytest.fail("No address was resolved"))
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert delivery.status == "pending"
    assert delivery.attempts == 1
    assert Job.objects.get(status="queued").run_after == delivery.next_attempt


@pytest.mark.parametrize("stale", [True, False])
def test_terminal_job_failure_settles_the_delivery(delivery, monkeypatch, stale):
    if stale:
        Job.objects.update(
            status="running", locked=timezone.now() - 2 * jobs.STALE_AFTER, attempts=jobs.MAX_ATTEMPTS
        )
        assert jobs.requeue_stale() == 1
    else:

        def fail(job):
            raise RuntimeError("Worker failed")

        monkeypatch.setitem(jobs.HANDLERS, webhooks.JOB_KIND, fail)
        assert jobs.run_next()
    delivery.refresh_from_db()
    assert delivery.status == "failed" and delivery.error
    assert delivery.next_attempt is None


def test_duplicate_job_respects_delivery_backoff(delivery, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(503)

    _transport(monkeypatch, handler)
    assert jobs.run_next()
    jobs.enqueue(delivery.workspace, webhooks.JOB_KIND, {"delivery_id": str(delivery.id)})
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert len(calls) == delivery.attempts == 1
    assert Job.objects.filter(status="queued").count() == 1


def test_webhook_response_body_is_closed_without_reading(delivery, monkeypatch):
    closed = []

    class Body(httpx.SyncByteStream, httpx.AsyncByteStream):
        def __iter__(self):
            pytest.fail("Webhook response body was read")

        async def __aiter__(self):
            pytest.fail("Webhook response body was read")
            yield b""

        def close(self):
            closed.append(True)

        async def aclose(self):
            self.close()

    _transport(monkeypatch, lambda request: httpx.Response(204, stream=Body()))
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert delivery.status == "delivered" and closed == [True]


def test_webhook_has_a_total_http_deadline(delivery, monkeypatch):
    async def slow(request):
        await asyncio.sleep(1)
        return httpx.Response(204)

    monkeypatch.setattr(webhooks, "TIMEOUT_SECONDS", 0.02)
    _transport(monkeypatch, lambda request: httpx.Response(204), slow)
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert delivery.status == "pending"
    assert delivery.next_attempt


def test_member_removal_disables_webhooks_and_pending_deliveries(owner, delivery, monkeypatch):
    workspace = delivery.workspace
    alex = User.objects.create_user("alex@example.com", "a long enough passphrase")
    Membership.objects.create(user=alex, organisation=workspace.organisation, role=Membership.Role.OWNER)
    Webhook.objects.filter(id=delivery.webhook_id).update(created_by=alex)
    _transport(monkeypatch, lambda request: pytest.fail("Turned-off webhook sent a request"))
    assert send(owner, "delete", f"/api/people/{alex.id}").status_code == 204
    delivery.refresh_from_db()
    assert delivery.webhook.revoked is not None
    assert delivery.status == "failed" and delivery.next_attempt is None
    assert not webhooks.queue_event(workspace, "brief.ready", None)
    assert jobs.run_next()


def test_a_send_stops_before_its_first_address_when_the_creator_loses_access(delivery, monkeypatch):
    real = webhooks.has_access
    asked = []

    def access_ends_after_the_claim(user_id, workspace):
        # The claim's own check passes; access ends before the send-time check, with no removal signal.
        asked.append(1)
        return real(user_id, workspace) if len(asked) == 1 else False

    monkeypatch.setattr(webhooks, "has_access", access_ends_after_the_claim)
    _transport(monkeypatch, lambda request: pytest.fail("A webhook whose creator lost access sent a request"))
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert len(asked) == 2
    assert (delivery.status, delivery.error) == ("failed", webhooks.NO_ACCESS)
    assert delivery.history[-1]["error"] == webhooks.NO_ACCESS


def test_delivery_never_sends_through_another_workspaces_webhook(delivery, monkeypatch):
    other = Workspace.objects.create(organisation=delivery.workspace.organisation, name="Other")
    Webhook.objects.filter(id=delivery.webhook_id).update(workspace=other)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(204)

    _transport(monkeypatch, handler)
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert not seen
    assert delivery.status == "failed"


def test_delivery_history_retains_failure_after_success(owner, delivery, monkeypatch):
    codes = iter([503, 204])
    _transport(monkeypatch, lambda request: httpx.Response(next(codes)))
    assert jobs.run_next()
    past = timezone.now() - timedelta(seconds=1)
    Job.objects.filter(status="queued").update(run_after=past)
    WebhookDelivery.objects.filter(id=delivery.id).update(next_attempt=past)
    assert jobs.run_next()
    (record,) = owner.get(f"/api/automation/webhooks/{delivery.webhook_id}/deliveries").json()
    assert [attempt["response_code"] for attempt in record["history"]] == [503, 204]
    assert record["history"][0]["error"] and not record["history"][1]["error"]


@pytest.fixture
def capacity(owner, settings):
    settings.MAX_BRIEFS_IN_FLIGHT = 5
    workspace = Workspace.objects.get()
    _, secret = ApiToken.issue(workspace, "CI", User.objects.get(email="sam@example.com"))
    for n in range(4):
        Brief.objects.create(workspace=workspace, keyword=f"queued {n}", status=Brief.Status.QUEUED)
    return workspace, bearer(secret)


def _public_create(headers):
    return Client().post(
        "/api/v1/briefs", {"keyword": "fresh"}, content_type="application/json", headers=headers
    )


@pytest.mark.parametrize("other_api", [False, True])
def test_concurrent_creates_cannot_exceed_build_capacity(owner, capacity, monkeypatch, other_api):
    workspace, headers = capacity
    enqueue = jobs.enqueue
    paused, resume = Event(), Event()

    def first_pauses(*args):
        if not paused.is_set():
            paused.set()
            assert resume.wait(10)
        return enqueue(*args)

    monkeypatch.setattr(jobs, "enqueue", first_pauses)
    first, second = _overlap(
        lambda: _public_create(headers),
        lambda: (
            send(owner, "post", "/api/briefs", {"keyword": "other"}) if other_api else _public_create(headers)
        ),
        paused,
        resume,
    )
    assert (first.status_code, second.status_code) == (201, 429)
    assert Brief.objects.in_workspace(workspace).filter(status="queued").count() == 5


@pytest.mark.parametrize("private", [False, True])
def test_choosing_pages_honours_build_capacity(owner, capacity, private):
    workspace, headers = capacity
    urls = [f"https://example.test/{n}" for n in range(3)]
    brief = Brief.objects.create(
        workspace=workspace,
        keyword="choose",
        status=Brief.Status.CHOOSING,
        found=[{"url": url, "choosable": True} for url in urls],
    )
    Draft.objects.create(workspace=workspace, brief=brief)
    assert _public_create(headers).status_code == 201
    if private:
        response = send(owner, "post", f"/api/briefs/{brief.id}/pages", {"urls": urls})
    else:
        response = Client().post(
            f"/api/v1/briefs/{brief.id}/pages",
            {"urls": urls},
            content_type="application/json",
            headers=headers,
        )
    assert response.status_code == 429
    brief.refresh_from_db()
    assert brief.status == Brief.Status.CHOOSING


def test_creation_reloads_the_brief_inside_its_workspace(capacity):
    _, headers = capacity
    with CaptureQueriesContext(connection) as queries:
        assert _public_create(headers).status_code == 201
    (reload,) = [
        query["sql"]
        for query in queries
        if query["sql"].startswith("SELECT") and 'JOIN "briefs_draft"' in query["sql"]
    ]
    assert '"briefs_brief"."workspace_id"' in reload.split(" WHERE ", 1)[1]


def test_guide_checks_freshness_and_uses_the_signed_delivery_id():
    guide = Path(__file__).resolve().parents[2] / "docs/guide/api.md"
    code = guide.read_text().split("```python\n", 1)[1].split("```", 1)[0]
    namespace = {}
    exec(code, namespace)
    verified = namespace["verified_delivery"]
    body = json.dumps({"id": "signed-id"}).encode()
    now = int(timezone.now().timestamp())
    signature = webhooks.sign("secret", body, now)
    assert verified("secret", signature, body, "signed-id") == "signed-id"
    assert verified("secret", signature, body, "different-id") is None
    assert verified("secret", webhooks.sign("secret", body, now - 301), body, "signed-id") is None
    assert verified("secret", signature, b'{"id":"edited"}', "signed-id") is None


def _database_reachable_by_name(monkeypatch):
    """Threads open their own database connections, which may need a real lookup."""
    monkeypatch.setattr(webhooks.socket, "getaddrinfo", REAL_GETADDRINFO)
    monkeypatch.setattr(webhooks, "_resolve", lambda host: ["93.184.215.14"])


def test_turning_a_webhook_off_never_waits_for_a_send_in_flight(delivery, monkeypatch):
    _database_reachable_by_name(monkeypatch)
    sending, release = Event(), Event()
    calls = []

    async def receiver(request):
        calls.append(request)
        sending.set()
        await asyncio.get_running_loop().run_in_executor(None, release.wait, 5)
        return httpx.Response(204)

    _transport(monkeypatch, lambda request: httpx.Response(204), receiver)
    with ThreadPoolExecutor(max_workers=1) as pool:
        worker = pool.submit(_in_thread, jobs.run_next)
        try:
            assert sending.wait(5)
            # A second job for the same delivery leaves the attempt in flight alone.
            jobs.enqueue(delivery.workspace, webhooks.JOB_KIND, {"delivery_id": str(delivery.id)})
            assert jobs.run_next()
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '2s'")
            hooks = Webhook.objects.in_workspace(delivery.workspace).filter(id=delivery.webhook_id)
            webhooks.disable(delivery.workspace, hooks)
        finally:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = 0")
            release.set()
        assert worker.result(10)
    delivery.refresh_from_db()
    assert len(calls) == 1
    assert (delivery.status, delivery.error) == ("failed", "The webhook was turned off")
    assert [(entry["number"], entry["response_code"]) for entry in delivery.history] == [(1, 204)]
    assert not Job.objects.filter(status="queued").exists()


def test_a_webhook_turned_off_during_the_lookup_sends_nothing(delivery, monkeypatch):
    _database_reachable_by_name(monkeypatch)

    def lookup(host):
        Webhook.objects.filter(id=delivery.webhook_id).update(revoked=timezone.now())
        connection.close()  # This lookup runs on its own thread.
        return ["93.184.215.14"]

    monkeypatch.setattr(webhooks, "_resolve", lookup)
    _transport(monkeypatch, lambda request: pytest.fail("Turned-off webhook sent a request"))
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert (delivery.status, delivery.error) == ("failed", "The webhook was turned off")


def test_webhook_deadline_includes_the_address_lookup(delivery, monkeypatch):
    def slow(host):
        sleep(0.5)
        return ["93.184.215.14"]

    monkeypatch.setattr(webhooks, "_resolve", slow)
    monkeypatch.setattr(webhooks, "TIMEOUT_SECONDS", 0.05)
    _transport(monkeypatch, lambda request: pytest.fail("A late lookup still sent"))
    start = monotonic()
    assert jobs.run_next()
    assert monotonic() - start < 0.4
    delivery.refresh_from_db()
    assert (delivery.status, delivery.error) == ("pending", "The receiver took too long to answer")
    assert delivery.next_attempt


def test_a_host_not_found_yet_is_retried_a_few_times(delivery, monkeypatch):
    def missing(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(webhooks.socket, "getaddrinfo", missing)
    _transport(monkeypatch, lambda request: pytest.fail("No address was resolved"))
    for attempt in range(1, webhooks.NOT_FOUND_ATTEMPTS + 1):
        past = timezone.now() - timedelta(seconds=1)
        Job.objects.filter(status="queued").update(run_after=past)
        WebhookDelivery.objects.filter(id=delivery.id).update(next_attempt=past if attempt > 1 else None)
        assert jobs.run_next()
        delivery.refresh_from_db()
        assert delivery.attempts == attempt
        assert delivery.error == "The address could not be found"
        expected = "failed" if attempt == webhooks.NOT_FOUND_ATTEMPTS else "pending"
        assert delivery.status == expected
    assert not Job.objects.filter(status="queued").exists()


def test_webhooks_connect_directly_even_when_a_proxy_is_set(delivery, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalid:3128")
    seen = []
    _transport(monkeypatch, lambda request: seen.append(request.url.host) or httpx.Response(204))
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert delivery.status == "delivered"
    assert seen == ["93.184.215.14"]


def test_a_webhook_turned_off_between_addresses_sends_nothing_more(delivery, monkeypatch):
    _database_reachable_by_name(monkeypatch)
    monkeypatch.setattr(webhooks, "_resolve", lambda host: ["93.184.215.14", "93.184.215.15"])
    sent = []

    def turn_off():
        Webhook.objects.filter(id=delivery.webhook_id).update(revoked=timezone.now())
        connection.close()  # This runs on its own thread.

    async def first_stalls_then_fails(request):
        if request.url.host == "93.184.215.14":
            with ThreadPoolExecutor(1) as pool:
                await asyncio.get_running_loop().run_in_executor(pool, turn_off)
            raise httpx.ConnectError("Stalled, then refused")
        sent.append(request)
        return httpx.Response(200)

    _transport(monkeypatch, lambda request: pytest.fail("Sent synchronously"), first_stalls_then_fails)
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert not sent
    assert (delivery.status, delivery.error) == ("failed", "The webhook was turned off")


def _crash_after_claiming(attempts_before: int = 0) -> Job:
    """A worker claims the delivery job and the delivery's next attempt, then dies before sending."""
    WebhookDelivery.objects.update(attempts=attempts_before)
    job = jobs.claim()
    assert webhooks._claim(job) is not None
    Job.objects.filter(id=job.id).update(locked=timezone.now() - 2 * jobs.STALE_AFTER)
    return job


def test_a_recovered_last_attempt_is_not_sent_again(delivery, monkeypatch):
    _crash_after_claiming(webhooks.MAX_ATTEMPTS - 1)
    assert jobs.requeue_stale() == 1
    _transport(monkeypatch, lambda request: pytest.fail("Sent an attempt past the limit"))
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert delivery.attempts == webhooks.MAX_ATTEMPTS
    assert delivery.status == "failed"


def test_a_delivery_whose_worker_died_moments_after_claiming_it_is_sent_again(delivery, monkeypatch):
    # The worker waited almost the whole stale period for the delivery, so its claim is recent.
    _crash_after_claiming()
    assert jobs.requeue_stale() == 1
    sent = []
    _transport(monkeypatch, lambda request: sent.append(request) or httpx.Response(200))
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert len(sent) == 1
    assert (delivery.status, delivery.attempts) == ("delivered", 2)


def test_a_dead_job_giving_up_never_fails_an_attempt_a_newer_job_owns(delivery, monkeypatch):
    _transport(monkeypatch, lambda request: httpx.Response(503))
    # Job A sends, schedules the retry as job B, then dies before marking itself done.
    first = jobs.claim()
    webhooks.deliver(first)
    retry = Job.objects.get(status="queued")
    WebhookDelivery.objects.update(next_attempt=timezone.now() - timedelta(seconds=1))
    Job.objects.filter(id=retry.id).update(run_after=timezone.now() - timedelta(seconds=1))
    second = jobs.claim()
    assert second.id == retry.id
    claimed = webhooks._claim(second)
    assert claimed is not None
    # A recorded its attempt and finished in one transaction, so it cannot die in between any
    # more. Put it back as if it had, to check giving up still leaves B's attempt alone.
    assert Job.objects.get(id=first.id).status == "done"
    # A's worker is gone for good: the queue gives up on it while B is sending.
    Job.objects.filter(id=first.id).update(
        status="running", attempts=jobs.MAX_ATTEMPTS, locked=timezone.now() - 2 * jobs.STALE_AFTER
    )
    assert jobs.requeue_stale() == 1
    webhooks._record(second, claimed[0], 503, "The receiver answered 503", True)
    delivery.refresh_from_db()
    assert (delivery.status, delivery.attempts) == ("pending", 2)
    assert delivery.next_attempt is not None


def test_a_replaced_job_attempt_never_claims_the_delivery(delivery, monkeypatch):
    # The worker waited so long for the delivery that the queue gave its job to another.
    WebhookDelivery.objects.update(attempts=webhooks.MAX_ATTEMPTS - 1)
    stalled = jobs.claim()
    Job.objects.filter(id=stalled.id).update(locked=timezone.now() - 2 * jobs.STALE_AFTER)
    assert jobs.requeue_stale() == 1
    replacement = jobs.claim()
    assert replacement.id == stalled.id
    sent = []
    _transport(monkeypatch, lambda request: sent.append(request) or httpx.Response(200))
    assert webhooks._claim(stalled) is None
    webhooks.deliver(replacement)
    delivery.refresh_from_db()
    assert len(sent) == 1
    assert (delivery.status, delivery.attempts) == ("delivered", webhooks.MAX_ATTEMPTS)


def test_an_earlier_attempt_of_the_same_job_never_fails_a_delivery_its_replacement_owns(
    delivery, monkeypatch
):
    stalled = jobs.claim()
    Job.objects.filter(id=stalled.id).update(locked=timezone.now() - 2 * jobs.STALE_AFTER)
    assert jobs.requeue_stale() == 1
    replacement = jobs.claim()
    claimed = webhooks._claim(replacement)
    assert claimed is not None
    # The stalled attempt now fails, with the job as it last saw it.
    webhooks.fail_delivery(stalled)
    webhooks._record(replacement, claimed[0], 503, "The receiver answered 503", True)
    delivery.refresh_from_db()
    assert delivery.status == "pending" and delivery.next_attempt is not None


def test_a_claim_names_a_job_in_its_own_workspace_only(delivery, monkeypatch):
    other = Workspace.objects.create(organisation=delivery.workspace.organisation, name="Other")
    elsewhere = jobs.enqueue(other, "build_brief", {})
    Job.objects.filter(id=elsewhere.id).update(status="running", attempts=1)
    WebhookDelivery.objects.update(claimed_by=f"{elsewhere.id}:1", attempts=1)
    sent = []
    _transport(monkeypatch, lambda request: sent.append(request) or httpx.Response(200))
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert len(sent) == 1 and delivery.status == "delivered"
