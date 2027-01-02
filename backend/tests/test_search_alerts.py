"""The checks of a site's Search Console figures (docs/decisions/0211). Every address, search and number
here is made up."""

import random
from collections.abc import Callable
from datetime import date, timedelta

import pytest
from django.db import transaction
from django.utils import timezone

from accounts.models import hold_workspace
from alerts import runs
from alerts.models import Alert, SiteCheck
from alerts.registry import CHECKS, GOOD, LOOK, WATCH, CannotSay, Found, Going, Look
from briefs import jobs
from googledata import checks, importing, properties, upkeep
from googledata.models import (
    PageDay,
    Property,
    QueryDay,
    SearchAddress,
    SearchDay,
    SearchPart,
    SearchQuery,
    SiteProperty,
)
from sites.models import Page, PageUrl, Site, SitePage

from .test_search_console import WWW, site_for

pytestmark = pytest.mark.django_db(transaction=True)

TODAY = date(2026, 6, 28)
DAY = timedelta(days=1)
# Days back from today -> clicks, impressions.
Shape = Callable[[int], tuple[int, int]]


class Made:
    """A site with figures for as many days as asked."""

    def __init__(self, site: Site, days: int) -> None:
        self.site, self.days = site, days
        self.prop = Property.objects.create(
            workspace=site.workspace,
            site_url=WWW,
            level="workspace",
            first_asked_at=timezone.now(),
            imported_at=timezone.now(),
            looked_since=TODAY - days * DAY,
        )
        SiteProperty.objects.create(workspace=site.workspace, site=site, property=self.prop)
        SearchDay.objects.bulk_create(
            SearchDay(
                workspace=site.workspace,
                property=self.prop,
                day=TODAY - n * DAY,
                imported=timezone.now(),
                by_page=True,
            )
            for n in range(days)
        )

    def _address(self, path: str) -> int:
        text = f"{WWW}{path}"
        own = self.prop.id, self.site.workspace_id
        return importing._numbers(SearchAddress, *own, {text}, importing._address)[text]

    def page(self, path: str, shape: Shape) -> Page:
        found = importing._address(f"{WWW}{path}")
        own = {"workspace": self.site.workspace}
        now = timezone.now()
        page = Page.objects.create(**own, address=found["address"], first_seen=now, last_seen=now)
        PageUrl.objects.create(**own, page=page, key=found["key"], host=found["host"], path=found["path"])
        SitePage.objects.create(**own, site=self.site, page=page)
        at = self._address(path)
        rows = []
        for n in range(self.days):
            clicks, impressions = shape(n)
            if impressions:
                rows.append(
                    PageDay(
                        **own,
                        property=self.prop,
                        address_id=at,
                        day=TODAY - n * DAY,
                        country="",
                        clicks=clicks,
                        impressions=impressions,
                        position=5,
                    )
                )
        PageDay.objects.bulk_create(rows)
        return page

    def search(self, query: str, shape: Callable[[int], tuple[int, float] | None], clicks: int = 0) -> None:
        """Days back -> impressions and position, or None when it wasn't shown."""
        own = self.prop.id, self.site.workspace_id
        at = self._address("guide")
        asked = importing._numbers(SearchQuery, *own, {query}, lambda q: {"query": q})[query]
        QueryDay.objects.bulk_create(
            QueryDay(
                workspace=self.site.workspace,
                property=self.prop,
                address_id=at,
                query_id=asked,
                day=TODAY - n * DAY,
                country="aus",
                clicks=clicks,
                impressions=said[0],
                position=said[1],
            )
            for n in range(self.days)
            if (said := shape(n)) is not None
        )

    def lose(self, *back: int) -> None:
        """Those days never came in, though Google lists them."""
        days = [TODAY - n * DAY for n in back]
        for model in (SearchDay, PageDay, QueryDay):
            model.objects.filter(day__in=days).delete()
        SearchPart.objects.bulk_create(
            SearchPart(
                workspace=self.site.workspace,
                property=self.prop,
                source="web",
                kind="total",
                day=day,
                imported=timezone.now(),
            )
            for day in days
        )

    def look(self, name: str, back: int = 0, going: dict[str, Going] | None = None, **limits) -> list[Found]:
        check = CHECKS[f"search.{name}"]
        day = TODAY - back * DAY
        return check.run(Look(self.site.workspace, self.site, day, check.settings(**limits), going or {}))


