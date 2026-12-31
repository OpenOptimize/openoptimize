"""Importing Search Console's new days by itself: docs/decisions/0082. Every address, query and
number here is made up, and Google is the stand-in of `test_search_console`."""

import importlib
from datetime import date, timedelta

import pytest
from django.apps import apps
from django.test import Client
from django.utils import timezone

from accounts.models import Membership, Organisation, User, Workspace
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googledata import connections, console, importing, joining, kinds, properties, upkeep
from googledata.models import PageDay, Property, SearchDay, SearchGap, SearchPart, WorkspaceConnection

from .helpers import member_of, send
from .test_google_connection import connect
from .test_search_console import (  # noqa: F401 - `fake` is a fixture
    AU,
    D1,
    D2,
    D3,
    WWW,
    erase,
    error,
    fake,
    fetch,
    path,
    site_for,
    use,
)

pytestmark = pytest.mark.django_db(transaction=True)

ROW = (f"{WWW}guide", "a", "aus", 1, 2, 1.0)
KINDS = (properties.IMPORT_JOB, properties.REMOVE_JOB, properties.CHECK_JOB)


def work() -> None:
    while jobs.run_next(KINDS):
        pass


def next_look() -> None:
    """The moment every schedule comes due, as a worker sees it."""
    Schedule.objects.update(due=timezone.now() - timedelta(minutes=1))
    schedules.tick()
    work()


def look(client, site: str) -> dict:
    return client.get(path(site)).json()["properties"][0]


def warned(client) -> list[dict]:
    return client.get("/api/search-console/warnings").json()


def switch(client, site: str, on: bool, status: int = 200) -> None:
    body = {"property_id": str(Property.objects.get().id), "on": on}
    assert send(client, "post", path(site, "/automatic"), body).status_code == status


def someone(email: str, role: str, organisation: Organisation | None = None) -> Client:
    user = User.objects.create_user(email, "a long enough password")
    member_of(user, organisation or Organisation.objects.get(), role=role)
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    return client


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: [ROW]})
    site = site_for(owner)
    use(owner, site, WWW)
    return site


def test_nothing_comes_by_itself_until_a_first_import_is_started(owner, fake, site):  # noqa: F811
    assert not Schedule.objects.exists()
    row = look(owner, site)
    assert (row["automatic"], row["next_due"]) == (False, None)
    # How far back to go is asked with the first import.
    switch(owner, site, True, status=409)
    assert not Schedule.objects.exists()
    fetch(owner, site)
    row = look(owner, site)
    assert row["automatic"] and row["next_due"] and warned(owner) == []


