"""Adding up each site's days ahead of time, so that a hundred sites open as quickly as one. See
docs/decisions/0220.

`googledata.figures` decides what counts. Nothing here is a second way to add up: a test holds
every figure to what `googledata.query` answers for the same dates.

Locks: the workspace, the job, the turn on the workspace's properties, the site, then its rows here.
"""

from __future__ import annotations

import hashlib
import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from uuid import UUID

from django.db import connection, transaction
from django.db.models import Max, Q
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job
from googledata import figures, properties, query
from googledata.figures import SETTLED
from googledata.models import Kind, Property, SearchDay, SearchPart, SiteProperty, Source
from googledata.properties import GOOGLE_ZONE
from sites.models import Site, SiteScope

from .models import CountedDay, SiteCount

log = logging.getLogger(__name__)

COUNT_JOB = "count_sites"
# Raised when the same figures would be counted differently, so that they all are again.
VERSION = 1
# An import writes the time before it commits, so what came in this lately can still turn up.
LATELY = timedelta(minutes=2)
# How long before a site already counted is counted again for new days, while someone looks on.
PAUSE = timedelta(minutes=1)
# How long after a count failed before the next, or an open screen would queue one every few seconds.
AFTER_FAILING = timedelta(minutes=10)
BATCH = 1000
SUMS = ("clicks", "impressions", "placed", "weighted")
_FIELDS = (*SUMS, "held", "fits", "known", "whole", "mark")


# --- what is out of date ------------------------------------------------------------------


def shapes(workspace) -> dict[UUID, str]:
    """What each site covers and takes its figures from. Only sites with a property have one."""
    of: dict[UUID, list[str]] = defaultdict(list)
    for site_id, property_id in SiteProperty.objects.in_workspace(workspace).values_list("site", "property"):
        of[site_id].append(f"property {property_id}")
    scopes = SiteScope.objects.in_workspace(workspace).filter(site__in=list(of))
    for site_id, *scope in scopes.values_list("site", "kind", "host", "path"):
        of[site_id].append(" ".join(scope))
    return {
        site_id: hashlib.sha256("\n".join([str(VERSION), *sorted(parts)]).encode()).hexdigest()
        for site_id, parts in of.items()
    }


def waiting(workspace, *, patient: bool = False) -> list[UUID]:
    """The sites whose days are to be counted, or counted again. `patient` leaves those counted a
    moment ago, unless what they are has changed."""
    now = shapes(workspace)
    counts = {c.site_id: c for c in SiteCount.objects.in_workspace(workspace)}
    links = list(SiteProperty.objects.in_workspace(workspace).values_list("site", "property"))
    used = {property_id for _site, property_id in links}
    days = SearchDay.objects.in_workspace(workspace).filter(property__in=used).order_by()
    newest = dict(days.values_list("property").annotate(at=Max("imported")))
    # An import writes a day's totals first, and can wait hours before its pages.
    for property_id, at in (
        SearchPart.objects.in_workspace(workspace)
        .filter(property__in=used, source=Source.WEB, kind=Kind.TOTAL)
        .order_by()
        .values_list("property")
        .annotate(at=Max("imported"))
    ):
        newest[property_id] = max(at, newest.get(property_id, at))
    finished = Property.objects.in_workspace(workspace).filter(id__in=used, imported_at__isnull=False)
    for property_id, at in finished.values_list("id", "imported_at"):
        newest[property_id] = max(at, newest.get(property_id, at))
    late = {
        site_id
        for site_id, property_id in links
        if property_id in newest
        and (count := counts.get(site_id)) is not None
        and newest[property_id] > count.counted
        and not (patient and timezone.now() - count.counted < PAUSE + LATELY)
    }
    changed = {
        site_id for site_id, shape in now.items() if site_id not in counts or counts[site_id].shape != shape
    }
    # A site whose last property was taken off keeps nothing.
    return sorted(changed | late | (set(counts) - set(now)), key=str)


def nudge(workspace: Workspace, *, patient: bool = False) -> bool:
    """Have the worker count what is out of date. True while there is any."""
    if not waiting(workspace, patient=patient):
        return False
    under_way = Job.objects.in_workspace(workspace).filter(
        Q(status__in=(Job.Status.QUEUED, Job.Status.RUNNING))
        | Q(status=Job.Status.FAILED, finished__gt=timezone.now() - AFTER_FAILING),
        kind=COUNT_JOB,
    )
    # Two at once would only do the same work twice.
    if not under_way.exists():
        jobs.enqueue(workspace, COUNT_JOB, {})
    return True


