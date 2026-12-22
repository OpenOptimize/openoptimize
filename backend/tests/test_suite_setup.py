"""How the suite itself is set up, so a run never stalls or trips over another (issue #321)."""

from pathlib import Path

import pytest
from django.db import connection

from .conftest import CHECKOUT, database_for

pytest_plugins = ["pytester"]


@pytest.mark.django_db
def test_this_checkout_has_a_test_database_of_its_own():
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        name = cursor.fetchone()[0]
    # Named from the checkout, even where another plugin has added to the name.
    assert name == connection.settings_dict["NAME"]
    assert len(name.rsplit("_", 1)[1]) == 8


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
        pytester.makepyfile(short_exit="from tests import timelimit\n\ntimelimit.EXIT_SECONDS = 2\n")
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


def test_what_a_hung_test_leaves_behind_cannot_stall_the_clean_up_or_the_exit(run_suite):
    ran = run_suite("""
        import threading
        import pytest

        held = threading.Lock()

        @pytest.fixture
        def cleaned_up():
            yield
            held.acquire()

        def test_that_hangs(cleaned_up):
            def hold():
                with held:
                    threading.Event().wait()

            threading.Thread(target=hold, name="left-behind").start()
            threading.Event().wait()

        def test_after_it():
            pass
    """)
    ran.assert_outcomes(failed=1, errors=1)
    ran.stdout.fnmatch_lines(["*held.acquire()*", "*cleaning up after *::test_that_hangs hung*"])
    ran.stderr.fnmatch_lines(["Timeout (0:00:02)!", "*in hold"])
    assert ran.ret != 0
