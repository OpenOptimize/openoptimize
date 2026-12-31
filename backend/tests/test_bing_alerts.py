"""What alerts say about Bing (docs/decisions/0184). Bing's answers are made up."""

from datetime import UTC, datetime, timedelta

import pytest
from django.db import transaction

from accounts.models import Workspace, hold_workspace
from alerts import runs
from alerts.models import Alert
from bing import checks
from bing.models import Answer, BingSite
from briefs import jobs

from .test_bing import connected, fake, send, stamp, work  # noqa: F401 - `fake` is a fixture

pytestmark = pytest.mark.django_db


def look() -> None:
    work()
    while jobs.run_next((runs.JOB_KIND,)):
        pass


def days(clicks_then: int, clicks_now: int) -> list[dict]:
    today = datetime.now(checks.ZONE).date()
    ago = [today - timedelta(days=n) for n in range(1, 29)]
    return [
        {"Date": stamp(d), "Clicks": clicks_now if n < 14 else clicks_then, "Impressions": 100}
        for n, d in enumerate(ago)
    ]


def fell() -> list[Alert]:
    return list(Alert.objects.filter(check_name="bing.clicks-fell"))


def test_clicks_that_fell_open_an_alert(owner, fake):  # noqa: F811
    fake.answers["GetRankAndTrafficStats"] = days(10, 2)
    connected(owner)
    look()
    assert [a.title for a in fell()] == ["Clicks from Bing fell"]


def test_a_missing_day_says_nothing(owner, fake):  # noqa: F811
    fake.answers["GetRankAndTrafficStats"] = days(10, 2)[:-3]
    connected(owner)
    look()
    assert fell() == []


def test_figures_that_stopped_are_said(owner, fake):  # noqa: F811
    site = connected(owner)
    look()
    BingSite.objects.update(status="failed", error="Bing no longer accepts this key.")
    with transaction.atomic():
        workspace = Workspace.objects.get()
        hold_workspace(workspace.id)
        runs.queue(workspace, [site], "bing", brought=False)
    look()
    stopped = Alert.objects.get(check_name="bing.import-stopped")
    assert stopped.over is None


def test_the_day_still_running_at_bing_is_not_counted(owner, fake):  # noqa: F811
    fake.answers["GetRankAndTrafficStats"] = days(10, 2)
    site = connected(owner)
    look()
    yesterday = datetime.now(checks.ZONE).date() - timedelta(days=1)
    # Early the next morning in UTC is still that day at Bing.
    Answer.objects.filter(method="GetRankAndTrafficStats").update(
        asked=datetime(yesterday.year, yesterday.month, yesterday.day, 3, tzinfo=UTC) + timedelta(days=1)
    )
    workspace = Workspace.objects.get()
    assert checks.newest(workspace, site) == yesterday - timedelta(days=1)


def test_turning_imports_off_takes_back_that_figures_stopped(owner, fake):  # noqa: F811
    site = connected(owner)
    look()
    BingSite.objects.update(imported_at=datetime.now(UTC) - timedelta(days=60))
    workspace = Workspace.objects.get()
    with transaction.atomic():
        hold_workspace(workspace.id)
        runs.queue(workspace, [site], "bing", brought=False)
    look()
    assert Alert.objects.get(check_name="bing.import-stopped").over is None
    assert send(owner, "post", f"/api/sites/{site}/bing/automatic", {"on": False}).status_code == 200
    look()
    assert Alert.objects.get(check_name="bing.import-stopped").over is not None
    # Back on, the import still to come isn't called late.
    assert send(owner, "post", f"/api/sites/{site}/bing/automatic", {"on": True}).status_code == 200
    look()
    assert Alert.objects.get(check_name="bing.import-stopped").over is not None