def look() -> None:
    """Every few minutes, so that new days are counted before anyone opens the screen."""
    used = SiteProperty.objects.values("workspace_id")
    held = SiteCount.objects.values("workspace_id")
    for workspace in Workspace.objects.filter(id__in=used.union(held)):
        try:
            nudge(workspace)
        except Exception:
            log.exception("Could not look at which sites of workspace %s to count", workspace.id)


# --- counting -----------------------------------------------------------------------------


def run(job: Job) -> None:
    failed = None
    for site_id in waiting(job.workspace):
        jobs.heartbeat(job)
        try:
            _write(job, site_id, _count(job.workspace_id, site_id))
        except jobs.LeaseLost:
            raise
        except Exception as e:
            # The others are still counted, and this one is tried again before long.
            log.exception("Could not count site %s", site_id)
            failed = e
    if failed is not None:
        raise failed


@dataclass
class _Counted:
    shape: str
    at: datetime
    first: date | None = None
    last: date | None = None
    reach: date | None = None
    # The last day worth counting, as Google was asked about it.
    until: date | None = None
    # By property, None for by page, and day.
    rows: dict[tuple[UUID | None, date], dict] = field(default_factory=dict)


def _stored(workspace_id, site_id) -> dict[tuple[UUID | None, date], dict]:
    rows = CountedDay.objects.in_workspace(workspace_id).filter(site_id=site_id)
    return {
        (row.pop("property_id"), row.pop("day")): row for row in rows.values("property_id", "day", *_FIELDS)
    }


def _count(workspace_id, site_id) -> _Counted | None:
    """The site's days, all from one moment. None when it has no property to count."""
    outer = connection.in_atomic_block
    with transaction.atomic():
        if not outer:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        at = timezone.now() - LATELY
        shape = shapes(workspace_id).get(site_id)
        if shape is None:
            return None
        found = _Counted(shape, at)
        own = properties.of_site(workspace_id, site_id)
        days = figures.days_of(workspace_id, own, Source.WEB)
        listed = set().union(*days.values())
        if not listed:
            return found
        found.first, found.last = min(listed), max(listed)
        # A day it was asked about since and lists nothing for was quiet. `_never` tells which.
        asked = [p.imported_at.astimezone(GOOGLE_ZONE).date() for p in own if p.imported_at]
        found.until = max([found.last, *(at - timedelta(days=SETTLED) for at in asked)])
        before = SiteCount.objects.in_workspace(workspace_id).filter(site_id=site_id).first()
        same = before is not None and before.shape == shape
        stored = _stored(workspace_id, site_id) if same else {}
        _by_page(found, workspace_id, site_id, own, days, stored, before.counted if same else at)
        _by_property(found, workspace_id, site_id, own, days)
        # By page, or as a property that says all there is counts it: its pages can come hours later.
        known = [day for (_of, day), row in found.rows.items() if row["known"] and row["fits"]]
        found.reach = max(known, default=found.last)
        end = max(found.last, found.reach)
        found.rows = {key: row for key, row in found.rows.items() if key[1] <= end}
        return found


def _every(found: _Counted) -> list[date]:
    assert found.first and found.until
    return [found.first + timedelta(days=n) for n in range((found.until - found.first).days + 1)]


def _marks(workspace_id, own: list[Property]) -> dict[date, datetime]:
    """When each day's figures last came in."""
    marks: dict[date, datetime] = {}
    totals = SearchPart.objects.in_workspace(workspace_id).filter(source=Source.WEB, kind=Kind.TOTAL)
    for rows in (SearchDay.objects.in_workspace(workspace_id), totals):
        for day, at in (
            rows.filter(property__in=own).order_by().values_list("day").annotate(at=Max("imported"))
        ):
            marks[day] = max(at, marks.get(day, at))
    return marks


def _added(rows, days: Iterable[date]) -> dict[date, dict]:
    ever = [(date.min, date.max)]
    return {
        row["day"]: {name: row[f"{name}_0"] or 0 for name in SUMS}
        for row in query.summed(rows.filter(day__in=list(days)), ever, "day")
    }


