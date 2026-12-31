"""Low CTR for its position, and Pages losing clicks: docs/decisions/0151. Everything is made up."""

from datetime import UTC, datetime, time, timedelta

import pytest
from django.utils import timezone

from googledata import clickrate, history, opportunities
from googledata.models import Kind, PageDay, Property, SearchDay, SearchPart, Source
from reports import registry
from reports.losing_clicks import is_beyond_chance, is_seasonal
from sites.limits import Limits
from sites.models import PageUrl, Site, SiteScope

from .test_reports import database, get
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

LOW, FALLS = "/low-ctr", "/losing-clicks"
MONTH = DAY * 28

# --- the usual CTR, with no database ---------------------------------------------------------


def test_a_few_searches_for_the_sites_own_name_dont_raise_the_usual_ctr():
    others = [(3.0, 10, 100)] * 9
    curve = clickrate.usual([*others, (3.0, 9000, 10_000)])
    assert curve == {3: 0.1}
    # One fewer and nothing is said.
    assert clickrate.usual(others) == {}


def test_between_two_positions_the_usual_ctr_is_between_theirs():
    curve = {2: 0.2, 3: 0.1}
    assert clickrate.usual_at(curve, 2.0) == 0.2
    assert clickrate.usual_at(curve, 2.5) == pytest.approx(0.15)
    # Only one is known, so it is that one's, and only as far as it reaches.
    assert clickrate.usual_at(curve, 3.4) == 0.1
    assert clickrate.usual_at(curve, 3.5) is None


# --- low CTR ---------------------------------------------------------------------------------


@database
def test_searches_clicked_far_less_than_the_sites_others(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    usual = [(FLIGHTS, f"flight {n}", 20, 200, 3.0) for n in range(10)]
    low = (HOTELS, "low", 20, 400, 3.0)
    fine = (HOTELS, "fine", 21, 400, 3.0)
    chance = (HOTELS, "chance", 0, 99, 3.0)
    hold(site, SITE, {NEWEST: [*usual, low, fine, chance]})
    said = get(client, site, LOW)
    assert [(r["name"], r["values"]["missed"], r["values"]["usual"]) for r in said["rows"]] == [
        ("low", 20, 0.1)
    ]
    assert said["card"]["value"] == 20 and said["card"] == get(client, site, f"{LOW}/card")
    assert "where about 40 would be usual" in said["rows"][0]["why"]
    # What can't be seen is said, on the row as well.
    assert "AI Overview" in said["rows"][0]["why"] and "AI Overview" in said["left_out"][0]
    assert said["rows"][0]["page"]["id"] == str(by_path("/au/hotels").id)


@database
def test_a_small_site_has_no_usual_ctr(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "flights", 3, 40, 3.0)] for n in range(28)})
    said = get(client, site, LOW)
    assert (said["rows"], said["card"]["value"]) == ([], None)
    assert "Too few searches" in said["card"]["sentence"] and "Too little data" in said["empty"]


@database
@pytest.mark.parametrize(("position", "ctr"), [(15.0, 20), (8.0, 4)])
def test_no_search_could_be_judged(fixture_site, position, ctr):  # noqa: F811
    """It is only known too far down, or for searches too few click on anyway. Neither is a clean bill."""
    client, site, _, _ = fixture_site
    usual = [(FLIGHTS, f"flight {n}", ctr, 200, position) for n in range(10)]
    hold(site, SITE, {NEWEST: [*usual, (HOTELS, "low", 0, 400, 2.0)]})
    said = get(client, site, LOW)
    assert (said["card"]["value"], said["rows"]) == (None, [])


@pytest.mark.parametrize("limits", [Limits(close_impressions=1), Limits(losing_percent=0.5)])
def test_a_sites_own_limits_can_always_be_used(limits):
    for report in registry.all_():
        assert report.read(report.usual(limits), limits) == report.usual(limits)


# --- falls, with no database -----------------------------------------------------------------


def test_a_fall_is_judged_as_opportunities_does():
    limits = Limits()
    assert [opportunities.least_lost(n, limits) for n in (10, 140, 10_000)] == [5, 7, 10]
    assert opportunities.has_fallen(50, 40, 10, 20) and not opportunities.has_fallen(51, 41, 10, 20)


