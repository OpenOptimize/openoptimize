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


def holds(scopes: Iterable[Scope], host: str, path: str) -> bool:
    """Whether a site covers an address."""
    over = [s for s in scopes if _holds((s.host, s.path), (host, path))]
    return any(s.include for s in over) and all(s.include for s in over)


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
    """The sites to leave out of a total, and why. Wider first, each site counts unless it shares a
    place with one that already does. Of two that cover the same, the one given first counts.

    One site is wider than another it shares pages with when it has all the other has and more, or has
    what is above a part they share. How many separate parts a site has says nothing of that: a whole
    website is one, and a blog with two others elsewhere is three."""
    own = {key: list(scopes) for key, scopes in sites.items()}
    places = covered(own)
    # Where each site starts, less any start already under another of its own.
    starts = {key: {(s.host, s.path) for s in scopes} & places[key] for key, scopes in own.items()}
    starts = {
        key: {p for p in some if not any(q != p and _holds(q, p) for q in some)}
        for key, some in starts.items()
    }

    def wider(a, b) -> bool:
        if not places[a] & places[b]:
            return False
        if places[b] < places[a]:
            return True
        return any(
            top != low and _holds(top, low) and low in places[a] and top not in places[b]
            for top in starts[a]
            for low in starts[b]
        )

    order = {key: n for n, key in enumerate(own)}
    under = {b: {a for a in own if a != b and wider(a, b)} for b in own}
    waiting, counted = set(own), []
    while waiting:
        # When each has a part above the other's, the one with more separate parts.
        best = min(waiting, key=lambda k: (len(under[k] & waiting), -len(starts[k]), order[k]))
        counted.append(best)
        waiting -= {key for key in waiting if key == best or places[key] & places[best]}
    out: dict[object, LeftOut] = {}
    for key in own:
        if key in counted:
            continue
        by = tuple(other for other in counted if places[other] & places[key])
        out[key] = LeftOut(by, places[key] <= frozenset().union(*(places[other] for other in by)))
    return out
