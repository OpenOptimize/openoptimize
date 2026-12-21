"""One pace per site, however many worker threads read it (issue #303, decision 0061).

These run real threads against the real database and its clock: the pace is shared through
the site's row and its pace lock, so nothing here stands in for the lock, the clock or the wait.
"""

from __future__ import annotations

import threading
import time
import traceback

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


def rows(site: Site):
    return Site.objects.in_workspace(site.workspace_id).filter(id=site.id)


def in_threads(*steps, names: list[str] | None = None) -> None:
    """Run each step on a thread of its own, as worker threads do, all starting together."""
    errors: list[str] = []
    start = threading.Barrier(len(steps))

    def run(step) -> None:
        try:
            start.wait()
            step()
        except BaseException as e:  # noqa: BLE001 - reported below
            errors.append("".join(traceback.format_exception(e)))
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
    assert not errors, "\n".join(errors)


def gaps(times: list[float]) -> list[float]:
    ordered = sorted(times)
    return [b - a for a, b in zip(ordered, ordered[1:], strict=False)]


def pace_lock_is_free(site: Site) -> bool:
    """Asked from a connection of its own: the one that took the lock could take it again."""
    free: list[bool] = []

    def probe() -> None:
        key = [indexing._PACE_LOCK, str(site.id)]
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s, hashtext(%s))", key)
            free.append(cursor.fetchone()[0])
            if free[0]:
                cursor.execute("SELECT pg_advisory_unlock(%s, hashtext(%s))", key)

    in_threads(probe)
    return free[0]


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
    # Each request noted a full gap after the one before, whichever thread sent it, on the
    # database's clock...
    assert min(gaps(confirmed)) >= GAP - 1e-6
    # ...and reached the site that far apart, give or take the moment a request takes to go
    # (building its client and opening the connection).
    assert min(gaps(pages)) >= GAP * 0.5
    # Ten requests take at least nine gaps (on this machine's clock, which runs with the
    # database's: both are on one host here).
    assert time.monotonic() - began >= 9 * GAP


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
    rows(site).update(sent_at=indexing._now() + 0.5)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(indexing, "_sleep", held_up)
        in_threads(lambda: reads("p0"), lambda: reads("p1"), names=["late", "next"])
    assert len(pages) == 2
    assert confirmed[1] - confirmed[0] >= GAP - 1e-6
    assert pages[1] - pages[0] >= GAP * 0.5


def test_a_paid_read_held_up_after_its_turn_still_goes_alone(site, pages):
    """A paid read takes its turn, then may wait for its job's row while it sets its cost
    aside, and its answer may be slow. No other request goes meanwhile, and the next one goes
    a full gap after the answer."""
    turned = threading.Event()
    times: dict[str, float] = {}

    def paid() -> None:
        pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
        with pace.paid() as go:
            turned.set()
            time.sleep(GAP * 2)  # held up setting its cost aside
            go()
            times["paid sent"] = time.monotonic()
            time.sleep(GAP * 2)  # a slow answer
            times["answered"] = time.monotonic()

    def plain() -> None:
        assert turned.wait(5)
        fetch.read_site_page(
            "https://example.com/p0", pace=indexing._paced(site.workspace_id, site.id, site.rate, 0)
        )

    in_threads(paid, plain)
    assert len(pages) == 1
    assert pages[0] - times["answered"] >= GAP * 0.5


def test_the_next_request_is_a_gap_from_a_paid_answer(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    with pace.paid() as go:
        go()
        sent = pace.sent
        time.sleep(GAP / 2)
    answered = rows(site).get().sent_at
    assert answered > sent
    with pace():
        assert pace.sent - answered >= GAP - 1e-6


def test_an_answer_never_moves_the_pace_back(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    with pace.paid() as go:
        go()
        rows(site).update(sent_at=pace.sent + 60)  # a request a minute ahead
    assert rows(site).get().sent_at == pace.sent + 60


def test_a_paid_read_that_never_went_leaves_the_pace_alone(site):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    with pace.paid():
        pass  # paid for in the last day: nothing was sent
    assert rows(site).get().sent_at is None


def test_a_thread_held_up_behind_the_sites_row_counts_its_gap_from_when_it_got_it(site, pages):
    """A page's write or a site edit can hold the site's row while a thread notes its request.
    The time noted is when it got the row, so the wait never eats into the next gap."""
    confirmed: list[float] = []
    held = threading.Event()

    def holds_the_row() -> None:
        with transaction.atomic():
            list(rows(site).select_for_update())
            held.set()
            time.sleep(GAP * 2)

    def reads(path: str) -> None:
        assert held.wait(5)
        pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
        fetch.read_site_page(f"https://example.com/{path}", pace=pace)
        confirmed.append(pace.sent)

    in_threads(holds_the_row, lambda: reads("p0"), lambda: reads("p1"))
    assert len(pages) == 2
    assert min(gaps(confirmed)) >= GAP - 1e-6
    assert min(gaps(pages)) >= GAP * 0.5


def test_a_deleted_site_stops_the_request(site, pages):
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0)
    rows(site).delete()
    with pytest.raises(jobs.Gone):
        fetch.read_site_page("https://example.com/p0", pace=pace)
    assert pages == []
    assert pace_lock_is_free(site)


def test_the_job_is_kept_alive_while_waiting(site, monkeypatch):
    """However long the queue or the crawl delay, the run shows its job is alive as it waits,
    and stops waiting once the job is lost."""
    monkeypatch.setattr(indexing, "_ALIVE_EVERY", 0.05)
    shown: list[float] = []
    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0, lambda: shown.append(time.monotonic()))
    rows(site).update(sent_at=indexing._now() + 0.3)  # a long wait
    with pace():
        pass
    assert len(shown) >= 3

    def lost() -> None:
        raise jobs.LeaseLost

    pace = indexing._paced(site.workspace_id, site.id, site.rate, 0, lost)
    rows(site).update(sent_at=indexing._now() + 0.3)
    with pytest.raises(jobs.LeaseLost), pace():
        pass
    assert pace_lock_is_free(site)


def test_a_thread_queued_behind_a_long_turn_keeps_its_job_alive(site, monkeypatch):
    monkeypatch.setattr(indexing, "_ALIVE_EVERY", 0.1)
    turned = threading.Event()
    shown: list[float] = []

    def long_turn() -> None:
        with indexing._paced(site.workspace_id, site.id, site.rate, 0).paid():
            turned.set()
            time.sleep(0.5)

    def queued() -> None:
        assert turned.wait(5)
        with indexing._paced(site.workspace_id, site.id, site.rate, 0, lambda: shown.append(1))():
            pass

    in_threads(long_turn, queued)
    assert len(shown) >= 2


def test_a_time_noted_ahead_of_now_holds_the_site_up_no_more_than_a_gap(site):
    """The database's clock may step back: the time already noted is then ahead of now."""
    rows(site).update(sent_at=indexing._now() + 600)
    began = time.monotonic()
    with indexing._paced(site.workspace_id, site.id, site.rate, 0)():
        pass
    assert time.monotonic() - began < GAP + 1
