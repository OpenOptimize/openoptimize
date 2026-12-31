"""Days and weekdays, and Pages by month: docs/decisions/0155 and 0156. Everything is made up."""

from datetime import date, timedelta

import pytest

from googledata.models import OwnQueryDay, QueryDay
from reports.days import _said

from .test_reports import database, get
from .test_reports_ctr_and_falls import lose
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

DAYS = "/days-and-weekdays"
MONTHS = "/pages-by-month"
WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def weekly(count: int = 91) -> dict:
    """Flights is busy on Tuesdays and quiet on Sundays. Hotels goes up and down by chance."""
    days = {}
    for day in (NEWEST - DAY * n for n in range(count)):
        busy = {2: 40, 7: 5}.get(day.isoweekday(), 20)
        days[day] = [(FLIGHTS, "flights", busy, 100, 3.0), (HOTELS, "hotels", day.day % 3, 50, 8.0)]
    return days


@pytest.mark.parametrize(
    ("value", "said"),
    [
        (0, "0.0"),
        (0.01, "fewer than 0.1"),
        (0.25, "0.3"),
        (9.96, "10"),
        (12.5, "13"),
        (12.462, "12"),
        (1234.5, "1,235"),
    ],
)
def test_an_average_is_said_as_the_table_has_it(value, said):
    assert _said(value) == said


@database
def test_the_busiest_weekday_and_each_page(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, weekly())
    said = get(client, site, DAYS)
    assert said["over"] == "Last 13 weeks"
    assert said["card"]["label"] == "clicks on an average Tuesday" and 40 <= said["card"]["value"] <= 42
    assert "Sunday is the quietest" in said["card"]["sentence"] and said["card"] == get(
        client, site, f"{DAYS}/card"
    )
    flights, hotels = said["rows"]
    assert [flights["values"][key] for key in WEEK] == [20, 40, 20, 20, 20, 20, 5]
    assert flights["shades"]["tue"] == 1 and flights["shades"]["sun"] == 0.125
    # With so few clicks, one weekday is on top by chance alone.
    assert hotels["shades"] == {} and "No day of the week stands out" in hotels["why"]
    shown = get(client, site, DAYS, settings={"measure": "impressions"})
    assert shown["rows"][0]["values"]["all"] == 100 and "No day" in shown["card"]["sentence"]


@database
def test_every_day_is_on_the_calendar_and_a_missing_one_is_none(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, weekly())
    gone = {NEWEST - DAY * 7 * n for n in range(2)}
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    chart = get(client, site, f"{DAYS}/chart")
    assert (chart["kind"], chart["title"], chart["start"]) == (
        "days",
        "Clicks",
        (NEWEST - DAY * 90).isoformat(),
    )
    assert len(chart["values"]) == 91 and [chart["values"][n] for n in (-1, -8)] == [None, None]
    assert None not in chart["values"][:83]
    said = get(client, site, DAYS)
    # Of the days that are in, so it is no lower for it.
    assert said["rows"][0]["values"]["tue"] == 40 and "Up to 2 of these days" in said["left_out"][0]


@database
def test_too_few_weeks_say_so(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, weekly(27))
    said = get(client, site, DAYS)
    assert (
        said["card"]["value"] is None
        and said["card"]["sentence"] == "This needs at least 28 days of figures."
    )
    assert said["rows"] == [] and said["over"] == "" and "28 days" in said["empty"]


def monthly(first: date, clicks: dict[int, int]) -> dict:
    """So many clicks a day in each month."""
    days = {}
    for n in range((NEWEST - first).days + 1):
        day = first + timedelta(days=n)
        days[day] = [(FLIGHTS, "flights", clicks[day.month], 100, float(day.month))]
    return days