@pytest.mark.parametrize(
    ("before", "now", "listed"),
    [(17, 6, False), (17, 3, True), (30, 8, True), (1000, 850, True), (1000, 900, False), (5, 5, False)],
)
def test_ups_and_downs_arent_a_fall(before, now, listed):
    assert is_beyond_chance(before, now) is listed


@pytest.mark.parametrize(
    ("now", "last_year", "seasonal"),
    [
        (50, 50, True),
        (41, 50, True),
        (40, 50, False),
        (90, 50, True),
        # It had only just begun, so last year says nothing.
        (101, 50, False),
        (50, 0, False),
        (50, None, False),
    ],
)
def test_no_lower_than_last_year_is_seasonal(now, last_year, seasonal):
    assert is_seasonal(now, last_year, 20) is seasonal


# --- pages losing clicks ---------------------------------------------------------------------


def spread(site: dict, months: dict[str, list[int]], without=()) -> None:
    """Each page's clicks in each 28 days back from the newest, all on that month's last day but one."""
    count = max(len(clicks) for clicks in months.values())
    days = {NEWEST - DAY * n: [(FLIGHTS, "quiet", 0, 1, 1.0)] for n in range(28 * count)}
    for page, found in months.items():
        for n, clicks in enumerate(found):
            days[NEWEST - DAY - MONTH * n].append((page, "found", clicks, clicks * 10, 5.0))
    hold(site, SITE, {day: rows for day, rows in days.items() if day not in without})


@database
def test_a_page_is_set_beside_its_own_best_month(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [40, 60, 200, 90], HOTELS: [50, 52, 55, 51]})
    said = get(client, site, FALLS)
    assert [(r["name"], r["values"]) for r in said["rows"]] == [
        (
            FLIGHTS,
            {
                "lost": 160,
                "clicks": 40,
                "best": 200,
                "when": (NEWEST - MONTH * 3 + DAY).isoformat(),
                "last_year": None,
                "position": said["rows"][0]["values"]["position"],
            },
        )
    ]
    assert said["card"] == {
        "value": 160,
        "kind": "count",
        "label": "clicks below their best",
        "sentence": "1 page is well down on its best 28 days.",
    }
    assert "Its best was 200, from 7 January 2026 to 3 February 2026." in said["rows"][0]["why"]
    assert "this could be seasonal" in said["rows"][0]["why"]
    assert "last_year" not in [c["key"] for c in said["columns"]]
    assert said["rows"][0]["page"]["id"] == str(by_path("/au/flights").id)
    assert said["card"] == get(client, site, f"{FALLS}/card")
    # Its dates are its own, whatever is asked.
    assert said["report"]["dates"] is False and said["on"] == "page"
    assert get(client, site, FALLS, range="91")["rows"] == said["rows"]


@database
def test_seasonal_dips_are_left_out_and_counted(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    summer = [50, 60, 80, 120, 200, 400, 420, 300, 150, 90, 70, 60, 55, 52]
    falling = [50, *[200] * 13]
    spread(site, {FLIGHTS: summer, HOTELS: falling})
    said = get(client, site, FALLS)
    assert [r["name"] for r in said["rows"]] == [HOTELS]
    assert said["rows"][0]["values"]["last_year"] == 200
    assert said["card"]["sentence"] == "1 page is well down on its best 28 days. 1 more looks seasonal."
    assert "1 page is left out as seasonal" in said["left_out"][0]
    shown = get(client, site, FALLS, settings={"seasonal": "in"})
    assert [r["name"] for r in shown["rows"]] == [FLIGHTS, HOTELS]
    assert "looks seasonal" in shown["rows"][0]["why"] and "seasonal" not in shown["card"]["sentence"]


def lose(site: dict, days: set) -> None:
    """Google gave a total for these days, and the figures by page never came."""
    row = Site.objects.get(id=site["id"])
    prop = SearchDay._base_manager.filter(workspace=row.workspace).first().property
    PageDay._base_manager.filter(property=prop, day__in=days).delete()
    SearchDay._base_manager.filter(property=prop, day__in=days).delete()
    own = {"workspace": row.workspace, "property": prop, "source": Source.WEB, "kind": Kind.TOTAL}
    SearchPart.objects.bulk_create([SearchPart(**own, day=day, imported=timezone.now()) for day in days])


@database
def test_a_missing_day_is_not_a_fall(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [100, 100, 100]})
    lose(site, {NEWEST - DAY})
    said = get(client, site, FALLS)
    assert (said["rows"], said["card"]["value"]) == ([], 0)
    assert "1 of the last 28 days hasn't come in" in said["left_out"][-1]


