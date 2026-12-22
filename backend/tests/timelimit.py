"""What `timeout` in pyproject.toml does not cover on its own: what a test that hung leaves
behind (issue #321).

pytest-timeout gives a test one limit, spent once it fails the test, and pytest cancels its
own watchdog then too. A thread the test left holding a database lock would then stall the
clean-up, which empties every table, or keep Python from exiting, with no limit at all.
"""

import faulthandler
import os
import threading
import time

import pytest
from pytest_timeout import _get_item_settings

# How much longer the clean-up may take once its own limit has passed, and how long Python may
# take to exit once every test is done.
GRACE_SECONDS = 60
# pytest takes the real stderr over while tests run, so this keeps a copy.
_stderr = pytest.StashKey[int]()


def _give_up(why: str, stderr: int) -> None:
    os.write(stderr, f"\n{why}, so the run was ended.\n".encode())
    faulthandler.dump_traceback(stderr)
    os._exit(1)


def pytest_configure(config) -> None:
    config.stash[_stderr] = os.dup(2)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    """A limit of its own for the clean-up. One that reaches it ends the run: whatever holds
    it up would hold up every test after it as well."""
    settings = _get_item_settings(item)
    if not settings.timeout:
        return (yield)
    why = f"Cleaning up after {item.nodeid} hung"
    hooks = item.config.pluginmanager.hook
    hooks.pytest_timeout_cancel_timer(item=item)
    # The limit interrupts one step of the clean-up. This ends it if a later step hangs too.
    watchdog = threading.Timer(settings.timeout + GRACE_SECONDS, _give_up, (why, item.config.stash[_stderr]))
    watchdog.daemon = True
    watchdog.start()
    began = time.monotonic()
    hooks.pytest_timeout_set_timer(item=item, settings=settings)
    try:
        return (yield)
    finally:
        hooks.pytest_timeout_cancel_timer(item=item)
        if time.monotonic() - began < settings.timeout:
            watchdog.cancel()
        else:
            # The watchdog stays, for the end of the run.
            item.session.shouldstop = why


def pytest_unconfigure(config) -> None:
    def watch() -> None:
        # Python counts the main thread as done once it starts to exit, then waits for the rest.
        threading.main_thread().join()
        time.sleep(GRACE_SECONDS)
        _give_up("A thread a test left behind kept Python from exiting", config.stash[_stderr])

    threading.Thread(target=watch, daemon=True).start()
