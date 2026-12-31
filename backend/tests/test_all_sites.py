"""All sites: docs/decisions/0220. Every address and number here is made up, and Google is the
stand-in of `test_search_console`."""

from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from googledata import query, sitepages
from googledata.models import PageDay, Property, SearchDay, SearchPart, SiteProperty
from googledata.properties import google_today
from portfolio import counting, reading
from portfolio.models import CountedDay, SiteChoice, SiteCount
from sites.models import SiteScope

from .helpers import send
from .test_google_connection import connect
from .test_search_console import (  # noqa: F401 - `fake` is a fixture
    D1,
    D2,
    D3,
    WWW,
    erase,
    error,
    fake,
    fetch,
    site_for,
    use,
    work,
)
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

DAY = timedelta(days=1)
DOMAIN = "sc-domain:example.com"
OTHER = "https://other.example/"


def row(
    address: str, clicks: int, impressions: int, position: float, query_: str | None = "gutters"
) -> tuple:
    return address, query_, "aus", clicks, impressions, position


def count() -> None:
    while jobs.run_next(jobs.COUNT_KINDS):
        pass


def counted(client, status: int = 200, **asked) -> dict:
    counting.nudge(Workspace.objects.earliest("created"))
    count()
    return get(client, status, **asked)


def get(client, status: int = 200, **asked) -> dict:
    said = client.get("/api/all-sites", asked)
    assert said.status_code == status, said.content
    return said.json()


def of(said: dict, site: str) -> dict:
    return next(s for s in said["sites"] if s["id"] == site)


def agrees(site: str, periods: list[sitepages.Period]) -> reading.Row:
    """What All sites says of a site is what every other screen and the API say."""
    workspace = Workspace.objects.earliest("created")
    counts = SiteCount.objects.get(site=site)
    said = reading.Row(counts.site_id, "ready", first=counts.first, last=counts.last, reach=periods[0][1])
    reading._fill(workspace, {said.id: said}, periods, 1)
    question = query.Question(
        start=periods[0][0], end=periods[0][1], compare=periods[1] if len(periods) > 1 else None
    )
    same = query.ask(workspace, site, question)
    assert said.now == {m: same["matched"][m] for m in query.METRICS}
    assert (said.counted is None) == (same["counted"] == "page")
    if said.before:
        assert said.before == same["matched"]["previous"]
    drawn = sitepages.points(query.rows_of(workspace, site, question), periods, sitepages.days_in(periods))
    known = [p for p in zip(said.points, drawn, strict=True) if p[0].now is not None]
    assert [p.now.get("clicks_0", 0) for p, _ in known] == [d.now["clicks"] for _, d in known]
    return said


@pytest.fixture
def google(owner, fake):  # noqa: F811
    connect(owner, fake)
    return fake


def test_a_site_counts_as_its_own_screens_do_however_it_is_covered(owner, google):
    days = {day: [row(f"{WWW}a", 3, 30, 2.0), row(f"{WWW}au/b", 2, 50, 6.0)] for day in (D1, D2, D3)}
    google.add(WWW, days)
    google.add(DOMAIN, {**days, D1 - DAY * 3: [row("https://shop.example.com/c", 9, 90, 1.0)]})
    whole, folder = site_for(owner), site_for(owner, f"{WWW}au/", name="Folder")
    use(owner, whole, WWW)
    use(owner, folder, DOMAIN)
    for site in (whole, folder):
        fetch(owner, site)
    counting.nudge(Workspace.objects.get())
    count()
    # The property's own figures, and those added up from pages.
    assert agrees(whole, [(D1, D3)]).counted is not None
    assert agrees(folder, [(D1, D3)]).counted is None
    for periods in ([(D2, D3), (D1 - DAY, D1)], [(D3, D3), (D2, D2)], [(D1 - DAY * 5, D3)]):
        agrees(whole, periods)
        agrees(folder, periods)


def test_a_property_that_lacks_a_day_stops_standing_for_the_site_on_dates_with_it(owner, google):
    google.add(WWW, {D2: [row(f"{WWW}a", 3, 30, 2.0)], D3: [row(f"{WWW}a", 4, 40, 2.0)]})
    google.add(DOMAIN, {day: [row(f"{WWW}a", 1, 10, 3.0)] for day in (D1, D2, D3)})
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site)
    counted(owner)
    assert agrees(site, [(D2, D3)]).counted is not None
    said = agrees(site, [(D1, D3)])
    assert (said.counted, said.now["clicks"]) == (None, 8)


