"""Importing a property's figures: a job on the thread kept for long ones. See docs/decisions/0141.

One request to Google for each kind of each day, newest day first, each written whole in a
transaction of its own. So stopping at any moment loses nothing finished, and starting again asks
only for what isn't held or can still change. The job hands over to a new one after a while, and
when Google's allowance runs low, so it never keeps the thread from other work.

Locks: the workspace and the job (`jobs.leased`), then the property.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from alerts import runs as alerts
from briefs import jobs
from briefs.models import Job
from googledata import connections, console, google
from googledata.importing import (
    ASIDE,
    BATCH,
    PAUSE,
    PAUSE_MAX,
    SLICE_SECONDS,
    UNREACHABLE_MAX,
    _clean,
    _delete,
    someone_waits,
)
from googledata.models import digest_of
from sites import addresses

from . import kinds, reports, titles
from .models import (
    AnalyticsGap,
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    AnalyticsSource,
    Kind,
    NotFoundDay,
)
from .properties import BUSY, IMPORT_JOB, SOURCE, Status, users_of

log = logging.getLogger(__name__)

# Google goes on changing a day's figures for this long: it can take two days to count them, a week
# for some to arrive, and twelve days to say which visit a key event belongs to.
# https://support.google.com/analytics/answer/11198161
SETTLES = 12
# The newest days, which change most.
RECENT = 3
# How many of them Google may not have counted yet, as that can take 48 hours from a day's end. An
# older one with nothing at all had nothing.
UNCOUNTED = 2
# How long the older of those that can still change are left alone, so they are read once a day.
DAILY = timedelta(hours=20)
# There was no Google Analytics 4 before this, for a property that doesn't say when it was made.
OLDEST = date(2020, 8, 1)
# Less than this much of what is held is far less, and Google has to say so this many times in a row
# before it is taken. A smaller drop is a correction: key events move between visits for days.
FAR_LESS = 0.5
FEWER_MAX = 3
# How much of each of the property's allowances an import of its past leaves for everything else.
LEAVES = 0.5
# Google's daily allowances start again at midnight there.
GOOGLE_ZONE = ZoneInfo("America/Los_Angeles")
HOUR = timedelta(hours=1)
# A kind Google refuses, or doesn't answer for, is left alone this long: a day when it has given it
# before or may only be having trouble, and a month when it never has.
GAP_SHORT = timedelta(days=1)
GAP_LONG = timedelta(days=30)
# After this long without an import, days that alerts were already asked about can have come in.
BEHIND = timedelta(days=3)

NOT_ALLOWED = "Not done: the person who asked can no longer change this workspace's sites."
NOT_CONNECTED = "Google Analytics is not connected any more. Connect it again, then import."
WITHDRAWN = (
    "Google no longer accepts the account this property is read with. Reconnect it, then import again."
)
KEYS = "Google refused this install's keys. Check them against the guide."
API_OFF = (
    "The Google Analytics Data API or Admin API is not turned on in the install's Google project. "
    "The guide says how."
)
NO_ACCESS = (
    "No connected Google account can read this property. Give one access in Google Analytics, or "
    "connect an account that has it."
)
REFUSED = "Google didn't accept the request for this property's figures."
UNREACHABLE = "Google didn't answer. Import again later: it continues from where it stopped."
FAILED = "The import stopped before it finished. Import again: it continues from where it stopped."


class _HandedOver(Exception):
    """This job has done its share, and queued another for the rest."""


class _Reconnected(Exception):
    """Another account is the one to read the property with now."""


class _Stopped(Exception):
    """Someone stopped this import, or the property is gone."""


class _Enough(Exception):
    """As much of Google's allowance is used as an import of the past may."""

    def __init__(self, until: datetime) -> None:
        self.until = until


# --- what to ask for ---------------------------------------------------------------------


@dataclass(frozen=True)
class Held:
    """What is known of one kind of a day already."""

    asked: datetime
    revenue_hidden: bool = False
    fewer: int = 0