@pytest.fixture
def make(owner) -> Callable[[int], Made]:
    return lambda days: Made(Site.objects.get(id=site_for(owner)), days)


def steady(clicks: int, impressions: int = 100) -> Shape:
    return lambda n: (clicks, impressions)


def since(n: int, now: tuple[int, int], before: tuple[int, int]) -> Shape:
    """One thing for the last `n` days, and another before."""
    return lambda back: now if back < n else before


def going(found: Found, since: date, status: str = "open") -> dict[str, Going]:
    items = [
        {"name": i.name, "figures": [{"name": f.name, "now": f.now, "before": f.before} for f in i.figures]}
        for i in found.items
    ]
    return {found.subject: Going(Alert.Status(status), found.began, since, found.members, [], items)}


# --- the whole site ------------------------------------------------------------------------


def test_clicks_that_fell_are_measured_against_a_usual_week(make):
    made = make(60)
    page = made.page("guide", since(7, (5, 100), (10, 100)))
    made.page("steady", steady(1))
    (found,) = made.look("clicks-fell")
    assert (found.title, found.severity, found.began) == ("Clicks fell 45%", LOOK, TODAY - 6 * DAY)
    assert (found.figures[0].now, found.figures[0].before) == (42, 77)
    assert found.what.startswith("Clicks from 22 June 2026 to 28 June 2026: 42.")
    assert [(i.page, i.figures[0].now, i.figures[0].before) for i in found.items] == [(page.id, 35, 70)]
    assert len(found.series) == 91 and found.series[-1].value == 6
    # There is nothing for those before the first day held. That isn't 0.
    assert found.series[0].value is None
    assert any("last year" in note for note in found.notes)
    assert made.look("impressions-fell") == []


def test_a_small_or_usual_fall_is_no_alert(make):
    made = make(60)
    # 14 clicks fewer of 21.
    made.page("small", since(7, (1, 100), (3, 100)))
    assert made.look("clicks-fell") == []
    assert len(made.look("clicks-fell", least=10)) == 1
    # As low as a week not long ago, so it is how the site goes.
    made.page("wavy", lambda n: (5, 100) if n < 7 else (3, 100) if 14 <= n < 21 else (20, 100))
    assert made.look("clicks-fell") == []


def test_last_years_dip_is_allowed_for(make):
    dip = {n for start in (0, 364) for n in range(start, start + 7)}
    made = make(420)
    made.page("guide", lambda n: (4, 100) if n in dip else (10, 100))
    assert made.look("clicks-fell") == []
    made.page("other", since(7, (0, 100), (10, 100)))
    (found,) = made.look("clicks-fell")
    assert any("last year at this time too" in note for note in found.notes)


def test_a_fall_lasts_until_it_is_well_on_its_way_back(make):
    made = make(120)
    # Down by half for 30 days, then most of the way back.
    made.page("guide", lambda n: (9, 100) if n < 7 else (5, 100) if n < 37 else (10, 100))
    (found,) = made.look("clicks-fell", back=30)
    now = going(found, TODAY - 30 * DAY)
    # The weeks before are low too by now. It is still measured from those before it began.
    assert made.look("clicks-fell", back=7) == []
    assert made.look("clicks-fell", back=7, going=now)[0].figures[0].before == 70
    assert made.look("clicks-fell", going=now) == []


def test_after_eight_weeks_it_is_how_things_are(make):
    made = make(120)
    made.page("guide", since(60, (5, 100), (10, 100)))
    (found,) = made.look("clicks-fell", back=53)
    now = going(found, TODAY - 53 * DAY)
    assert made.look("clicks-fell", back=10, going=now)
    assert made.look("clicks-fell", going=now) == []


def test_missing_days_are_never_a_fall(make):
    made = make(60)
    made.page("guide", steady(10))
    made.lose(3)
    with pytest.raises(CannotSay):
        made.look("clicks-fell")
    # One of the weeks before can be missing.
    assert made.look("clicks-fell", back=4) == []
    with pytest.raises(CannotSay):
        made.look("clicks-fell", back=45)


# --- pages ---------------------------------------------------------------------------------


