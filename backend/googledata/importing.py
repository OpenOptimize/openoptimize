"""Importing a property's figures, and deleting them once no site uses it: two jobs on the
thread kept for long ones. See docs/decisions/0071.

Web search comes first (`_web`): each day is written whole in its own transaction, newest
first. Then everything else Google has (`_rest`, docs/decisions/0081), oldest day first, as
those are the next Google drops, with each kind of a day in a transaction of its own. So
stopping at any moment loses nothing finished, and starting again asks Google only for what
isn't held. The job hands over to a new one after a while, and when Google asks for a pause, so it never keeps
the thread from other work or sits waiting on it.

Locks: the workspace and the job (`jobs.leased`), then the property. Only the job that holds
the property writes its figures.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import NoReturn

from django.db.models import F, Q, Sum, Value
from django.db.models.functions import Least
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from alerts import runs as alerts
from briefs import jobs, schedules
from briefs.models import Job
from portfolio.models import CountedDay
from sites import addresses

from . import connections, console, google, kinds, provisional
from .figures import FALLEN_BEHIND, SETTLED
from .models import (
    SOURCE_FIGURES,
    Kind,
    PageDay,
    Property,
    PropertyTotal,
    QueryDay,
    SearchAddress,
    SearchDay,
    SearchGap,
    SearchPart,
    SearchQuery,
    SiteProperty,
    Source,
    digest_of,
)
from .properties import (
    BUSY,
    CHECK_JOB,
    GOOGLE_ZONE,
    IMPORT_JOB,
    JOIN_JOB,
    MONTHS_MAX,
    PROVISIONAL_JOB,
    REMOVE_JOB,
    SOURCE,
    Stage,
    Status,
    first_day,
    google_today,
    queue_join,
    users_of,
)

log = logging.getLogger(__name__)

# How often an import waits for what it had to put off, before it ends without it.
WAITS_MAX = 5

# How long one job works before it goes to the back of the queue.
SLICE_SECONDS = 10 * 60
# Google counts its load limit over ten minutes and asks for fifteen before trying again.
# Its daily quota takes longer, so the pause doubles up to a few hours.
PAUSE = timedelta(minutes=15)
PAUSE_MAX = timedelta(hours=4)
# How many times in a row Google may give no answer at all before the import gives up.
UNREACHABLE_MAX = 5
# A kind Google refuses, or doesn't answer for, this many times in a row is left alone for a while,
# so it never holds up the others: a day when Google has given it before, or may just be
# having trouble, and a month when it never has.
GAP_TIMES = 3
GAP_SHORT = timedelta(days=1)
GAP_LONG = timedelta(days=30)
# How near the oldest day Google keeps a day has to be to be looked for again once it is read.
EDGE = timedelta(days=3)
BATCH = 2000
# Long jobs that nobody waits for, and imports, which somebody waits for only when it says who. Other
# apps add their own.
UNWAITED = {CHECK_JOB, JOIN_JOB, PROVISIONAL_JOB}
IMPORTS = {IMPORT_JOB}
# A day's pages add up to the property's own total or a little more. This much less, and by at
# least so many, means Google left some out.
SHORT = 0.9
SHORT_LEAST = 10
# On a quiet day every search can be a rare one, so having no pages by hour is only odd from here.
NONE_LEAST = 100
# How many imports ask for such a day before it is taken as all there is.
SHORT_TRIES = 3
# How long an automatic import stands aside for each time, so it never goes round and round when
# no worker is free for the other job.
ASIDE = timedelta(minutes=1)
# Addresses and searches deleted in one transaction, so it never holds the property for long.
REMOVE_BATCH = 20_000
# How long before a removal that failed is tried again.
REMOVE_AGAIN = timedelta(hours=1)

NOT_ALLOWED = "Not done: the person who asked can no longer change this workspace's sites."
NOT_CONNECTED = "Google is not connected any more. Connect it again, then import."
WITHDRAWN = (
    "Google no longer accepts the account this property is read with. Reconnect it, then import again."
)
KEYS = "Google refused this install's keys. Check them against the guide."
API_OFF = "The Search Console API is not turned on in the install's Google project. The guide says how."
NO_ACCESS = (
    "No connected Google account can read this property. Give one access in Search Console, or "
    "connect an account that has it."
)
REFUSED = "Google didn't accept the request for this property's figures."
UNREACHABLE = "Google didn't answer. Import again later: it continues from where it stopped."
FAILED = "The import stopped before it finished. Import again: it continues from where it stopped."


class _HandedOver(Exception):
    """This job has done its share, and queued another for the rest."""


class _Dropped(Exception):
    """Google let go of the day while it was read."""


class _Reconnected(Exception):
    """Another connection has taken the place of the one this job reads through."""


class _Unsure(Exception):
    """Google gave the day, but not whether that was all of it."""


class _Later(Exception):
    """Google answers, but not yet for all that was asked."""


class _Stopped(Exception):
    """Someone stopped this import, or the property is gone."""


def _mine(job: Job):
    """The job's property while the import it belongs to is still the current one."""
    return Property.objects.in_workspace(job.workspace_id).filter(
        id=job.payload.get("property_id"), run=job.payload.get("run"), status__in=BUSY
    )


def _began(job: Job) -> datetime:
    """When the import began. One queued by a version that didn't say begins with the first job that
    asks, and those that carry it on are told."""
    return datetime.fromisoformat(job.payload.setdefault("began", timezone.now().isoformat()))


