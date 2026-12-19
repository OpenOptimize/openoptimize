"""A webhook attempt cut off by a crash or restart (issue #184).

Every attempt that starts leaves a line in the delivery's history, and a delivery whose
queue job can't run again never stays pending.
"""

import httpx
import pytest
from django.utils import timezone

from accounts.models import User, Workspace
from briefs import jobs
from briefs.models import Job
from publicapi import webhooks
from publicapi.models import Webhook, WebhookDelivery

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def delivery(owner, settings, monkeypatch):
    settings.WEBHOOKS_ALLOW_PRIVATE = False
    monkeypatch.setattr(
        webhooks.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, "", ("93.184.215.14", 443))],
    )
    hook = Webhook.objects.create(
        workspace=Workspace.objects.get(),
        url="https://receiver.example/hook",
        secret="test-secret",
        events=["brief.ready"],
        created_by=User.objects.get(email="sam@example.com"),
    )
    (delivery,) = webhooks.queue_event(hook.workspace, "ping", None, only=hook)
    return delivery


@pytest.fixture
def receiver(monkeypatch):
    sent = []

    def answer(request):
        sent.append(request)
        return httpx.Response(204)

    monkeypatch.setattr(httpx.AsyncClient, "_init_transport", lambda *a, **kw: httpx.MockTransport(answer))
    return sent


def _dies_mid_send() -> Job:
    """A worker claims the delivery's attempt, then dies before the answer is recorded."""
    job = jobs.claim()
    assert webhooks._claim(job) is not None
    Job.objects.filter(id=job.id).update(locked=timezone.now() - 2 * jobs.STALE_AFTER)
    return job


def _history(delivery: WebhookDelivery) -> list[tuple[int, int | None, str]]:
    delivery.refresh_from_db()
    return [(entry["number"], entry["response_code"], entry["error"]) for entry in delivery.history]


def test_a_delivery_never_stays_pending_once_its_job_is_out_of_attempts(delivery):
    # The sequence in #184: attempt J:1 dies mid-send and still owns the delivery. Recovery
    # hands the job to J:2, which dies before it claims the delivery. The queue then gives up.
    job = _dies_mid_send()
    assert jobs.requeue_stale() == 1
    second = jobs.claim()
    assert (second.id, second.attempts) == (job.id, jobs.MAX_ATTEMPTS)
    Job.objects.filter(id=job.id).update(locked=timezone.now() - 2 * jobs.STALE_AFTER)
    assert jobs.requeue_stale() == 1
    assert Job.objects.get(id=job.id).status == Job.Status.FAILED
    delivery.refresh_from_db()
    assert (delivery.status, delivery.claimed_by) == (WebhookDelivery.Status.FAILED, "")
    assert delivery.error == "The delivery job stopped before it finished"
    assert _history(delivery) == [(1, None, webhooks.INTERRUPTED)]


def test_an_interrupted_attempt_stays_in_the_history_when_the_next_one_succeeds(delivery, receiver):
    _dies_mid_send()
    assert jobs.requeue_stale() == 1
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert (delivery.status, delivery.attempts, len(receiver)) == (WebhookDelivery.Status.DELIVERED, 2, 1)
    assert _history(delivery) == [(1, None, webhooks.INTERRUPTED), (2, 204, "")]


def test_an_interrupted_last_attempt_is_in_the_history_when_none_is_left(delivery, receiver):
    WebhookDelivery.objects.filter(id=delivery.id).update(attempts=webhooks.MAX_ATTEMPTS - 1)
    _dies_mid_send()
    assert jobs.requeue_stale() == 1
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert (delivery.status, delivery.attempts, len(receiver)) == ("failed", webhooks.MAX_ATTEMPTS, 0)
    assert _history(delivery) == [(webhooks.MAX_ATTEMPTS, None, webhooks.INTERRUPTED)]


def test_an_interrupted_attempt_is_kept_when_the_webhook_is_turned_off_meanwhile(delivery, receiver):
    _dies_mid_send()
    webhooks.disable(delivery.workspace, Webhook.objects.in_workspace(delivery.workspace))
    assert jobs.requeue_stale() == 1
    assert jobs.run_next()
    delivery.refresh_from_db()
    assert (delivery.status, delivery.error, len(receiver)) == ("failed", "The webhook was turned off", 0)
    assert _history(delivery) == [(1, None, webhooks.INTERRUPTED)]


def test_a_recorded_attempt_is_never_also_counted_as_interrupted(delivery, receiver):
    # Turned off while it was sent: the attempt records its answer, then a later job runs.
    job = jobs.claim()
    claimed = webhooks._claim(job)
    webhooks.disable(delivery.workspace, Webhook.objects.in_workspace(delivery.workspace))
    webhooks._record(job, claimed[0], 204, "", True)
    webhooks._queue(delivery)
    assert jobs.run_next()
    assert _history(delivery) == [(1, 204, "")]


def test_a_claim_left_on_a_settled_delivery_by_an_older_release_is_only_released(delivery, receiver):
    # Before #184 a delivery turned off while it was sent kept the claim of the attempt it recorded.
    job = jobs.claim()
    claimed = webhooks._claim(job)
    webhooks.disable(delivery.workspace, Webhook.objects.in_workspace(delivery.workspace))
    webhooks._record(job, claimed[0], 204, "", True)
    WebhookDelivery.objects.filter(id=delivery.id).update(claimed_by=claimed[0].claimed_by)
    webhooks._queue(delivery)
    assert jobs.run_next()
    assert _history(delivery) == [(1, 204, "")]
    assert delivery.claimed_by == ""


def test_an_answer_replaces_an_interrupted_line_for_the_same_attempt(delivery):
    job = jobs.claim()
    claimed = webhooks._claim(job)
    WebhookDelivery.objects.filter(id=delivery.id).update(
        history=[
            {"number": 1, "at": claimed[0].last_attempt.isoformat(), "response_code": None, "error": "x"}
        ]
    )
    webhooks._record(job, claimed[0], 204, "", True)
    assert _history(delivery) == [(1, 204, "")]
