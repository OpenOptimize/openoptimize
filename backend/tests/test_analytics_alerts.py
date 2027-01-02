"""What alerts say about Google Analytics figures (docs/decisions/0147). Every number is made up."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from django.utils import timezone

from alerts import runs
from alerts.models import Alert, SiteCheck
from alerts.registry import CHECKS, CannotSay, Found, Going, Look
from analytics import checks, properties
from analytics.models import (
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    KeyEventDay,
    LandingChannelDay,
    LandingDay,
)
from briefs.models import Job
from sites.models import Page, PageUrl, Site, SitePage

from .test_analytics_import import NUMBER, connect, fake, use, visit, work  # noqa: F401
from .test_analytics_screen import HOST, LANDING, Held, ago, site  # noqa: F401

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.no_lock_order_check]

# Google may still be counting the two newest.
LAST = 3
VISITS, EVENTS, STOPPED = "analytics.visits-fell", "analytics.key-events-fell", "analytics.counting-stopped"


class Made(Held):
    def fill(self, sessions: Callable[[int], int], keys: Callable[[int], float] = lambda n: 0) -> None:
        """So many visits and key events for each number of days ago, all on one page."""
        own = {"workspace": self.ws, "property": self.p}
        place = AnalyticsPlace.objects.create(
            **own, digest="p", key=f"{HOST}/guide", host=HOST, path="/guide"
        )
        days = range(1, (timezone.now().date() - self.p.since).days + 1)
        rows = [
            {
                **own, "day": ago(n), "place": place, "sessions": sessions(n), "engaged": 0, "seconds": 0,
                "new_people": 0, "key_events": keys(n), "revenue": 0,
            }
            for n in days
            if sessions(n)
        ]  # fmt: skip
        LandingDay.objects.bulk_create(LandingDay(**row) for row in rows)
        LandingChannelDay.objects.bulk_create(
            LandingChannelDay(**row, channel="Organic Search") for row in rows
        )
        KeyEventDay.objects.bulk_create(
            KeyEventDay(**own, day=r["day"], place=place, event="form_sent", key_events=r["key_events"])
            for r in rows
            if r["key_events"]
        )


def look(site: str, name: str, going: Found | None = None, back: int = LAST) -> Look:  # noqa: F811
    row = Site.objects.select_related("workspace").get(id=site)
    had = {going.subject: Going(Alert.Status.OPEN, going.began, going.began, [], [], [])} if going else {}
    return Look(row.workspace, row, ago(back), CHECKS[name].settings(), had)


def found(site: str, name: str, going: Found | None = None, back: int = LAST) -> Found | None:  # noqa: F811
    said = CHECKS[name].run(look(site, name, going, back))
    assert len(said) <= 1
    return said[0] if said else None


def newest(site: str):  # noqa: F811
    row = Site.objects.select_related("workspace").get(id=site)
    return checks.newest_day(row.workspace, row.id)


def week(n: int) -> bool:
    """Whether so many days ago is in the newest whole week."""
    return LAST <= n < LAST + 7


def test_a_steady_site_has_no_alerts(owner, site):  # noqa: F811
    Made(site, days=range(1, 80)).fill(lambda n: 20 + n % 3, lambda n: 2 + n % 2)
    assert [found(site, name) for name in (VISITS, EVENTS, STOPPED)] == [None, None, None]


def test_a_fall_is_said_with_its_channel_and_is_over_at_half(owner, site):  # noqa: F811
    held = Made(site, days=range(1, 80))
    held.fill(lambda n: 12 if week(n) else 20)
    said = found(site, VISITS)
    assert said and said.title == "Visits fell 40%" and said.began == ago(LAST + 6)
    assert (said.figures[0].now, said.figures[0].before) == (84, 140)
    assert any("Organic Search from 140 to 84" in note for note in said.notes)
    assert len(said.series) == checks.CHART_DAYS and said.series[-1].value == 12
    assert said.series[0].value is None
    # 15% down: too little to begin with, and enough for one that is open.
    LandingDay.objects.filter(day__gte=ago(LAST + 6)).update(sessions=17)
    assert found(site, VISITS) is None and found(site, VISITS, going=said)
    LandingDay.objects.filter(day__gte=ago(LAST + 6)).update(sessions=18)
    assert found(site, VISITS, going=said) is None


def test_a_fall_that_could_be_chance_is_left_alone(owner, site):  # noqa: F811
    # From 105 a week to 84: past these limits, and less than three times the square root of 105.
    Made(site, days=range(1, 80)).fill(lambda n: 12 if week(n) else 15)
    asked = look(site, VISITS)
    asked.settings.percent, asked.settings.least = 10, 15
    assert CHECKS[VISITS].run(asked) == []
    LandingDay.objects.filter(day__gte=ago(LAST + 6)).update(sessions=10)
    assert CHECKS[VISITS].run(asked)


def test_chance_and_small_sites_are_left_alone(owner, site):  # noqa: F811
    Made(site, days=range(1, 80)).fill(lambda n: 3 if week(n) else 6, lambda n: 0 if week(n) else 1)
    assert found(site, VISITS) is None
    assert found(site, EVENTS) is None


def test_a_dip_that_comes_every_year_is_left_out(owner, site):  # noqa: F811
    held = Made(site, days=range(1, 420))
    held.fill(lambda n: 60 if week(n) or week(n - 364) else 100)
    assert found(site, VISITS) is None
    LandingDay.objects.filter(day__range=(ago(LAST + 370), ago(LAST + 364))).update(sessions=100)
    assert found(site, VISITS)


def test_a_missing_day_is_not_a_fall(owner, site):  # noqa: F811
    Made(site, days=range(1, 80)).fill(lambda n: 20)
    AnalyticsPart.objects.filter(day=ago(5)).delete()
    LandingDay.objects.filter(day=ago(5)).delete()
    for name in (VISITS, EVENTS):
        with pytest.raises(CannotSay):
            found(site, name)
    AnalyticsPart.objects.filter(day=ago(LAST)).delete()
    with pytest.raises(CannotSay):
        found(site, STOPPED)


def test_key_events_name_the_ones_that_fell(owner, site):  # noqa: F811
    Made(site, days=range(1, 80)).fill(lambda n: 50, lambda n: 1 if week(n) else 6)
    said = found(site, EVENTS)
    assert said and said.title == "Key events fell 83%"
    assert [(i.name, i.figures[0].now, i.figures[0].before) for i in said.items] == [("form_sent", 7, 42)]
    assert found(site, VISITS) is None


def test_counting_that_stops_is_said_once_and_ends_when_it_is_back(owner, site):  # noqa: F811
    held = Made(site, days=range(1, 80))
    held.fill(lambda n: 0 if n <= LAST + 2 else 40, lambda n: 0 if n <= LAST + 2 else 5)
    said = found(site, STOPPED)
    assert said and said.began == ago(LAST + 2)
    assert (said.figures[0].now, said.figures[0].before) == (0, 120)
    # That is why the others fell, so they aren't said too.
    assert found(site, VISITS) is None and found(site, EVENTS) is None
    assert found(site, STOPPED, going=said)
    place = AnalyticsPlace.objects.get()
    LandingDay.objects.create(
        workspace=held.ws, property=held.p, place=place, day=ago(LAST), sessions=30, engaged=0, seconds=0,
        new_people=0, key_events=0, revenue=0,
    )  # fmt: skip
    assert found(site, STOPPED, going=said) is None


def test_a_short_stop_leaves_no_fall_behind(owner, site):  # noqa: F811
    # Three days without, and two back to normal.
    Made(site, days=range(1, 80)).fill(lambda n: 0 if LAST + 2 <= n <= LAST + 4 else 40)
    assert found(site, STOPPED) is None
    assert found(site, VISITS) is None
    # With the check that says it turned off, the fall is all that would.
    row = Site.objects.get(id=site)
    off = SiteCheck.objects.create(workspace=row.workspace, site=row, check_name=STOPPED, on=False)
    assert found(site, VISITS)
    # So it is with a limit the site is too small for.
    off.on, off.limits = None, {"least": 500}
    off.save()
    assert found(site, VISITS)


def test_a_tag_lost_for_good_is_one_alert_that_ends(owner, site):  # noqa: F811
    gone = 100
    Made(site, days=range(1, 200)).fill(lambda n: 0 if n <= gone else 40)
    said = {age: found(site, STOPPED, back=gone - age + 1) for age in range(1, 90)}
    assert said[1] is None and all(said[age] and said[age].began == ago(gone) for age in range(2, 56))
    assert not any(said[age] for age in range(58, 90))


@pytest.mark.parametrize("gone", [3, 5, 7, 14, 40])
def test_coming_back_with_less_is_a_fall(owner, site, gone):  # noqa: F811
    # Nothing for so many days, and then under a third of what there was for good.
    back = 20
    held = Made(site, days=range(1, 200))
    held.fill(lambda n: 12 if n < back else 0 if n < back + gone else 40)
    now = timezone.now()
    guide = Page.objects.create(
        workspace=held.ws, address=f"https://{HOST}/guide", first_seen=now, last_seen=now
    )
    PageUrl.objects.create(workspace=held.ws, page=guide, key=f"{HOST}/guide", host=HOST, path="/guide")
    SitePage.objects.create(workspace=held.ws, site_id=site, page=guide)
    assert found(site, STOPPED) is None
    # Held back for as long as the newest week has a day without counting in it.
    assert found(site, VISITS, back=back - 1) is None and found(site, VISITS, back=back - 6) is None
    said = found(site, VISITS, back=back - 7)
    assert said and (said.figures[0].now, said.figures[0].before) == (84, 280)
    # What fell is measured from before counting stopped, as the headline is.
    [channel] = [note for note in said.notes if "channels that fell" in note]
    assert "Organic Search from 280 to 84" in channel
    # Whole weeks back from the newest one, past those with a day it had stopped on.
    newest_whole = back + -(-gone // 7) * 7
    assert checks._between((ago(newest_whole + 6), ago(newest_whole))) in channel
    [page] = said.items
    assert page.page == guide.id
    assert (page.figures[0].now, page.figures[0].before) == (84, 280)


@pytest.mark.parametrize("gone", [2, 4, 7, 70])
@pytest.mark.parametrize("name", [VISITS, EVENTS])
def test_a_stop_last_year_hides_no_fall(owner, site, name, gone):  # noqa: F811
    # The tag was off at this time last year, up to the end of the same week.
    off = range(LAST + 364, LAST + 364 + gone)
    Made(site, days=range(1, 560)).fill(
        lambda n: 15 if week(n) else 0 if n in off else 40, lambda n: 2 if week(n) else 0 if n in off else 6
    )
    said = found(site, name)
    assert said and any("stopped at this time last year" in note for note in said.notes)


@pytest.mark.parametrize("gone", [7, 28, 35, 42, 49])
def test_a_second_stop_soon_after_a_long_one_is_said_for_its_eight_weeks(owner, site, gone):  # noqa: F811
    # Out, back for five days, and then out for good.
    second = 70
    Made(site, days=range(1, 360)).fill(
        lambda n: 0 if n <= second or second + 5 < n <= second + 5 + gone else 40
    )
    said = {age: found(site, STOPPED, back=second - age + 1) for age in (2, 20, 30, 40, 56, 57, 60, 66)}
    assert all(said[age] and said[age].began == ago(second) for age in (2, 20, 30, 40, 56))
    assert not any(said[age] for age in (57, 60, 66))


def test_a_holiday_beside_a_weekend_is_not_a_stop(owner, site):  # noqa: F811
    # Nobody comes on two days of each week, and on the working day after them, the newest.
    Made(site, days=range(1, 80)).fill(lambda n: 0 if (n - LAST) % 7 in (1, 2) or n == LAST else 40)
    assert found(site, STOPPED) is None


def test_a_stray_visit_on_a_quiet_day_does_not_end_it(owner, site):  # noqa: F811
    # Closed on two days of each week. Gone for a week, but for one visit on a closed day, the newest.
    Made(site, days=range(1, 80)).fill(
        lambda n: 1 if n == LAST else 0 if n < LAST + 7 or (n - LAST) % 7 in (0, 1) else 40
    )
    said = found(site, STOPPED)
    assert said and said.began == ago(LAST + 6) and said.figures[0].before == 200
    assert found(site, STOPPED, going=said) and found(site, VISITS) is None


def test_a_stop_that_comes_back_is_the_same_one(owner, site):  # noqa: F811
    # Three days without, one day back, and two without.
    Made(site, days=range(1, 80)).fill(lambda n: 0 if n in (3, 4, 6, 7, 8) else 40)
    first, between, then = (found(site, STOPPED, back=n) for n in (6, 5, 3))
    assert first and between is None and then and first.subject == then.subject
    assert then.began == ago(4)


def test_a_day_read_too_early_is_not_judged(owner, site):  # noqa: F811
    held = Made(site, days=range(1, 80))
    held.fill(lambda n: 40)
    assert newest(site) == ago(LAST)
    early = AnalyticsPart.objects.filter(day=ago(LAST))
    early.update(asked=timezone.now() - timedelta(days=LAST - 1))
    assert newest(site) == ago(LAST + 1)


def test_a_property_far_behind_is_said_and_one_import_isnt_enough_to(owner, site):  # noqa: F811
    imports = "analytics.imports"
    Held(site)
    other = Held(site, number="2")
    AnalyticsPart.objects.filter(property=other.p, day__gte=ago(12)).delete()
    assert found(site, imports) is None
    AnalyticsPart.objects.filter(property=other.p, day__gte=ago(14)).delete()
    said = found(site, imports)
    assert said and said.items[0].name == "Property 2" and "behind" in said.title


def test_a_site_quiet_on_the_same_days_each_week_has_not_stopped(owner, site):  # noqa: F811
    # The two newest days are always its quiet ones.
    Made(site, days=range(1, 80)).fill(lambda n: 0 if (n - LAST) % 7 in (0, 1) else 40)
    assert found(site, STOPPED) is None


def test_the_newest_day_is_one_every_property_has(owner, site):  # noqa: F811
    assert newest(site) is None
    Made(site)
    assert newest(site) == ago(LAST)
    other = Held(site, number="2")
    AnalyticsPart.objects.filter(property=other.p, day__gte=ago(6)).delete()
    assert newest(site) == ago(7)
    AnalyticsPart.objects.all().delete()
    assert newest(site) is None
    AnalyticsProperty.objects.update(imported_at=None)
    with pytest.raises(CannotSay):
        newest(site)


def test_a_sign_in_that_ended_is_said_at_once_and_a_failure_later(owner, site, monkeypatch):  # noqa: F811
    held = Held(site)
    imports = "analytics.imports"
    said = {held.p.id: (checks.upkeep.RECONNECT, True)}
    monkeypatch.setattr(checks.upkeep, "warnings", lambda *_: said)
    assert found(site, imports).title == "Reconnect your Google account"
    said[held.p.id] = ("It failed.", True)
    assert found(site, imports) is None
    AnalyticsProperty.objects.update(imported_at=timezone.now() - timedelta(hours=49))
    assert found(site, imports).what == "It failed."
    said[held.p.id] = (checks.upkeep.HIDDEN, False)
    assert found(site, imports) is None


def test_an_import_and_a_change_of_properties_have_the_checks_run(owner, fake, site):  # noqa: F811
    connect(owner, fake)
    fake.add(days={ago(3): [visit("/")]})
    use(owner, site, NUMBER)
    asked = Job.objects.filter(kind=runs.JOB_KIND)
    assert asked.count() == 1 and SiteCheck.objects.filter(site_id=site).count() == 4
    work()
    sources = [job.payload["source"] for job in asked.order_by("created")]
    assert sources == [properties.SOURCE] * 2
    assert asked.order_by("created").last().payload["anew"] is True