def _by_itself(job: Job) -> bool:
    return "requested_by" not in job.payload


def someone_waits() -> bool:
    """Whether the thread for long jobs has any that somebody asked for. The queue is every
    workspace's. Joining figures to pages is quick, and follows an automatic import too."""
    ready = Job.objects.filter(
        kind__in=jobs.LONG_KINDS, status=Job.Status.QUEUED, run_after__lte=timezone.now()
    ).exclude(kind__in=UNWAITED)
    # A site's weekly read is queued by itself, for nobody (decision 0172).
    ready = ready.exclude(payload__contains={"free": True})
    return ready.filter(~Q(kind__in=IMPORTS) | Q(payload__requested_by__isnull=False)).exists()


def _check_person(job: Job) -> None:
    """The person who asked for the import still manages the workspace. An automatic one has nobody to
    ask about: turning it off or disconnecting Google ends it (docs/decisions/0082)."""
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
        # From the start, with the account there is now. Every day finished stays.
        with contextlib.suppress(_Stopped):
            _again(job, timezone.now(), status=Status.QUEUED)
    except console.QuotaUsed:
        _pause(job)
    except _Later:
        job.payload.pop("later", None)
        job.payload.pop("days_later", None)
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


def _pass_on(job: Job) -> bool:
    """Go on with another account that may read the property, as this one can't any more. False
    when every account has been tried (docs/decisions/0140)."""
    found = _mine(job).first()
    tried = [*job.payload.get("tried", []), job.payload.get("account", "")]
    if found is None or _reader(found, tried) is None:
        return False
    job.payload["tried"] = tried
    with contextlib.suppress(_Stopped):
        _again(job, timezone.now(), status=Status.QUEUED)
    return True


def _reader(
    found: Property, tried: Collection[str] = (), workspace: Workspace | None = None
) -> connections.Connection | None:
    workspace = workspace or Workspace.objects.select_related("organisation").get(id=found.workspace_id)
    # Looked up around every question to Google, so the usual one is asked for by itself first.
    if found.account is not None and str(found.account) not in tried:
        usual = connections.get(workspace, found.account, found.level)
        if usual is not None and usual.problem != connections.Problem.RECONNECT:
            return usual
    rows = connections.accounts(google.SEARCH_CONSOLE, workspace)
    return connections.pick(rows, found.level, found.account, tried)


class _Google:
    """The property's connection. A token lasts an hour, so it is asked for once a job, and
    once more if Google stops taking it."""

    def __init__(self, workspace: Workspace, property_id, tried: Collection[str] = ()) -> None:
        self.workspace, self.property_id, self.tried = workspace, property_id, tried
        self.token = ""
        self.remembered = False
        self.row = self.connection()
        self.sealed, self.grant = self.row.token_sealed, connections.revision(self.row)

    def connection(self) -> connections.Connection:
        """The one the property is read through now, as that can be changed part way."""
        found = Property.objects.in_workspace(self.workspace).filter(id=self.property_id).first()
        if found is None:
            raise _Stopped
        return _check_connected(found, self.tried, self.workspace)

    def same(self) -> None:
        """One job reads through one connection, so no day or refusal mixes two accounts."""
        if self.connection().token_sealed != self.sealed:
            raise _Reconnected

    def check(self) -> None:
        """Disconnected means no more reading, even while an old token still works."""
        self.same()
        if not self.token:
            row = self.connection()
            self._of_this(lambda: setattr(self, "token", connections.access_token(row, self.workspace)))

    def _of_this(self, call):
        """What the call gives or fails with, if the connection is still the one it was made with."""
        try:
            found = call()
        except google.GoogleError:
            self.same()
            raise
        self.same()
        return found

    def ask(self, call):
        for _ in range(2):
            self.check()
            try:
                answer = self._of_this(lambda: call(self.token))
            except console.TokenRefused:
                self.token = ""
                continue
            if not self.remembered:
                connections.remember(self.workspace, self.property_id, self.row)
                self.remembered = True
            return answer
        raise google.Withdrawn


def _check_connected(
    found: Property, tried: Collection[str] = (), workspace: Workspace | None = None
) -> connections.Connection:
    row = _reader(found, tried, workspace)
    if row is None:
        # One that was tried and may still be connected can't read it, which is what to say.
        raise jobs.JobFailed(NO_ACCESS if tried and _reader(found) else NOT_CONNECTED)
    return row


def _forget(job: Job) -> None:
    for what in ("later", "days_later", "days_kept", "refused", "waits"):
        job.payload.pop(what, None)