def test_a_day_another_property_has_no_pages_for_yet_is_unknown(owner, google):
    google.add(WWW, {day: [row(f"{WWW}a", 3, 30, 2.0)] for day in (D1, D2)})
    google.add(DOMAIN, {day: [row(f"{WWW}a", 3, 30, 3.0)] for day in (D1, D2, D3)})
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site)
    # Google gives a day's totals first, and its pages can come hours later.
    newest = {"day": D3, "property__site_url": DOMAIN}
    SearchDay.objects.filter(**newest).delete()
    PageDay.objects.filter(**newest).delete()
    counted(owner)
    counts = SiteCount.objects.get(site=site)
    assert (counts.reach, agrees(site, [(D1, D2)]).counted is not None) == (D2, True)
    workspace = Workspace.objects.get()
    asked = query.ask(workspace, site, query.Question(start=D3, end=D3, compare=(D2, D2)))
    assert (asked["counted"], asked["partial"]) == ("page", True)
    [shown] = reading.answer(workspace, f"{D3}_{D3}", "previous").rows
    assert (shown.now, shown.before) == (None, None) or shown.partial


def test_a_day_the_sites_own_property_was_asked_about_once_final_is_quiet(owner, google):
    google.add(WWW, {day: [row(f"{WWW}a", 3, 30, 2.0)] for day in (D1, D3)})
    elsewhere = {D2: [row("https://other.example.com/", 3, 30, 3.0)]}
    google.add(DOMAIN, {**{day: [row(f"{WWW}a", 3, 30, 3.0)] for day in (D1, D3)}, **elsewhere})
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site)
    # The other property's pages never came for that day.
    missing = {"day": D2, "property__site_url": DOMAIN}
    assert SearchDay.objects.filter(**missing).delete()[0]
    PageDay.objects.filter(**missing).delete()
    # Asked about it only while Google could still add to it.
    Property.objects.filter(site_url=WWW).update(imported_at=timezone.now() - DAY * 3)
    counted(owner)
    assert agrees(site, [(D1, D3)]).counted is None
    # Asked again a week on, Google still lists nothing for the site's own.
    Property.objects.filter(site_url=WWW).update(imported_at=timezone.now() + DAY * 7)
    SiteCount.objects.all().delete()
    counted(owner)
    assert agrees(site, [(D1, D3)]).counted is not None


def test_new_days_and_changes_to_a_site_are_counted_again_and_nothing_else_is(owner, google):
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    assert counted(owner)["dates"] is None
    fetch(owner, site)
    said = counted(owner)
    assert (of(said, site)["state"], of(said, site)["now"]["clicks"]) == ("ready", 3)
    before = set(CountedDay.objects.filter(day=D1).values_list("id", flat=True))
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)], D2: [row(f"{WWW}a", 4, 40, 2.0)]})
    fetch(owner, site)
    assert of(counted(owner), site)["now"]["clicks"] == 7
    assert before <= set(CountedDay.objects.values_list("id", flat=True))
    # Once what came in is older than the time an import can take to commit, there is nothing to do.
    long_ago = timezone.now() - timedelta(hours=1)
    SearchDay.objects.update(imported=long_ago)
    SearchPart.objects.update(imported=long_ago)
    Property.objects.update(imported_at=long_ago)
    assert counting.waiting(Workspace.objects.get()) == []
    # What it covers is what is counted, so the old figures are of another site.
    SiteScope.objects.filter(site=site, path="/").update(path="/none/")
    said = get(owner)
    assert (said["counting"], of(said, site)["state"], of(said, site)["now"]) == (True, "counting", None)
    assert of(counted(owner), site)["now"]["clicks"] == 0
    SiteProperty.objects.all().delete()
    assert counted(owner)["sites"] == []
    assert not CountedDay.objects.exists() and not SiteCount.objects.exists()


