"""The newest days, before Google has finished with them. See docs/decisions/0085.

Google gives figures for a day within hours and makes them final days later. Those in between
are kept apart, in `ProvisionalDay` and `ProvisionalPage`: only the property's totals and its
pages. Nothing here counts as held, so an import still asks for each of these days once it is
final, and what it writes takes the place of the copy here in the same transaction.

This runs as a job of its own once an import is done. Every refresh replaces the last one, and
one that fails leaves that be: the next look brings another. A copy grows old in two days, and
is then neither shown nor kept.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import Exists, Max, OuterRef
from django.utils import timezone

from accounts.models import Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job

from . import console, google, importing, kinds
from .models import (
    Kind,
    Property,
    ProvisionalDay,
    ProvisionalPage,
    SearchAddress,
    SearchPart,
    SiteProperty,
    Source,
)
from .properties import BUSY, PROVISIONAL_JOB, STALE, Status, google_today

log = logging.getLogger(__name__)

# The furthest back a day is still looked for. One that takes Google longer is a gap until then.
SPAN = timedelta(days=10)


class _Over(Exception):
    """There is no reason to go on."""


class _Aside(Exception):
    """Something somebody waits for goes first, then this from the source named."""


def queue(workspace: Workspace, property_id: UUID) -> None:
    """Refresh them all, unless that is waiting to be done already."""
    waiting = Job.objects.in_workspace(workspace).filter(
        kind=PROVISIONAL_JOB, status=Job.Status.QUEUED, payload__property_id=str(property_id)
    )
    whole = {"property_id": str(property_id)}
    # One that waits to do the rest of an earlier refresh does it all instead.
    if not waiting.update(payload=whole):
        jobs.enqueue(workspace, PROVISIONAL_JOB, whole)


def _final_ones_wait() -> bool:
    """Whether the thread has anything else to do, final days above all. The queue is every
    workspace's, and so is Google's quota for the install."""
    ready = Job.objects.filter(
        kind__in=jobs.LONG_KINDS, status=Job.Status.QUEUED, run_after__lte=timezone.now()
    )
    return ready.exclude(kind=PROVISIONAL_JOB).exists()


def _quota_is_short() -> bool:
    """Whether an import waits for Google to give more. What there is then is for that one,
    whichever workspace has it: the quota is the install's."""
    return Property.objects.filter(status=Status.WAITING).exists()


def run(job: Job) -> None:
    if _quota_is_short():
        # That import ends by asking for these, or the next look does.
        return
    try:
        if _final_ones_wait():
            raise _Aside(job.payload.get("from", ""))
        _refresh(job)
    except _Aside as rest:
        with jobs.leased(job):
            following = jobs.enqueue(job.workspace, PROVISIONAL_JOB, {**job.payload, "from": str(rest)})
            # Set apart: the field fills itself in when a row is made.
            Job.objects.in_workspace(job.workspace_id).filter(id=following.id).update(
                run_after=timezone.now() + importing.ASIDE
            )
            jobs.finish(job)
    except (_Over, importing._Stopped, importing._Reconnected, google.GoogleError, jobs.JobFailed) as e:
        # The next look says what is wrong, if anything still is.
        log.info("Provisional figures were not refreshed: %s", type(e).__name__)


def _refresh(job: Job) -> None:
    found = _wanted(job).first()
    if found is None:
        raise _Over
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
    source = importing._Google(workspace, found.id)
    under_way = ""

    def alive() -> None:
        jobs.heartbeat(job)
        if not _wanted(job).exists() or _quota_is_short():
            raise _Over
        if _final_ones_wait():
            raise _Aside(under_way)
        source.same()

    today = google_today()
    resting = importing._resting(found)
    names = list(kinds.SOURCES)
    start = job.payload.get("from")
    for name in names[names.index(start) if start in names else 0 :]:
        spec, under_way = kinds.SOURCES[name], str(name.value)
        if (name, "") in resting:
            continue
        final = SearchPart.objects.in_workspace(workspace).filter(
            property=found, source=name, kind=Kind.TOTAL
        )
        newest = final.order_by("-day").values_list("day", flat=True).first() or date.min
        first = max(today - SPAN, newest + timedelta(days=1), spec.since)
        try:
            _refresh_source(job, found, source, name, first, today, alive)
        except (console.BadRequest, console.NoAccess, google.Unreachable):
            # Only this one, as far as is known. What there was of it grows old by itself.
            continue


def _refresh_source(job: Job, found: Property, google_: importing._Google, name, first, today, alive) -> None:
    feed = kinds.SOURCES[name].feed
    totals: dict[date, console.Row] = {}
    changing: date | None = None
    began = timezone.now()
    # Before each request, so only the one under way is ever waited for.
    alive()
    if first <= today:
        totals, changing = google_.ask(
            lambda token: console.fresh_days(token, found.site_url, first, today, alive, feed)
        )
    pages: dict[date, list[console.Row]] = {}
    capped: set[date] = set()
    for day in totals:
        alive()
        pages[day], cut = google_.ask(
            lambda token, day=day: console.day_rows(
                token, found.site_url, day, ["page"], alive, feed, fresh=True
            )
        )
        if cut:
            capped.add(day)
    _write(job, name, totals, changing, pages, capped, google_, began)