def test_pages_losing_clicks_against_their_best(make):
    made = make(200)
    fell = made.page("fell", since(28, (2, 100), (6, 100)))
    made.page("steady", steady(6))
    made.page("small", since(28, (0, 100), (0, 100)))
    (found,) = made.look("pages-losing")
    assert (found.title, found.severity, found.subject) == ("1 page losing clicks", LOOK, "2026-06-28")
    assert [(i.page, i.figures[0].now, i.figures[0].before) for i in found.items] == [(fell.id, 56, 168)]
    assert found.members == [str(fell.id)]
    assert found.series[-1].value == 2 and found.series[-40].value == 6
    # One that is a small part of the site is only to watch.
    made.page("big", steady(100, 1000))
    assert made.look("pages-losing")[0].severity == WATCH
    Page.objects.filter(id=fell.id).update(excluded=True)
    assert made.look("pages-losing") == []


def test_a_dip_that_comes_every_year_is_left_out(make):
    made = make(487)
    made.page("season", lambda n: (2, 100) if n % 364 < 28 else (6, 100))
    assert made.look("pages-losing") == []
    # Down by two thirds as last year, and then by half again.
    made.page("worse", lambda n: (2, 100) if n < 28 else (4, 100) if 364 <= n < 392 else (12, 100))
    (found,) = made.look("pages-losing")
    assert [i.name for i in found.items] == [f"{WWW}worse"]
    assert not any("last year" in note for note in found.notes)


def test_a_missing_day_is_left_out_of_both_sides(make):
    made = make(120)
    made.page("steady", steady(2))
    made.lose(3, 4)
    assert made.look("pages-losing", percent=5, least=1) == []
    made.lose(5, 6)
    with pytest.raises(CannotSay):
        made.look("pages-losing")


def test_pages_that_begin_later_get_an_alert_of_their_own(make):
    made = make(200)
    first = made.page("first", since(40, (2, 100), (6, 100)))
    later = made.page("later", since(20, (0, 100), (6, 100)))
    (found,) = made.look("pages-losing", back=20)
    assert found.members == [str(first.id)]
    alerts = made.look("pages-losing", going=going(found, TODAY - 20 * DAY))
    assert [a.members for a in alerts] == [[str(first.id)], [str(later.id)]]


def test_a_page_that_stopped_appearing(make):
    made = make(60)
    gone = made.page("gone", since(7, (0, 0), (3, 20)))
    made.page("rare", since(7, (0, 0), (0, 3)))
    made.page("steady", steady(3))
    (found,) = made.look("pages-gone")
    assert (found.title, found.severity) == ("1 page stopped appearing in Google", LOOK)
    assert (found.items[0].page, found.items[0].figures[0].before) == (gone.id, 140)
    # It is no longer a page losing clicks as well.
    assert made.look("pages-losing") == []


def test_a_page_stays_gone_until_it_is_shown_again(make):
    made = make(120)
    made.page("gone", lambda n: (3, 20) if n < 3 or n >= 40 else (0, 0))
    (found,) = made.look("pages-gone", back=33)
    now = going(found, TODAY - 33 * DAY)
    assert made.look("pages-gone", back=5) == []
    assert made.look("pages-gone", back=5, going=now)[0].items[0].figures[0].before == 140
    assert made.look("pages-gone", going=now) == []


def test_nothing_is_gone_when_a_day_never_came_in(make):
    made = make(60)
    made.page("gone", since(7, (0, 0), (3, 20)))
    made.lose(2)
    with pytest.raises(CannotSay):
        made.look("pages-gone")


def test_pages_rising_fast(make):
    made = make(60)
    up = made.page("up", since(14, (6, 100), (2, 100)))
    # Back from a dip, which is no rise.
    made.page("back", lambda n: (1, 100) if 14 <= n < 28 else (6, 100))
    made.page("steady", steady(6))
    (found,) = made.look("pages-rising")
    assert (found.title, found.severity) == ("1 page rising fast", GOOD)
    assert [(i.page, i.figures[0].now, i.figures[0].before) for i in found.items] == [(up.id, 84, 28)]


# --- searches ------------------------------------------------------------------------------