def test_a_change_is_only_given_with_every_day_of_both_known(owner, google):
    """A site whose imports stopped, or that began half way, never looks like a fall or a gain."""
    full = {D3 - DAY * n: [row(f"{WWW}a", 2, 20, 2.0)] for n in range(28)}
    google.add(WWW, full)
    google.add(OTHER, {D3 - DAY * n: [row(f"{OTHER}a", 5, 50, 2.0)] for n in range(10)})
    one, two = site_for(owner), site_for(owner, OTHER, name="Other")
    use(owner, one, WWW)
    use(owner, two, OTHER)
    fetch(owner, one, 2)
    fetch(owner, two, 2)
    said = counted(owner, range=f"{D3 - DAY * 6}_{D3}")
    assert said["dates"]["before"] == {"start": str(D3 - DAY * 13), "end": str(D3 - DAY * 7)}
    assert (of(said, one)["before"]["clicks"], of(said, one)["unfair"]) == (14, "")
    assert (of(said, two)["now"]["clicks"], of(said, two)["before"], of(said, two)["unfair"]) == (
        35,
        None,
        "started",
    )
    # Its imports stop: the last days are unknown, not zero.
    for kept in (SearchDay, SearchPart):
        kept.objects.filter(property__site_url=OTHER, day__gt=D3 - DAY * 3).delete()
    other = Property.objects.get(site_url=OTHER)
    Property.objects.filter(id=other.id).update(imported_at=timezone.now() - timedelta(days=9))
    SiteCount.objects.all().delete()
    said = of(counted(owner, range=f"{D3 - DAY * 3}_{D3}"), two)
    assert (said["now"]["clicks"], said["before"], said["unfair"], said["partial"]) == (
        5,
        None,
        "stopped",
        True,
    )
    assert said["clicks"] == [5, None, None, None]


def test_the_screen_ends_where_at_least_half_of_the_sites_do():
    assert reading.ends([D3]) == D3
    assert reading.ends([D3, D2]) == D3
    assert reading.ends([D3, D2, D2]) == D2
    # Those long behind have no say.
    assert reading.ends([D3, D3 - DAY * 40, D3 - DAY * 50, D3 - DAY * 60]) == D3


def test_a_quiet_day_is_zero_once_google_was_asked_and_unknown_until_then(owner, google):
    google.add(WWW, {day: [row(f"{WWW}a", 2, 20, 2.0)] for day in (D1, D2, D3)})
    google.add(OTHER, {D1: [row(f"{OTHER}a", 5, 50, 2.0)]})
    one, two = site_for(owner), site_for(owner, OTHER, name="Other")
    use(owner, one, WWW)
    use(owner, two, OTHER)
    fetch(owner, one)
    fetch(owner, two)
    days = f"{D1}_{D3}"
    # The last day isn't five days old, and Google may only be late with it.
    said = of(counted(owner, range=days, compare="none"), two)
    assert (said["clicks"], said["partial"]) == ([5, 0, None], True)
    said = of(get(owner, range=f"{D2}_{D3}", compare=f"{D1 - DAY}_{D1}"), two)
    # The first of these two was quiet, and nothing is known of the second.
    assert (said["now"]["clicks"], said["partial"], said["clicks"]) == (0, True, [0, None])
    assert (said["before"], said["unfair"]) == (None, "stopped")
    Property.objects.update(imported_at=timezone.now() + DAY)
    said = of(counted(owner, range=days, compare="none"), two)
    assert (said["clicks"], said["partial"], said["unfair"]) == ([5, 0, 0], False, "")
    Property.objects.filter(site_url=OTHER).update(imported_at=timezone.now() - timedelta(days=5))
    # An import never goes back in time, so it is told to count again.
    SiteCount.objects.update(shape="")
    said = of(counted(owner, range=days, compare="none"), two)
    assert (said["clicks"], said["partial"]) == ([5, None, None], True)
    said = of(get(owner, range=f"{D3}_{D3}", compare=f"{D1}_{D1}"), two)
    assert (said["now"], said["before"], said["unfair"]) == (None, None, "none")
    said = of(get(owner, range=f"{D1}_{D2}", compare=f"{D1}_{D1}"), two)
    assert (said["now"]["clicks"], said["before"], said["unfair"]) == (5, None, "stopped")


def test_dates_compared_with_that_come_after_its_last_day_are_no_gain(owner, google):
    google.add(WWW, {D3 - DAY * n: [row(f"{WWW}a", 2, 20, 2.0)] for n in range(20)})
    google.add(OTHER, {D3 - DAY * n: [row(f"{OTHER}a", 5, 50, 2.0)] for n in range(10, 20)})
    one, two = site_for(owner), site_for(owner, OTHER, name="Other")
    use(owner, one, WWW)
    use(owner, two, OTHER)
    fetch(owner, one, 2)
    fetch(owner, two, 2)
    Property.objects.filter(site_url=OTHER).update(imported_at=timezone.now() - DAY * 12)
    older = f"{D3 - DAY * 12}_{D3 - DAY * 11}"
    said = of(counted(owner, range=older, compare=f"{D2}_{D3}"), two)
    assert (said["now"]["clicks"], said["before"], said["unfair"]) == (10, None, "stopped")