class _Run:
    """One job's share of an import."""

    def __init__(self, job: Job, found: Property, workspace: Workspace) -> None:
        self.job, self.found, self.workspace = job, found, workspace
        self.started = time.monotonic()
        self.source = _Google(workspace, found.id, job.payload.get("tried", []))
        job.payload["account"] = str(self.source.row.id)
        if job.payload.get("grant") != self.source.grant:
            # What the last account couldn't be given says nothing about this one.
            _forget(job)
            job.payload["grant"] = self.source.grant
        self.since = date.fromisoformat(job.payload["since"])
        self.today = google_today()
        # Whether it has got anywhere yet: written something, or found what can't be had.
        self.moved = False
        # What Google gave no answer for, as source, kind and day, tried again once the rest is
        # in. The jobs that continue from this one are told, or each would start with it.
        self.later: set[tuple[str, str, str]] = {tuple(x) for x in job.payload.get("later", [])}
        # The same for what it refused, which this import doesn't ask for again.
        self.refused: set[tuple[str, str, str]] = {tuple(x) for x in job.payload.get("refused", [])}
        # The days of a source Google let go of since it listed them.
        self.gone: set[tuple[str, str]] = {tuple(x) for x in job.payload.get("gone", [])}
        # The last list of appearances read, and what for: several kinds of a day start from it.
        self.shown: tuple[tuple[Source, date], tuple[list[console.Row], bool]] | None = None

    def alive(self) -> None:
        jobs.heartbeat(self.job)
        if not _mine(self.job).exists():
            raise _Stopped
        _check_person(self.job)
        self.source.connection()

    def reading(self) -> None:
        self.alive()
        self.source.same()

    def days(self, feed: console.Feed = console.WEB, since: date = date.min) -> dict[date, console.Row]:
        """The days with figures, from one request, so a quiet day is never asked for."""
        first = max(self.since, since)
        if first > self.today:
            return {}
        site_url = self.found.site_url
        found = self.source.ask(
            lambda token: console.days(token, site_url, first, self.today, self.reading, feed)
        )
        self.alive()
        return found

    def read(
        self, day: date, dimensions: list[str], feed: console.Feed = console.WEB, appearance: str = ""
    ) -> tuple[list[console.Row], bool]:
        site_url = self.found.site_url
        return self.source.ask(
            lambda token: console.day_rows(token, site_url, day, dimensions, self.reading, feed, appearance)
        )

    def without(self, source: str, kind: str, day: date | None, *, refused: bool) -> None:
        """Go on without this, and tell the jobs that continue."""
        what = self.refused if refused else self.later
        what.add((source, kind, day.isoformat() if day else ""))
        self.job.payload["refused" if refused else "later"] = sorted(what)
        self.moved = True

    def ask_again(self, what: tuple[str, str, str]) -> None:
        """Take back that this has to wait."""
        self.later.discard(what)
        self.job.payload["later"] = sorted(self.later)

    def let_go(self, source: str, day: date | None) -> None:
        """Google dropped this day of the source, so there is nothing of it left to wait for."""
        gone = day.isoformat() if day else ""
        self.gone.add((source, gone))
        self.later = {x for x in self.later if (x[0], x[2]) != (source, gone)}
        self.job.payload["gone"], self.job.payload["later"] = sorted(self.gone), sorted(self.later)

    def dropped(self, day: date, feed: console.Feed = console.WEB) -> bool:
        """Whether Google has let go of the day since it was listed. It answers for such a day
        with nothing, or with part of it, and that must never pass for all there was."""
        if day > first_day(self.today, MONTHS_MAX) + EDGE:
            return False
        site_url = self.found.site_url
        return day not in self.source.ask(
            lambda token: console.days(token, site_url, day, day, self.reading, feed)
        )

    def begin(self, stage: str, left: int) -> None:
        """Say how far this stage is, continuing the count of an earlier job. By what is left,
        as a day can be left again when only part of it could be had."""
        total = max(self.found.days_total, left) if self.found.stage == stage else left
        _update(self.job, stage=stage, days_done=total - left, days_total=total, error="")
        self.found.stage, self.found.days_total = stage, total

    def share(self) -> None:
        """Hand over once this job has had its time. Never before it has got somewhere, or slow
        answers about which days there are could use up every job's time."""
        # An automatic import gives way at once to what somebody is waiting for.
        if _by_itself(self.job) and someone_waits():
            self.hand_over(ASIDE)
        if self.moved and time.monotonic() - self.started > SLICE_SECONDS:
            self.hand_over()

    def hand_over(self, wait: timedelta = timedelta(0)) -> NoReturn:
        _again(self.job, timezone.now() + wait, status=Status.QUEUED)
        raise _HandedOver


def _import(job: Job) -> None:
    found = _mine(job).first()
    if found is None:
        return
    workspace = Workspace.objects.select_related("organisation").get(id=job.workspace_id)
    _check_person(job)
    _update(job, status=Status.IMPORTING, waiting_until=None)
    share = _Run(job, found, workspace)
    share.share()
    listed = share.days()
    _write_totals(job, Source.WEB, listed)
    _web(share, listed)
    _rest(share, listed)
    # Held as for a write: one connected anew by now may give what the last account was refused.
    with _holding(job) as found:
        looked = Least("looked_since", Value(share.since))
        # Where the one before had looked at every day up to this one's first, they are one stretch.
        unbroken, before = share.since, found.imported_at
        if before is not None and found.unbroken_since is not None:
            until = before.astimezone(GOOGLE_ZONE).date() - timedelta(days=SETTLED)
            if share.since <= until + timedelta(days=1):
                unbroken = min(unbroken, found.unbroken_since)
        _mine(job).update(
            status=Status.DONE,
            run=None,
            error="",
            imported_at=timezone.now(),
            looked_since=looked,
            unbroken_since=unbroken,
        )
        # Last, and as a job of its own, so it can neither fail nor hold up what is final.
        provisional.queue(job.workspace, found.id)
        # The site's days had none of this property's figures until now, or not for a good while.
        anew = before is None or timezone.now() - before > FALLEN_BEHIND
        alerts.queue(job.workspace, users_of(job.workspace_id, [found.id]), SOURCE, anew=anew)
        jobs.finish(job)


