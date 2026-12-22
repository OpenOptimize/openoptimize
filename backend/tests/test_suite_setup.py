"""How the suite itself is set up, so a run never stalls or trips over another (issue #321)."""

from pathlib import Path

import pytest
from django.db import connection

from . import timelimit
from .conftest import CHECKOUT, database_for

pytest_plugins = ["pytester"]


@pytest.mark.django_db
def test_this_checkout_has_a_test_database_of_its_own(django_db_modify_db_settings):
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        assert cursor.fetchone()[0] == database_for(django_db_modify_db_settings)


def test_the_time_limits_tried_below_are_in_place_for_this_suite(pytestconfig):
    hooks = pytestconfig.pluginmanager.hook
    for name in (
        "pytest_runtest_setup",
        "pytest_runtest_call",
        "pytest_runtest_teardown",
        "pytest_unconfigure",
    ):
        placed = [impl.function for impl in getattr(hooks, name).get_hookimpls()]
        assert getattr(timelimit, name) in placed


def test_no_two_checkouts_or_workers_share_a_test_database_however_long_the_name():
    long = "test_" + "é" * 40
    names = [
        database_for(name, checkout)
        for name in ("test_openoptimize", f"{long}_gw0", f"{long}_gw1")
        for checkout in (CHECKOUT, Path("/work/two"))
    ]
    assert len(set(names)) == 6
    assert all(len(name.encode()) <= 63 for name in names)


@pytest.fixture
def run_suite(pytester, pytestconfig, monkeypatch):
    """Run a file of tests in a process of its own, with this suite's time limits but short."""
    assert float(pytestconfig.getini("timeout")) > 0
    # Set by someone debugging, it would override the limit below.
    monkeypatch.delenv("PYTEST_TIMEOUT", raising=False)
    monkeypatch.setenv("PYTHONPATH", str(CHECKOUT / "backend"))

    def run(source: str):
        pytester.makepyfile(source)
        args = ("-p", "no:django", "-p", "short_exit", "-p", "tests.timelimit", "-o", "timeout=1")
        pytester.makepyfile(short_exit="from tests import timelimit\n\ntimelimit.GRACE_SECONDS = 2\n")
        pytester.syspathinsert()
        # Killed after this long, should no limit work.
        return pytester.runpytest_subprocess(*args, timeout=60)

    return run


def test_a_test_that_hangs_fails_by_name_with_a_traceback_and_the_rest_still_run(run_suite):
    ran = run_suite("""
        import threading

        def test_that_hangs():
            threading.Event().wait()

        def test_after_it():
            pass
    """)
    ran.assert_outcomes(failed=1, passed=1)
    ran.stdout.fnmatch_lines(["*threading.Event().wait()*", "*Timeout*", "FAILED *::test_that_hangs*"])


LEFT_BEHIND = """
    import threading
    import pytest

    held = threading.Lock()

    def wait_for_it():
        yield
        held.acquire()

    first_step = pytest.fixture(wait_for_it)
    second_step = pytest.fixture(wait_for_it)

    def test_that_hangs(STEPS):
        def hold():
            with held:
                threading.Event().wait()

        threading.Thread(target=hold, name="left-behind").start()
        threading.Event().wait()

    def test_after_it():
        pass
"""


def test_a_clean_up_that_hangs_ends_the_run_and_so_does_a_thread_that_never_ends(run_suite):
    ran = run_suite(LEFT_BEHIND.replace("STEPS", "first_step"))
    ran.assert_outcomes(failed=1, errors=1)
    ran.stdout.fnmatch_lines(["*held.acquire()*", "*Cleaning up after *::test_that_hangs hung*"])
    ran.stderr.fnmatch_lines(["*so the run was ended.", "*in hold"])
    assert ran.ret == 1


def test_a_clean_up_that_hangs_twice_ends_the_run_and_names_the_test(run_suite):
    ran = run_suite(LEFT_BEHIND.replace("STEPS", "first_step, second_step"))
    ran.stderr.fnmatch_lines(["Cleaning up after *::test_that_hangs hung, so the run was ended.", "*in hold"])
    assert ran.ret == 1


def test_a_thread_pool_that_never_finishes_ends_the_run_and_names_the_test(run_suite):
    ran = run_suite("""
        import threading
        from concurrent.futures import ThreadPoolExecutor

        def test_that_hangs():
            with ThreadPoolExecutor() as pool:
                pool.submit(threading.Event().wait).result()
    """)
    ran.stderr.fnmatch_lines(["*::test_that_hangs hung, so the run was ended.", "*in test_that_hangs"])
    assert ran.ret == 1


@pytest.mark.parametrize(
    "leave",
    [
        "threading.Thread(target=threading.Event().wait).start()",
        "ThreadPoolExecutor().submit(threading.Event().wait)",
    ],
    ids=["thread", "pool"],
)
def test_a_thread_that_never_ends_cannot_keep_a_finished_run_going(run_suite, leave):
    ran = run_suite(f"""
        import threading
        from concurrent.futures import ThreadPoolExecutor

        def test_that_leaves_a_thread():
            {leave}
    """)
    ran.assert_outcomes(passed=1)
    ran.stderr.fnmatch_lines(["A thread a test left behind kept Python from exiting, so the run was ended."])
    assert ran.ret == 1


def test_a_debugger_is_left_alone_however_long_it_waits(run_suite):
    ran = run_suite("""
        import time
        import pytest_timeout

        def test_being_stepped_through():
            pytest_timeout.pytest_enter_pdb()
            time.sleep(4)
    """)
    ran.assert_outcomes(passed=1)
    assert ran.ret == 0