def test_searches_that_left_the_top(make):
    made = make(60)
    made.search("left", lambda n: (10, 14.0) if n < 14 else (10, 6.0), clicks=1)
    made.search("vanished", lambda n: None if n < 14 else (10, 6.0))
    made.search("edge", lambda n: (10, 10.5) if n < 14 else (10, 9.8))
    made.search("rare", lambda n: (1, 14.0) if n < 14 else (1, 6.0))
    (found,) = made.look("searches-lost")
    assert (found.title, found.severity) == ("2 searches left the top 10", LOOK)
    assert {i.name: i.figures[0].now for i in found.items} == {"left": 14.0, "vanished": None}
    assert {i.figures[0].before for i in found.items} == {6.0}
    # The same number each day is no change, though one period is twice the other.
    (left,) = [i for i in found.items if i.name == "left"]
    assert left.figures[1].name == "Impressions a week" and left.figures[1].now == left.figures[1].before


def test_a_search_stays_lost_until_it_is_back_or_settled(make):
    made = make(150)
    made.search("left", lambda n: (10, 14.0) if n < 90 else (10, 6.0))
    (found,) = made.look("searches-lost", back=76)
    now = going(found, TODAY - 76 * DAY)
    assert made.look("searches-lost", back=30) == []
    assert made.look("searches-lost", back=30, going=now)[0].severity == WATCH
    assert made.look("searches-lost", back=20, going=now) == []


def test_searches_new_in_the_top(make):
    made = make(60)
    made.search("climbed", lambda n: (10, 7.0) if n < 14 else (10, 15.0))
    made.search("unseen", lambda n: (10, 7.0) if n < 14 else None)
    made.search("already", lambda n: (10, 7.0))
    (found,) = made.look("searches-new")
    assert (found.title, found.severity) == ("2 searches reached the top 10", GOOD)
    assert found.members == ["climbed", "unseen"]


def test_nothing_is_new_with_too_few_days_to_know(make):
    made = make(30)
    made.search("unseen", lambda n: (10, 7.0))
    with pytest.raises(CannotSay):
        made.look("searches-new")


# --- the data itself -----------------------------------------------------------------------


def test_a_sign_in_that_ended_is_said_at_once_and_a_failed_import_only_after_a_while(make, monkeypatch):
    made = make(1)
    said = {}
    monkeypatch.setattr(upkeep, "warnings", lambda workspace, found: said)
    assert made.look("imports") == []
    said[made.prop.id] = upkeep.RECONNECT
    (found,) = made.look("imports")
    assert (found.title, found.severity, found.what) == (
        "Reconnect your Google account",
        LOOK,
        upkeep.RECONNECT,
    )
    assert found.items[0].name == WWW
    said[made.prop.id] = "Google didn't answer."
    assert made.look("imports") == []
    Property.objects.update(imported_at=timezone.now() - timedelta(hours=49))
    assert made.look("imports")[0].title == "Search Console import stopped"


def test_every_check_is_registered_and_says_how_it_decides():
    ours = [c for c in CHECKS.values() if c.source == properties.SOURCE and c.listed]
    assert len(ours) == 8 and all(c.about and c.title for c in ours)
    assert all(f.title for c in ours for f in c.settings.model_fields.values())
    assert [c.name for c in ours if c.every_look] == ["search.imports"]
    assert checks.CHANCE == 3


# --- noise ---------------------------------------------------------------------------------


def test_a_small_steady_site_gets_no_alerts(make):
    """Three months of a site with about 6 clicks a day, whose figures only ever change by chance and by
    the day of the week."""
    chance = random.Random(4)
    made = make(400)

    def by_chance(clicks: float) -> Shape:
        def on(n: int) -> tuple[int, int]:
            quiet = 0.5 if (TODAY - n * DAY).weekday() >= 5 else 1.2
            shown = max(round(chance.gauss(clicks * 30 * quiet, (clicks * 30 * quiet) ** 0.5 * 2)), 1)
            return sum(chance.random() < 1 / 30 for _ in range(shown)), shown

        return on

    for path, clicks in {"guide": 3, "a": 1.5, "b": 1, "c": 0.5}.items():
        made.page(path, by_chance(clicks))
    names = ("clicks-fell", "impressions-fell", "pages-losing", "pages-gone", "pages-rising")
    said = [(name, back) for back in range(0, 90, 3) for name in names if made.look(name, back=back)]
    assert said == []