def _web(share: _Run, listed: dict[date, console.Row]) -> None:
    """Web search: what the app shows and ranks by, so all of it comes before anything else."""
    job, found = share.job, share.found
    days = SearchDay.objects.in_workspace(job.workspace_id).filter(property=found)
    held = set(days.values_list("day", flat=True))
    # A day whose pages were asked for by country is read again, as Google left some out. So is
    # one that came far short, a few times. Once in an import, whatever comes of it.
    tries = Q(short__lt=SHORT_TRIES)
    part = Q(by_page=False) & tries if _by_itself(job) else Q(by_page=False)
    old = days.filter(part | Q(by_page=True, short__gt=0) & tries, imported__lt=_began(job))
    kept = set(job.payload.get("days_kept", []))
    again = {day for day in old.values_list("day", flat=True) if day.isoformat() not in kept}
    # New days first. Then the oldest, which Google drops next.
    lacking = sorted(set(listed) - held, reverse=True) + sorted(set(listed) & again)
    # One put off that Google has let go of since is not worth waiting for.
    put_off = set(job.payload.get("days_later", [])) & {d.isoformat() for d in lacking}
    job.payload["days_later"] = sorted(put_off)
    missing = [d for d in lacking if d.isoformat() not in put_off]
    if listed:
        newest = max(listed)
        _update(job, final_until=max(newest, found.final_until or newest))
    if missing or found.stage != Stage.REST:
        share.begin(Stage.WEB, len(missing))
    for day in missing:
        share.share()
        try:
            # By page and nothing else, or rare searches are left out, and whole pages with them.
            pages, pages_cut = share.read(day, ["page"])
            queries, queries_cut = share.read(day, ["page", "query", "country"])
            dropped = share.dropped(day)
        except google.Unreachable:
            # Everything, or only this day? One never holds up those before it, which Google
            # drops first.
            share.days()
            put_off.add(day.isoformat())
            job.payload["days_later"] = sorted(put_off)
            share.moved = True
            continue
        if dropped:
            continue
        short = not pages_cut and _falls_short(found, Source.WEB, day, pages, listed[day])
        _write_day(job, day, pages, queries, capped=pages_cut or queries_cut, short=short)
        share.moved = True
    if found.stage == Stage.WEB and _by_itself(job) and not _brought(job, found):
        # A look that finds nothing new, as most do, leaves everybody's pages as they are.
        _update(job, stage=Stage.REST, days_done=0, days_total=0)
        found.stage, found.days_total = Stage.REST, 0
    elif found.stage == Stage.WEB:
        # Now, not once the rest is in: that can take hours, and nothing in it is joined to pages.
        with jobs.leased(job):
            if not _mine(job).exists():
                raise _Stopped
            queue_join(job.workspace, users_of(job.workspace_id, [found.id]))
            _mine(job).update(stage=Stage.REST, days_done=0, days_total=0)
        found.stage, found.days_total = Stage.REST, 0
        # Behind that join, which would wait for the rest if this job went on.
        share.hand_over()


def _falls_short(
    found: Property,
    source: Source,
    day: date,
    pages: list[console.Row],
    total: console.Row | PropertyTotal | None,
) -> bool:
    """Whether a day's pages come to far less than Google's own total for it. They never should, and
    nothing else would show it (docs/decisions/0088)."""
    if total is None:
        return False

    def short(some: int, all_: int) -> bool:
        return some < all_ * SHORT and all_ - some >= SHORT_LEAST

    said = short(sum(r.clicks for r in pages), total.clicks) or short(
        sum(r.impressions for r in pages), total.impressions
    )
    if said:
        # Never the address or the figures: a log is not the workspace's.
        log.warning(
            "Search Console: the %s pages of %s in property %s add up to far less than its total",
            source,
            day,
            found.id,
        )
    return said


def _less(model, found: Property, day: date, rows: list[console.Row]) -> bool:
    """Whether Google now gives clearly less of a day than is held. It can answer with nothing, or
    part, for a moment, and that never takes the place of figures it gave before."""
    held = model.objects.in_workspace(found.workspace_id).filter(property=found, day=day)
    had = held.aggregate(clicks=Sum("clicks"), impressions=Sum("impressions"))

    def less(some: int, had: int) -> bool:
        return some < had * SHORT and (not rows or had - some >= SHORT_LEAST)

    return less(sum(r.clicks for r in rows), had["clicks"] or 0) or less(
        sum(r.impressions for r in rows), had["impressions"] or 0
    )


def _brought(job: Job, found: Property) -> bool:
    """Whether this import has written a day of web search, in this job or an earlier one."""
    began = _began(job)
    days = SearchDay.objects.in_workspace(job.workspace_id).filter(property=found, imported__gte=began)
    return days.exists()


# --- everything else ---------------------------------------------------------------------


