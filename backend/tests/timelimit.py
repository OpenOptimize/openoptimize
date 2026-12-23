"""What `timeout` in pyproject.toml does not cover on its own: a test that stays stuck after
its limit has failed it, and what it leaves behind (issue #321).

pytest-timeout gives a test one limit, spent once it fails the test, and pytest cancels its
own watchdog then too. A thread the test started, still waiting on the database, would then
stall the end of a thread pool, the clean-up, which empties every table, or Python's own exit,
with no limit at all.
"""

import faulthandler
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest
from pytest_timeout import KNOWN_DEBUGGING_MODULES, _get_item_settings, is_debugging

# How much longer a test or its clean-up may take once its limit has passed, and how long
# Python may take to exit once every test is done.
GRACE_SECONDS = 60
# pytest takes the real stderr over while tests run, so this keeps a copy.
_stderr = pytest.StashKey[int]()


def _give_up(why: str, stderr: int) -> None:
    os.write(stderr, f"\n{why}, so the run was ended.\n".encode())
    faulthandler.dump_traceback(stderr)
    os._exit(1)


def pytest_configure(config) -> None:
    config.stash[_stderr] = os.dup(2)


def _debugging() -> bool:
    """Whether someone is stepping through the main thread in a debugger, asked from any thread:
    on its own, `is_debugging` sees most debuggers only from the thread they run in."""
    if is_debugging():
        return True
    frame = sys._current_frames().get(threading.main_thread().ident)
    while frame:
        if frame.f_globals.get("__name__", "").split(".")[0].startswith(tuple(KNOWN_DEBUGGING_MODULES)):
            return True
        frame = frame.f_back
    return False


def _later(after: float, do: Callable[[], None]) -> threading.Timer:
    timer = threading.Timer(after, do)
    timer.daemon = True
    timer.start()
    return timer


def _watch(why: str, config, after: float, even_debugging: bool = False) -> threading.Timer:
    """End the run in `after` seconds, unless the timer returned is cancelled first. As
    pytest-timeout does, leave someone in a debugger alone."""

    def end() -> None:
        if even_debugging or not _debugging():
            _give_up(why, config.stash[_stderr])

    return _later(after, end)


def _watch_item(item, why: str, settings) -> threading.Timer:
    return _watch(why, item.config, settings.timeout + GRACE_SECONDS, settings.disable_debugger_detection)


@contextmanager
def _limited(item) -> Iterator[None]:
    """End the run if the test stays stuck once its limit has failed it, as it does when a
    thread pool waits for a thread that never ends."""
    settings = _get_item_settings(item)
    if not settings.timeout:
        yield
        return
    watchdog = _watch_item(item, f"{item.nodeid} hung", settings)
    try:
        yield
    finally:
        watchdog.cancel()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    with _limited(item):
        return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item):
    with _limited(item):
        return (yield)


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
    watchdog = _watch_item(item, why, settings)
    # Asked as the limit passes: by the end they may have closed the debugger.
    paused = threading.Event()
    asks = _later(settings.timeout, lambda: paused.set() if _debugging() else None)
    began = time.monotonic()
    hooks.pytest_timeout_set_timer(item=item, settings=settings)
    try:
        return (yield)
    finally:
        hooks.pytest_timeout_cancel_timer(item=item)
        asks.cancel()
        left_alone = paused.is_set() and not settings.disable_debugger_detection
        if left_alone or time.monotonic() - began < settings.timeout:
            watchdog.cancel()
        else:
            # The watchdog stays, for the end of the run.
            item.session.shouldstop = why


def pytest_unconfigure(config) -> None:
    # Started here, as Python waits for thread pools before anything can see it is exiting.
    _watch("A thread a test left behind kept Python from exiting", config, GRACE_SECONDS)