def settled(day: date, asked: datetime, zone: tzinfo) -> bool:
    """Whether Google was last asked for the day after it had stopped changing."""
    return asked.astimezone(zone).date() >= day + timedelta(days=SETTLES)


def counted(day: date, asked: date) -> bool:
    """Whether Google had finished counting the day when it was asked, though it can still change."""
    return asked >= day + timedelta(days=UNCOUNTED + 1)


def wanted(
    day: date, held: Held | None, today: date, began: datetime, zone: tzinfo, *, daily: bool, sees: bool
) -> bool:
    """Whether an import that `began` then asks for a kind of the day. `daily` for an automatic one,
    which leaves the older days for once a day, and `sees` when the account is shown revenue."""
    if held is None:
        return True
    if held.asked >= began:
        # An import can take days, and may have read this one before it was over.
        if counted(day, today) and not counted(day, held.asked.astimezone(zone).date()):
            return True
        # By this import, but maybe through an account that turned out not to be shown revenue.
        return held.revenue_hidden and sees and held.fewer < FEWER_MAX
    if settled(day, held.asked, zone):
        # The last answer was far less than is held, or there is revenue to fill in.
        return (held.fewer > 0 or (held.revenue_hidden and sees)) and held.fewer < FEWER_MAX
    if held.revenue_hidden and sees:
        return True
    age = (today - day).days
    # One that is past changing was missed while no import ran, so it is read a last time.
    if not daily or age <= RECENT or age >= SETTLES:
        return True
    return held.asked < began - DAILY


def zone_of(found: AnalyticsProperty) -> tzinfo:
    try:
        return ZoneInfo(found.zone) if found.zone else UTC
    except (OSError, ValueError, KeyError):
        # One newer than what this install knows is a KeyError.
        return UTC


# --- the job -----------------------------------------------------------------------------


def _mine(job: Job):
    """The job's property while the import it belongs to is still the current one."""
    return AnalyticsProperty.objects.in_workspace(job.workspace_id).filter(
        id=job.payload.get("property_id"), run=job.payload.get("run"), status__in=BUSY
    )


def _by_itself(job: Job) -> bool:
    return "requested_by" not in job.payload


def _check_person(job: Job) -> None:
    """The person who asked for the import still manages the workspace. An automatic one has nobody
    to ask about."""
    if _by_itself(job):
        return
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
    except (_Stopped, _HandedOver):
        return
    except _Reconnected:
        with contextlib.suppress(_Stopped):
            _again(job, timezone.now(), status=Status.QUEUED)
    except _Enough as e:
        with contextlib.suppress(_Stopped):
            _again(job, e.until, status=Status.WAITING, waiting_until=e.until)
    except console.QuotaUsed:
        _pause(job)
    except google.Withdrawn:
        if not _pass_on(job):
            # An account that works but lost the property says more than a dead one tried after it.
            raise jobs.JobFailed(NO_ACCESS if job.payload.get("shut_out") else WITHDRAWN) from None
    except google.KeysRefused:
        raise jobs.JobFailed(KEYS) from None
    except console.ApiOff:
        raise jobs.JobFailed(API_OFF) from None
    except console.NoAccess:
        job.payload["shut_out"] = True
        if not _pass_on(job):
            raise jobs.JobFailed(NO_ACCESS) from None
    except console.BadRequest:
        raise jobs.JobFailed(REFUSED) from None
    except google.Unreachable:
        _pause(job, missed=True)


def failed(job: Job) -> None:
    error = (job.result or {}).get("error") or FAILED
    found = _mine(job).values_list("id", flat=True).first()
    if found and _mine(job).update(status=Status.FAILED, run=None, error=error[:500], waiting_until=None):
        # Whatever keeps figures from coming in can be a check's to say.
        alerts.queue(job.workspace, users_of(job.workspace_id, [found]), SOURCE, brought=False)


def _pass_on(job: Job) -> bool:
    """Go on with another account that may read the property, as this one can't any more. False
    when every account has been tried (docs/decisions/0140)."""
    found = _mine(job).first()
    tried = [*job.payload.get("tried", []), job.payload.get("account", "")]
    if found is None or reader(found, tried) is None:
        return False
    job.payload["tried"] = tried
    with contextlib.suppress(_Stopped):
        _again(job, timezone.now(), status=Status.QUEUED)
    return True