@database
def test_too_few_days_are_in_to_tell(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [0, 100, 100]})
    lose(site, {NEWEST - DAY * n for n in range(1, 11)})
    said = get(client, site, FALLS)
    assert (said["rows"], said["card"]["value"], said["empty"]) == (
        [],
        None,
        "Too little has come in to tell",
    )
    assert said["card"] == get(client, site, f"{FALLS}/card")


@database
def test_a_gap_last_year_isnt_a_season(fixture_site):  # noqa: F811
    """Without those days last year looks as low as now, and it wasn't."""
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [50, *[200] * 13]})
    lose(site, {NEWEST - DAY - MONTH * 13})
    (row,) = get(client, site, FALLS)["rows"]
    assert (row["values"]["last_year"], row["values"]["lost"]) == (None, 150)
    assert "isn't known in full" in row["why"]


@database
def test_a_gap_in_one_property_is_only_its_pages(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(FLIGHTS, "flights", 2 if n < 28 else 10, 50, 5.0)] for n in range(84)}
    hold(site, f"{SITE}au/", days)
    row = Site.objects.get(id=site["id"])
    SiteScope.objects.create(workspace=row.workspace, site=row, host="example.com", path="/nz")
    # It stopped coming in 40 days ago.
    other = "https://example.com/nz/hotels"
    hold(site, f"{SITE}nz/", {NEWEST - DAY * n: [(other, "hotels", 10, 50, 5.0)] for n in range(40, 84)})
    said = get(client, site, FALLS)
    assert [(r["name"], r["values"]["lost"]) for r in said["rows"]] == [(FLIGHTS, 224)]
    assert "in the last 28 days" in said["rows"][0]["why"]
    assert "1 page isn't judged" in said["left_out"][-1]


@database
@pytest.mark.parametrize("broad", ["sc-domain:example.com", SITE])
@pytest.mark.parametrize("behind", ["broad", "narrow"])
def test_what_one_property_lacks_another_can_have(fixture_site, broad, behind):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(FLIGHTS, "flights", 2 if n < 28 else 10, 50, 5.0)] for n in range(84)}
    old = {day: rows for day, rows in days.items() if day <= NEWEST - DAY * 40}
    hold(site, f"{SITE}au/", days if behind == "broad" else old)
    hold(site, broad, days if behind == "narrow" else old)
    said = get(client, site, FALLS)
    assert [(r["name"], r["values"]["lost"]) for r in said["rows"]] == [(FLIGHTS, 224)]
    assert not any("judged" in line or "come in" in line for line in said["left_out"])


@database
def test_a_day_no_property_has_is_missing_whoever_stopped(fixture_site):  # noqa: F811
    """One stopped, which the other makes up for, but for the days that one never got the pages of."""
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(FLIGHTS, "flights", 10, 50, 5.0)] for n in range(112)}
    hold(site, SITE, days)
    lose(site, {NEWEST - DAY * n for n in range(3, 10)})
    hold(site, f"{SITE}au/", {day: rows for day, rows in days.items() if day <= NEWEST - DAY * 40})
    said = get(client, site, FALLS)
    assert (said["rows"], said["card"]["value"]) == ([], 0)
    assert "Up to 7 of the last 28 days haven't come in" in said["left_out"][-1]


