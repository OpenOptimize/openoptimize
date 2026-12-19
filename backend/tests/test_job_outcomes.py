"""A job's outcome is written whole, and a webhook delivery is sent only by the attempt that owns it.

See "Locks and job ownership" in docs/decisions/0038.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import httpx
import pytest
from django.db import OperationalError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Brief, Draft, Job
from publicapi import webhooks
from publicapi.models import Webhook, WebhookDelivery

from .helpers import DOC, send
from .test_score_split import (  # noqa: F401 - offline_builder is a fixture
    _hook_and_delivery,
    _in_a_thread,
    _make_ready_brief,
    offline_builder,
)

# Four canned pages stand in for search and web fetches in every test here.
pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.usefixtures("offline_builder")]


class Crash(BaseException):
    """The worker process dying: nothing in the job code catches it."""


def _hook(events=("brief.ready", "brief.failed")) -> Webhook:
    return Webhook.objects.create(
        workspace=Workspace.objects.get(), url="https://a.example.com/hook", events=list(events), secret="s"
    )


def _queue_breaks(monkeypatch, times: int | None) -> None:
    """Queueing a webhook delivery fails, the first `times` times or every time."""
    real = webhooks._queue
    calls = {"n": 0}

    def breaks(delivery, run_after=None):
        calls["n"] += 1
        if times is None or calls["n"] <= times:
            raise OperationalError("the database went away")
        return real(delivery, run_after)

    monkeypatch.setattr(webhooks, "_queue", breaks)


def test_a_build_whose_webhook_cannot_be_queued_is_not_left_without_it(owner, monkeypatch):
    _hook()
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    _queue_breaks(monkeypatch, times=1)
    jobs.run_next()
    brief = Brief.objects.get(id=made.json()["id"])
    job = Job.objects.get(kind="build_brief")
    events = list(WebhookDelivery.objects.filter(brief_id=brief.id).values_list("event", flat=True))
    # The build's outcome went with its notification; what was written instead has its own.
    assert brief.status == Brief.Status.FAILED and job.status == Job.Status.FAILED
    assert events == ["brief.failed"]


def test_a_build_is_kept_for_recovery_while_its_webhook_cannot_be_queued(owner, monkeypatch):
    _hook()
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    real = webhooks._queue
    _queue_breaks(monkeypatch, times=None)
    jobs.run_next()
    job = Job.objects.get(kind="build_brief")
    # Neither the build nor its failure could be written whole, so neither was.
    assert job.status == Job.Status.RUNNING
    assert Brief.objects.get(id=made.json()["id"]).status != Brief.Status.READY
    assert not WebhookDelivery.objects.exists()

    monkeypatch.setattr(webhooks, "_queue", real)
    Job.objects.filter(id=job.id).update(locked=job.locked - timedelta(days=1))
    assert jobs.requeue_stale() == 1
    jobs.run_next()
    assert Brief.objects.get(id=made.json()["id"]).status == Brief.Status.READY
    assert list(WebhookDelivery.objects.values_list("event", flat=True)) == ["brief.ready"]


def test_recovery_goes_on_past_a_job_whose_failure_cannot_be_written(owner, monkeypatch):
    _hook()
    send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    workspace = Workspace.objects.get()
    later = jobs.enqueue(
        workspace, "import_page", {"brief_id": "x", "url": "https://a.example", "user_id": "x"}
    )
    stale = timezone.now() - timedelta(hours=1)
    Job.objects.update(status=Job.Status.RUNNING, attempts=jobs.MAX_ATTEMPTS, locked=stale)
    _queue_breaks(monkeypatch, times=None)
    assert jobs.requeue_stale() == 1
    assert Job.objects.get(id=later.id).status == Job.Status.FAILED
    assert Job.objects.get(kind="build_brief").status == Job.Status.RUNNING


def test_a_build_whose_failure_cannot_be_told_is_failed_a_day_after_recovery_first_could_not(
    owner, monkeypatch
):
    _hook()
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    _queue_breaks(monkeypatch, times=None)
    job = Job.objects.get(kind="build_brief")
    # Its last attempt began long ago, as after a worker outage: that alone is no reason to give up.
    Job.objects.filter(id=job.id).update(
        status=Job.Status.RUNNING, attempts=jobs.MAX_ATTEMPTS, locked=timezone.now() - timedelta(days=3)
    )
    assert jobs.requeue_stale() == 0
    first = Job.objects.get(id=job.id)
    assert first.status == Job.Status.RUNNING and "unsettled_since" in first.result
    # Within a day of the first pass that could not write it, recovery keeps trying.
    assert jobs.requeue_stale() == 0
    assert Job.objects.get(id=job.id).result == first.result

    past = timezone.now() - jobs.GIVE_UP_AFTER - timedelta(hours=1)
    Job.objects.filter(id=job.id).update(result={"unsettled_since": past.isoformat()})
    assert jobs.requeue_stale() == 1
    assert Job.objects.get(id=job.id).status == Job.Status.FAILED
    # The brief no longer waits on the build, so it no longer holds a build slot.
    assert Brief.objects.get(id=made.json()["id"]).status == Brief.Status.FAILED
    assert not WebhookDelivery.objects.exists()
    assert jobs.requeue_stale() == 0


def test_the_queue_cannot_hand_a_delivery_to_another_attempt_while_it_is_sent(owner, monkeypatch, caplog):
    delivery, job = _hook_and_delivery(owner)
    # Past the stale limit, as a send that ran long would be.
    Job.objects.filter(id=job.id).update(locked=job.locked - timedelta(days=1))
    # Another stale delivery job, not being sent: the same recovery pass must put it back, which
    # shows the pass ran and skipped the job being sent rather than failing.
    idle = jobs.enqueue(job.workspace, webhooks.JOB_KIND, {"delivery_id": str(uuid.uuid4())})
    Job.objects.filter(id=idle.id).update(
        status=Job.Status.RUNNING, attempts=1, locked=job.locked - timedelta(days=1)
    )
    sent: list[str] = []
    answers: dict = {}

    def recover_and_send_again() -> tuple[int, list[str]]:
        moved = jobs.requeue_stale((webhooks.JOB_KIND,))
        ran = []
        while (again := jobs.claim((webhooks.JOB_KIND,))) is not None:
            ran.append(str(again.id))
            jobs.run(again)
        return moved, ran

    def post(url, body, headers, still_active):
        sent.append(headers["OpenOptimize-Delivery"])
        if len(sent) == 1:
            # Another worker's recovery pass, between this attempt's last check and its send.
            other = _in_a_thread(answers, "other", recover_and_send_again)
            other.start()
            other.join(timeout=30)
            answers["finished"] = not other.is_alive()
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", post)
    jobs.run(job)
    assert answers["finished"], "the other worker's recovery pass did not finish"
    # The pass put back only the idle job, and ran only that one.
    assert answers["other"] == (1, [str(idle.id)])
    assert "Could not recover" not in caplog.text
    assert sent == [str(delivery.id)]
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.DELIVERED and len(delivery.history) == 1


def test_an_attempt_replaced_before_it_sends_sends_nothing(owner, monkeypatch):
    delivery, job = _hook_and_delivery(owner)
    sent: list[str] = []
    monkeypatch.setattr(webhooks, "_post", lambda *args: sent.append("sent") or httpx.Response(200))
    real = webhooks._claim

    def claim_then_replaced(job):
        claimed = real(job)
        # The worker stalls after its claim; the queue puts the job back and runs it again.
        Job.objects.filter(id=job.id).update(status=Job.Status.QUEUED)
        jobs.claim((webhooks.JOB_KIND,))
        return claimed

    monkeypatch.setattr(webhooks, "_claim", claim_then_replaced)
    jobs.run(job)
    assert sent == []
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.PENDING and delivery.history == []


def test_a_failed_read_before_the_send_is_retried_like_any_send_error(owner, monkeypatch):
    delivery, job = _hook_and_delivery(owner)

    def fails(execute, sql, params, many, context):
        if '"publicapi_webhook"' in sql and "revoked" in sql:
            # A statement that really fails, aborting what it runs in, as a cancelled query would.
            return execute("SELECT 1/0", None, many, context)
        return execute(sql, params, many, context)

    def post(url, body, headers, still_active):
        with connection.execute_wrapper(fails):
            still_active()
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", post)
    jobs.run(job)
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.PENDING
    assert delivery.next_attempt is not None and len(delivery.history) == 1
    assert delivery.history[0]["error"] == "Could not send (DataError)"
    assert Job.objects.get(id=job.id).status == Job.Status.DONE


@pytest.mark.parametrize("why", ["no attempt left", "turned off", "secret unreadable"])
def test_a_delivery_failed_when_claimed_fails_with_its_job(owner, monkeypatch, why):
    delivery, job = _hook_and_delivery(owner)
    if why == "no attempt left":
        # A worker died after claiming the last attempt.
        WebhookDelivery.objects.filter(id=delivery.id).update(
            attempts=webhooks.MAX_ATTEMPTS, claimed_by=f"{job.id}:0"
        )
    elif why == "secret unreadable":
        # Unreadable, as a secret sealed with a lost link key is: the same branch reads both.
        Webhook.objects.filter(id=delivery.webhook_id).update(secret_sealed="not a sealed secret")
    else:
        Webhook.objects.filter(id=delivery.webhook_id).update(revoked=job.locked)
    real = jobs.finish

    def crash(job):
        raise Crash

    monkeypatch.setattr(jobs, "finish", crash)
    with pytest.raises(Crash):
        jobs.run(job)
    delivery.refresh_from_db()
    # Neither or both: never a failed delivery beside a job still running.
    assert (delivery.status, Job.objects.get(id=job.id).status) == (
        WebhookDelivery.Status.PENDING,
        Job.Status.RUNNING,
    )

    monkeypatch.setattr(jobs, "finish", real)
    jobs.run(job)
    delivery.refresh_from_db()
    assert (delivery.status, Job.objects.get(id=job.id).status) == (
        WebhookDelivery.Status.FAILED,
        Job.Status.DONE,
    )


def test_the_migration_takes_the_score_off_drafts_nobody_saved(owner):
    untouched = _make_ready_brief(owner)
    written = _make_ready_brief(owner, "rye starter")
    assert send(owner, "put", f"/api/briefs/{written}/draft", {"doc": DOC, "revision": 0}).status_code == 200
    kept = Draft.objects.get(brief_id=written).score
    # What a rebuild or term change used to leave on a draft nobody had written in.
    Draft.objects.filter(brief_id=untouched).update(score=0, scorer="0.6.0")

    executor = MigrationExecutor(connection)
    executor.migrate([("briefs", "0012_upload_key")])
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())

    assert Draft.objects.filter(brief_id=untouched).values_list("score", "scorer").get() == (None, "")
    assert Draft.objects.get(brief_id=written).score == kept
    listed = {b["id"]: b for b in owner.get("/api/briefs").json()["items"]}
    assert (listed[untouched]["started"], listed[untouched]["score"]) == (False, None)
    assert owner.get("/api/briefs").json()["stats"]["average_score"] == kept


def test_recovery_counts_only_the_jobs_it_committed(owner, monkeypatch):
    workspace = Workspace.objects.get()
    job = jobs.enqueue(
        workspace, "import_page", {"brief_id": "x", "url": "https://a.example", "user_id": "x"}
    )
    Job.objects.filter(id=job.id).update(
        status=Job.Status.RUNNING, attempts=1, locked=timezone.now() - timedelta(days=1)
    )
    wrapper = type(connections["default"])
    real = wrapper.commit

    def commit_fails(self):
        raise OperationalError("the connection dropped as it committed")

    monkeypatch.setattr(wrapper, "commit", commit_fails)
    moved = jobs.requeue_stale()
    monkeypatch.setattr(wrapper, "commit", real)
    assert moved == 0
    assert Job.objects.get(id=job.id).status == Job.Status.RUNNING
    assert jobs.requeue_stale() == 1
    assert Job.objects.get(id=job.id).status == Job.Status.QUEUED


def _claim_fields(job: Job, delivery: WebhookDelivery):
    delivery.attempts += 1
    delivery.last_attempt = timezone.now()
    delivery.claimed_by = webhooks._owner(job)
    delivery.save(update_fields=["attempts", "last_attempt", "claimed_by"])
    body = json.dumps(delivery.payload).encode()
    return delivery, body, {"OpenOptimize-Delivery": str(delivery.id)}


def _claim_on_owner_read_first(job: Job):
    """`_claim` with its owner read before the delivery's lock, and that earlier value used."""
    with transaction.atomic():
        if not webhooks._running(job.workspace, webhooks._owner(job)).select_for_update().exists():
            return None
        prior_owner = webhooks._pending(job).values_list("claimed_by", flat=True).first()
        delivery = webhooks._pending(job).select_for_update(of=("self",)).select_related("webhook").first()
        if delivery is None or (prior_owner and webhooks._running(delivery.workspace, prior_owner).exists()):
            return None
        return _claim_fields(job, delivery)