def look_each_day(made: Made, *backs: int) -> None:
    """As if the figures came in day by day, up to each of those days."""
    for back in backs:
        SearchDay.objects.all().delete()
        SearchDay.objects.bulk_create(
            SearchDay(
                workspace=made.site.workspace,
                property=made.prop,
                day=TODAY - n * DAY,
                imported=timezone.now(),
                by_page=True,
            )
            for n in range(back, made.days)
        )
        with transaction.atomic():
            hold_workspace(made.site.workspace_id)
            runs.queue(made.site.workspace, [made.site.id], properties.SOURCE)
        while jobs.run_next(jobs.ALERT_KINDS):
            pass
        assert not SiteCheck.objects.filter(unsure=runs.BROKE).exists()


def test_a_page_that_was_tiny_last_year_can_lose_clicks(make):
    made = make(540)
    # 3 in the same four weeks last year, and 2 the four before. It grew, and then fell by most of it.
    made.page("guide", lambda n: (1, 40) if n < 28 else (10, 100) if n < 170 else (n % 14 == 0, 10))
    (found,) = made.look("pages-losing")
    assert found.figures[1].before - found.figures[1].now > 200


def test_a_page_that_is_only_months_old_can_lose_clicks(make):
    made = make(300)
    made.page("new", lambda n: (2, 40) if n < 28 else (10, 100) if n < 110 else (0, 0))
    assert len(made.look("pages-losing")) == 1


def test_a_page_back_from_one_good_month_is_not_losing(make):
    made = make(200)
    made.page("spike", lambda n: (9, 100) if 28 <= n < 56 else (4, 100))
    assert made.look("pages-losing") == []


