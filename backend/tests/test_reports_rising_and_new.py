"""Rising pages, Steady pages, and New and lost: docs/decisions/0153. Everything is made up."""

import pytest

from googledata.models import Property
from reports.rising import has_risen
from reports.steady import is_steady
from sites.models import Site, SiteScope

from .test_opportunities import CARS
from .test_reports import database, get
from .test_reports_ctr_and_falls import MONTH, lose, spread
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

RISING, STEADY = "/rising-pages", "/steady-pages"
SEARCHES, PAGES = "/new-and-lost-searches", "/new-and-lost-pages"
GONE = "https://example.com/au/gone"


# --- the rules, with no database -------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "usual", "risen"),
    # A small site's page going from 10 to 20 is chance, and from 10 to 30 isn't.
    [(20, 10, False), (30, 10, True), (9, 0, True), (8, 0, False), (1190, 1000, False), (1200, 1000, True)],
)
def test_a_rise_is_more_than_chance(now, usual, risen):
    assert has_risen(now, usual, 3, 5, 20) is risen


def test_one_month_before_says_less_than_three():
    assert has_risen(27, 10, 3, 5, 20) and not has_risen(27, 10, 1, 5, 20)


def test_few_clicks_vary_by_more_than_the_percentage():
    assert is_steady([9, 14, 7], 20) and not is_steady([9, 18, 3], 20)
    assert is_steady([1000, 1190, 810], 20) and not is_steady([1000, 1300, 700], 20)


# --- rising ----------------------------------------------------------------------------------


@database
def test_pages_up_on_the_months_before(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    # Cars is only up on one bad month.
    spread(site, {FLIGHTS: [90, 30, 50, 40], CARS: [90, 10, 90, 90], HOTELS: [40]})
    said = get(client, site, RISING)
    assert [(r["name"], r["values"]["gained"], r["values"]["usual"]) for r in said["rows"]] == [
        (FLIGHTS, 50, 40),
        (HOTELS, 40, 0),
    ]
    assert said["card"]["value"] == 90 and said["card"] == get(client, site, f"{RISING}/card")
    assert "averaged 40 in the 3 months before" in said["rows"][0]["why"]
    assert "It had none in the 3 months before" in said["rows"][1]["why"]
    assert said["rows"][0]["page"]["id"] == str(by_path("/au/flights").id)


@database
def test_a_rise_at_this_time_last_year_is_said(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [200, *[50] * 12, 200, *[50] * 3]})
    (row,) = get(client, site, RISING)["rows"]
    assert "rose at this time last year too" in row["why"]


@database
def test_a_gap_before_is_not_a_rise(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [100, 100, 100, 100]})
    # The clicks of a month are all on its newest day.
    lose(site, {NEWEST - MONTH * n for n in (1, 2)})
    said = get(client, site, RISING)
    assert (said["rows"], said["card"]["value"]) == ([], 0)


# --- steady ----------------------------------------------------------------------------------


@database
def test_pages_that_stayed_level(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [100, 110, 90, 100, 105, 95], CARS: [100, 90, 80, 60, 50, 40], HOTELS: [3] * 6})
    said = get(client, site, STEADY)
    (row,) = said["rows"]
    assert (row["name"], row["values"]["average"], row["values"]["lowest"]) == (FLIGHTS, 100, 90)
    assert (said["card"]["value"], said["card"]["label"]) == (1, "steady page")
    assert said["card"]["sentence"] == "Level for 6 months. It gets 49% of the clicks."
    # A lower bar takes in what a small site has.
    lower = get(client, site, STEADY, settings={"clicks": 2})
    assert {r["name"] for r in lower["rows"]} == {FLIGHTS, HOTELS}


@database
def test_two_months_are_too_few_to_be_steady(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [100, 100]})
    said = get(client, site, STEADY)
    assert (said["rows"], said["card"]["value"]) == ([], None)
    assert "84 days" in said["empty"]


# --- new and lost ----------------------------------------------------------------------------


