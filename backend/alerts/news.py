"""What is news for each place alerts go. `tell` sends it. See docs/decisions/0214."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.db.models import Q
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job

from .models import Alert, Destination, Told

JOB_KIND = "tell_alerts"
# How long "right away" waits, so what several checks and sites find together is one message.
TOGETHER = timedelta(minutes=2)


def shown(alert: Alert) -> str | None:
    """How serious it is, while it is open for people to see."""
    return alert.severity if alert.over is None and alert.status == Alert.Status.OPEN else None


# --- what is news ------------------------------------------------------------------------


def note(workspace: Workspace, site_id: UUID, moved: list[tuple[Alert, str | None]]) -> None:
    """Keep what each destination should hear of: the alerts that are new to it, and those it could see
    that are over. `moved` has each alert as it is now, with what `shown` said before. Call it in the
    transaction that wrote them."""
    moved = [(alert, before) for alert, before in moved if shown(alert) != before]
    if not moved:
        return
    here = Destination.objects.in_workspace(workspace).filter(Q(site=site_id) | Q(site=None), on=True)
    for to in here.select_for_update(no_key=True).order_by("id"):
        # Locked before it is read: a message to it may be settling what it has heard.
        known = Told.objects.in_workspace(workspace).filter(destination=to, alert__in=[a for a, _ in moved])
        held = {row.alert_id: row for row in known.select_for_update().order_by("id")}
        wrote = False
        for alert, before in moved:
            now, row = shown(alert), held.get(alert.id)
            if now in to.levels and before not in to.levels:
                wrote |= _keep(to, alert, row, Told.News.NEW)
            elif alert.over is not None and (
                before in to.levels or (before and row and (row.heard or row.sending))
            ):
                wrote |= _keep(to, alert, row, Told.News.OVER)
            elif alert.over is not None and row and not row.sending:
                # It was dealt with by hand before it ended, so its end is no news.
                Told.objects.in_workspace(workspace).filter(id=row.id).delete()
        if wrote and to.when == Destination.When.NOW:
            queue(workspace, to.id, timezone.now() + TOGETHER)


def _keep(to: Destination, alert: Alert, row: Told | None, what: str) -> bool:
    """Whether there is now something to say that there wasn't."""
    if row is None:
        Told.objects.create(workspace_id=to.workspace_id, destination=to, alert=alert, news=what)
        return True
    if row.news == what:
        return False
    if row.sending or not row.news or (what == Told.News.OVER and row.heard):
        # While a message is on its way, or may have arrived, this is what comes after it. `tell` sees
        # that it changed.
        row.news = what
    elif row.heard:
        # Over and back again before it was told.
        row.news = ""
    else:
        # New and over before anyone heard: there is nothing to say.
        Told.objects.in_workspace(to.workspace_id).filter(id=row.id).delete()
        return False
    row.save(update_fields=["news"])
    return bool(row.news)


def queue(workspace: Workspace, destination_id: UUID, at: datetime) -> None:
    """Have it told by then, unless a job already will."""
    payload = {"destination": str(destination_id)}
    waiting = Job.objects.in_workspace(workspace).filter(
        kind=JOB_KIND, status=Job.Status.QUEUED, run_after__lte=at, payload__destination=str(destination_id)
    )
    if not waiting.exists():
        job = jobs.enqueue(workspace, JOB_KIND, payload)
        Job.objects.in_workspace(workspace).filter(id=job.id).update(run_after=at)
