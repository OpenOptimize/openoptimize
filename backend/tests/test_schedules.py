"""Work that comes round again: docs/decisions/0082."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import Workspace, hold_workspace
from briefs import jobs, schedules
from briefs.models import Job, Schedule

pytestmark = pytest.mark.django_db(transaction=True)

KIND = "made_up"
DAY = timedelta(days=1)


@pytest.fixture
def ws(owner, monkeypatch) -> Workspace:
    monkeypatch.setitem(schedules.EVERY, KIND, DAY)
    return Workspace.objects.get()


def due(ws: Workspace, ago: timedelta, **extra) -> Schedule:
    return Schedule.objects.create(
        workspace=ws, kind=KIND, subject=uuid.uuid4(), due=timezone.now() - ago, **extra
    )


def at_once(call, times: int = 1) -> list:
    """What the call gives in each of several threads, as several workers would run it."""

    def one(_n: int):
        try:
            return call()
        finally:
            connection.close()

    with ThreadPoolExecutor(times) as pool:
        return list(pool.map(one, range(times)))


def queued() -> int:
    return Job.objects.filter(kind=KIND).count()


def test_what_is_due_is_queued_once_and_moves_to_its_next_turn(ws):
    row = due(ws, timedelta(minutes=3))
    was = row.due
    assert schedules.tick() == 1 and schedules.tick() == 0
    row.refresh_from_db()
    assert row.due == was + DAY
    job = Job.objects.get(kind=KIND)
    assert (job.workspace_id, job.payload) == (ws.id, {"subject": str(row.subject)})


def test_after_a_week_off_it_catches_up_once_and_keeps_its_time_of_day(ws):
    row = due(ws, timedelta(days=7, minutes=3))
    was = row.due
    schedules.tick()
    schedules.tick()
    row.refresh_from_db()
    assert queued() == 1
    assert row.due == was + 8 * DAY and row.due > timezone.now()


def test_a_workspace_being_deleted_never_holds_up_the_others(ws):
    row = due(ws, timedelta(minutes=3))
    with transaction.atomic():
        Workspace.objects.select_for_update().get(id=ws.id)
        assert at_once(schedules.tick) == [0]
    # Still due, so had the deletion failed it would have its turn.
    assert Schedule.objects.get(id=row.id).due == row.due and schedules.tick() == 1


def test_one_not_due_or_switched_off_or_of_a_kind_no_longer_known_is_left(ws):
    due(ws, -timedelta(hours=1))
    due(ws, timedelta(hours=1), on=False)
    Schedule.objects.create(workspace=ws, kind="gone", subject=uuid.uuid4(), due=timezone.now())
    assert schedules.tick() == 0 and not Job.objects.exists()


def test_a_turn_still_waiting_stands_for_the_next_one(ws):
    row = due(ws, timedelta(minutes=1))
    schedules.tick()
    Schedule.objects.filter(id=row.id).update(due=timezone.now())
    assert schedules.tick() == 0 and queued() == 1


def test_several_workers_looking_at_once_queue_each_only_once(ws):
    for _ in range(5):
        due(ws, timedelta(minutes=1))

    assert sum(at_once(schedules.tick, 4)) == 5
    assert queued() == 5


def test_a_row_another_worker_holds_is_not_waited_for(ws):
    row = due(ws, timedelta(minutes=1))

    with transaction.atomic():
        Schedule.objects.select_for_update().get(id=row.id)
        assert at_once(schedules.tick) == [0]
    assert schedules.tick() == 1


def test_one_that_cant_be_queued_never_stops_the_others_or_the_worker(ws, monkeypatch):
    bad, good = due(ws, timedelta(hours=2)), due(ws, timedelta(hours=1))
    enqueue = jobs.enqueue

    def broken(workspace, kind, payload):
        if payload["subject"] == str(bad.subject):
            raise RuntimeError
        return enqueue(workspace, kind, payload)

    monkeypatch.setattr(jobs, "enqueue", broken)
    assert schedules.tick() == 1
    assert Job.objects.get().payload["subject"] == str(good.subject)
    monkeypatch.undo()
    schedules.EVERY[KIND] = DAY
    # It is still due, so it is only late.
    assert schedules.tick() == 1
    del schedules.EVERY[KIND]


def test_first_turns_are_spread_over_the_round_and_always_the_same(monkeypatch):
    monkeypatch.setitem(schedules.EVERY, KIND, DAY)
    now = datetime(2026, 12, 26, 9, 30, tzinfo=UTC)
    subjects = [uuid.uuid5(uuid.NAMESPACE_URL, str(n)) for n in range(200)]
    first = [schedules.first_due(KIND, s, now) for s in subjects]
    assert all(now < d <= now + DAY for d in first)
    assert len({d.hour for d in first}) == 24
    assert first == [schedules.first_due(KIND, s, now) for s in subjects]


def held(ws: Workspace, call, *args) -> None:
    """As its callers do: with the workspace held."""
    with transaction.atomic():
        hold_workspace(ws.id)
        call(ws, *args)


def test_adding_again_leaves_the_switch_alone_and_switching_on_skips_what_was_missed(ws):
    subject = uuid.uuid4()
    held(ws, schedules.add, KIND, subject)
    held(ws, schedules.switch, KIND, subject, False)
    held(ws, schedules.add, KIND, subject)
    row = Schedule.objects.get()
    assert not row.on
    Schedule.objects.update(due=timezone.now() - 3 * DAY)
    held(ws, schedules.switch, KIND, subject, True)
    row.refresh_from_db()
    assert row.on and row.due > timezone.now()


def test_the_worker_looks_among_its_housekeeping():
    assert schedules.tick in jobs.HOUSEKEEPING