def _rest(share: _Run, web: dict[date, console.Row]) -> None:
    job, found = share.job, share.found
    resting = _resting(found)
    listed: dict[Source, dict[date, console.Row]] = {Source.WEB: web}
    for source, spec in kinds.SOURCES.items():
        if source == Source.WEB or (source, "") in resting or (source, "", "") in share.later:
            continue
        share.share()
        days = _try(share, source, "", lambda spec=spec: share.days(spec.feed, spec.since))
        if days is not None:
            listed[source] = days
            share.moved = _write_totals(job, source, days) or share.moved

    # A day put off that Google has let go of since is not worth waiting for.
    shown = {(source, day.isoformat()) for source, days in listed.items() for day in days}
    share.later = {x for x in share.later if x[0] not in listed or (x[0], x[2]) in shown}
    parts = SearchPart.objects.in_workspace(job.workspace_id).filter(property=found)
    held = set(parts.values_list("source", "kind", "day"))
    known: dict[str, Iterable[date]] = {**listed}
    for source, kind, _day in share.later:
        if not kind:
            # Not listed this time, but the oldest of the days it had before may not last until it is.
            known[source] = [d for s, k, d in held if (s, k) == (source, Kind.TOTAL) and d >= share.since]
    todo: dict[date, list[tuple[Source, Kind]]] = defaultdict(list)
    for source, days in known.items():
        for kind in kinds.SOURCES[source].kinds:
            if (source, kind) in resting:
                continue
            first = kinds.first_day(kind, share.today)
            for day in days:
                if day >= first and (source, kind, day) not in held:
                    todo[day].append((source, kind))
    # Hours too old to ask for by now, or held after all, are not worth waiting for either.
    share.later = {
        (source, kind, day)
        for source, kind, day in share.later
        if kind not in kinds.HOURS or (source, kind) in todo.get(date.fromisoformat(day), ())
    }
    share.begin(Stage.REST, len(todo))
    done: set[tuple[Source, Kind, date]] = set()
    empty = _empty(share, listed)
    # The kinds Google is known to give, by having given one. A refusal has to be heard from Google.
    answers = {(source, kind) for source, kind, _day in held}

    def quiet(source: Source, kind: Kind, day: date) -> bool:
        # Hours come from another set of Google's than the list of days, so that says nothing of them.
        return (source, day) in empty and (source, kind) in answers and kind not in kinds.HOURS

    # The kinds whose newest day was refused too.
    hopeless: set[tuple[Source, Kind]] = set()

    def take(source: Source, kind: Kind, day: date) -> bool:
        if quiet(source, kind, day):
            # Held with no rows, exactly as if Google had been asked and given none.
            _write_part(job, source, kind, day, [], capped=False, asked=False)
            done.add((source, kind, day))
            share.moved = True
            return True
        read = _try(share, source, kind, lambda: _read_part(share, source, kind, day), day)
        if read is None:
            return False
        rows, capped = read
        _write_part(job, source, kind, day, rows, capped=capped)
        done.add((source, kind, day))
        answers.add((source, kind))
        share.moved = True
        return True

    def newest(source: Source, kind: Kind) -> date | None:
        """The newest day of a kind still to be asked for."""
        for day in sorted(todo, reverse=True):
            text = day.isoformat()
            asked = (source, kind, day) in done or (source, text) in share.gone
            asked = asked or (source, kind, text) in share.refused | share.later
            if (source, kind) in todo[day] and not asked and not quiet(source, kind, day):
                return day
        return None

    def attempt(source: Source, kind: Kind, day: date) -> bool:
        """Whether the day is dealt with: taken, or not to be waited for."""
        nonlocal resting
        if take(source, kind, day):
            return True
        settled = (source, kind, day.isoformat()) not in share.later
        # Old days Google never gives come first every time, and enough of them would have
        # the kind left alone before its newer days were asked for.
        asked = (source, day.isoformat()) not in share.gone and (source, kind) not in hopeless
        if asked and (last := newest(source, kind)):
            share.share()
            # Without an answer to that one, the next newest is still worth asking for.
            if not take(source, kind, last) and (source, kind, last.isoformat()) in share.refused:
                hopeless.add((source, kind))
        resting = _resting(found)
        return settled

    # Google keeps hours for days and everything else for months, and the rest of a first import can
    # take longer than that. Those an earlier job got no answer for are asked for again, after the
    # ones not asked for yet: a bad day that came first in every job would keep the others out.
    hours = [(source, kind, day) for day in sorted(todo) for source, kind in todo[day] if kind in kinds.HOURS]
    unanswered = [x for x in hours if (x[0], x[1], x[2].isoformat()) in share.later]
    for source, kind, day in [x for x in hours if x not in unanswered] + unanswered:
        what = (source, kind, day.isoformat())
        again = (source, kind, day) in unanswered
        if (source, kind) in resting or what in share.refused or (what in share.later and not again):
            continue
        if (source, day.isoformat()) in share.gone or (source, kind, day) in done:
            continue
        share.share()
        if again:
            share.ask_again(what)
        attempt(source, kind, day)

    for day in sorted(todo):
        whole = True
        for source, kind in todo[day]:
            if (source, day.isoformat()) in share.gone or (source, kind, day) in done:
                continue
            share.share()
            if (source, kind, day.isoformat()) in share.later:
                whole = False
                continue
            if (source, kind) in resting or (source, kind, day.isoformat()) in share.refused:
                continue
            whole = attempt(source, kind, day) and whole
        if whole:
            _update(job, days_done=F("days_done") + 1)
    resting = _resting(found)
    left = {(s, k) for s, k, _ in share.later if (s, k) not in resting and (s, "") not in resting}
    days_left = job.payload.get("days_later")
    if not left and not days_left:
        return
    waits = job.payload.get("waits", 0)
    if waits < WAITS_MAX:
        # Everything else is in, so now there is nothing to hold up by waiting.
        job.payload["waits"] = waits + 1
        raise _Later
    # Waiting on would keep the days since from being asked for. The next import tries again.
    for source, kind in sorted(left):
        _gap(job, Source(source), kind, SearchGap.Why.NO_ANSWER)
    if days_left:
        # Web search is what the app shows, so an import without all of it hasn't finished.
        raise jobs.JobFailed(UNREACHABLE)