@database
def test_each_month_and_its_shade(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    # From late in November, so that isn't there. March is under way.
    days = monthly(date(2025, 11, 20), {11: 9, 12: 10, 1: 5, 2: 20, 3: 10})
    hold(site, SITE, {day: rows for day, rows in days.items() if day <= NEWEST - DAY * 10})
    said = get(client, site, MONTHS)
    assert [c["label"] for c in said["columns"]] == ["All", "Dec ’25", "Jan ’26", "Feb ’26", "Mar ’26"]
    assert said["columns"][-1]["help"] == "Clicks in March 2026 so far"
    assert said["over"] == "4 months"
    (row,) = said["rows"]
    assert row["values"] == {
        "all": 310 + 155 + 560 + 210,
        "2025-12": 310,
        "2026-01": 155,
        "2026-02": 560,
        "2026-03": 210,
    }
    # As much as March will have at that pace: 310 beside 560.
    assert row["shades"]["2026-02"] == 1 and row["shades"]["2026-03"] == row["shades"]["2025-12"] == 0.554
    assert (said["card"]["value"], said["card"]["label"]) == (560, "clicks in February 2026")
    assert said["card"]["sentence"] == "The most in any of the last 3 whole months."
    assert said["card"] == get(client, site, f"{MONTHS}/card")
    placed = get(client, site, MONTHS, settings={"measure": "position", "months": 3})
    (row,) = placed["rows"]
    assert (row["values"]["2026-01"], row["shades"]["2026-01"], row["shades"]["2026-02"]) == (1, 1, 0.5)
    assert placed["sort"] == "impressions" and placed["direction"] == "desc"


@database
def test_a_month_with_too_much_missing_is_unknown(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, monthly(date(2026, 1, 1), {1: 10, 2: 10, 3: 10}))
    gone = {date(2026, 2, n) for n in range(1, 9)} | {date(2026, 1, 5)}
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    said = get(client, site, MONTHS)
    (row,) = said["rows"]
    assert (row["values"]["2026-01"], row["values"]["2026-02"], row["values"]["2026-03"]) == (300, None, 310)
    assert row["shades"] == {"2026-01": 1, "2026-03": 1} and len(said["left_out"]) == 2
    assert (said["card"]["value"], said["card"]["label"]) == (310, "clicks in March 2026")


@database
def test_what_is_said_agrees_with_what_is_drawn(fixture_site):  # noqa: F811
    """The best month and the total go by the cells, and a month with a dash is in neither."""
    client, site, _, _ = fixture_site
    hold(site, SITE, monthly(date(2026, 1, 1), {1: 10, 2: 100, 3: 9}))
    gone = {date(2026, 2, n) for n in range(1, 9)} | {date(2026, 1, n) for n in range(5, 12)}
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    said = get(client, site, MONTHS)
    (row,) = said["rows"]
    assert row["values"] == {"all": 240 + 279, "2026-01": 240, "2026-02": None, "2026-03": 279}
    # The shade is by the pace, which was a little better in January.
    assert row["shades"]["2026-01"] == 1 and "best whole month was March 2026, with 279" in row["why"]
    assert said["card"]["sentence"] == "The most in any of the last 2 whole months."


@database
def test_a_page_has_only_the_days_all_its_addresses_have(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = [date(2026, 1, 1) + DAY * n for n in range(90)]
    hold(site, SITE, {day: [(FLIGHTS, "flights", 10, 100, 3.0)] for day in days})
    plain = {d: [(FLIGHTS.replace("https", "http"), "flights", 1, 10, 3.0)] for d in days[:-7]}
    hold(site, SITE.replace("https", "http"), plain)
    said = get(client, site, MONTHS)
    (row,) = said["rows"]
    assert (row["values"]["2026-01"], row["values"]["2026-03"]) == (341, 264)
    assert row["shades"]["2026-01"] == row["shades"]["2026-03"] == 1
    assert "January 2026, with 341" in row["why"] and said["card"]["value"] == 264


@database
def test_a_column_that_is_gone_is_no_longer_sorted_by(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, monthly(date(2026, 1, 1), {1: 10, 2: 10, 3: 10}))
    assert get(client, site, MONTHS, sort="impressions")["sort"] == "all"
    assert get(client, site, MONTHS, sort="2026-01", settings={"months": 2})["sort"] == "all"
    assert get(client, site, MONTHS, sort="2026-01")["sort"] == "2026-01"


@database
def test_a_page_with_every_month_missing_is_not_called_empty(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {date(2026, 1, 1) + DAY * n: [(FLIGHTS, "flights", 10, 100, 3.0)] for n in range(90)})
    plain = HOTELS.replace("https", "http")
    hold(
        site,
        SITE.replace("https", "http"),
        {date(2026, 2, n): [(plain, "rooms", 5, 50, 3.0)] for n in range(1, 11)},
    )
    for measure in ("clicks", "position"):
        rows = get(client, site, MONTHS, settings={"measure": measure})["rows"]
        (row,) = [r for r in rows if r["name"] == plain]
        assert set(row["values"].values()) == {None}
        assert row["why"] == "Too many of its days haven't come in yet to tell."