def test_days_that_never_came_in_are_not_zero(owner, google):
    google.add(WWW, {D3 - DAY * n: [row(f"{WWW}a", 2, 20, 2.0)] for n in range(20)})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 2)
    counted(owner)
    lost = [D3 - DAY * n for n in (8, 9, 10)]
    CountedDay.objects.filter(day__in=lost).update(clicks=0, impressions=0, held=False, known=False)
    said = of(get(owner, range=f"{lost[-1]}_{lost[0]}", compare="none"), site)
    assert (said["now"], said["unfair"], said["clicks"]) == (None, "none", [])
    said = of(get(owner, range=f"{lost[-1] - DAY}_{lost[0]}", compare="none"), site)
    assert (said["now"]["clicks"], said["partial"], said["clicks"]) == (2, True, [2, None, None, None])


def two_hosts(owner) -> str:
    site = site_for(owner)
    workspace = Workspace.objects.get()
    SiteScope.objects.create(
        workspace=workspace, site_id=site, kind="include", host="other.example", path="/"
    )
    return site


def test_a_property_google_is_later_with_is_no_fall(owner, google):
    last = google_today() - DAY * 2
    google.add(WWW, {last - DAY * n: [row(f"{WWW}a", 10, 100, 2.0)] for n in range(3)})
    google.add(OTHER, {last - DAY * n: [row(f"{OTHER}a", 90, 900, 2.0)] for n in (1, 2)})
    site = two_hosts(owner)
    use(owner, site, WWW, OTHER)
    fetch(owner, site, 1)
    # Left to itself, the screen ends on the day all of it is in.
    assert counted(owner, range="7")["dates"]["last"] == str(last - DAY)
    whole = site_for(owner, name="Whole")
    use(owner, whole, WWW)
    said = of(counted(owner, range=f"{last}_{last}", compare=f"{last - DAY}_{last - DAY}"), site)
    assert (said["now"]["clicks"], said["before"], said["unfair"]) == (10, None, "gaps")
    assert said["partial"]


