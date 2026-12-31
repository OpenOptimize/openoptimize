"""Low CTR for its position, and Pages losing clicks: docs/decisions/0151. Everything is made up."""

from datetime import timedelta

import pytest

from googledata import clickrate, history, opportunities
from reports import losing_clicks
from reports.losing_clicks import is_beyond_chance, is_seasonal
from sites.limits import Limits
from sites.models import PageUrl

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


@database
def test_a_missing_day_is_not_a_fall(fixture_site, monkeypatch):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [0, 100, 100]})
    assert [r["name"] for r in get(client, site, FALLS)["rows"]] == [FLIGHTS]
    # The day its clicks come on never came in this month, so it is left out of the others too.
    monkeypatch.setattr(losing_clicks.history, "missing", lambda *_: {NEWEST - DAY})
    assert get(client, site, FALLS)["rows"] == []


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