def test_a_page_a_little_under_last_years_low_season_is_not_losing(make):
    # Its best was five months ago, which Google no longer has for last year.
    made = make(420)
    dips = lambda n: (3, 100) if n < 28 else (n // 28 * 7, 300)  # noqa: E731
    made.page("season", lambda n: (4, 100) if 364 <= n < 392 else (8, 100) if n >= 392 else dips(n))
    assert made.look("pages-losing") == []
    # Last year there was no dip from the month before.
    made.page("other", lambda n: (4, 100) if n >= 364 else (3, 100) if n < 28 else (30 + (n >= 140), 300))
    assert len(made.look("pages-losing")[0].members) == 1


def test_a_page_whose_last_week_is_back_is_not_losing(make):
    made = make(140)
    made.page("back", lambda n: (0, 0) if 8 <= n < 24 else (10, 100))
    assert made.look("pages-losing") == []


def test_a_page_that_is_back_is_not_losing_for_the_weeks_it_was_away(make):
    made = make(140)
    made.page("guide", lambda n: (0, 0) if 8 <= n < 22 else (10, 100))
    look_each_day(made, 15, 9, 4, 0)
    (gone,) = Alert.objects.filter(check_name__contains="pages")
    assert (gone.check_name, gone.status) == ("search.pages-gone", "resolved")


def test_a_run_of_short_days_now_is_not_how_the_site_is_counted(make):
    made = make(130)
    made.page("guide", since(9, (1, 10), (10, 100)))
    SearchDay.objects.filter(day__gt=TODAY - 9 * DAY).update(short=1)
    with pytest.raises(CannotSay):
        made.look("clicks-fell")
    # It was so before as well, now and then: then it is.
    SearchDay.objects.filter(day__in=[TODAY - n * DAY for n in range(30, 118, 7)]).update(short=1)
    assert len(made.look("clicks-fell")) == 1


def test_a_page_that_fades_and_then_vanishes_keeps_its_alert(make):
    made = make(120)
    # Too few in the last weeks to be said to have stopped appearing.
    fading = {0: (0, 0), 1: (0, 4), 2: (1, 17), 3: (3, 43)}
    made.page("guide", lambda n: fading.get(n // 7, (10, 100)))
    look_each_day(made, 14, 7, 3, 0)
    assert Alert.objects.get(check_name="search.pages-losing").status == "open"
    assert not Alert.objects.filter(check_name="search.pages-gone").exists()


def test_a_page_said_to_be_gone_is_not_also_losing(make):
    made = make(120)
    made.page("guide", since(7, (0, 0), (10, 100)))
    look_each_day(made, 0)
    assert [a.check_name for a in Alert.objects.filter(check_name__contains="pages")] == ["search.pages-gone"]


def test_many_pages_stay_gone_past_those_listed(make, monkeypatch):
    monkeypatch.setattr(runs, "ITEMS_KEPT", 2)
    made = make(80)
    pages = [made.page(f"p{n}", since(27, (0, 0), (1, 20))) for n in range(5)]
    # Shown twice since, which isn't being back.
    PageDay.objects.create(
        workspace=made.site.workspace,
        property=made.prop,
        address_id=made._address("p0"),
        day=TODAY,
        country="",
        clicks=0,
        impressions=2,
        position=50,
    )
    look_each_day(made, 20, 10, 0)
    (gone,) = Alert.objects.filter(check_name="search.pages-gone")
    assert (gone.status, len(gone.members), len(gone.items)) == ("open", len(pages), 2)
    assert gone.items[0]["figures"][0]["before"] == 140


def test_a_second_fall_after_eight_weeks_is_another_alert(make):
    made = make(200)
    made.page("guide", lambda n: (3, 100) if n < 13 else (10, 100) if n < 76 else (20, 100))
    look_each_day(made, 69, 40, 20, 12, 9, 6, 5, 4, 3, 0)
    fell = Alert.objects.filter(check_name="search.clicks-fell").order_by("created")
    assert [(a.status, a.returned) for a in fell] == [("resolved", 0), ("open", 0)]


def test_a_chart_leaves_out_days_that_are_not_known(make):
    made = make(80)
    made.page("guide", since(14, (10, 100), (2, 100)))
    made.page("gone", since(7, (0, 0), (2, 100)))
    made.lose(60)
    for name in ("pages-rising", "pages-gone"):
        (found,) = made.look(name)
        points = {p.day: p.value for p in found.series}
        assert points[TODAY - 60 * DAY] is None and points[TODAY - 85 * DAY] is None
        assert points[TODAY - 50 * DAY] == (2 if name == "pages-rising" else 100)


def test_a_search_that_vanished_stays_lost_for_eight_weeks_with_its_old_figures(make):
    made = make(150)
    made.search("lost", lambda n: None if n < 50 else (10, 4.0), clicks=1)
    (found,) = made.look("searches-lost", back=36)
    (still,) = made.look("searches-lost", going=going(found, TODAY - 36 * DAY))
    assert still.members == ["lost"] and still.severity == found.severity == LOOK
    assert still.items[0].figures[0].before == found.items[0].figures[0].before == 4


def test_a_search_that_nearly_vanished_is_lost(make):
    made = make(60)
    made.search("faded", lambda n: (1, 45.0) if n < 5 else None if n < 14 else (10, 4.0))
    assert made.look("searches-lost")[0].members == ["faded"]


def test_scattered_gaps_are_not_an_all_clear(make):
    made = make(200)
    made.page("guide", since(28, (2, 100), (10, 100)))
    made.lose(0, 1, 2, 31, 32, 33, 62, 63, 64)
    with pytest.raises(CannotSay):
        made.look("pages-losing")


def test_a_day_cut_short_is_not_compared(make):
    made = make(80)
    made.page("guide", steady(10))
    SearchDay.objects.filter(day=TODAY - DAY).update(short=1)
    with pytest.raises(CannotSay):
        made.look("clicks-fell")


def test_no_new_figures_is_said_though_imports_finish(make, monkeypatch):
    made = make(1)
    monkeypatch.setattr(upkeep, "warnings", lambda *_: {made.prop.id: upkeep.BEHIND.format(day="1 June")})
    assert made.look("imports")[0].title == "No new data from Google"


def test_through_the_engine_a_problem_is_one_alert_until_it_is_over(make):
    made = make(120)
    made.page("guide", lambda n: (5, 100) if 20 <= n < 40 else (10, 100))
    for back in (33, 30, 25, 10):
        SearchDay.objects.all().delete()
        SearchDay.objects.bulk_create(
            SearchDay(
                workspace=made.site.workspace,
                property=made.prop,
                day=TODAY - n * DAY,
                imported=timezone.now(),
                by_page=True,
            )
            for n in range(back, 120)
        )
        with transaction.atomic():
            hold_workspace(made.site.workspace_id)
            runs.queue(made.site.workspace, [made.site.id], properties.SOURCE)
        while jobs.run_next(jobs.ALERT_KINDS):
            pass
        fell = Alert.objects.get(check_name="search.clicks-fell")
        assert fell.status == ("resolved" if back == 10 else "open")
        assert not SiteCheck.objects.filter(unsure=runs.BROKE).exists()
    assert (fell.since, fell.day) == (TODAY - 33 * DAY, TODAY - 25 * DAY)
