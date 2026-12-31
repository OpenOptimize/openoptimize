"""Running a site's checks, and keeping its alerts as they say. See docs/decisions/0210.

A run is a job, queued when a source has been looked at. Each check reads outside any transaction,
then its alerts are written in one, and only if nobody changed its settings meanwhile.

Locks: the workspace, the job, the site, the check's row, then its alerts in id order.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from django.db.models import Q, QuerySet
from django.utils import timezone
from pydantic import ValidationError

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job
from sites.models import Site

from . import news, registry
from .models import Alert, SiteCheck
from .registry import Check, Found, subject_of

log = logging.getLogger(__name__)

JOB_KIND = "check_alerts"
# A problem that comes back this soon after it was over is the same one, not a new one.
SAME = timedelta(days=7)
# How long someone's own Resolve is taken at its word while the check still finds the problem. What
# they did about it can take weeks to show.
TRUSTED = timedelta(days=28)
ITEMS_KEPT = 200
POINTS_KEPT = 500
MEMBERS_KEPT = 5000

BROKE = "This check stopped with an error. It is tried again when new data comes in."
SOME_UNSURE = "It can't say anything about some of them yet, as figures are missing."
BAD_LIMITS = "The limits saved for this check can't be used. Set them again."


def queue(
    workspace: Workspace,
    site_ids: Iterable[UUID],
    source: str,
    *,
    brought: bool = True,
    anew: bool = False,
) -> None:
    """Have the source's checks run for these sites. Call it in the transaction that finishes bringing the
    source up to date, which holds the workspace. With nothing new it costs next to nothing.

    When that failed, or is stuck half way, say so with `brought=False`: only the checks of the source
    itself run then, as the newest day may not be whole. With `anew` they answer for a day they already
    have, as when it has figures it had none of before."""
    for site_id in site_ids:
        payload = {"site_id": str(site_id), "source": source, "brought": brought, "anew": anew}
        jobs.enqueue(workspace, JOB_KIND, payload)


def again(workspace: Workspace, site_id: UUID, sources: Iterable[str] | None = None) -> None:
    """Have the checks answer anew, as what the site covers or takes from the source changed. Call it in
    that transaction, which holds the site, after everything else is locked. Whatever a run under
    way finds is thrown away."""
    names = set(registry.SOURCES if sources is None else sources)
    _clear(workspace, site_id, names)
    for name in sorted(names):
        queue(workspace, [site_id], name)


def anew(workspace: Workspace, site_id: UUID, name: str) -> None:
    """Have one check answer again from the data already here, as what it goes by changed. Call it in that
    transaction, which holds the site."""
    _clear_checks(workspace, site_id, [name])
    queue(workspace, [site_id], registry.CHECKS[name].source)


def _clear(workspace: Workspace, site_id: UUID, sources: Collection[str]) -> None:
    """No day is answered for any more. The caller holds the site."""
    _clear_checks(workspace, site_id, [c.name for c in registry.CHECKS.values() if c.source in sources])


def _clear_checks(workspace: Workspace, site_id: UUID, checks: list[str]) -> None:
    SiteCheck.objects.bulk_create(
        [SiteCheck(workspace=workspace, site_id=site_id, check_name=name) for name in checks],
        ignore_conflicts=True,
    )
    rows = SiteCheck.objects.in_workspace(workspace).filter(site_id=site_id, check_name__in=checks)
    held = list(rows.select_for_update().order_by("id").values_list("id", flat=True))
    rows.filter(id__in=held).update(day=None, unsure="", ran=timezone.now())


def run(job: Job) -> None:
    source = registry.SOURCES.get(job.payload.get("source", ""))
    workspace = Workspace.objects.select_related("organisation").filter(id=job.workspace_id).first()
    if source is None or workspace is None:
        return
    site = Site.objects.in_workspace(workspace).filter(id=job.payload.get("site_id")).first()
    if site is None:
        return
    if job.payload.get("anew"):
        with jobs.leased(job):
            if not hold_site(workspace.id, site.id):
                return
            _clear(workspace, site.id, [source.name])
    started = timezone.now()
    day: date | None = None
    waiting = ""
    try:
        day = source.newest(workspace, site.id)
    except registry.CannotSay as e:
        waiting = str(e)[:300]
    except Exception as e:
        log.error("Newest day of %s failed for site %s: %s", source.name, site.id, type(e).__name__)
        waiting = BROKE
    for check in list(registry.CHECKS.values()):
        if check.source != source.name or not (check.every_look or job.payload.get("brought", True)):
            continue
        jobs.heartbeat(job)
        try:
            _run(job, workspace, site, check, day, waiting, started)
        except jobs.LeaseLost:
            raise
        except Exception as e:
            # The type only: what can't be stored is named in its message.
            log.error("Alerts of %s not kept for site %s: %s", check.name, site.id, type(e).__name__)
            _broke(job, site, check)


# --- one check ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Answer:
    # What to store for each subject, and the day it began.
    found: dict[str, tuple[dict, date | None]]
    # Those nothing can be said about today.
    unsure: set[str]
    day: date | None


def is_on(check: Check, row: SiteCheck | None) -> bool:
    return check.on if row is None or row.on is None else row.on


def live(workspace: Workspace, site_id: UUID, name: str) -> QuerySet[Alert]:
    """The check's alerts that aren't over, whatever people have done with them."""
    return Alert.objects.in_workspace(workspace).filter(site_id=site_id, check_name=name, over=None)


def _run(
    job: Job,
    workspace: Workspace,
    site: Site,
    check: Check,
    day: date | None,
    waiting: str,
    started: datetime,
) -> None:
    row = SiteCheck.objects.in_workspace(workspace).filter(site=site, check_name=check.name).first()
    if row is not None and row.day is None and row.ran is not None and row.ran > started:
        # Cleared since the day was read, which queued another run.
        return
    seen = _state(row)
    answer: _Answer | None = None
    unsure = ""
    stopped = False
    if not is_on(check, row) or (day is None and not waiting and not check.every_look):
        # Turned off, or its source is gone, so nothing would ever say its alerts are over.
        if not live(workspace, site.id, check.name).exists():
            return
        answer, stopped = _Answer({}, set(), None), True
    elif waiting and not check.every_look:
        unsure = waiting
    elif (
        not check.every_look
        and row is not None
        and row.day is not None
        and day is not None
        and day <= row.day
    ):
        # Never for an older day either: a property that was far behind can bring one.
        return
    else:
        answer, unsure = _ask(job, workspace, site, check, row, day)
    with jobs.leased(job):
        own = _held_row(site, check)
        if own is None or _state(own) != seen:
            # The site is gone. Or someone changed it while it ran, which queued another run, or
            # another run was quicker.
            return
        own.ran, own.unsure = timezone.now(), unsure
        if answer is not None:
            # With one it can't say anything about, the day isn't done and is asked about again.
            own.day = own.day if answer.unsure else answer.day
            own.unsure = SOME_UNSURE if answer.unsure else ""
            _write(workspace, site, check, answer, told=not stopped)
        own.save()


def _held_row(site: Site, check: Check) -> SiteCheck | None:
    """The check's row for the site, held or new. None when the site is gone."""
    if not hold_site(site.workspace_id, site.id):
        return None
    rows = SiteCheck.objects.in_workspace(site.workspace_id).filter(site=site, check_name=check.name)
    return rows.select_for_update().first() or SiteCheck(
        workspace_id=site.workspace_id, site=site, check_name=check.name
    )


