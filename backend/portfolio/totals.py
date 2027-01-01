"""Several sites as one: their total and its chart. See docs/decisions/0221."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from googledata import query
from googledata.sitepages import Period, Point
from sites.models import Site, SiteScope

from . import overlap, reading

_NAMES = reading.SUMS


@dataclass
class Left:
    """A site that isn't in the total, and why: `inside` others that are, or partly (`overlaps`), or
    `waiting` for figures, or as `reading.Row.unfair` says it."""

    site_id: UUID
    why: str
    by: tuple = ()


@dataclass
class Total:
    now: dict | None
    before: dict | None
    points: list[Point]
    partial: bool
    counted: list[UUID]
    left: list[Left]


def scopes_of(workspace, site_ids: Iterable[UUID]) -> dict[UUID, list[overlap.Scope]]:
    """Oldest site first, as that is the one counted when two cover the same."""
    sites = Site.objects.in_workspace(workspace).filter(id__in=list(site_ids)).order_by("created", "id")
    found: dict[UUID, list[overlap.Scope]] = {site_id: [] for site_id in sites.values_list("id", flat=True)}
    scopes = SiteScope.objects.in_workspace(workspace).filter(site__in=list(found))
    for site_id, kind, host, path in scopes.values_list("site_id", "kind", "host", "path"):
        found[site_id].append(overlap.Scope(kind == SiteScope.Kind.INCLUDE, host, path))
    return found


def _add(rows: Iterable[dict], n: int, to: int) -> dict:
    sums: dict = {f"{name}_{to}": None for name in _NAMES}
    for row in rows:
        for name in _NAMES:
            value = row.get(f"{name}_{n}")
            if value is not None:
                sums[f"{name}_{to}"] = (sums[f"{name}_{to}"] or 0) + value
    return sums


def total(workspace, site_ids: Iterable[UUID], answer: reading.Answer) -> Total:
    """The sites as one. Every figure of it is of the same sites: with dates to compare, those with every
    day of both, so that one whose figures stopped takes nothing off the total."""
    found = {row.id: row for row in answer.rows}
    periods = answer.dates.periods if answer.dates else []
    left: list[Left] = []
    known: dict[UUID, reading.Row] = {}
    for site_id in site_ids:
        row = found.get(site_id)
        if row is None or row.state != "ready":
            left.append(Left(site_id, "waiting"))
        elif row.now is None or (len(periods) > 1 and row.before is None):
            left.append(Left(site_id, row.unfair or "none"))
        else:
            known[site_id] = row
    out = overlap.left_out(scopes_of(workspace, known))
    left += [Left(site_id, "inside" if o.whole else "overlaps", o.by) for site_id, o in out.items()]
    rows = [row for site_id, row in known.items() if site_id not in out]
    if not rows:
        return Total(None, None, [], False, [], left)
    sums = {}
    for n in range(len(periods)):
        sums |= _add((row.sums for row in rows), n, n)
    said = query.answers(sums, periods)
    return Total(
        {m: said[m] for m in query.METRICS},
        said["previous"],
        _points(rows, periods, answer.step) if rows[0].points else [],
        any(row.partial for row in rows),
        [row.id for row in rows],
        left,
    )


def _points(rows: list[reading.Row], periods: list[Period], step: int) -> list[Point]:
    """As `sitepages.points` places them: counted back from the newest day."""
    (first, last), points = periods[0], []
    count = len(rows[0].points)

    def of(sums: list[dict | None]) -> dict | None:
        have = [s for s in sums if s is not None]
        if not have:
            return None
        said = query.answers(_add(have, 0, 0), periods[:1])
        return {m: said[m] for m in query.METRICS}

    for n in range(count):
        end = last - timedelta(days=(count - 1 - n) * step)
        start = max(first, end - timedelta(days=step - 1))
        now = [row.points[n].now for row in rows]
        point = Point(start, end, of(now))
        point.part = point.now is not None and any(row.points[n].days < step for row in rows)
        if len(periods) > 1:
            back = first - periods[1][0]
            if end - back <= periods[1][1]:
                point.before_start, point.before_end = start - back, end - back
                point.before = of([row.points[n].before for row in rows])
        points.append(point)
    return points