def _empty(share: _Run, listed: dict[Source, dict[date, console.Row]]) -> set[tuple[str, date]]:
    """The days Google lists with no clicks and no impressions, so that no split of them can have any
    (docs/decisions/0117). Only where nothing could be lost by taking its word:

    - not while the day is new, as Google now and then still adds to one;
    - not at the edge of what it keeps, where it answers with part of a day before letting go of it;
    - not when the total stored earlier says otherwise, as it can answer with nothing for a moment."""
    totals = PropertyTotal.objects.in_workspace(share.job.workspace_id).filter(property=share.found)
    stored = set(totals.filter(clicks=0, impressions=0).values_list("source", "day"))
    first = first_day(share.today, MONTHS_MAX) + EDGE
    last = share.today - timedelta(days=SETTLED)
    return {
        (source, day)
        for source, days in listed.items()
        for day, row in days.items()
        if not row.clicks and not row.impressions and first < day <= last and (source, day) in stored
    }


def _connection(found: Property) -> connections.Connection:
    """When the connection the property is read through now was made."""
    return _check_connected(Property.objects.in_workspace(found.workspace_id).get(id=found.id))


def _resting(found: Property) -> set[tuple[str, str]]:
    """The kinds left alone for now, and the sources, as a kind of nothing."""
    rows = SearchGap.objects.in_workspace(found.workspace_id).filter(property=found, until__gt=timezone.now())
    row = _connection(found)
    rows = rows.filter(asked__gte=row.connected, grant=connections.revision(row))
    return set(rows.values_list("source", "kind"))


def _read_part(share: _Run, source: Source, kind: Kind, day: date) -> tuple[list[console.Row], bool]:
    read = _read_rows(share, source, kind, day)
    try:
        dropped = share.dropped(day, kinds.SOURCES[source].feed)
    except google.Unreachable:
        raise _Unsure from None
    if dropped:
        raise _Dropped
    return read


def _read_rows(share: _Run, source: Source, kind: Kind, day: date) -> tuple[list[console.Row], bool]:
    feed = kinds.SOURCES[source].feed
    names = kinds.split(source, kind)
    if kind in kinds.HOURS:
        return _hours(*share.read(day, names, feed))
    if not kinds.by_appearance(kind):
        return share.read(day, names, feed)
    # Google won't split by appearance and anything else at once: which there are, then the rest
    # of each.
    if share.shown is None or share.shown[0] != (source, day):
        share.shown = (source, day), share.read(day, ["searchAppearance"], feed)
    shown, capped = share.shown[1]
    if kind == Kind.APPEARANCE_TOTAL:
        return shown, capped
    rows: list[console.Row] = []
    for appearance in sorted(row.keys[0] for row in shown):
        found, cut = share.read(day, names[:-1], feed, appearance)
        rows += [console.Row((*r.keys, appearance), r.clicks, r.impressions, r.position) for r in found]
        capped = capped or cut
    return rows, capped


def _hours(rows: list[console.Row], capped: bool) -> tuple[list[console.Row], bool]:
    """The same, once each hour is known to be one. An hour without its offset could be any."""
    try:
        if all(datetime.fromisoformat(r.keys[-1]).tzinfo for r in rows):
            return rows, capped
    except ValueError:
        pass
    raise google.Unreachable


def _try(share: _Run, source: Source, kind: str, ask, day: date | None = None):
    """What Google gives, or None when it won't: then the next day of the kind is tried, until it
    has failed too many times in a row and is left alone for a while. Google having trouble
    with everything still pauses the import."""
    # A connection's own trouble is never put down to the kind.
    share.source.check()
    when = timezone.now()
    try:
        return ask()
    except _Dropped:
        share.let_go(source, day)
    except _Unsure:
        # No fault of the kind's, so its later days are still read.
        share.days()
        share.without(source, kind, day, refused=False)
    except console.BadRequest:
        _gap(share.job, source, kind, SearchGap.Why.REFUSED, when)
        share.without(source, kind, day, refused=True)
    except console.NoAccess:
        # The whole property, or only this? It could be read when this job began.
        share.days()
        _gap(share.job, source, kind, SearchGap.Why.REFUSED, when)
        share.without(source, kind, day, refused=True)
    except google.Unreachable:
        # Everything, or only this?
        share.days()
        _gap(share.job, source, kind, SearchGap.Why.NO_ANSWER, when)
        share.without(source, kind, day, refused=False)
    return None