def _broke(job: Job, site: Site, check: Check) -> None:
    with jobs.leased(job):
        if (own := _held_row(site, check)) is not None:
            own.ran, own.unsure = timezone.now(), BROKE
            own.save()


def _state(row: SiteCheck | None) -> tuple:
    return (None, {}, None, None) if row is None else (row.on, row.limits, row.day, row.ran)


def _ask(
    job: Job, workspace: Workspace, site: Site, check: Check, row: SiteCheck | None, day: date | None
) -> tuple[_Answer | None, str]:
    """What the check finds, or None with why it can't say. One that breaks never stops the others."""
    try:
        limits = check.settings(**(row.limits if row else {}))
    except ValidationError:
        return None, BAD_LIMITS
    here = Alert.objects.in_workspace(workspace).filter(site=site, check_name=check.name)
    going = {a.subject: _going(a, day) for a in here.filter(over=None)}
    # By the last to end, of several for one subject.
    recent = here.filter(over__gt=timezone.now() - SAME).order_by("over")
    ended = {a.subject: _going(a, day) for a in recent if a.subject not in going}
    look = registry.Look(workspace, site, day, limits, going, ended, alive=lambda: jobs.heartbeat(job))
    try:
        found = check.run(look)
        by_subject = {subject_of(f.subject): (_content(f), f.began or day) for f in found}
        if len(by_subject) != len(found):
            raise ValueError("two alerts with one subject")
        return _Answer(by_subject, {subject_of(s) for s in look.unsure}, day), ""
    except registry.CannotSay as e:
        return None, str(e)[:300]
    except jobs.LeaseLost:
        raise
    except Exception as e:
        # The type only: its message can hold a site's figures or searches.
        log.error("Alert check %s failed for site %s: %s", check.name, site.id, type(e).__name__)
        return None, BROKE