def _wanted(job: Job):
    """The property, while a site uses it and no import of it is under way: one ends by asking
    for these again."""
    used = SiteProperty.objects.in_workspace(job.workspace_id).values("property_id")
    rows = Property.objects.in_workspace(job.workspace_id).filter(id=job.payload.get("property_id"))
    return rows.filter(id__in=used).exclude(status__in=BUSY)


def _write(
    job: Job,
    name: Source,
    totals: dict[date, console.Row],
    changing: date | None,
    pages: dict[date, list[console.Row]],
    capped: set[date],
    google_: importing._Google,
    began: datetime,
) -> None:
    """Put these in place of every one there was of the source, but for days final by now."""
    with jobs.leased(job):
        found = _wanted(job).select_for_update(no_key=True, of=("self",)).first()
        if found is None:
            raise _Over
        google_.same()
        workspace_id = job.workspace_id
        copies = ProvisionalDay.objects.in_workspace(workspace_id).filter(property=found, source=name)
        if copies.filter(read__gt=began).exists():
            # Another worker's, asked for since this one was.
            return
        named = _named(workspace_id, property_id=found.id, source=name)
        for model in (ProvisionalDay, ProvisionalPage):
            importing._delete(model, workspace_id, property_id=found.id, source=name)
        own = {"workspace_id": workspace_id, "property_id": found.id, "source": name}
        # When it was asked for, so whichever was asked last is the one that stays.
        read = began
        parts = SearchPart.objects.in_workspace(workspace_id).filter(property=found, source=name)
        # A day before the last final one that isn't final itself has nothing Google stands by.
        last = parts.filter(kind=Kind.TOTAL).aggregate(day=Max("day"))["day"] or date.min
        ProvisionalDay.objects.bulk_create(
            ProvisionalDay(
                **own,
                day=day,
                read=read,
                changing=changing is not None and day >= changing,
                capped=day in capped,
                clicks=row.clicks,
                impressions=row.impressions,
                position=row.position,
            )
            for day, row in totals.items()
            if day > last
        )
        for day, rows in pages.items():
            if day <= last:
                continue
            _field, ids = importing._column("page", [row.keys[0] for row in rows], own)
            ProvisionalPage.objects.bulk_create(
                (
                    ProvisionalPage(
                        **own,
                        day=day,
                        read=read,
                        address_id=address_id,
                        clicks=row.clicks,
                        impressions=row.impressions,
                        position=row.position,
                    )
                    for address_id, row in zip(ids, rows, strict=True)
                ),
                batch_size=importing.BATCH,
            )
        _forget_addresses(workspace_id, named)


def _named(workspace_id, **which) -> set[int]:
    rows = ProvisionalPage.objects.in_workspace(workspace_id).filter(**which)
    return set(rows.values_list("address_id", flat=True).distinct())


def _forget_addresses(workspace_id, named: set[int]) -> None:
    """Delete those that nothing names any more. One Google only gave for a while is not history,
    and addresses are in a workspace's export."""
    ids = sorted(named)
    for n in range(0, len(ids), importing.BATCH):
        rows = SearchAddress._base_manager.filter(
            workspace_id=workspace_id, id__in=ids[n : n + importing.BATCH]
        )
        # Hidden ones are those with no name for the way back, which is all of these.
        for tie in (f for f in SearchAddress._meta.get_fields(include_hidden=True) if f.one_to_many):
            table = tie.related_model._base_manager.filter(**{tie.field.name: OuterRef("pk")})
            rows = rows.exclude(Exists(table))
        rows._raw_delete(rows.db)


def became_final(workspace_id, property_id: UUID, source: Source, days) -> None:
    """Take out what there is of a source up to the last of these days, whose final totals are
    written in this same transaction. Their pages follow in others."""
    if days:
        _clear(workspace_id, property_id=property_id, source=source, day__lte=max(days))


def clear(workspace_id, property_id: UUID) -> None:
    """All there is of a property that is being deleted, inside the caller's transaction."""
    _clear(workspace_id, property_id=property_id)


def _clear(workspace_id, **which) -> None:
    named = _named(workspace_id, **which)
    for model in (ProvisionalDay, ProvisionalPage):
        importing._delete(model, workspace_id, **which)
    _forget_addresses(workspace_id, named)


def expire(now: datetime | None = None) -> None:
    """Delete copies nobody has refreshed, as when imports are off or Google is disconnected."""
    old = (now or timezone.now()) - STALE
    left = {
        pair
        for model in (ProvisionalDay, ProvisionalPage)
        for pair in model.objects.filter(read__lt=old).values_list("workspace_id", "property_id").distinct()
    }
    for workspace_id, property_id in sorted(left, key=str):
        with transaction.atomic():
            # Never waited for: this runs on the thread that builds briefs.
            if not hold_workspace(workspace_id, wait=False):
                continue
            rows = Property.objects.in_workspace(workspace_id).filter(id=property_id)
            if rows.select_for_update(skip_locked=True, no_key=True).first() is None:
                continue
            _clear(workspace_id, property_id=property_id, read__lt=old)
