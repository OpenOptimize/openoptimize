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
from briefs import jobs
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


def test_a_thread_held_up_in_its_wait_never_sends_close_to_the_next(site, pages):
    """A thread can be held up past its turn by the machine. The next thread's turn comes
    only a full gap after the late one's request, however long it was held up."""
    confirmed: list[float] = []
    holding = threading.Event()
    real = indexing._sleep

    def held_up(seconds: float) -> None:
        if threading.current_thread().name == "late":
            holding.set()
            seconds += GAP * 0.9
        real(seconds)

    def reads(path: str) -> None:
        pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
        if threading.current_thread().name == "next":
            assert holding.wait(5)  # asks while the late one holds the turn
        fetch.read_site_page(f"https://example.com/{path}", pace=pace)
        confirmed.append(pace.sent)

    # A request just booked to go a little ahead, so the late thread has a wait to be held up in.
    Site.objects.filter(id=site.id).update(sent_at=indexing._now() + 0.5)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(indexing, "_sleep", held_up)
        in_threads(lambda: reads("p0"), lambda: reads("p1"), names=["late", "next"])
    assert len(pages) == 2
    assert confirmed[1] - confirmed[0] >= GAP - 1e-6
    assert pages[1] - pages[0] >= GAP * 0.75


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


def test_the_next_request_is_a_gap_from_a_paid_answer(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    pace()
    time.sleep(GAP / 2)
    pace.answered()
    answered = Site.objects.get(id=site.id).sent_at
    assert answered > pace.sent
    pace()
    assert pace.sent - answered >= GAP - 1e-6


def test_an_answer_never_moves_the_pace_back(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    pace()
    Site.objects.filter(id=site.id).update(sent_at=pace.sent + 60)  # a request a minute ahead
    pace.answered()
    assert Site.objects.get(id=site.id).sent_at == pace.sent + 60


def test_a_thread_held_up_behind_the_sites_row_counts_its_gap_from_when_it_got_it(site, pages):
    """A page's write or a site edit can hold the site's row while a thread notes its request.
    The time noted is when it got the row, so the wait never eats into the next gap."""
    confirmed: dict[str, float] = {}
    held = threading.Event()
    asked = threading.Event()

    def holds_the_row() -> None:
        with transaction.atomic():
            list(Site.objects.select_for_update().filter(id=site.id))
            held.set()
            assert asked.wait(5)
            time.sleep(GAP * 2)

    def reads(path: str) -> None:
        assert held.wait(5)
        if threading.current_thread().name == "second":
            time.sleep(GAP / 4)  # asks for its turn after the first
        pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
        if threading.current_thread().name == "first":
            asked.set()
        fetch.read_site_page(f"https://example.com/{path}", pace=pace)
        confirmed[threading.current_thread().name] = pace.sent

    in_threads(holds_the_row, lambda: reads("p0"), lambda: reads("p1"), names=["row", "first", "second"])
    assert len(pages) == 2
    assert confirmed["second"] - confirmed["first"] >= GAP - 1e-6
    assert pages[1] - pages[0] >= GAP * 0.75


def test_a_deleted_site_stops_the_request(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    Site.objects.filter(id=site.id).delete()
    with pytest.raises(jobs.Gone):
        pace()
    pace.answered()
    # The pace lock is let go, so a later wait is not stuck behind it.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s, hashtext(%s))", [indexing._PACE_LOCK, str(site.id)])
        assert cursor.fetchone()[0]
        cursor.execute("SELECT pg_advisory_unlock(%s, hashtext(%s))", [indexing._PACE_LOCK, str(site.id)])