def _again(job: Job, when: datetime, **fields) -> None:
    """End this job and queue one that continues. A new job, so the attempts a crash uses up are
    counted afresh."""
    with jobs.leased(job):
        if not _mine(job).update(**fields):
            raise _Stopped
        following = jobs.enqueue(job.workspace, IMPORT_JOB, job.payload)
        # Set apart: the field fills itself in when a row is made.
        Job.objects.in_workspace(job.workspace_id).filter(id=following.id).update(run_after=when)
        jobs.finish(job)


def _pause(job: Job, *, missed: bool = False) -> None:
    """Continue later: when Google's allowance is used up, however often, or when Google gave no
    answer, for so many times in a row."""
    found = _mine(job).values("pauses", "misses").first()
    if found is None:
        return
    pauses, misses = found["pauses"], found["misses"] + 1 if missed else 0
    if misses >= UNREACHABLE_MAX:
        raise jobs.JobFailed(UNREACHABLE)
    when = timezone.now() + min(PAUSE * 2 ** min(pauses, 10), PAUSE_MAX)
    with contextlib.suppress(_Stopped):
        _again(job, when, status=Status.WAITING, waiting_until=when, pauses=pauses + 1, misses=misses)


# --- the account -------------------------------------------------------------------------


def reader(
    found: AnalyticsProperty, tried: Collection[str] = (), workspace: Workspace | None = None
) -> connections.Connection | None:
    """The account to read the property with: the one it was last read with while that works, then
    the others in order. One that isn't shown revenue gives way to any that may be."""
    workspace = workspace or Workspace.objects.select_related("organisation").get(id=found.workspace_id)
    rows = connections.accounts(google.ANALYTICS, workspace)
    return min(
        (row for row in rows if str(row.id) not in tried),
        key=lambda r: (
            r.problem == connections.Problem.RECONNECT,
            connections.revision(r) in found.blind,
            r.id != found.account,
        ),
        default=None,
    )


def _connected(
    found: AnalyticsProperty, tried: Collection[str], workspace: Workspace | None = None
) -> connections.Connection:
    row = reader(found, tried, workspace)
    if row is None:
        # One that was tried and may still be connected can't read it, which is what to say.
        raise jobs.JobFailed(NO_ACCESS if tried and reader(found) else NOT_CONNECTED)
    return row


class _Run:
    """One job's share of an import. It reads through one account, so no figures or refusal mix
    two of them."""

    def __init__(self, job: Job, found: AnalyticsProperty, workspace: Workspace) -> None:
        self.job, self.found, self.workspace = job, found, workspace
        self.started = time.monotonic()
        self.began = datetime.fromisoformat(job.payload["began"])
        self.tried = job.payload.get("tried", [])
        self.row = _connected(found, self.tried, workspace)
        self.grant = connections.revision(self.row)
        job.payload.update(account=str(self.row.id), grant=self.grant)
        self.token = ""
        self.remembered = self.moved = False
        # Kinds this job goes on without.
        self.without: set[Kind] = set()

    def same(self) -> None:
        now = _mine(self.job).first()
        if now is None:
            raise _Stopped
        if connections.revision(_connected(now, self.tried, self.workspace)) != self.grant:
            raise _Reconnected

    def alive(self) -> None:
        jobs.heartbeat(self.job)
        _check_person(self.job)
        self.same()

    def _of_this(self, call):
        """What the call gives or fails with, if the account is still the one it was made with."""
        try:
            found = call()
        except google.GoogleError:
            self.same()
            raise
        self.same()
        return found

    def ask(self, call):
        """A token lasts an hour, so it is asked for once a job, and once more if Google stops
        taking it."""
        for _ in range(2):
            self.same()
            if not self.token:
                self.token = self._of_this(lambda: connections.access_token(self.row, self.workspace))
            try:
                answer = self._of_this(lambda: call(self.token))
            except console.TokenRefused:
                self.token = ""
                continue
            if not self.remembered:
                mine = AnalyticsProperty.objects.in_workspace(self.workspace).filter(id=self.found.id)
                mine.update(account=self.row.id)
                self.remembered = True
            return answer
        raise google.Withdrawn

    def share(self) -> None:
        """Hand over once this job has had its time, though never before it has got somewhere. An
        automatic import gives way at once to what somebody is waiting for."""
        if _by_itself(self.job) and someone_waits():
            _again(self.job, timezone.now() + ASIDE, status=Status.QUEUED)
            raise _HandedOver
        if self.moved and time.monotonic() - self.started > SLICE_SECONDS:
            _again(self.job, timezone.now(), status=Status.QUEUED)
            raise _HandedOver

    def sees(self) -> bool:
        """Whether the account is shown revenue, as far as is known."""
        return self.grant not in self.found.blind