def _going(alert: Alert, day: date | None) -> registry.Going:
    left = _still_left(alert.left, day)
    status = Alert.Status(alert.status)
    return registry.Going(status, alert.began, alert.since, alert.members, left, alert.items)


def _still_left(left: dict[str, str], day: date | None) -> dict[str, str]:
    return {k: on for k, on in left.items() if day is None or day - date.fromisoformat(on) <= SAME}


def hold_site(workspace_id: UUID, site_id: UUID) -> bool:
    """Runs and changes for one site take turns: a check's own row may not exist yet. Pages and briefs
    can still be pointed at the site meanwhile."""
    sites = Site.objects.in_workspace(workspace_id).select_for_update(no_key=True)
    return sites.filter(id=site_id).values_list("id", flat=True).first() is not None


# --- keeping its alerts ------------------------------------------------------------------


def _plain(value: object) -> str:
    if isinstance(value, date | UUID):
        return str(value)
    raise TypeError(f"{type(value).__name__} can't be kept in an alert")


def _content(found: Found) -> dict:
    """The alert's own fields. Fails on a figure that isn't a number, before anything is written."""
    lists = {
        "figures": found.figures,
        "items": found.items[:ITEMS_KEPT],
        "points": found.series[-POINTS_KEPT:],
    }
    text = json.dumps({k: [asdict(x) for x in v] for k, v in lists.items()}, default=_plain, allow_nan=False)
    kept = json.loads(text)
    return {
        "figures": kept["figures"],
        "items": kept["items"],
        "series": {"name": found.series_name, "unit": found.series_unit, "points": kept["points"]},
        "severity": registry.Severity(found.severity),
        "title": found.title[:300],
        "what": found.what,
        "items_total": len(found.items),
        "members": found.members[:MEMBERS_KEPT],
        "notes": [str(note) for note in found.notes],
    }


def _write(workspace: Workspace, site: Site, check: Check, answer: _Answer, told: bool) -> None:
    """`told` is False when its alerts end only because nothing looks any more, which isn't news."""
    now = timezone.now()
    here = Alert.objects.in_workspace(workspace).filter(site=site, check_name=check.name)
    recent = here.filter(Q(over=None) | Q(over__gt=now - SAME))
    held = list(recent.select_for_update().order_by("id"))
    # Of several for one subject the last is kept: the live one, or else the one over most recently.
    was = {a.id: news.shown(a) for a in held}
    kept = list(held)
    by_subject = {a.subject: a for a in sorted(held, key=lambda a: (a.over is None, a.over or now))}
    for subject, (content, began) in answer.found.items():
        alert = by_subject.get(subject)
        if alert is None:
            alert = Alert(workspace=workspace, site=site, check_name=check.name, subject=subject, changed=now)
            kept.append(alert)
        else:
            _still(alert, now)
        if answer.day is not None:
            here = set(content["members"])
            gone = {k: str(answer.day) for k in alert.members if k not in here}
            before = {k: on for k, on in _still_left(alert.left, answer.day).items() if k not in here}
            alert.left = before | gone
        for name, value in content.items():
            setattr(alert, name, value)
        alert.began, alert.since = alert.began or began, alert.since or answer.day
        alert.day, alert.updated = answer.day, now
        alert.save()
    for alert in held:
        if alert.over is None and alert.subject not in answer.found and alert.subject not in answer.unsure:
            if alert.status == Alert.Status.SNOOZED and alert.snoozed_until and alert.snoozed_until <= now:
                # Its snooze had ended, so people saw it as open.
                was[alert.id] = alert.severity
            end(alert, now)
            alert.save()
    if told:
        news.note(workspace, site.id, [(a, was.get(a.id)) for a in kept])


def _still(alert: Alert, now: datetime) -> None:
    """What finding the problem again does to its status."""
    S = Alert.Status
    if alert.over is not None:
        alert.over = None
        alert.returned += 1
        if alert.status == S.RESOLVED:
            become(alert, S.OPEN, now)
    if alert.status == S.SNOOZED and (alert.snoozed_until is None or alert.snoozed_until <= now):
        become(alert, S.OPEN, now)
    # Someone said they dealt with it, a good while ago, and it is still there.
    if alert.status == S.RESOLVED and alert.changed <= now - TRUSTED:
        become(alert, S.OPEN, now)


def end(alert: Alert, now: datetime) -> None:
    """The problem is over. One dismissed stays so, and so stays quiet if it soon comes back."""
    alert.over = now
    if alert.status in (Alert.Status.OPEN, Alert.Status.SNOOZED):
        become(alert, Alert.Status.RESOLVED, now)


def become(alert: Alert, status: str, now: datetime, by=None, until: datetime | None = None) -> None:
    alert.status, alert.changed, alert.changed_by, alert.snoozed_until = status, now, by, until