@database
def test_a_quiet_day_is_not_missing_because_another_property_stopped(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    row = Site.objects.get(id=site["id"])
    SiteScope.objects.create(workspace=row.workspace, site=row, host="example.com", path="/nz")
    days = {NEWEST - DAY * n: [(FLIGHTS, "flights", 2 if n < 28 else 10, 50, 5.0)] for n in range(112)}
    quiet = {NEWEST - DAY * n for n in (5, 33, 61, 89)}
    hold(site, f"{SITE}au/", {day: rows for day, rows in days.items() if day not in quiet})
    old = {NEWEST - DAY * n: [("https://example.com/nz/hotels", "x", 5, 50, 5.0)] for n in range(100, 112)}
    hold(site, f"{SITE}nz/", old)
    said = get(client, site, FALLS)
    assert [(r["name"], r["values"]["lost"]) for r in said["rows"]] == [(FLIGHTS, 216)]
    assert "1 page isn't judged" in said["left_out"][-1]


@database
def test_a_property_a_few_days_behind_is_not_a_fall(fixture_site, monkeypatch):  # noqa: F811
    """Its newest days are too new to say it was never asked, but the other has them."""
    client, site, _, _ = fixture_site
    monkeypatch.setattr("googledata.figures.google_today", lambda: NEWEST + DAY * 2)
    row = Site.objects.get(id=site["id"])
    SiteScope.objects.create(workspace=row.workspace, site=row, host="example.com", path="/nz")
    hold(site, f"{SITE}au/", {NEWEST - DAY * n: [(FLIGHTS, "x", 100, 500, 5.0)] for n in range(112)})
    other = "https://example.com/nz/hotels"
    days = {NEWEST - DAY * n: [(other, "x", 88 if n < 28 else 100, 500, 5.0)] for n in range(3, 112)}
    prop = hold(site, f"{SITE}nz/", days)
    Property._base_manager.filter(id=prop.id).update(
        looked_since=NEWEST - DAY * 200,
        imported_at=datetime.combine(NEWEST - DAY, time(12), tzinfo=UTC),
    )
    said = get(client, site, FALLS)
    assert (said["rows"], said["card"]["value"]) == ([], 0)
    assert "Up to 3 of the last 28 days haven't come in" in said["left_out"][-1]


@database
def test_a_page_with_no_whole_month_before_isnt_judged(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [20, 200]})
    lose(site, {NEWEST - DAY * 40})
    said = get(client, site, FALLS)
    assert (said["rows"], said["card"]["value"], said["empty"]) == (
        [],
        None,
        "Too little has come in to tell",
    )
    assert "1 page isn't judged" in said["left_out"][-1]


@database
def test_a_gap_at_one_of_a_pages_addresses_is_not_a_fall(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    where = {"host": "example.com", "path": "/au/flights/"}
    PageUrl.objects.create(workspace=page.workspace, page=page, key="example.com/au/flights/", **where)
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "flights", 6, 50, 5.0)] for n in range(84)})
    other = "http://example.com/au/flights/"
    old = {NEWEST - DAY * n: [(other, "flights", 4, 50, 5.0)] for n in range(40, 84)}
    hold(site, "http://example.com/", old)
    said = get(client, site, FALLS)
    assert (said["rows"], said["card"]["value"]) == ([], None)


@database
def test_a_fall_from_before_last_year_isnt_a_season(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [50] * 14 + [400] * 3})
    (row,) = get(client, site, FALLS)["rows"]
    assert row["values"]["lost"] == 350 and "seasonal" not in row["why"]


@database
def test_a_page_with_two_addresses_is_one_page(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    key = "example.com/au/flights/"
    PageUrl.objects.create(
        workspace=page.workspace, page=page, key=key, host="example.com", path="/au/flights/"
    )
    spread(site, {FLIGHTS: [20, 0, 0], f"{FLIGHTS}/": [0, 150, 0], "https://example.com/au/gone": [0, 80, 0]})
    said = get(client, site, FALLS)
    assert [(r["name"], r["values"]["lost"]) for r in said["rows"]] == [
        (f"{FLIGHTS}/", 130),
        ("https://example.com/au/gone", 80),
    ]
    # One that isn't among the site's pages has nothing to optimize, and is still said.
    assert [bool(r["page"]) for r in said["rows"]] == [True, False]


@database
def test_a_month_of_figures_is_too_few(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [100]})
    said = get(client, site, FALLS)
    assert (said["card"]["value"], said["rows"]) == (None, [])
    assert "at least 56 days" in said["card"]["sentence"]


def test_months_are_whole_and_newest_first():
    first = NEWEST - timedelta(days=60)
    assert history.months(first, NEWEST) == [
        (NEWEST - DAY * 27, NEWEST),
        (NEWEST - DAY * 55, NEWEST - DAY * 28),
    ]