def _import(job: Job) -> None:
    found = _mine(job).first()
    if found is None:
        return
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
    _check_person(job)
    _update(job, status=Status.IMPORTING, waiting_until=None)
    share = _Run(job, found, workspace)
    share.share()
    about = share.ask(lambda token: reports.about(token, found.number, share.alive))
    said = {
        "name": _clean(about.name),
        "zone": about.zone or found.zone,
        "currency": about.currency or found.currency,
        "made": about.made or found.made,
        "paid": about.paid,
    }
    _update(job, **said)
    for name, value in said.items():
        setattr(found, name, value)
    _retitle(share)
    zone = zone_of(found)
    today = timezone.now().astimezone(zone).date()
    listed = _days(share, today)
    if listed:
        found.since = min(listed)
        _update(job, since=found.since)
        _quiet(share, listed, today)
        _read(share, listed, today, zone)
    with _holding(job) as mine:
        # Changed since they were read above. Whoever did left them to this import.
        if titles.lacks(mine, titles.titles_for(mine)):
            _again(job, timezone.now(), status=Status.QUEUED)
            return
        before = _mine(job).values_list("imported_at", flat=True).first()
        _mine(job).update(status=Status.DONE, run=None, error="", imported_at=timezone.now())
        anew = before is None or timezone.now() - before > BEHIND
        alerts.queue(job.workspace, users_of(job.workspace_id, [found.id]), SOURCE, anew=anew)
        jobs.finish(job)


def _retitle(share: _Run) -> None:
    """Ask again for the pages not found once a site looks for words Google wasn't asked for."""
    wanted = titles.titles_for(share.found)
    if not titles.lacks(share.found, wanted):
        return
    with _holding(share.job) as found:
        own = {"property": found, "kind": Kind.NOT_FOUND}
        _delete(NotFoundDay, share.workspace.id, property_id=found.id)
        AnalyticsPart.objects.in_workspace(share.workspace).filter(**own).delete()
        AnalyticsGap.objects.in_workspace(share.workspace).filter(**own).delete()
        _mine(share.job).update(not_found_titles=wanted)
    share.found.not_found_titles = wanted


def _days(share: _Run, today: date) -> set[date]:
    """The days Google has anything for, from one request, so none is asked for in vain."""
    found = share.found
    # It is made at a moment, which can be a day later here than there.
    first = found.made - timedelta(days=1) if found.made else OLDEST
    last = today - timedelta(days=1)
    if first > last:
        return set()
    answer = share.ask(
        lambda token: reports.report(
            token, found.number, first, last, ("date",), ("eventCount",), share.alive
        )
    )
    try:
        days = {
            datetime.strptime(names[0], "%Y%m%d").date() for names, (events,) in answer.rows if events > 0
        }
    except ValueError:
        raise google.Unreachable from None
    days = {day for day in days if first <= day <= last}
    if answer.held_back and days:
        # Google left something out, so a day that isn't there may still have had visits. The newest
        # may only not be counted yet.
        older = (min(days) + timedelta(days=n) for n in range((today - min(days)).days - UNCOUNTED))
        return days | set(older)
    return days