def _gap(job: Job, source: Source, kind: str, why: str, asked: datetime | None = None) -> None:
    """Note that Google gave nothing for this kind, and leave it alone if that keeps happening."""
    with _holding(job) as found:
        own = {"workspace_id": job.workspace_id, "property_id": found.id}
        gap = SearchGap.objects.in_workspace(job.workspace_id).filter(
            property=found, source=source, kind=kind
        ).first() or SearchGap(**own, source=source, kind=kind, times=0)
        if gap.until is not None and gap.until <= timezone.now():
            # Its rest is over, so it has as many tries as at first.
            gap.times, gap.until = 0, None
        # The one that was asked, though another may have taken its place by now.
        grant = job.payload["grant"]
        said = gap.why
        if gap.asked < _connection(found).connected or gap.grant != grant:
            gap.times, gap.until, said = 0, None, ""
        given = SearchPart.objects.in_workspace(job.workspace_id).filter(property=found, source=source)
        given = given.filter(kind=kind) if kind else given
        # No answer this time doesn't take back that Google refuses what it never gave.
        gap.why = said if kind and said == SearchGap.Why.REFUSED and not given.exists() else why
        gap.times, gap.asked = gap.times + 1, asked or timezone.now()
        gap.grant = grant
        if gap.times >= GAP_TIMES or (not kind and why == SearchGap.Why.REFUSED):
            # A month is longer than Google keeps hours, so those are never left for one.
            brief = why == SearchGap.Why.NO_ANSWER or kind in kinds.HOURS or given.exists()
            gap.until = timezone.now() + (GAP_SHORT if brief else GAP_LONG)
        gap.save()


def _write_totals(job: Job, source: Source, days: dict[date, console.Row]) -> bool:
    """The property's own total for each day, which came with the list of days: kept at once, so
    it is there whatever Google says about the rest. Whether any was new."""
    with _holding(job) as found:
        _delete(SearchGap, job.workspace_id, property_id=found.id, source=source, kind="")
        own = {"workspace_id": job.workspace_id, "property_id": found.id, "source": source}
        parts = SearchPart.objects.in_workspace(job.workspace_id).filter(
            property=found, source=source, kind=Kind.TOTAL
        )
        held = set(parts.values_list("day", flat=True))
        fresh = [(day, row) for day, row in days.items() if day not in held]
        PropertyTotal.objects.bulk_create(
            PropertyTotal(
                **own, day=day, clicks=row.clicks, impressions=row.impressions, position=row.position
            )
            for day, row in fresh
        )
        now = timezone.now()
        SearchPart.objects.bulk_create(
            SearchPart(**own, kind=Kind.TOTAL, day=day, imported=now, capped=False) for day, _row in fresh
        )
        provisional.became_final(job.workspace_id, found.id, source, [d for d, _row in fresh])
        return bool(fresh)


def _write_part(
    job: Job,
    source: Source,
    kind: Kind,
    day: date,
    rows: list[console.Row],
    *,
    capped: bool,
    asked: bool = True,
) -> None:
    """One kind of a source's figures for a day, whole. Not `asked` when Google didn't have to be."""
    model, _split = kinds.TABLES[kind]
    names = kinds.split(source, kind)
    with _holding(job) as found:
        own = {"workspace_id": job.workspace_id, "property_id": found.id}
        figures = {**own, "day": day, "source": source}
        short = False
        whole = kind in (Kind.PAGE_TOTAL, Kind.HOUR)
        # Pages by hour leave rare searches out, so only none at all, on a day with many, says something.
        none = kind == Kind.HOUR_PAGE and not rows
        if (whole or none) and not capped:
            totals = PropertyTotal.objects.in_workspace(job.workspace_id)
            total = totals.filter(property=found, source=source, day=day).first()
            if whole or (total and total.impressions >= NONE_LEAST):
                short = _falls_short(found, source, day, rows, total)
        columns = [_column(name, [r.keys[n] for r in rows], own) for n, name in enumerate(names)]
        model.objects.bulk_create(
            (
                model(
                    **figures,
                    **{field: values[n] for field, values in columns},
                    clicks=row.clicks,
                    impressions=row.impressions,
                    position=row.position,
                )
                for n, row in enumerate(rows)
            ),
            batch_size=BATCH,
        )
        SearchPart.objects.create(
            **own, source=source, kind=kind, day=day, imported=timezone.now(), capped=capped, short=short
        )
        if not asked:
            # Google said nothing, so what it refused or didn't answer before still counts.
            return
        # Not in a row any more. What an earlier day was refused for is still why it is missing.
        gaps = SearchGap.objects.in_workspace(job.workspace_id).filter(property=found)
        gaps.filter(source=source, kind=kind).update(times=0, until=None)
        _mine(job).update(pauses=0, misses=0)


def _column(name: str, said: list[str], own: dict) -> tuple[str, list]:
    """What Google said for one dimension, as the field that keeps it and its values."""
    if name == "page":
        said = [_clean(s) for s in said]
        ids = _numbers(SearchAddress, own["property_id"], own["workspace_id"], set(said), _address)
        return "address_id", [ids[s] for s in said]
    if name == "query":
        said = [_clean(s) for s in said]
        ids = _numbers(
            SearchQuery, own["property_id"], own["workspace_id"], set(said), lambda q: {"query": q}
        )
        return "query_id", [ids[s] for s in said]
    if name == "country":
        return name, [s[:3].lower() for s in said]
    if name == "device":
        return name, [s[:8].lower() for s in said]
    if name == "brandedClassification":
        return "brand", [_clean(s)[:20].lower() for s in said]
    if name == "hour":
        return name, [datetime.fromisoformat(s) for s in said]
    return name, [_clean(s)[:100] for s in said]


def _again(job: Job, when: datetime, **fields) -> None:
    """End this job and queue one that continues. A new job, so the attempts a crash uses up
    are counted afresh."""
    with jobs.leased(job):
        if not _mine(job).update(**fields):
            raise _Stopped
        following = jobs.enqueue(job.workspace, IMPORT_JOB, job.payload)
        # Set apart: the field fills itself in when a row is made.
        Job.objects.in_workspace(job.workspace_id).filter(id=following.id).update(run_after=when)
        jobs.finish(job)