def test_what_one_property_has_is_shown_while_another_has_nothing_yet(owner, google):
    google.add(WWW, {day: [row(f"{WWW}a", 50, 500, 2.0)] for day in (D1, D2, D3)})
    google.add(OTHER, {})
    site = two_hosts(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    use(owner, site, WWW, OTHER)
    said = of(counted(owner, range=f"{D1}_{D3}", compare="none"), site)
    assert (said["now"]["clicks"], said["partial"], said["clicks"]) == (150, True, [50, 50, 50])


def test_days_whose_pages_are_still_to_come_are_counted(owner, google):
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    old = timezone.now() - timedelta(hours=3)
    for model in (SearchDay, SearchPart):
        model.objects.update(imported=old)
    Property.objects.update(imported_at=old)
    counted(owner)
    assert counting.waiting(Workspace.objects.get()) == []
    google.rows[WWW][D2] = [row(f"{WWW}a", 40, 400, 2.0)]
    google.on_query = lambda asked: error("quotaExceeded") if "page" in asked["dimensions"] else None
    fetch(owner, site)
    said = of(counted(owner, range=f"{D1}_{D2}", compare="none"), site)
    assert (said["now"]["clicks"], said["clicks"]) == (43, [3, 40])


def test_days_an_import_skipped_after_the_last_figures_are_unknown(owner, google):
    today = google_today()
    google.add(WWW, {today - DAY * n: [row(f"{WWW}a", 10, 100, 2.0)] for n in (6, 95)})
    google.add(OTHER, {today - DAY * n: [row(f"{OTHER}a", 10, 100, 2.0)] for n in (90, 91)})
    one, two = site_for(owner), site_for(owner, OTHER, name="Other")
    use(owner, one, WWW)
    use(owner, two, OTHER)
    fetch(owner, one, 6)
    fetch(owner, two, 6)
    stopped, held = timezone.now() - DAY * 85, Property.objects.filter(site_url=OTHER)
    held.update(imported_at=stopped)
    for model in (SearchDay, SearchPart):
        model.objects.filter(property__in=held).update(imported=stopped)
    fetch(owner, two, 1)
    asked = {
        "range": f"{today - DAY * 70}_{today - DAY * 69}",
        "compare": f"{today - DAY * 91}_{today - DAY * 90}",
    }
    said = of(counted(owner, **asked), two)
    assert (said["now"], said["before"], said["unfair"]) == (None, None, "none")


def test_figures_saved_behind_newer_ones_of_the_same_day_are_counted(owner, google):
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    google.add(DOMAIN, {D1: [row(f"{WWW}b", 4, 40, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site)
    counted(owner)
    # Stamped before the newest of that day, and only saved once it had been counted.
    PageDay.objects.filter(property__site_url=WWW).update(clicks=1000)
    SiteCount.objects.update(counted=timezone.now() - timedelta(hours=1))
    count()
    counting.nudge(Workspace.objects.get())
    count()
    assert CountedDay.objects.get(property=None, day=D1).clicks == 1000


def test_a_week_cut_short_in_the_dates_compared_with_is_not_drawn(owner, google):
    last = google_today() - DAY * 5
    google.add(WWW, {last - DAY * n: [row(f"{WWW}a", 10, 100, 2.0)] for n in (0, 190)})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 12)
    counted(owner)
    CountedDay.objects.update(clicks=10, impressions=100, known=True)
    now, before = f"{last - DAY * 109}_{last}", f"{last - DAY * 190}_{last - DAY * 161}"
    said = of(get(owner, range=now, compare=before), site)
    assert set(said["clicks"][1:]) == {70}
    # Counted from the start, whose first week is short too; the one the thirty days end in is left out.
    drawn = [n for n in said["clicks_before"] if n is not None]
    assert drawn == [50, 70, 70, 70]


def test_the_screen_keeps_asking_until_the_newest_days_are_counted(owner, google):
    google.add(WWW, {})
    site = site_for(owner)
    use(owner, site, WWW)
    counted(owner)
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    fetch(owner, site)
    said = get(owner)
    assert (said["counting"], of(said, site)["state"]) == (True, "counting")
    said = counted(owner)
    assert (of(said, site)["state"], of(said, site)["now"]["clicks"]) == ("ready", 3)


def test_a_count_that_fails_is_not_queued_again_at_once(owner, google, monkeypatch):
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)

    def fail(*_):
        raise RuntimeError("no")

    with monkeypatch.context() as broken:
        broken.setattr(counting, "_count", fail)
        for _ in range(3):
            get(owner)
            count()
    failed = jobs.Job.objects.filter(kind=counting.COUNT_JOB, status="failed")
    assert failed.count() == 1
    failed.update(finished=timezone.now() - timedelta(hours=1))
    assert of(counted(owner), site)["now"]["clicks"] == 3


def test_a_site_that_was_counted_pinned_and_hidden_can_be_deleted(owner, google):
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    counted(owner)
    send(owner, "put", f"/api/all-sites/{site}/choice", {"pinned": True, "hidden": False})
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert (
        not CountedDay.objects.exists() and not SiteCount.objects.exists() and not SiteChoice.objects.exists()
    )


def test_kept_history_can_be_deleted_before_its_site_is_counted_again(owner, google):
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    counted(owner)
    assert CountedDay.objects.filter(property__isnull=False).exists()
    use(owner, site)
    erase(owner)
    work()
    assert not Property.objects.exists()
    assert not CountedDay.objects.filter(property__isnull=False).exists()


def test_pinning_and_hiding_are_each_persons_own_and_figures_are_for_admins(place):  # noqa: F811
    owner = place["owner"]
    site = site_for(owner)
    path = f"/api/all-sites/{site}/choice"
    assert send(owner, "put", path, {"pinned": True, "hidden": False}).json() == [
        {"site_id": site, "pinned": True, "hidden": False}
    ]
    member = _login("mel@example.com")
    said = get(member)
    assert (said["dates"], said["sites"], said["choices"]) == (None, [], [])
    assert send(member, "put", path, {"pinned": False, "hidden": True}).status_code == 200
    assert get(owner)["choices"][0]["pinned"] is True
    assert send(owner, "put", path, {"pinned": False, "hidden": False}).json() == []
    assert SiteChoice.objects.count() == 1
    assert (
        send(
            owner,
            "put",
            "/api/all-sites/8c4b4a52-6f0a-4c59-9d2e-2f6a3b0f8d11/choice",
            {"pinned": True, "hidden": False},
        ).status_code
        == 404
    )
    assert get(owner, 422, range="ever")


def test_another_workspaces_sites_are_never_there(owner, google):
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    counted(owner)
    mine = Workspace.objects.get()
    other = Workspace.objects.create(organisation=mine.organisation, name="Other")
    assert reading.answer(other, "28", "previous").rows == []
    counting.look()
    assert jobs.Job.objects.filter(workspace=other, kind=counting.COUNT_JOB).count() == 0


def test_the_worker_looks_by_itself():
    assert counting.look in jobs.HOUSEKEEPING
    assert counting.COUNT_JOB in jobs.HANDLERS
