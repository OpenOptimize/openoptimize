"""What is news for each place alerts go. `tell` sends it. See docs/decisions/0214."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.db.models import Q
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job

from .models import Alert, Destination, Untold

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
        news = {}
        for alert, before in moved:
            now = shown(alert)
            if now in to.levels and before not in to.levels:
                news[alert.id] = Untold.News.NEW
            elif before in to.levels and alert.over is not None:
                news[alert.id] = Untold.News.OVER
        if news and _keep(workspace, to, news) and to.when == Destination.When.NOW:
            queue(workspace, to.id, timezone.now() + TOGETHER)


def _keep(workspace: Workspace, to: Destination, news: dict[UUID, str]) -> bool:
    waiting = Untold.objects.in_workspace(workspace).filter(destination=to)
    held = waiting.filter(alert_id__in=news).select_for_update().order_by("id")
    # New and over before anyone heard, or over and back again: there is nothing to say.
    undone = {row.alert_id: row.id for row in held if row.news != news[row.alert_id]}
    same = {row.alert_id for row in held if row.news == news[row.alert_id]}
    Untold.objects.in_workspace(workspace).filter(id__in=list(undone.values())).delete()
    rows = [
        Untold(workspace=workspace, destination=to, alert_id=alert_id, news=what)
        for alert_id, what in news.items()
        if alert_id not in undone and alert_id not in same
    ]
    Untold.objects.bulk_create(rows)
    return bool(rows)


def queue(workspace: Workspace, destination_id: UUID, at: datetime) -> None:
    """Have it told by then, unless a job already will."""
    payload = {"destination": str(destination_id)}
    waiting = Job.objects.in_workspace(workspace).filter(
        kind=JOB_KIND, status=Job.Status.QUEUED, run_after__lte=at, payload__destination=str(destination_id)
    )
    if not waiting.exists():
        job = jobs.enqueue(workspace, JOB_KIND, payload)
        Job.objects.in_workspace(workspace).filter(id=job.id).update(run_after=at)
