"""Importing a property's figures, and deleting them once no site uses it: two jobs on the
thread kept for long ones. See docs/decisions/0071.

Each day is written whole in its own transaction, newest first, so stopping at any moment
loses nothing finished and starting again asks Google only for the days not held. The job
hands over to a new one after a while, and when Google asks for a pause, so it never keeps
the thread from other work or sits waiting on it.

Locks: the workspace and the job (`jobs.leased`), then the property. Only the job that holds
the property writes its figures.
"""

from __future__ import annotations

import hashlib
import time
from datetime import date, datetime, timedelta

from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job
from sites import addresses

from . import connections, console, google
from .models import (
    PageDay,
    Property,
    QueryDay,
    SearchAddress,
    SearchDay,
    SearchQuery,
    SiteProperty,
)
from .properties import BUSY, IMPORT_JOB, REMOVE_JOB, Status, google_today, queue_join, users_of

# How long one job works before it goes to the back of the queue.
SLICE_SECONDS = 10 * 60
# Google counts its load limit over ten minutes and asks for fifteen before trying again.
# Its daily one takes longer, so the pause doubles up to a few hours.
PAUSE = timedelta(minutes=15)
PAUSE_MAX = timedelta(hours=4)
# How many times in a row Google may give no answer at all before the import gives up.
UNREACHABLE_MAX = 5
BATCH = 2000
# Addresses and searches deleted in one transaction, so it never holds the property for long.
REMOVE_BATCH = 20_000
# How long before a removal that failed is tried again.
REMOVE_AGAIN = timedelta(hours=1)

NOT_ALLOWED = "Not done: the person who asked can no longer change this workspace's sites."
NOT_CONNECTED = "Google is not connected any more. Connect it again, then import."
WITHDRAWN = "Google no longer accepts the connection. Reconnect it, then import again."
KEYS = "Google refused this install's keys. Check them against the guide."
API_OFF = "The Search Console API is not turned on in the install's Google project. The guide says how."
NO_ACCESS = "The connected Google account can't read this property."
REFUSED = "Google didn't accept the request for this property's figures."
UNREACHABLE = "Google didn't answer. Import again later: it carries on from where it stopped."
FAILED = "The import stopped before it finished. Import again: it carries on from where it stopped."


class _Stopped(Exception):
    """Someone stopped this import, or the property is gone."""


def _mine(job: Job):
    """The job's property while the import it belongs to is still the current one."""
    return Property.objects.in_workspace(job.workspace_id).filter(
        id=job.payload.get("property_id"), run=job.payload.get("run"), status__in=BUSY
    )


def _check_person(job: Job) -> None:
    """The person who asked for the import still manages the workspace."""
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
    user_id = job.payload.get("requested_by")
    if not user_id or not access.can(user_id, Action.MANAGE, workspace):
        raise jobs.JobFailed(NOT_ALLOWED)


def _update(job: Job, **fields) -> None:
    with jobs.leased(job):
        if not _mine(job).update(**fields):
            raise _Stopped


def run(job: Job) -> None:
    try:
        _import(job)
    except _Stopped:
        return
    except console.QuotaUsed:
        _pause(job)
    except google.Withdrawn:
        raise jobs.JobFailed(WITHDRAWN) from None
    except google.KeysRefused:
        raise jobs.JobFailed(KEYS) from None
    except console.ApiOff:
        raise jobs.JobFailed(API_OFF) from None
    except console.NoAccess:
        raise jobs.JobFailed(NO_ACCESS) from None
    except console.BadRequest:
        raise jobs.JobFailed(REFUSED) from None
    except google.Unreachable:
        _pause(job, missed=True)


class _Google:
    """The property's connection. A token lasts an hour, so it is asked for once a job, and
    once more if Google stops taking it."""

    def __init__(self, workspace: Workspace, level: str) -> None:
        self.workspace, self.level = workspace, level
        self.sealed = ""
        self.token = ""

    def check(self) -> None:
        """Disconnected means no more reading, even while an old token still works."""
        row = _check_connected(self.workspace, self.level)
        if row.token_sealed != self.sealed:
            self.token = connections.access_token(row, self.workspace)
            self.sealed = row.token_sealed

    def ask(self, call):
        self.check()
        try:
            return call(self.token)
        except console.TokenRefused:
            self.sealed = ""
            self.check()
        try:
            return call(self.token)
        except console.TokenRefused:
            raise google.Withdrawn from None


