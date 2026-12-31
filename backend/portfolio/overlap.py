"""Which sites of a group count toward its total, so that no page is counted twice. See
docs/decisions/0221.

Worked out from what each site covers, never from its figures: the answer is the same whatever
dates are looked at. Nothing here reads the database."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import NamedTuple


class Scope(NamedTuple):
    """As `sites.models.SiteScope` has it."""

    include: bool
    host: str
    path: str


@dataclass(frozen=True)
class LeftOut:
    """A site whose own figures aren't added to the total."""

    # Those that hold what it covers.
    by: tuple
    # Whether all of it is counted there. When not, the rest of it is in no total.
    whole: bool


Place = tuple[str, str]


def _holds(outer: Place, inner: Place) -> bool:
    """Whether everything under `inner` is under `outer`, as `figures._within` matches addresses."""
    if outer[0] != inner[0]:
        return False
    if outer[1] == inner[1]:
        return True
    under = outer[1] if outer[1].endswith("/") else outer[1] + "/"
    return inner[1].startswith((under, outer[1] + "?"))


def covered(sites: Mapping[object, Iterable[Scope]]) -> dict[object, frozenset[Place]]:
    """What each site covers, as places all of them can be compared by: every spot where any of
    them starts or stops, standing for what is under it and under no deeper one."""
    scopes = {key: list(own) for key, own in sites.items()}
    places = {(s.host, s.path) for own in scopes.values() for s in own}

    def has(own: list[Scope], place: Place) -> bool:
        over = [s for s in own if _holds((s.host, s.path), place)]
        # Taken out anywhere above it, it stays out.
        return any(s.include for s in over) and all(s.include for s in over)

    return {key: frozenset(p for p in places if has(own, p)) for key, own in scopes.items()}


def left_out(sites: Mapping[object, Iterable[Scope]]) -> dict[object, LeftOut]:
    """The sites to leave out of a total, and why. Broadest first, each site counts unless it shares
    a place with one that already does. Of two that cover the same, the one given first counts."""
    places = covered(sites)
    order = {key: n for n, key in enumerate(places)}
    counted: list = []
    out: dict[object, LeftOut] = {}
    for key in sorted(places, key=lambda k: (-len(places[k]), order[k])):
        by = tuple(other for other in counted if places[other] & places[key])
        if by:
            held = frozenset().union(*(places[other] for other in by))
            out[key] = LeftOut(by, places[key] <= held)
        else:
            counted.append(key)
    return out