def _claim_on_a_row_read_under_an_earlier_lock(job: Job):
    """`_claim` deciding on a row it read under a lock it has since given up, then locked again."""
    with transaction.atomic():
        delivery = webhooks._pending(job).select_for_update(of=("self",)).select_related("webhook").first()
    if delivery is None:
        return None
    with transaction.atomic():
        if not webhooks._running(job.workspace, webhooks._owner(job)).select_for_update().exists():
            return None
        webhooks._pending(job).select_for_update(of=("self",)).filter(id=delivery.id).first()
        if delivery.claimed_by and webhooks._running(delivery.workspace, delivery.claimed_by).exists():
            return None
        return _claim_fields(job, delivery)


STALE_CLAIMS = {
    "none": None,
    "owner read before the lock": _claim_on_owner_read_first,
    "row read under an earlier lock": _claim_on_a_row_read_under_an_earlier_lock,
}


@pytest.mark.parametrize("stale", list(STALE_CLAIMS))
def test_a_claim_made_while_an_attempt_was_not_holding_the_delivery_survives(owner, monkeypatch, stale):
    """Whenever the attempt being run reads the delivery without its lock, or gives the lock
    up, another job's attempt claims it. The first claim must stand: the attempt decides on
    the row it read under its lock, so it sees that claim and sends nothing."""
    delivery, job = _hook_and_delivery(owner)
    rival = jobs.enqueue(job.workspace, webhooks.JOB_KIND, {"delivery_id": str(delivery.id)})
    Job.objects.filter(id=rival.id).update(status=Job.Status.RUNNING, attempts=1, locked=timezone.now())
    rival.refresh_from_db()
    if STALE_CLAIMS[stale] is not None:
        monkeypatch.setattr(webhooks, "_claim", STALE_CLAIMS[stale])
    rival_claims: list[bool] = []
    sent: list[str] = []
    holding = {"delivery": False}

    def rival_claims_it() -> None:
        if rival_claims and rival_claims[-1]:
            return
        answers: dict = {}
        other = _in_a_thread(answers, "claim", lambda: CLAIM(rival))
        other.start()
        other.join(timeout=30)
        assert not other.is_alive(), "the rival claim waited on a lock the attempt still held"
        assert not isinstance(answers["claim"], Exception), answers["claim"]
        rival_claims.append(answers["claim"] is not None)

    def let_go() -> None:
        holding["delivery"] = False
        rival_claims_it()

    def watch(execute, sql, params, many, context):
        answer = execute(sql, params, many, context)
        if '"publicapi_webhookdelivery"' not in sql or not sql.lstrip().upper().startswith("SELECT"):
            return answer
        if "FOR UPDATE" in sql:
            if not holding["delivery"]:
                holding["delivery"] = True
                transaction.on_commit(let_go)
        elif not holding["delivery"]:
            rival_claims_it()
        return answer

    monkeypatch.setattr(
        webhooks, "_post", lambda url, body, headers, still_active: sent.append("sent") or httpx.Response(200)
    )
    with connection.execute_wrapper(watch):
        jobs.run(job)
    delivery.refresh_from_db()
    overwritten = any(rival_claims) and (
        delivery.claimed_by != webhooks._owner(rival) or delivery.attempts != 1 or sent
    )
    if stale == "none":
        # Offered every gap there was, the rival found the delivery already claimed each time.
        assert rival_claims and not any(rival_claims)
        assert sent == ["sent"] and delivery.attempts == 1
    else:
        assert any(rival_claims), "the rival never had a chance to claim"
        assert overwritten, "the stale claim was not caught"


CLAIM = webhooks._claim  # the rival always claims as the application does
