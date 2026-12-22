"""What `timeout` in pyproject.toml does not cover on its own: what a test that hung leaves
behind (issue #321).

pytest-timeout gives a test one limit, spent once it fails the test, and pytest cancels its
own watchdog then too. A thread the test left holding a database lock would then stall the
clean-up, which empties every table, or keep Python from exiting, with no limit at all.
"""

import faulthandler
import sys
import time

import pytest
from pytest_timeout import _get_item_settings

# How long Python may take to exit once every result is out.
EXIT_SECONDS = 60


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    """A limit of its own for the clean-up. One that reaches it ends the run: whatever holds
    it up would hold up every test after it as well."""
    settings = _get_item_settings(item)
    if not settings.timeout:
        return (yield)
    hooks = item.config.pluginmanager.hook
    hooks.pytest_timeout_cancel_timer(item=item)
    hooks.pytest_timeout_set_timer(item=item, settings=settings)
    began = time.monotonic()
    try:
        return (yield)
    finally:
        if time.monotonic() - began >= settings.timeout:
            item.session.shouldstop = f"cleaning up after {item.nodeid} hung, so the run stopped"


@pytest.hookimpl(trylast=True)
def pytest_unconfigure() -> None:
    faulthandler.dump_traceback_later(EXIT_SECONDS, exit=True, file=sys.__stderr__)