def _by_page(found: _Counted, workspace_id, site_id, own, days, stored: dict, counted: datetime) -> None:
    every, whole = _every(found), [(found.first, found.until)]
    marks = _marks(workspace_id, own)
    # Adding up pages is what takes the time, so only days whose figures changed are done again.
    # Figures stamped just before the last count can have been saved after it, behind newer ones.
    changed = [
        day
        for day in every
        if (None, day) not in stored
        or stored[None, day]["mark"] != marks.get(day)
        or ((mark := marks.get(day)) is not None and mark > counted)
    ]
    rows = figures.kind_figures(workspace_id, site_id, Source.WEB, None, Kind.PAGE_TOTAL, whole)
    assert rows is not None
    sums = _added(rows.rows, changed) if changed else {}
    nothing = dict.fromkeys(SUMS, 0)
    cover = figures.coverage(workspace_id, own, Source.WEB, Kind.PAGE_TOTAL, whole)
    unknown = cover.missing | _never(workspace_id, site_id, own, days, whole)
    again = set(changed)
    for day in every:
        had = nothing if day in again else {name: stored[None, day][name] for name in SUMS}
        found.rows[None, day] = {
            **sums.get(day, had),
            "held": day in cover.held,
            "fits": True,
            "known": day not in unknown,
            "whole": day not in cover.cut,
            "mark": marks.get(day),
        }


def _never(workspace_id, site_id, own, days, whole) -> set[date]:
    """The days one of the properties lacks though it could have had figures then, or may still get."""
    unasked = figures.never_asked(workspace_id, site_id, own, Source.WEB, days, whole)
    absent = figures.absent(workspace_id, site_id, own, Source.WEB, days, whole)
    return unasked | {day for a in absent for day in (*a.gone, *a.unsure)}


def _by_property(found: _Counted, workspace_id, site_id, own, days) -> None:
    every, whole = _every(found), [(found.first, found.until)]
    never = None
    for each in figures.own_days(workspace_id, site_id, own, *whole[0]):
        never = _never(workspace_id, site_id, own, days, whole) if never is None else never
        rows = figures.own_figures(workspace_id, each.property.id, Source.WEB, Kind.TOTAL, whole).rows
        sums = _added(rows, every)
        cover = figures.coverage(workspace_id, [each.property], Source.WEB, Kind.TOTAL, whole)
        for day in every:
            found.rows[each.property.id, day] = {
                **sums.get(day, dict.fromkeys(SUMS, 0)),
                "held": day in each.held,
                "fits": day not in each.unfit,
                "known": day not in never and day not in cover.missing,
                "whole": day not in cover.cut,
                "mark": None,
            }


def _write(job: Job, site_id, found: _Counted | None) -> None:
    workspace_id = job.workspace_id
    with jobs.leased(job):
        properties.take_turns(workspace_id)
        site = Site.objects.in_workspace(workspace_id).select_for_update(no_key=True).filter(id=site_id)
        if site.first() is None:
            return
        if shapes(workspace_id).get(site_id) != (found.shape if found else None):
            # It changed meanwhile. It is still out of date, so it is counted again.
            return
        kept = CountedDay.objects.in_workspace(workspace_id).filter(site_id=site_id)
        counts = SiteCount.objects.in_workspace(workspace_id)
        if found is None:
            kept.delete()
            counts.filter(site_id=site_id).delete()
            return
        stored = _stored(workspace_id, site_id)
        stale = [key for key, row in stored.items() if found.rows.get(key) != row]
        for property_id in {property_id for property_id, _day in stale}:
            gone = [day for id_, day in stale if id_ == property_id]
            kept.filter(property_id=property_id, day__in=gone).delete()
        CountedDay.objects.bulk_create(
            [
                CountedDay(
                    workspace_id=workspace_id, site_id=site_id, property_id=property_id, day=day, **row
                )
                for (property_id, day), row in found.rows.items()
                if stored.get((property_id, day)) != row
            ],
            batch_size=BATCH,
        )
        counts.update_or_create(
            site_id=site_id,
            defaults={
                "workspace_id": workspace_id,
                "shape": found.shape,
                "counted": found.at,
                "first": found.first,
                "last": found.last,
                "reach": found.reach,
            },
        )
