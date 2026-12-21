"""One pace per site, however many worker threads read it (issue #303, decision 0060).

These run real threads against the real database and its clock: the pace is shared through
the site's row, so nothing here stands in for the lock, the clock or the wait.
"""

from __future__ import annotations

import threading
import time

import httpx
import pytest
from django.db import connection, transaction

from accounts.models import Organisation, Workspace
from engine import fetch
from sites import indexing
from sites.models import Site

from .test_site_index import HTML
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

GAP = 0.2  # five requests a second


@pytest.fixture
def site() -> Site:
    org = Organisation.objects.create(name="Pace test")
    workspace = Workspace.objects.create(organisation=org, name="Pace")
    return Site.objects.create(workspace=workspace, name="Example", home="https://example.com/", rate=1 / GAP)


def in_threads(*steps, names: list[str] | None = None) -> None:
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

    threads = [
        threading.Thread(target=run, args=(step,), name=(names or [None] * len(steps))[i])
        for i, step in enumerate(steps)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads), "a thread never finished"
    assert not errors, errors


def gaps(times: list[float]) -> list[float]:
    ordered = sorted(times)
    return [b - a for a, b in zip(ordered, ordered[1:], strict=False)]


@pytest.fixture
def pages(site_web):  # noqa: F811
    """`example.com` answers every page, noting when each request reached it."""
    _, _, replies = site_web
    arrived: list[float] = []

    async def answer(_request):
        arrived.append(time.monotonic())
        return httpx.Response(200, headers=HTML, stream=httpx.ByteStream(b"<html><p>Hi</p></html>"))

    for n in range(10):
        replies[f"/p{n}"] = answer
    return arrived


def test_two_threads_reading_one_site_keep_to_its_rate_together(site, pages):
    confirmed: list[float] = []

    def reads(first: int) -> None:
        pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
        for n in range(first, first + 5):
            fetch.read_site_page(f"https://example.com/p{n}", pace=pace)
            confirmed.append(pace.sent)

    began = time.monotonic()
    in_threads(lambda: reads(0), lambda: reads(5))
    assert len(pages) == len(confirmed) == 10
    # Each request confirmed a full gap after the one before, whichever thread sent it, on the
    # database's clock...
    assert min(gaps(confirmed)) >= GAP - 1e-6
    # ...and reaching the site that far apart, give or take the moment a request takes to go.
    assert min(gaps(pages)) >= GAP * 0.75
    # They take turns rather than waiting more than they need: ten requests, about nine gaps.
    assert 9 * GAP <= time.monotonic() - began < 9 * GAP + 2


def test_a_thread_that_wakes_late_never_sends_close_to_the_next(site, pages):
    """A thread can be held up between its turn and its request: by setting a paid read's cost
    aside, or by the machine. The next thread's turn has come by then, but its request still
    waits a full gap after the late one."""
    confirmed: list[float] = []
    booked = threading.Event()
    next_booked = threading.Event()
    turns: dict[str, float] = {}
    real_book, real_confirm = indexing._Pace.book, indexing._Pace.confirm

    def book(pace) -> bool:
        done = real_book(pace)
        turns[threading.current_thread().name] = pace.booked
        if threading.current_thread().name == "next":
            next_booked.set()
        return done

    def late(pace, *args) -> bool:
        if threading.current_thread().name == "late" and not booked.is_set():
            booked.set()
            # Held up until just before the other's turn, which it has booked by then.
            assert next_booked.wait(5)
            time.sleep(max(0.0, turns["next"] - indexing._now() - GAP * 0.1))
        return real_confirm(pace, *args)

    def reads(path: str) -> None:
        pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
        if threading.current_thread().name != "late":
            booked.wait(5)  # books after the late thread
        fetch.read_site_page(f"https://example.com/{path}", pace=pace)
        confirmed.append(pace.sent)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(indexing._Pace, "book", book)
        patch.setattr(indexing._Pace, "confirm", late)
        in_threads(lambda: reads("p0"), lambda: reads("p1"), names=["late", "next"])
    assert len(pages) == 2
    # The late request went within a gap of the other's turn, so that one had to wait more.
    assert min(confirmed) > turns["next"] - GAP
    assert min(gaps(confirmed)) >= GAP - 1e-6
    assert min(gaps(pages)) >= GAP * 0.75


def test_robots_crawl_delay_is_kept_across_threads(site, pages):
    confirmed: list[float] = []

    def reads(first: int) -> None:
        pace = indexing._paced(site.workspace_id, site.id, 100, 0.3)
        for n in range(first, first + 3):
            fetch.read_site_page(f"https://example.com/p{n}", pace=pace)
            confirmed.append(pace.sent)

    in_threads(lambda: reads(0), lambda: reads(3))
    assert len(pages) == 6 and min(gaps(confirmed)) >= 0.3 - 1e-6
    assert min(gaps(pages)) >= 0.3 * 0.75


def test_a_paid_request_counts_its_gap_from_when_it_went(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    pace.book()
    time.sleep(GAP / 2)  # its cost set aside
    assert pace.confirm()
    went = pace.sent
    pace()
    assert pace.sent - went >= GAP - 1e-6
    # About one gap: the turn booked before the payment never makes the next wait a gap longer.
    assert pace.sent - went < GAP * 1.9


def test_the_next_request_is_a_gap_from_a_paid_answer(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    pace()
    time.sleep(GAP / 2)
    pace.answered()
    answered = Site.objects.get(id=site.id).sent_at
    pace()
    assert pace.sent - answered >= GAP - 1e-6


def test_a_deleted_site_stops_nothing(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    Site.objects.filter(id=site.id).delete()
    pace()
    assert pace.book() is False and pace.confirm() is False
    pace.answered()


def test_a_paid_request_waiting_its_turn_stops_once_the_check_says_so(site):
    """A paid request that has to wait for another thread's request asks again whether it may
    still go (the run still holds its job) before it goes."""
    other = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    other()  # another thread's request went just now
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    asked: list[bool] = []

    class Lost(Exception):
        pass

    def still() -> None:
        asked.append(True)
        raise Lost

    with pytest.raises(Lost):
        pace.confirm(still)
    assert asked == [True] and pace.sent is None


def test_a_thread_kept_waiting_books_its_own_turn(site):
    """A thread told to wait takes the turn after those already booked, so threads that keep
    booking never pass it over for good."""
    sender = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    sender()
    waiting = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    queued = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    stop = Exception("stop")

    def booked_meanwhile() -> None:
        raise stop

    with transaction.atomic():
        Site.objects.filter(id=site.id).update(paced_at=sender.sent + GAP)  # another thread's turn
    with pytest.raises(Exception, match="stop"):
        waiting.confirm(booked_meanwhile)
    assert waiting.booked == pytest.approx(sender.sent + 2 * GAP)
    queued.book()
    assert queued.booked == pytest.approx(sender.sent + 3 * GAP)