def _pause(job: Job, *, missed: bool = False) -> None:
    """Continue later: when Google's quota is used up, however often, or when Google gave no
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


def _clean(text: str) -> str:
    # Postgres can't hold these two; everything else is kept as Google gave it.
    return text.replace("\x00", "").encode("utf-8", "replace").decode()


def _numbers(model, property_id, workspace_id, texts: set[str], make) -> dict[str, int]:
    """The row number of each text, adding the ones not seen before."""
    by_digest = {digest_of(t): t for t in texts}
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


@contextmanager
def _holding(job: Job) -> Iterator[Property]:
    """The job and its property held for a write, while the import may still go on."""
    with jobs.leased(job):
        found = _mine(job).select_for_update(no_key=True).first()
        if found is None:
            raise _Stopped
        # Once the property is held: they may have been demoted while this waited for it.
        _check_person(job)
        if (
            connections.revision(_check_connected(found, job.payload.get("tried", [])))
            != job.payload["grant"]
        ):
            raise _Reconnected
        yield found


def _write_day(
    job: Job, day: date, pages: list[console.Row], queries: list[console.Row], *, capped: bool, short: bool
) -> None:
    with _holding(job) as found:
        workspace_id = job.workspace_id
        held = SearchDay.objects.in_workspace(workspace_id).filter(property=found, day=day)
        if held.exists() and _less(PageDay, found, day, pages):
            # What is held stays as it was, and the next import asks again.
            held.update(short=Least(F("short") + 1, SHORT_TRIES))
            _mine(job).update(days_done=found.days_done + 1, pauses=0, misses=0)
            job.payload["days_kept"] = [*job.payload.get("days_kept", []), day.isoformat()]
            return
        # Tries at a day of the old kind say nothing of one of this kind.
        tried = held.filter(by_page=True).values_list("short", flat=True).first() or 0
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
                "clicks": row.clicks,
                "impressions": row.impressions,
                "position": row.position,
            }

        # Judged apart: fewer searches are no reason to go without the pages' whole figures.
        fewer = _less(QueryDay, found, day, queries)
        # What there is of a day read again.
        for model in (PageDay, SearchDay):
            _delete(model, workspace_id, property_id=found.id, day=day)
        PageDay.objects.bulk_create([PageDay(**figures(r), country="") for r in pages], batch_size=BATCH)
        if not fewer:
            _delete(QueryDay, workspace_id, property_id=found.id, day=day)
            QueryDay.objects.bulk_create(
                [
                    QueryDay(
                        **figures(r), query_id=query_ids[_clean(r.keys[1])], country=r.keys[2][:3].lower()
                    )
                    for r in queries
                ],
                batch_size=BATCH,
            )
        SearchDay.objects.create(
            **own,
            day=day,
            imported=timezone.now(),
            capped=capped,
            by_page=True,
            short=tried + 1 if short else 0,
        )
        _mine(job).update(days_done=found.days_done + 1, pauses=0, misses=0)


def failed(job: Job) -> None:
    error = (job.result or {}).get("error") or FAILED
    mine = _mine(job)
    found = mine.first()
    if found is not None and mine.update(
        status=Status.FAILED, run=None, error=error[:500], waiting_until=None
    ):
        # Whatever keeps figures from coming in can be a check's to say.
        alerts.queue(job.workspace, users_of(job.workspace_id, [found.id]), SOURCE, brought=False)
        # The days finished before it failed are kept, so they count.
        if _by_itself(job) and not _brought(job, found):
            return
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
    """Delete a property someone asked to have deleted, a day at a time so no transaction runs for
    minutes. Nothing else is a reason to: not that no site uses it, nor that it can't be read."""
    workspace_id, property_id = job.workspace_id, job.payload.get("property_id")
    while True:
        with jobs.leased(job):
            row = (
                Property.objects.in_workspace(workspace_id).select_for_update().filter(id=property_id).first()
            )
            used = SiteProperty.objects.in_workspace(workspace_id).filter(property_id=property_id)
            if row is None or row.deleting is None or used.exists():
                jobs.finish(job)
                return
            if row.run is not None:
                Property.objects.in_workspace(workspace_id).filter(id=row.id).update(
                    run=None, status=Status.STOPPED
                )
            provisional.clear(workspace_id, row.id)
            # A day can hold other figures and none of web search, and the reverse.
            held = [
                model.objects.in_workspace(workspace_id)
                .filter(property=row)
                .order_by("day")
                .values_list("day", flat=True)
                .first()
                for model in (SearchDay, SearchPart)
            ]
            day = min((d for d in held if d is not None), default=None)
            if day is not None:
                for model in (QueryDay, PageDay, *SOURCE_FIGURES, SearchDay, SearchPart):
                    _delete(model, workspace_id, property_id=row.id, day=day)
            elif not any(_delete_some(m, workspace_id, row.id) for m in (SearchQuery, SearchAddress)):
                _delete(SearchGap, workspace_id, property_id=row.id)
                schedules.drop(workspace_id, CHECK_JOB, row.id)
                # Counted from what is now gone, for a site that no longer uses it.
                _delete(CountedDay, workspace_id, property_id=row.id)
                _delete(Property, workspace_id, id=row.id)
                jobs.finish(job)
                return
        jobs.heartbeat(job)