def _held(workspace_id, property_id) -> dict[tuple[date, str], Held]:
    rows = AnalyticsPart.objects.in_workspace(workspace_id).filter(property_id=property_id)
    return {
        (day, kind): Held(asked, hidden, fewer)
        for day, kind, asked, hidden, fewer in rows.values_list(
            "day", "kind", "asked", "revenue_hidden", "fewer"
        )
    }


def _quiet(share: _Run, listed: set[date], today: date) -> None:
    """Keep that nothing happened on the days Google leaves out, so they are 0 and not unknown. The
    newest may only not be counted yet."""
    found, held = share.found, _held(share.workspace, share.found.id)
    first, now = min(listed), timezone.now()
    days = (first + timedelta(days=n) for n in range((today - first).days - UNCOUNTED))
    parts = [
        AnalyticsPart(
            workspace=share.workspace,
            property=found,
            kind=kind,
            day=day,
            imported=now,
            asked=now,
            currency=found.currency,
        )
        for day in days
        if day not in listed
        for kind in kinds.SPECS
        if (day, kind) not in held
    ]
    if parts:
        with _holding(share.job):
            AnalyticsPart.objects.bulk_create(parts, batch_size=BATCH)


def _read(share: _Run, listed: set[date], today: date, zone: tzinfo) -> None:
    """Ask for each kind of each day that isn't held or can have changed, the newest first. One that
    isn't held and that Google leaves out is not counted yet (`_quiet`)."""
    job, found = share.job, share.found
    held = _held(share.workspace, found.id)
    gaps = AnalyticsGap.objects.in_workspace(share.workspace).filter(property=found)
    share.without = {Kind(k) for k in gaps.filter(until__gt=timezone.now()).values_list("kind", flat=True)}
    daily = _by_itself(job)

    def want(day: date, kind: Kind) -> bool:
        known = held.get((day, kind))
        if kind in share.without or (known is None and day not in listed):
            return False
        return wanted(day, known, today, share.began, zone, daily=daily, sees=share.sees())

    days = [today - timedelta(days=n + 1) for n in range((today - found.since).days)]
    left = [day for day in days if any(want(day, kind) for kind in kinds.SPECS)]
    total = max(found.days_total, len(left))
    _update(job, days_total=total, days_done=total - len(left))
    for n, day in enumerate(left, start=1):
        for kind in kinds.SPECS:
            if not want(day, kind):
                continue
            share.share()
            answer = _ask_kind(share, kind, day)
            if answer is None:
                continue
            _write(share, kind, day, answer, zone)
            share.moved = True
            # Only its past is held back for: what is new is little, and soon out of date.
            if (today - day).days > SETTLES:
                _spare(found, answer)
        _update(job, days_done=total - len(left) + n)


def _ask_kind(share: _Run, kind: Kind, day: date) -> reports.Answer | None:
    """One kind of the day, or None to go on without it. One refused, or too much for Google to
    answer, never keeps the others from coming in. Without the daily totals the rest means little."""
    spec, number = kinds.SPECS[kind], share.found.number
    try:
        return share.ask(
            lambda token: reports.report(
                token,
                number,
                day,
                day,
                spec.dimensions,
                tuple(spec.figures),
                share.alive,
                spec.some,
                share.found.not_found_titles if spec.titled else None,
            )
        )
    except console.BadRequest:
        if kind == Kind.TOTAL:
            raise
        _gap(share, kind, AnalyticsGap.Why.REFUSED)
    except google.Unreachable:
        # The least there is to ask. When that isn't answered either, it is Google and not this kind.
        share.ask(lambda token: reports.report(token, number, day, day, (), ("eventCount",), share.alive))
        _gap(share, kind, AnalyticsGap.Why.NO_ANSWER)
    return None


