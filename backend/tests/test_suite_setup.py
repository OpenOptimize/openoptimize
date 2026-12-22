"""How the suite itself is set up, so a run never stalls or trips over another (issue #321)."""

from pathlib import Path

import pytest
from django.db import connection

from .conftest import checkout_id

pytest_plugins = ["pytester"]


@pytest.mark.django_db
def test_each_checkout_has_a_test_database_of_its_own():
    assert checkout_id(Path("/work/one")) != checkout_id(Path("/work/two"))
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        assert cursor.fetchone()[0].endswith(f"_{checkout_id()}")


HANGS = """
import threading


def test_that_hangs():
    threading.Event().wait()


def test_after_it():
    pass
"""


def test_a_test_that_hangs_fails_by_name_with_a_traceback_and_the_rest_still_run(pytester, pytestconfig):
    assert 0 < float(pytestconfig.getini("timeout")) < float(pytestconfig.getini("faulthandler_timeout"))
    pytester.makepyfile(HANGS)
    # The suite's own way of stopping a test, with a limit short enough to wait for here.
    method = pytestconfig.getini("timeout_method")
    ran = pytester.runpytest_subprocess(
        "-p", "no:django", "-o", "timeout=1", "-o", f"timeout_method={method}"
    )
    ran.assert_outcomes(failed=1, passed=1)
    ran.stdout.fnmatch_lines(["*threading.Event().wait()*", "*Timeout*", "FAILED *::test_that_hangs*"])