def _check_connected(workspace: Workspace, level: str) -> connections.Connection:
    row = connections.find(level, workspace)
    if row is None:
        raise jobs.JobFailed(NOT_CONNECTED)
    return row


def _import(job: Job) -> None:
    started = time.monotonic()
    found = _mine(job).first()
    if found is None:
        return
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
    _check_person(job)
    _update(job, status=Status.IMPORTING, waiting_until=None)
    source = _Google(workspace, found.level)
    today = google_today()
    since = date.fromisoformat(job.payload["since"])

    def alive() -> None:
        jobs.heartbeat(job)
        if not _mine(job).exists():
            raise _Stopped
        _check_person(job)
        _check_connected(workspace, found.level)

    # One request says which days have figures, so a quiet day is never asked for.
    listed = source.ask(lambda token: console.days(token, found.site_url, since, today, alive))
    held = set(SearchDay.objects.in_workspace(workspace).filter(property=found).values_list("day", flat=True))
    missing = sorted(set(listed) - held, reverse=True)
    fields = {"days_total": found.days_done + len(missing)}
    if listed:
        fields["final_until"] = max(listed[-1], found.final_until or listed[-1])
    _update(job, **fields)

    for day in missing:
        if time.monotonic() - started > SLICE_SECONDS:
            _again(job, timezone.now(), status=Status.QUEUED)
            return

        def read(dimensions: list[str], on: date = day) -> tuple[list[console.Row], bool]:
            return source.ask(lambda token: console.day_rows(token, found.site_url, on, dimensions, alive))

        pages, pages_cut = read(["page", "country"])
        queries, queries_cut = read(["page", "query", "country"])
        _write_day(job, day, pages, queries, capped=pages_cut or queries_cut)
    with jobs.leased(job):
        now = timezone.now()
        if not _mine(job).update(status=Status.DONE, run=None, error="", imported_at=now):
            raise _Stopped
        queue_join(job.workspace, users_of(workspace, [found.id]))
        jobs.finish(job)


def _again(job: Job, when: datetime, **fields) -> None:
    """End this job and queue one that carries on. A new job, so the attempts a crash uses up
    are counted afresh."""
    with jobs.leased(job):
        if not _mine(job).update(**fields):
            raise _Stopped
        following = jobs.enqueue(job.workspace, IMPORT_JOB, job.payload)
        # Set apart: the field fills itself in when a row is made.
        Job.objects.in_workspace(job.workspace_id).filter(id=following.id).update(run_after=when)
        jobs.finish(job)


def _pause(job: Job, *, missed: bool = False) -> None:
    """Carry on later: when Google's quota is used up, however often, or when Google gave no
    answer, for so many times in a row."""
    found = _mine(job).values("pauses", "misses").first()
    if found is None:
        return
    pauses, misses = found["pauses"], found["misses"] + 1 if missed else 0
    if misses >= UNREACHABLE_MAX:
        raise jobs.JobFailed(UNREACHABLE)
    when = timezone.now() + min(PAUSE * 2 ** min(pauses, 10), PAUSE_MAX)
    try:
        _again(job, when, status=Status.WAITING, waiting_until=when, pauses=pauses + 1, misses=misses)
    except _Stopped:
        return


# --- writing a day -----------------------------------------------------------------------


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _clean(text: str) -> str:
    # Postgres can't hold these two; everything else is kept as Google gave it.
    return text.replace("\x00", "").encode("utf-8", "replace").decode()


def _numbers(model, property_id, workspace_id, texts: set[str], make) -> dict[str, int]:
    """The row number of each text, adding the ones not seen before."""
    by_digest = {_digest(t): t for t in texts}
    found: dict[str, int] = {}
    digests = sorted(by_digest)
    for n in range(0, len(digests), BATCH):
        chunk = digests[n : n + BATCH]
        rows = model.objects.in_workspace(workspace_id).filter(property_id=property_id, digest__in=chunk)
        known = dict(rows.values_list("digest", "id"))
        fresh = [
            model(workspace_id=workspace_id, property_id=property_id, digest=d, **make(by_digest[d]))
            for d in chunk
            if d not in known
        ]
        known.update((row.digest, row.id) for row in model.objects.bulk_create(fresh))
        found.update((by_digest[d], i) for d, i in known.items())
    return found


