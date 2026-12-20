"""Who each paid call was for, so its cost can be recorded against them (decision 0050).

The engine knows nothing of workspaces or people. A caller that wants the cost of
what it starts wraps the work in `metering(sink)`; every call the engine pays for,
and every one it answers from the cache instead, is then handed to `sink` as a
`Charge`. Without a sink, charges go nowhere and the engine behaves as before.

The sink is carried in a context variable. Work handed to another thread takes it
along through `carry`, so a search or AI answer run side by side is still counted.
A sink must be quick and must not touch the database: it can be called inside an
event loop (a page read) or from any of the builder's threads.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps

# The three kinds a cost is split into wherever it is shown.
SEARCH = "search"
ANSWERS = "answers"
PAGES = "pages"
KINDS = (SEARCH, ANSWERS, PAGES)


@dataclass(frozen=True)
class Charge:
    """One call to an outside service, or one answered from the cache instead."""

    kind: str
    provider: str
    usd: float
    what: str
    cached: bool = False
    units: float = 1


Sink = Callable[[Charge], None]

_sink: ContextVar[Sink | None] = ContextVar("meter_sink", default=None)


@contextmanager
def metering(sink: Sink) -> Iterator[None]:
    """Hand every charge made inside to `sink`."""
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)


def charge(
    kind: str, provider: str, usd: float, what: str, *, cached: bool = False, units: float = 1
) -> None:
    sink = _sink.get()
    if sink is not None:
        sink(Charge(kind, provider, usd, what, cached, units))


def hit(kind: str, provider: str, what: str) -> None:
    """A call answered from the cache: it cost nothing, and is recorded as such."""
    charge(kind, provider, 0.0, what, cached=True, units=0)


def carry[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    """`fn`, run with the sink in use now, wherever it runs. For work handed to a
    thread, which starts with none of its caller's context."""
    sink = _sink.get()

    @wraps(fn)
    def run(*args: P.args, **kwargs: P.kwargs) -> R:
        if sink is None:
            return fn(*args, **kwargs)
        with metering(sink):
            return fn(*args, **kwargs)

    return run


@contextmanager
def tallied() -> Iterator[list[float]]:
    """Add up what the work inside pays, in US dollars, as `total[0]`. Each charge still goes
    to the sink outside, so it is recorded as before."""
    outer = _sink.get()
    total = [0.0]

    def sink(c: Charge) -> None:
        if not c.cached:
            total[0] += max(c.usd, 0.0)
        if outer is not None:
            outer(c)

    with metering(sink):
        yield total
