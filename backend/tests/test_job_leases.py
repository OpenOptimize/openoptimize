"""An attempt that stalls past its lease must not write once another attempt has the job."""

import pytest

from briefs import jobs
from briefs.models import Brief, Job
from engine import build as build_mod

from .helpers import send

pytestmark = pytest.mark.django_db(transaction=True)


def _stall(job: Job) -> None:
    Job.objects.filter(id=job.id).update(locked=job.locked - jobs.STALE_AFTER * 2)


def test_a_stale_build_never_writes_over_the_attempt_that_replaced_it(owner, monkeypatch):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    Job.objects.filter(kind="build_brief").update(
        payload={"brief_id": made["id"], "previous": {"pages": ["old"]}}
    )
    stalled = jobs.claim()
    _stall(stalled)
    assert jobs.requeue_stale() == 1
    monkeypatch.setattr(build_mod, "build", lambda *a, **k: {"builder": "test", "terms": []})
    Brief.objects.filter(id=made["id"]).update(pages=["new"])
    assert jobs.run_next()
    replacement = Job.objects.get(id=stalled.id)
    assert (replacement.status, replacement.attempts) == ("done", 2)

    def wakes_then_fails(*_args, progress, **_kwargs):
        progress("Still going")
        raise build_mod.BuildError("The search failed")

    monkeypatch.setattr(build_mod, "build", wakes_then_fails)
    jobs.run(stalled)
    brief = Brief.objects.get(id=made["id"])
    assert (brief.status, brief.error, brief.progress, brief.pages) == ("ready", "", "", ["new"])
    assert Job.objects.get(id=stalled.id).locked == replacement.locked


def test_an_expired_attempt_never_revives_a_failed_job(owner, monkeypatch):
    send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"})
    job = jobs.claim()
    Job.objects.filter(id=job.id).update(attempts=jobs.MAX_ATTEMPTS)
    job.attempts = jobs.MAX_ATTEMPTS
    _stall(job)
    jobs.requeue_stale()
    assert Job.objects.get(id=job.id).status == "failed"
    monkeypatch.setattr(build_mod, "build", lambda *a, **k: {"builder": "test", "terms": []})
    jobs.run(job)
    assert Job.objects.get(id=job.id).status == "failed"
    assert Brief.objects.get().status == "failed"


def test_an_expired_attempt_never_fails_a_job_put_back_for_a_retry(owner, monkeypatch):
    send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"})
    job = jobs.claim()
    _stall(job)
    jobs.requeue_stale()

    def crashes(*_args, **_kwargs):
        raise RuntimeError("woke up late")

    monkeypatch.setattr(build_mod, "build", crashes)
    jobs.run(job)
    assert Job.objects.get(id=job.id).status == "queued"
    assert Brief.objects.get().status != "failed"
