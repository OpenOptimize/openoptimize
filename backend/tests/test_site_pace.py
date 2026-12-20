"""One pace per site, however many worker threads read it (issue #303, decision 0060).

These run real threads against the real database and its clock: the pace is shared through
the site's row, so nothing here stands in for the lock, the clock or the wait.
"""

from __future__ import annotations

import threading
import time

import pytest
from django.db import connection, transaction

from accounts.models import Organisation, Workspace
from sites import indexing
from sites.models import Site

pytestmark = pytest.mark.django_db(transaction=True)

GAP = 0.2  # five requests a second


@pytest.fixture
def site() -> Site:
    org = Organisation.objects.create(name="Pace test")
    workspace = Workspace.objects.create(organisation=org, name="Pace")
    return Site.objects.create(workspace=workspace, name="Example", home="https://example.com/", rate=1 / GAP)


def in_threads(*steps) -> None:
    """Run each step on a thread of its own, as worker threads do, all starting together."""
    errors: list[BaseException] = []
    start = threading.Barrier(len(steps))

    def run(step) -> None:
        try:
            start.wait()
            step()
        except BaseException as e:  # noqa: BLE001 - reported below
            errors.append(e)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(step,)) for step in steps]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors


def gaps(times: list[float]) -> list[float]:
    ordered = sorted(times)
    return [b - a for a, b in zip(ordered, ordered[1:], strict=False)]


def request(pace, turns: list[float], step=None) -> None:
    """Wait as a request does, then note the turn it was given. The database's clock, read once
    the wait is over, must have reached that turn: a request never goes before it."""
    (step or pace)()
    turns.append(pace.booked)
    assert indexing._now() >= pace.booked


def test_two_threads_reading_one_site_keep_to_its_rate_together(site):
    turns: list[float] = []

    def reads() -> None:
        pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
        for _ in range(5):
            request(pace, turns)

    began = time.monotonic()
    in_threads(reads, reads)
    assert len(turns) == 10
    # Each request's turn a full gap after the one before, whichever thread it is...
    assert min(gaps(turns)) >= GAP - 1e-6
    # ...and they take turns rather than wait more than they need: ten requests, nine gaps.
    assert max(turns) - min(turns) == pytest.approx(9 * GAP, abs=GAP / 2)
    assert time.monotonic() - began >= 9 * GAP


def test_robots_crawl_delay_is_kept_across_threads(site):
    turns: list[float] = []

    def reads() -> None:
        pace = indexing._paced(site.workspace_id, site.id, 100, 0.3)
        for _ in range(3):
            request(pace, turns)

    in_threads(reads, reads)
    assert len(turns) == 6 and min(gaps(turns)) >= 0.3 - 1e-6


def test_a_paid_request_sent_late_waits_for_a_turn_another_thread_booked(site):
    """A paid request goes after the payment is set aside, later than its turn. If another
    thread has booked the next turn meanwhile, the paid one takes the turn after it."""
    turns: list[float] = []
    booked = threading.Event()
    others = threading.Event()

    def pays() -> None:
        pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
        request(pace, turns)
        booked.set()
        others.wait(5)  # setting the payment aside while the other thread books its turn
        request(pace, turns, pace.stamp)

    def reads() -> None:
        booked.wait(5)
        with transaction.atomic():
            # Booked as `pace()` does, but noted before the sleep, so the paid one goes after.
            last = Site.objects.get(id=site.id).paced_at
            mine = last + GAP
            Site.objects.filter(id=site.id).update(paced_at=mine)
        others.set()
        turns.append(mine)

    in_threads(pays, reads)
    assert len(turns) == 3 and min(gaps(turns)) >= GAP - 1e-6


def test_a_lone_paid_request_counts_its_gap_from_when_it_went(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    pace()
    time.sleep(GAP / 2)
    pace.stamp()
    went = pace.booked
    pace()
    assert pace.booked - went == pytest.approx(GAP)


def test_the_next_turn_is_a_gap_from_a_paid_answer(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    pace()
    time.sleep(GAP / 2)
    pace.answered()
    answered = Site.objects.get(id=site.id).paced_at
    pace()
    assert pace.booked - answered == pytest.approx(GAP)


def test_a_deleted_site_stops_nothing(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    Site.objects.filter(id=site.id).delete()
    pace()
    pace.stamp()
    pace.answered()