def _address(text: str) -> dict:
    try:
        key, host, path = addresses.page_key(addresses.page_address(text))
    except addresses.Refused:
        key = host = path = ""
    return {"address": text, "key": key, "host": host, "path": path}


def _write_day(
    job: Job, day: date, pages: list[console.Row], queries: list[console.Row], *, capped: bool
) -> None:
    with jobs.leased(job):
        found = _mine(job).select_for_update(no_key=True).first()
        if found is None:
            raise _Stopped
        # Once the property is held: they may have been demoted while this waited for it.
        _check_person(job)
        _check_connected(job.workspace, found.level)
        workspace_id = job.workspace_id
        own = {"workspace_id": workspace_id, "property_id": found.id}
        texts = {_clean(r.keys[0]) for r in (*pages, *queries)}
        address_ids = _numbers(SearchAddress, found.id, workspace_id, texts, _address)
        query_ids = _numbers(
            SearchQuery, found.id, workspace_id, {_clean(r.keys[1]) for r in queries}, lambda q: {"query": q}
        )

        def figures(row: console.Row) -> dict:
            return {
                **own,
                "address_id": address_ids[_clean(row.keys[0])],
                "day": day,
                "country": row.keys[-1][:3].lower(),
                "clicks": row.clicks,
                "impressions": row.impressions,
                "position": row.position,
            }

        PageDay.objects.bulk_create([PageDay(**figures(r)) for r in pages], batch_size=BATCH)
        QueryDay.objects.bulk_create(
            [QueryDay(**figures(r), query_id=query_ids[_clean(r.keys[1])]) for r in queries],
            batch_size=BATCH,
        )
        SearchDay.objects.create(**own, day=day, imported=timezone.now(), capped=capped)
        _mine(job).update(days_done=found.days_done + 1, pauses=0, misses=0)


def failed(job: Job) -> None:
    error = (job.result or {}).get("error") or FAILED
    if _mine(job).update(status=Status.FAILED, run=None, error=error[:500], waiting_until=None):
        # The days finished before it failed are kept, so they count.
        queue_join(job.workspace, users_of(job.workspace_id, [job.payload.get("property_id")]))


# --- deleting ----------------------------------------------------------------------------


def _delete(model, workspace_id, **which) -> None:
    rows = model._base_manager.filter(workspace_id=workspace_id, **which)
    rows._raw_delete(rows.db)


def _delete_some(model, workspace_id, property_id) -> bool:
    rows = model.objects.in_workspace(workspace_id).filter(property_id=property_id)
    ids = list(rows.order_by("id").values_list("id", flat=True)[:REMOVE_BATCH])
    if ids:
        _delete(model, workspace_id, id__in=ids)
    return bool(ids)


def remove_failed(job: Job) -> None:
    """Nobody sees a removal, so one that failed is tried again until nothing is left."""
    following = jobs.enqueue(job.workspace, REMOVE_JOB, job.payload)
    Job.objects.in_workspace(job.workspace_id).filter(id=following.id).update(
        run_after=timezone.now() + REMOVE_AGAIN
    )


def remove(job: Job) -> None:
    """Delete a property no site uses, a day at a time so no transaction runs for minutes. If a
    site takes it up again part way, what is left stays and an import fills in the rest."""
    workspace_id, property_id = job.workspace_id, job.payload.get("property_id")
    while True:
        with jobs.leased(job):
            row = (
                Property.objects.in_workspace(workspace_id).select_for_update().filter(id=property_id).first()
            )
            used = SiteProperty.objects.in_workspace(workspace_id).filter(property_id=property_id)
            if row is None or used.exists():
                jobs.finish(job)
                return
            if row.run is not None:
                Property.objects.in_workspace(workspace_id).filter(id=row.id).update(
                    run=None, status=Status.STOPPED
                )
            days = SearchDay.objects.in_workspace(workspace_id).filter(property=row)
            day = days.order_by("day").values_list("day", flat=True).first()
            if day is not None:
                for model in (QueryDay, PageDay, SearchDay):
                    _delete(model, workspace_id, property_id=row.id, day=day)
            elif not any(_delete_some(m, workspace_id, row.id) for m in (SearchQuery, SearchAddress)):
                _delete(Property, workspace_id, id=row.id)
                jobs.finish(job)
                return
        jobs.heartbeat(job)