def _gap(share: _Run, kind: Kind, why: str) -> None:
    share.without.add(kind)
    with _holding(share.job) as found:
        parts = AnalyticsPart.objects.in_workspace(share.workspace).filter(property=found, kind=kind)
        # A day with nothing is held without being asked for, so it says nothing of the kind.
        known = why == AnalyticsGap.Why.NO_ANSWER or parts.filter(adds_up__gt=0).exists()
        AnalyticsGap.objects.in_workspace(share.workspace).update_or_create(
            property=found,
            kind=kind,
            defaults={
                "workspace_id": share.workspace.id,
                "why": why,
                "until": timezone.now() + (GAP_SHORT if known else GAP_LONG),
            },
        )


def _spare(found: AnalyticsProperty, answer: reports.Answer) -> None:
    """Wait once half of an allowance is gone, whoever used it: other tools need it too."""
    times = 10 if found.paid else 1
    low = {name for name, left in answer.left.items() if left < reports.ALLOWED[name] * times * LEAVES}
    now = timezone.now()
    if "tokensPerDay" in low:
        midnight = now.astimezone(GOOGLE_ZONE).replace(hour=0, minute=5, second=0, microsecond=0)
        raise _Enough(midnight + timedelta(days=1))
    if low:
        raise _Enough(now + HOUR)


# --- writing -----------------------------------------------------------------------------


@contextmanager
def _holding(job: Job) -> Iterator[AnalyticsProperty]:
    """The job and its property held for a write, while the import may still go on."""
    with jobs.leased(job):
        found = _mine(job).select_for_update(no_key=True).first()
        if found is None:
            raise _Stopped
        # Once the property is held: they may have been demoted while this waited for it.
        _check_person(job)
        if connections.revision(_connected(found, job.payload.get("tried", []))) != job.payload["grant"]:
            raise _Reconnected
        yield found


def _write(share: _Run, kind: Kind, day: date, answer: reports.Answer, zone: tzinfo) -> None:
    """One kind of a day, whole, in place of what is held of it. Far less than is held is only taken
    once Google has said so a few times, and never in place of what it gave once the day had stopped
    changing. Nor is revenue that is known given up for an account that isn't shown it, unless the day
    was still being counted: half a day's visits are worth less."""
    spec, job = kinds.SPECS[kind], share.job
    hidden = answer.revenue_hidden and kinds.REVENUE in spec.figures
    column = list(spec.figures.values()).index(spec.counts)
    adds_up = sum(figures[column] for _names, figures in answer.rows)
    now = timezone.now()
    with _holding(job) as found:
        workspace_id = job.workspace_id
        if kinds.REVENUE in spec.figures and hidden != (share.grant in found.blind):
            blind = {*found.blind, share.grant} if hidden else {*found.blind} - {share.grant}
            share.found.blind = sorted(blind)
        parts = AnalyticsPart.objects.in_workspace(workspace_id).filter(property=found, kind=kind, day=day)
        held = parts.first()
        if held is not None:
            was_settled = settled(day, held.imported, zone)
            less = adds_up < held.adds_up * FAR_LESS
            was_whole = counted(day, held.imported.astimezone(zone).date()) and not held.revenue_hidden
            spare = hidden and (was_settled or was_whole)
            if (less and (was_settled or held.fewer + 1 < FEWER_MAX)) or spare:
                parts.update(asked=now, fewer=held.fewer + 1 if less else 0)
                _mine(job).update(blind=share.found.blind, pauses=0, misses=0)
                return
            _delete(spec.model, workspace_id, property_id=found.id, day=day)
        own = {"workspace_id": workspace_id, "property_id": found.id}
        names = _names(spec, answer, own)
        spec.model.objects.bulk_create(
            (
                spec.model(**own, day=day, **names[n], **_figures(spec, figures, hidden))
                for n, (_said, figures) in enumerate(answer.rows)
            ),
            batch_size=BATCH,
        )
        AnalyticsPart.objects.in_workspace(workspace_id).update_or_create(
            property=found,
            kind=kind,
            day=day,
            defaults={
                "workspace_id": workspace_id,
                "imported": now,
                "asked": now,
                "adds_up": adds_up,
                "fewer": 0,
                "sampled": answer.sampled,
                "held_back": answer.held_back,
                "rolled_up": answer.rolled_up,
                "revenue_hidden": hidden,
                "currency": answer.currency or found.currency,
            },
        )
        AnalyticsGap.objects.in_workspace(workspace_id).filter(property=found, kind=kind).delete()
        _mine(job).update(blind=share.found.blind, pauses=0, misses=0)