def before_and_after(site: dict) -> None:
    days = {NEWEST - DAY * n: [(FLIGHTS, "always", 1, 20, 5.0)] for n in range(84)}
    days[NEWEST - DAY * 2] += [(HOTELS, "new", 3, 12, 6.0), (FLIGHTS, "back", 1, 11, 6.0)]
    days[NEWEST - DAY * 30] += [(GONE, "lost", 4, 15, 7.0), (FLIGHTS, "rare", 0, 9, 7.0)]
    days[NEWEST - DAY * 60] += [(FLIGHTS, "back", 1, 11, 6.0)]
    hold(site, SITE, days)


@database
def test_searches_that_are_new_and_lost(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    before_and_after(site)
    said = get(client, site, SEARCHES)
    assert [(r["name"], r["values"]["what"], r["values"]["impressions"]) for r in said["rows"]] == [
        ("lost", "Lost", 15),
        ("new", "New", 12),
        ("back", "New", 11),
    ]
    why = {r["name"]: r["why"] for r in said["rows"]}
    assert "It isn't in any figures from before then" in why["new"]
    seen = NEWEST - DAY * 60
    assert f"it was last shown on {seen.day} {seen:%B %Y}" in why["back"]
    last = NEWEST - DAY * 30
    assert f"The last day was {last.day} {last:%B %Y}" in why["lost"]
    # The page is the one it was shown with, whichever dates those are.
    assert {r["name"]: r["address"] for r in said["rows"]} == {"lost": GONE, "new": HOTELS, "back": FLIGHTS}
    assert (said["card"]["value"], said["card"]["sentence"]) == (2, "1 was lost.")
    assert said["card"] == get(client, site, f"{SEARCHES}/card")
    only = get(client, site, SEARCHES, settings={"show": "lost", "impressions": 1})
    assert {r["name"] for r in only["rows"]} == {"lost", "rare"} and only["card"]["value"] == 2


@database
def test_pages_that_are_new_and_lost(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    before_and_after(site)
    said = get(client, site, PAGES)
    assert [(r["name"], r["values"]["what"]) for r in said["rows"]] == [(GONE, "Lost"), (HOTELS, "New")]
    assert said["card"] == get(client, site, f"{PAGES}/card")


@database
def test_a_search_in_two_properties_is_one_search(fixture_site):  # noqa: F811
    """One of them has it now and the other had it before, so it is neither."""
    client, site, _, _ = fixture_site
    row = Site.objects.get(id=site["id"])
    SiteScope.objects.create(workspace=row.workspace, site=row, host="example.com", path="/nz")
    quiet = {NEWEST - DAY * n: [(FLIGHTS, "always", 1, 20, 5.0)] for n in range(56)}
    quiet[NEWEST - DAY] += [(FLIGHTS, "moved", 1, 20, 5.0)]
    hold(site, f"{SITE}au/", quiet)
    other = "https://example.com/nz/hotels"
    old = {NEWEST - DAY * n: [(other, "always", 1, 20, 5.0)] for n in range(56)}
    old[NEWEST - DAY * 40] += [(other, "moved", 1, 20, 5.0)]
    hold(site, f"{SITE}nz/", old)
    assert get(client, site, SEARCHES)["rows"] == []


@database
def test_what_is_not_in_yet_is_not_lost(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    row = Site.objects.get(id=site["id"])
    SiteScope.objects.create(workspace=row.workspace, site=row, host="example.com", path="/nz")
    hold(site, f"{SITE}au/", {NEWEST - DAY * n: [(FLIGHTS, "always", 1, 20, 5.0)] for n in range(84)})
    other = "https://example.com/nz/hotels"
    hold(site, f"{SITE}nz/", {NEWEST - DAY * n: [(other, "hotels", 9, 20, 5.0)] for n in range(30, 84)})
    said = get(client, site, SEARCHES)
    assert (said["rows"], said["card"]["value"]) == ([], None)
    # Each page is in a part of its own, so the others can still be told.
    said = get(client, site, PAGES)
    assert (said["rows"], said["card"]["value"]) == ([], 0)
    assert "1 page can't be judged yet" in said["card"]["sentence"]
    assert Property._base_manager.count() == 2


@database
def test_nothing_before_to_compare_with(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "always", 1, 20, 5.0)] for n in range(40)})
    for path in (SEARCHES, PAGES):
        said = get(client, site, path)
        assert (said["rows"], said["card"]["value"]) == ([], None)
        assert "no figures for the dates before" in said["empty"]