def test_new_days_come_in_and_any_gap_is_filled(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    # A day that was missed, and a new one.
    fake.rows[WWW] = {D1: [ROW], D2: [ROW], D3: [ROW]}
    fake.asked.clear()
    next_look()
    assert set(SearchDay.objects.values_list("day", flat=True)) == {D1, D2, D3}
    assert not [b for _s, b in fake.asked if b["dimensions"] != ["date"] and b["startDate"] == str(D1)]
    row = look(owner, site)
    assert (row["status"], row["days"]) == ("done", 3)


def test_a_look_that_finds_nothing_new_asks_only_which_days_are_final(owner, fake, site):  # noqa: F811
    fake.more[WWW, "image", False] = {D1: [ROW]}
    fetch(owner, site)
    assert schedules.EVERY[properties.CHECK_JOB] == timedelta(hours=6)
    Job.objects.all().delete()
    fake.asked.clear()
    next_look()
    assert {tuple(b["dimensions"]) for _s, b in fake.asked} == {("date",)}
    asked = {(b["type"], b.get("scope")) for _s, b in fake.asked}
    assert len(asked) == len(fake.asked) == len(kinds.SOURCES)
    # Nobody's pages have changed, so none are gone through again.
    assert not Job.objects.filter(kind=properties.JOIN_JOB).exists()
    assert look(owner, site)["status"] == "done"


def test_kinds_of_search_that_become_final_at_different_times_each_come_in_then(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    fake.more[WWW, "image", False] = {D2: [ROW]}
    next_look()
    assert set(SearchPart.objects.filter(source="image").values_list("day", flat=True)) == {D2}
    assert not SearchDay.objects.filter(day=D2).exists()
    Job.objects.all().delete()
    fake.rows[WWW][D2] = [ROW]
    fake.asked.clear()
    next_look()
    assert SearchDay.objects.filter(day=D2).exists()
    assert Job.objects.filter(kind=properties.JOIN_JOB).exists()
    assert not [b for _s, b in fake.asked if b["type"] == "image" and b["dimensions"] != ["date"]]


def test_a_late_day_is_only_said_once_it_is_well_overdue(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    ws, prop = Workspace.objects.get(), Property.objects.get()
    last = properties.google_today() - timedelta(days=10)
    SearchDay.objects.all().delete()
    for n in range(20):
        SearchDay.objects.create(
            workspace=ws, property=prop, day=last - timedelta(days=n), imported=timezone.now()
        )
    Property.objects.update(final_until=last)
    assert warned(owner) == []
    SearchDay.objects.create(
        workspace=ws, property=prop, day=last - timedelta(days=20), imported=timezone.now()
    )
    Property.objects.update(final_until=last - timedelta(days=1))
    assert [w["message"] for w in warned(owner)] == [
        upkeep.BEHIND.format(day=f"{prop.final_until:%-d %B}") for prop in Property.objects.all()
    ]
    # A quiet site has no figures for weeks, and nothing is wrong.
    SearchDay.objects.filter(day__lt=last - timedelta(days=5)).delete()
    assert warned(owner) == []


def test_it_goes_back_as_far_as_anyone_has_asked_and_no_further(owner, fake, site):  # noqa: F811
    fetch(owner, site, months=3)
    fetch(owner, site, months=1)
    fake.asked.clear()
    next_look()
    since = properties.first_day(properties.google_today(), 3)
    assert {b["startDate"] for _s, b in fake.asked if b["dimensions"] == ["date"]} == {str(since)}
    # Google keeps 16 months, so that is where it stops.
    Property.objects.update(since=date(2020, 1, 1))
    fake.asked.clear()
    next_look()
    oldest = properties.first_day(properties.google_today(), 16)
    assert str(oldest) in {b["startDate"] for _s, b in fake.asked}


def test_what_google_refused_is_not_asked_for_every_time(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: error("invalidParameter", 400) if b["type"] == "video" else None
    fetch(owner, site)
    assert SearchGap.objects.get().source == "video"
    fake.asked.clear()
    next_look()
    assert "video" not in {b["type"] for _s, b in fake.asked}


def test_an_old_day_google_never_gives_does_not_hold_back_the_new_ones(owner, fake, site):  # noqa: F811
    fake.more[WWW, "image", False] = {D1: [ROW]}
    fake.on_query = lambda b: (
        error("invalidParameter", 400)
        if b["type"] == "image" and b["dimensions"] != ["date"] and b["startDate"] == str(D1)
        else None
    )
    fetch(owner, site)
    # As it is after enough looks that found only that day to ask for, once its rest is over.
    SearchGap.objects.update(times=importing.GAP_TIMES, until=timezone.now())
    fake.more[WWW, "image", False][D2] = [ROW]
    next_look()
    images = SearchPart.objects.filter(source="image", kind="page")
    assert list(images.values_list("day", flat=True)) == [D2]


def test_one_under_way_is_never_joined_by_another(owner, fake, site):  # noqa: F811
    send(owner, "post", path(site, "/import"), {"months": 1})
    run = Property.objects.get().run
    Schedule.objects.update(due=timezone.now())
    schedules.tick()
    assert jobs.run_next((properties.CHECK_JOB,))
    assert Property.objects.get().run == run
    assert Job.objects.filter(kind=properties.IMPORT_JOB).count() == 1


def test_import_pressed_takes_over_from_a_daily_one(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    Schedule.objects.update(due=timezone.now())
    schedules.tick()
    assert jobs.run_next((properties.CHECK_JOB,))
    row = Property.objects.get()
    assert row.by_itself and row.status == "queued"
    send(owner, "post", path(site, "/import"), {"months": 6})
    now = Property.objects.get()
    assert not now.by_itself and now.run != row.run
    fake.asked.clear()
    work()
    # The automatic one found itself replaced and asked Google nothing.
    since = str(properties.first_day(properties.google_today(), 6))
    assert {b["startDate"] for _s, b in fake.asked if b["dimensions"] == ["date"] and "scope" not in b} == {
        since
    }
    assert look(owner, site)["status"] == "done"


def test_a_daily_import_gives_way_to_anything_somebody_waits_for(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    fake.add(AU, {D1: [ROW], D2: [ROW]})
    other = site_for(owner, home=AU, name="Other")
    use(owner, other, AU)
    Schedule.objects.update(due=timezone.now())
    schedules.tick()
    assert jobs.run_next((properties.CHECK_JOB,))
    send(owner, "post", path(other, "/import"), {"months": 1})
    fake.asked.clear()
    only = (properties.IMPORT_JOB,)
    assert jobs.run_next(only) and not fake.asked
    assert Property.objects.get(site_url=WWW).status == "queued"
    # It stands aside for a minute, so it can't go round and round while the other waits.
    assert jobs.run_next(only) and {s for s, _b in fake.asked} == {AU}
    work()
    assert Property.objects.get(site_url=WWW).status == "queued"
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    assert set(Property.objects.values_list("status", flat=True)) == {"done"}


def test_turning_it_off_ends_one_under_way_and_leaves_one_started_by_hand(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    Schedule.objects.update(due=timezone.now())
    schedules.tick()
    assert jobs.run_next((properties.CHECK_JOB,))
    switch(owner, site, False)
    assert look(owner, site)["status"] == "stopped"
    fake.asked.clear()
    next_look()
    assert not fake.asked and not look(owner, site)["automatic"]
    # Importing by hand still works, and doesn't turn it on again.
    send(owner, "post", path(site, "/import"), {"months": 1})
    switch(owner, site, False)
    work()
    row = look(owner, site)
    assert (row["status"], row["automatic"]) == ("done", False)
    switch(owner, site, True)
    assert look(owner, site)["automatic"]


def test_turned_off_after_it_was_queued_it_does_nothing(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    Schedule.objects.update(due=timezone.now())
    schedules.tick()
    switch(owner, site, False)
    fake.asked.clear()
    work()
    assert not fake.asked and look(owner, site)["status"] == "done"


def test_the_switch_is_the_propertys_so_sites_that_share_it_cant_differ(owner, fake, site):  # noqa: F811
    other = site_for(owner, home=AU, name="Other")
    use(owner, other, WWW)
    fetch(owner, site)
    assert look(owner, site)["shared"] == look(owner, other)["shared"] == 1
    switch(owner, other, False)
    assert not look(owner, site)["automatic"]
    # It outlives the site it was started from, as the property does.
    switch(owner, other, True)
    use(owner, site)
    work()
    assert look(owner, other)["automatic"] and look(owner, other)["shared"] == 0


def test_only_a_property_of_the_site_can_be_switched_and_only_by_someone_who_manages(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    other = site_for(owner, home=AU, name="Other")
    switch(owner, other, False, status=409)
    member = someone("member@example.com", "member")
    switch(member, site, False, status=403)
    assert member.get("/api/search-console/warnings").status_code == 403
    assert look(owner, site)["automatic"]


def test_it_goes_with_the_property(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    use(owner, site)
    erase(owner)
    work()
    assert not Property.objects.exists() and not Schedule.objects.exists()


def test_it_carries_on_when_whoever_started_it_leaves(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    fake.rows[WWW][D2] = [ROW]
    first = Membership.objects.get()
    second_owner = someone("second@example.com", "owner")
    Membership.objects.filter(id=first.id).update(role=Membership.Role.MEMBER)
    next_look()
    assert SearchDay.objects.filter(day=D2).exists() and warned(second_owner) == []


def test_disconnecting_ends_it_and_the_site_says_so(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    fake.rows[WWW][D2] = [ROW]
    WorkspaceConnection.objects.all().delete()
    fake.asked.clear()
    assert [w["message"] for w in warned(owner)] == [upkeep.NOT_CONNECTED]
    next_look()
    assert not fake.asked and not SearchDay.objects.filter(day=D2).exists()
    (said,) = warned(owner)
    assert said["message"] == upkeep.NOT_CONNECTED and said["site_id"] == site and said["site_url"] == WWW
    assert said["imported_at"] and said["next_due"]
    connect(owner, fake)
    next_look()
    assert SearchDay.objects.filter(day=D2).exists() and warned(owner) == []


def test_trouble_with_the_installs_keys_is_never_put_down_to_the_connection(owner, fake, site, settings):  # noqa: F811
    fetch(owner, site)
    WorkspaceConnection.objects.update(problem="keys")
    assert [w["message"] for w in warned(owner)] == [upkeep.KEYS]
    settings.GOOGLE_CLIENT_SECRET = ""
    assert [w["message"] for w in warned(owner)] == [upkeep.NO_KEYS]


def test_taking_a_property_off_its_last_site_ends_an_import_at_once(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    Schedule.objects.update(due=timezone.now())
    schedules.tick()
    assert jobs.run_next((properties.CHECK_JOB,))
    use(owner, site)
    use(owner, site, WWW)
    row = Property.objects.get()
    assert (row.status, row.run) == ("stopped", None)
    fake.asked.clear()
    assert jobs.run_next((properties.IMPORT_JOB,)) and not fake.asked


def test_google_connected_again_part_way_through_a_day_reads_it_from_the_start(
    owner,  # noqa: F811
    fake,  # noqa: F811
    monkeypatch,
):
    monkeypatch.setattr(console, "PAGE_ROWS", 2)
    monkeypatch.setattr(console, "DAY_ROWS", 4)
    connect(owner, fake)
    fake.add(WWW, {D1: [(f"{WWW}{n}", "a", "aus", 1, 2, 1.0) for n in range(3)]})
    site = site_for(owner)
    use(owner, site, WWW)
    pages = []

    def answer(body):
        if (
            body["dimensions"] == ["page"]
            and body["dataState"] == "final"
            and body.get("type", "web") == "web"
        ):
            pages.append(body["startRow"])
            if len(pages) == 1:
                row = WorkspaceConnection.objects.get()
                row.token_sealed = connections._seal(row.id, "another account's")
                row.save()
                fake.live["another account's"] = fake.scope

    fake.on_query = answer
    assert fetch(owner, site)["properties"][0]["status"] == "done"
    assert pages[:3] == [0, 0, 2] and PageDay.objects.count() == 3


def test_a_refusal_meant_for_an_account_since_replaced_is_not_believed(owner, fake, site):  # noqa: F811
    def answer(body):
        fake.on_query = lambda b: None
        row = WorkspaceConnection.objects.get()
        row.token_sealed = connections._seal(row.id, "another account's")
        row.save()
        fake.live["another account's"] = fake.scope
        return error("forbidden")

    fake.on_query = answer
    assert fetch(owner, site)["properties"][0]["status"] == "done"


def test_a_kind_is_not_left_alone_for_what_the_last_account_could_not_read(owner, fake, site):  # noqa: F811
    refused = []

    def answer(body):
        if body["type"] == "image" and not refused:
            refused.append(body)
            return error("forbidden")
        if refused and len(refused) == 1:
            # Google is connected again while web search is checked.
            refused.append(body)
            row = WorkspaceConnection.objects.get()
            row.token_sealed = connections._seal(row.id, "another account's")
            row.save()
            fake.live["another account's"] = fake.scope
        return None

    fake.on_query = answer
    assert fetch(owner, site)["properties"][0]["status"] == "done"
    assert not SearchGap.objects.exists()


def test_what_one_account_was_refused_is_asked_for_again_once_another_is_connected(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: error("forbidden") if b["type"] == "image" else None
    fetch(owner, site)
    assert SearchGap.objects.get(source="image").until > timezone.now() + timedelta(days=20)
    asked = []
    fake.on_query = lambda b: asked.append(b["type"])
    next_look()
    assert "image" not in asked
    WorkspaceConnection.objects.update(connected=timezone.now())
    next_look()
    assert "image" in asked and not SearchGap.objects.filter(source="image").exists()


def test_what_a_paused_import_was_refused_is_forgotten_when_google_is_connected_anew(owner, fake, site):  # noqa: F811
    fake.more[WWW, "image", False] = {D1: [ROW]}
    split = ["country", "device"]
    fake.on_query = lambda b: (
        error("badRequest", 400)
        if (b["type"], b["dimensions"]) == ("image", split)
        else error("quotaExceeded")
        if b["type"] == "video"
        else None
    )
    assert fetch(owner, site)["properties"][0]["status"] == "waiting"
    row = WorkspaceConnection.objects.get()
    row.token_sealed, row.connected = connections._seal(row.id, "another account's"), timezone.now()
    row.save()
    fake.live["another account's"] = fake.scope
    fake.on_query = lambda b: None
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    assert look(owner, site)["status"] == "done"
    assert SearchPart.objects.filter(source="image", kind="property").exists()


def test_google_connected_anew_at_the_very_end_is_asked_for_what_was_refused(owner, fake, site, monkeypatch):  # noqa: F811
    fake.on_query = lambda b: error("forbidden") if b["type"] == "image" else None
    rest = importing._rest

    def then_connect(*args):
        rest(*args)
        monkeypatch.setattr(importing, "_rest", rest)
        row = WorkspaceConnection.objects.get()
        row.token_sealed, row.connected = connections._seal(row.id, "another account's"), timezone.now()
        row.save()
        fake.live["another account's"] = fake.scope
        fake.on_query = lambda b: None

    monkeypatch.setattr(importing, "_rest", then_connect)
    assert fetch(owner, site)["properties"][0]["status"] == "done"
    assert not SearchGap.objects.filter(source="image").exists()


def test_access_lost_is_said_and_put_right_by_itself(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    joins = Job.objects.filter(kind=properties.JOIN_JOB).count()
    fake.on_query = lambda b: error("forbidden")
    next_look()
    assert [w["message"] for w in warned(owner)] == [importing.NO_ACCESS]
    # The next one waiting its turn has put nothing right yet.
    Schedule.objects.update(due=timezone.now())
    schedules.tick()
    assert jobs.run_next((properties.CHECK_JOB,)) and look(owner, site)["status"] == "queued"
    assert [w["message"] for w in warned(owner)] == [importing.NO_ACCESS]
    # It brought nothing, so there is nothing to match to pages.
    assert Job.objects.filter(kind=properties.JOIN_JOB).count() == joins
    send(owner, "post", path(site, "/stop"), {})
    assert [w["message"] for w in warned(owner)] == [importing.NO_ACCESS]
    fake.on_query = lambda b: None
    next_look()
    assert warned(owner) == []


def test_joining_pages_that_failed_is_tried_again(owner, fake, site, monkeypatch):  # noqa: F811
    def broken(*args) -> None:
        raise RuntimeError("Made up")

    send(owner, "post", path(site, "/import"), {"months": 1})
    monkeypatch.setattr(joining, "refresh", broken)
    while jobs.run_next((*KINDS, properties.JOIN_JOB)):
        pass
    again = Job.objects.get(kind=properties.JOIN_JOB, status="queued")
    assert again.run_after > timezone.now() and again.payload["site_ids"] == [site]


def test_days_without_a_finished_import_are_said_even_if_no_worker_ran(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    Property.objects.update(imported_at=timezone.now() - timedelta(days=5))
    assert [w["message"] for w in warned(owner)] == [upkeep.STUCK.format(days=5)]
    # One that is getting somewhere is fine however long it takes, and one that isn't, isn't.
    Property.objects.update(status="importing", by_itself=True)
    assert warned(owner) == []
    long_ago = timezone.now() - timedelta(days=4)
    for model in (SearchDay, importing.SearchPart):
        model.objects.update(imported=long_ago)
    assert [w["message"] for w in warned(owner)] == [upkeep.STILL_GOING.format(days=5)]
    # Nor do totals say it is: they come with the list of days, before anything else is asked for.
    SearchPart.objects.filter(kind="total").update(imported=timezone.now())
    assert [w["message"] for w in warned(owner)] == [upkeep.STILL_GOING.format(days=5)]
    # Turned off, nobody expects anything.
    Property.objects.update(status="done")
    switch(owner, site, False)
    assert warned(owner) == []


def test_another_workspaces_warnings_are_never_shown(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    Property.objects.update(status="failed", error="Made up")
    other = Organisation.objects.create(name="Other")
    Workspace.objects.create(name="Other", organisation=other)
    assert warned(owner) and warned(someone("other@example.com", "owner", other)) == []


@pytest.mark.no_lock_order_check  # A migration runs alone, with nothing to take turns with.
def test_properties_imported_before_are_switched_on_by_the_upgrade(owner, fake, site):  # noqa: F811
    fetch(owner, site, months=3)
    never = Property.objects.create(workspace=Workspace.objects.get(), site_url=AU, level="workspace")
    Schedule.objects.all().delete()
    Property.objects.update(since=None, first_asked_at=None)
    importlib.import_module("googledata.migrations.0004_automatic").switch_on(apps, None)
    row = Schedule.objects.get()
    assert row.subject != never.id and row.kind == properties.CHECK_JOB
    assert timezone.now() < row.due <= timezone.now() + timedelta(days=1)
    found = Property.objects.get(site_url=WWW)
    assert found.since == properties.first_day(properties.google_today(), 3) and found.first_asked_at
    next_look()
    assert look(owner, site)["status"] == "done"