def _figures(spec: kinds.Spec, figures: tuple[float, ...], hidden: bool) -> dict:
    found: dict = {}
    for (said, column), value in zip(spec.figures.items(), figures, strict=True):
        found[column] = round(value) if column in kinds.WHOLE_NUMBERS else value
        if said == kinds.REVENUE and hidden:
            found[column] = None
    return found


def _names(spec: kinds.Spec, answer: reports.Answer, own: dict) -> list[dict]:
    """The columns that say what each row is of. None is ever longer than its column, or one odd
    word would keep a whole day out for good."""
    said = [tuple(_clean(name) for name in names) for names, _figures in answer.rows]
    if not spec.dimensions:
        return [{} for _ in said]
    if not spec.placed:
        return [{"host": _host(host)} for (host,) in said]
    places = _numbers(AnalyticsPlace, own, {names[:2] for names in said}, _place)
    found = [{"place_id": places[names[:2]]} for names in said]
    if spec.names == ("source_id",):
        sources = _numbers(
            AnalyticsSource, own, {names[2:4] for names in said}, lambda s: {"source": s[0], "medium": s[1]}
        )
        return [{**row, "source_id": sources[names[2:4]]} for row, names in zip(found, said, strict=True)]
    if spec.titled:
        return [
            {**row, "title": names[2][:300], "came": _came(names[3])}
            for row, names in zip(found, said, strict=True)
        ]
    if spec.names:
        [column] = spec.names
        longest = spec.model._meta.get_field(column).max_length
        for row, names in zip(found, said, strict=True):
            row[column] = _country(names[2]) if column == "country" else names[2][:longest]
    return found


def _host(said: str) -> str:
    """In the spelling pages have, or as Google gave it for what is no website."""
    try:
        return addresses.public_host(said)
    except addresses.Refused:
        # Some letters are longer in lower case.
        return said.lower()[:253]


def _came(said: str) -> str:
    """The page before, without what follows its path, or empty when Google doesn't know."""
    try:
        parts = urlsplit(said)
        host = parts.hostname or ""
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not host:
        # An app says its own name: `android-app://com.example/`.
        return host[:500]
    return f"{_host(host)}{parts.path.rstrip('/')}"[:500]


def _country(said: str) -> str:
    return said.upper() if len(said) == 2 and said.isascii() and said.isalpha() else ""


def _numbers(model, own: dict, said: set[tuple[str, str]], make) -> dict[tuple[str, str], int]:
    """The row number of each pair, adding the ones not seen before."""
    # No name has this character left in it (`_clean`), so no two pairs are ever taken for one.
    by_digest = {digest_of("\x00".join(pair)): pair for pair in said}
    found: dict[tuple[str, str], int] = {}
    digests = sorted(by_digest)
    for n in range(0, len(digests), BATCH):
        chunk = digests[n : n + BATCH]
        rows = model.objects.in_workspace(own["workspace_id"])
        rows = rows.filter(property_id=own["property_id"], digest__in=chunk)
        known = dict(rows.values_list("digest", "id"))
        fresh = [model(**own, digest=d, **make(by_digest[d])) for d in chunk if d not in known]
        known.update((row.digest, row.id) for row in model.objects.bulk_create(fresh))
        found.update((by_digest[d], i) for d, i in known.items())
    return found


def _place(said: tuple[str, str]) -> dict:
    said_host, said_path = said
    key = host = path = ""
    with contextlib.suppress(addresses.Refused):
        host = addresses.public_host(said_host)
        if said_path.startswith("/"):
            key, host, path = addresses.page_key(addresses.page_address(f"https://{said_host}{said_path}"))
    return {"said_host": said_host, "said_path": said_path, "key": key, "host": host, "path": path}
