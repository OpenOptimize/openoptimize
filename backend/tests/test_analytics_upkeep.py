"""Google Analytics figures kept up to date, and deleted only on purpose (docs/decisions/0142).
Google is the stand-in of `test_analytics_import`."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from accounts.models import Workspace
from analytics import importing, properties, upkeep
from analytics.models import (
    FIGURES,
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    AnalyticsSource,
    LandingDay,
    SiteAnalytics,
    TotalDay,
)
from briefs import jobs, schedules
from briefs.models import Job, Schedule

from .helpers import send
from .test_analytics_import import (  # noqa: F401 - `fake` and `site` are fixtures
    NUMBER,
    ago,
    connect,
    error,
    fake,
    path,
    site,
    the_property,
    use,
    visit,
)
from .test_google_connection import accounts, disconnect
from .test_site_pages import make_site

pytestmark = pytest.mark.django_db(transaction=True)

KINDS = (properties.IMPORT_JOB, properties.REMOVE_JOB, properties.CHECK_JOB)


def work() -> None:
    while jobs.run_next(KINDS):
        pass


def next_look() -> None:
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    Schedule.objects.update(due=timezone.now() - timedelta(minutes=1))
    schedules.tick()
    work()


def automatic(client, site: str, on: bool, status: int = 200) -> dict:  # noqa: F811
    body = {"property_id": str(the_property().id), "on": on}
    response = send(client, "post", path(site, "/automatic"), body)
    assert response.status_code == status, response.content
    return response.json()


def said(client) -> list[tuple[str, bool]]:
    found = client.get("/api/analytics/warnings")
    assert found.status_code == 200
    return [(w["message"], w["stops"]) for w in found.json()]


@pytest.fixture
def imported(owner, fake, site) -> str:  # noqa: F811
    fake.add(days={ago(n): [visit()] for n in (1, 2, 5, 11, 20)})
    use(owner, site, NUMBER)
    work()
    assert the_property().status == "done"
    fake.asked.clear()
    return site


# --- new days ----------------------------------------------------------------------------


def test_new_days_come_in_by_themselves(owner, fake, imported):  # noqa: F811
    [seen] = owner.get(path(imported)).json()["properties"]
    assert seen["automatic"] and seen["next_due"]
    fake.days[NUMBER][ago(1)] = [visit(sessions=8)]
    next_look()
    assert LandingDay.objects.get(day=ago(1)).sessions == 8
    assert the_property().by_itself
    # The newest each time, the rest of those that can still change only once a day.
    assert fake.kinds_asked(ago(2))
    assert not fake.kinds_asked(ago(5)) and not fake.kinds_asked(ago(20))
    AnalyticsPart.objects.update(asked=timezone.now() - timedelta(hours=21))
    fake.asked.clear()
    next_look()
    assert fake.kinds_asked(ago(5)) and fake.kinds_asked(ago(11))


def test_switched_off_nothing_comes_in_until_someone_asks(owner, fake, imported):  # noqa: F811
    assert automatic(owner, imported, False)["properties"][0]["next_due"] is None
    next_look()
    assert fake.asked == []
    # Asking for an import doesn't turn it back on.
    send(owner, "post", path(imported, "/import"), {})
    work()
    assert fake.asked and not owner.get(path(imported)).json()["properties"][0]["automatic"]
    assert automatic(owner, imported, True)["properties"][0]["automatic"]


def test_switching_off_ends_only_the_automatic_import(owner, imported):
    Schedule.objects.update(due=timezone.now() - timedelta(minutes=1))
    schedules.tick()
    assert jobs.run_next((properties.CHECK_JOB,))
    assert the_property().status == "queued"
    automatic(owner, imported, False)
    assert the_property().status == "stopped"
    send(owner, "post", path(imported, "/import"), {})
    automatic(owner, imported, True)
    automatic(owner, imported, False)
    assert the_property().status == "queued"


def test_one_no_site_uses_is_left_alone(owner, fake, imported):  # noqa: F811
    use(owner, imported)
    next_look()
    assert fake.asked == []
    use(owner, imported, NUMBER)
    next_look()
    assert fake.asked


def test_another_site_s_switch_is_not_changed_from_here(owner, imported):
    other = make_site(owner, home="https://other.example/", name="Other")["id"]
    automatic(owner, other, False, status=409)


# --- warnings ----------------------------------------------------------------------------


def test_nothing_wrong_says_nothing(owner, imported):
    assert said(owner) == []


def test_a_lost_account_is_said_and_puts_itself_right(owner, fake, imported):  # noqa: F811
    disconnect(owner, account=accounts(owner)[0])
    assert said(owner) == [(upkeep.NOT_CONNECTED, True)]
    next_look()
    assert said(owner) == [(upkeep.NOT_CONNECTED, True)]
    connect(owner, fake)
    next_look()
    assert said(owner) == []


def test_missing_keys_and_a_withdrawn_account_are_said(owner, fake, imported, settings):  # noqa: F811
    fake.live.clear()
    next_look()
    assert said(owner) == [(upkeep.RECONNECT, True)]
    settings.GOOGLE_CLIENT_ID = ""
    assert said(owner) == [(upkeep.NO_KEYS, True)]


def test_an_import_that_failed_says_why_until_one_finishes(owner, fake, imported):  # noqa: F811
    fake.on_report = lambda body: error(403, "PERMISSION_DENIED")
    next_look()
    assert said(owner) == [(importing.NO_ACCESS, True)]
    Schedule.objects.update(due=timezone.now() - timedelta(minutes=1))
    schedules.tick()
    jobs.run_next((properties.CHECK_JOB,))
    # Queued again, and nothing is put right by that.
    assert said(owner) == [(importing.NO_ACCESS, True)]
    fake.on_report = lambda body: None
    work()
    assert said(owner) == []


def test_days_without_a_finished_import_are_said(owner, imported):
    AnalyticsProperty.objects.update(imported_at=timezone.now() - timedelta(days=4))
    assert said(owner) == [(upkeep.STUCK.format(days=4), True)]
    # A long import is well while anything comes in.
    AnalyticsProperty.objects.update(status="importing")
    assert said(owner) == []
    AnalyticsPart.objects.update(imported=timezone.now() - timedelta(days=4))
    # One that has only just begun has had no time to bring anything.
    assert said(owner) == []
    job = Job.objects.get(kind=properties.IMPORT_JOB)
    Job.objects.update(payload={**job.payload, "began": (timezone.now() - timedelta(days=4)).isoformat()})
    AnalyticsProperty.objects.update(run=job.payload["run"])
    assert said(owner) == [(upkeep.STILL_GOING.format(days=4), True)]
    automatic(owner, imported, False)
    assert said(owner) == []


def test_revenue_nobody_connected_may_see_is_said_apart(owner, fake, site):  # noqa: F811
    fake.blind = set(fake.live)
    fake.add(days={ago(n): [visit(totalRevenue=n)] for n in (1, 6, 30)})
    use(owner, site, NUMBER)
    work()
    assert said(owner) == [(upkeep.HIDDEN, False)]
    # Another that can't read this property at all changes nothing.
    fake.barred = {connect(owner, fake, "3003", "lee@other.example")}
    assert said(owner) == [(upkeep.HIDDEN, False)]
    next_look()
    assert said(owner) == [(upkeep.HIDDEN, False)]
    connect(owner, fake, "2002", "kim@client.example")
    next_look()
    assert said(owner) == []
    assert set(TotalDay.objects.values_list("revenue", flat=True)) >= {1, 6, 30}


# --- history -----------------------------------------------------------------------------


def kept(client) -> list[dict]:
    return client.get("/api/analytics/kept").json()


def erase(client, row: dict, status: int = 200, **more) -> list[dict]:
    body = {k: row[k] for k in ("name", "days", "first", "last", "parts")} | more
    response = send(client, "post", f"/api/analytics/kept/{row['id']}/delete", body)
    assert response.status_code == status, response.content
    return response.json()


def test_history_is_deleted_only_by_name_and_only_as_shown(owner, fake, imported):  # noqa: F811
    assert kept(owner) == []
    seen = the_property().id
    use(owner, imported)
    [row] = kept(owner)
    assert (row["id"], row["name"], row["number"]) == (str(seen), f"Site {NUMBER}", NUMBER)
    assert owner.get(path(imported)).json()["kept"]
    erase(owner, row, 400, name="Site")
    erase(owner, row, 409, parts=row["parts"] - 1)
    work()
    assert LandingDay.objects.exists()
    [going] = erase(owner, row)
    assert going["deleting"]
    # Never chosen again halfway.
    use(owner, imported, NUMBER, status=409)
    work()
    assert kept(owner) == []
    for model in (*FIGURES, AnalyticsPart, AnalyticsPlace, AnalyticsSource, AnalyticsProperty, Schedule):
        assert not model.objects.exists(), model
    # And it can start afresh.
    use(owner, imported, NUMBER)
    work()
    assert LandingDay.objects.count() == 5


def test_one_a_site_uses_again_is_never_deleted(owner, imported):
    use(owner, imported)
    [row] = kept(owner)
    use(owner, imported, NUMBER)
    erase(owner, row, 409)
    work()
    assert SiteAnalytics.objects.count() == 1 and LandingDay.objects.exists()


def test_it_is_listed_until_all_of_it_is_gone(owner, imported, monkeypatch):
    use(owner, imported)
    [row] = kept(owner)
    erase(owner, row)
    listed = []
    delete_some = upkeep._delete_some
    monkeypatch.setattr(upkeep, "_delete_some", lambda *a: listed.append(kept(owner)) or delete_some(*a))
    work()
    assert listed and all(one[0]["deleting"] for one in listed)
    assert kept(owner) == [] and not AnalyticsProperty.objects.exists()


def test_a_removal_that_failed_is_tried_again(owner, imported, monkeypatch):
    use(owner, imported)
    [row] = kept(owner)
    erase(owner, row)
    with monkeypatch.context() as m:
        m.setattr(upkeep, "FIGURES", None)
        for _ in range(jobs.MAX_ATTEMPTS):
            Job.objects.filter(status="queued").update(run_after=timezone.now())
            jobs.run_next((properties.REMOVE_JOB,))
    assert AnalyticsProperty.objects.exists()
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    assert not AnalyticsProperty.objects.exists()


def test_another_workspace_s_history_is_out_of_reach(owner, imported):
    use(owner, imported)
    mine = Workspace.objects.get()
    other = Workspace.objects.create(name="Other", organisation=mine.organisation)
    assert properties.kept(other) == []
    me = get_user_model().objects.get()
    with pytest.raises(properties.Gone):
        properties.erase(other, me.pk, the_property().id, f"Site {NUMBER}", {})
    assert LandingDay.objects.exists()
