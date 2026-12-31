"""Rising pages, Steady pages, and New and lost: docs/decisions/0153. Everything is made up."""

import pytest

from googledata.models import OwnQueryDay, Property, QueryDay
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
        assert "aren't enough days before" in said["empty"]


@database
@pytest.mark.parametrize("path", [SEARCHES, PAGES])
def test_what_missing_days_could_hide_is_not_judged(fixture_site, path):  # noqa: F811
    """The days on one side of the line are missing, and it was shown right up to them."""
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(FLIGHTS, "always", 1, 20, 5.0)] for n in range(84)}
    for n in range(84):
        if n < 35:
            days[NEWEST - DAY * n] += [(HOTELS, "began in the gap", 1, 30, 5.0)]
        if n < 3:
            days[NEWEST - DAY * n] += [(CARS, "new", 1, 30, 5.0)]
    hold(site, SITE, days)
    gone = {NEWEST - DAY * n for n in range(28, 35)}
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    said = get(client, site, path)
    (row,) = said["rows"]
    assert (row["name"], row["values"]["what"]) == (CARS if path == PAGES else "new", "New")
    assert "7 of those days haven't come in." in row["why"]
    assert "can't be judged yet" in said["card"]["sentence"] and said["card"]["value"] == 1
    assert any("Up to 0 of these days and 7 of the ones before" in line for line in said["left_out"])


@database
@pytest.mark.parametrize("path", [SEARCHES, PAGES])
def test_what_could_have_gone_on_in_missing_days_is_not_lost(fixture_site, path):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(FLIGHTS, "always", 1, 20, 5.0)] for n in range(84)}
    for n in range(28, 84):
        days[NEWEST - DAY * n] += [(HOTELS, "until the gap", 1, 30, 5.0)]
    days[NEWEST - DAY * 40] += [(CARS, "lost", 1, 30, 5.0)]
    hold(site, SITE, days)
    lose(site, {NEWEST - DAY * n for n in range(22, 28)})
    (row,) = get(client, site, path)["rows"]
    assert (row["name"], row["values"]["what"]) == (CARS if path == PAGES else "lost", "Lost")
    assert "6 of those days haven't come in." in row["why"]


@database
def test_a_page_was_last_seen_under_any_of_its_addresses(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(CARS, "always", 1, 20, 5.0)] for n in range(140)}
    days[NEWEST - DAY * 2] += [(FLIGHTS, "deals", 3, 12, 6.0)]
    days[NEWEST - DAY * 100] += [(f"{FLIGHTS}#deals", "deals", 1, 12, 6.0)]
    days[NEWEST - DAY * 50] += [(HOTELS, "rooms", 9, 30, 6.0)]
    days[NEWEST - DAY * 30] += [(f"{HOTELS}#rooms", "rooms", 1, 30, 6.0)]
    hold(site, SITE, days)
    why = {r["name"]: r["why"] for r in get(client, site, PAGES)["rows"]}
    first, last = NEWEST - DAY * 100, NEWEST - DAY * 30
    assert f"it was last shown on {first.day} {first:%B %Y}" in why[FLIGHTS]
    assert f"The last day was {last.day} {last:%B %Y}" in why[HOTELS]


@database
def test_a_page_that_rose_or_slid_is_not_steady(fixture_site):  # noqa: F811
    """Each month is within a fifth of the average, but the page has gone somewhere."""
    client, site, _, _ = fixture_site
    slid = [800, 900, 1000, 1000, 1100, 1190]
    spread(site, {FLIGHTS: [1200, *[1000] * 5], HOTELS: slid, CARS: [1000] * 6})
    assert [r["name"] for r in get(client, site, STEADY)["rows"]] == [CARS]
    assert [r["name"] for r in get(client, site, RISING)["rows"]] == [FLIGHTS]
    assert [r["name"] for r in get(client, site, "/losing-clicks")["rows"]] == [HOTELS]


@database
def test_a_rise_says_which_months_it_is_from(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [200, 5, 5, 20, 20], HOTELS: [100, 90, 95, 20, 20]})
    # A day of each of the two months before. Hotels had about as many in them even so.
    lose(site, {NEWEST - MONTH * n for n in (1, 2)})
    (row,) = get(client, site, RISING)["rows"]
    start, end = NEWEST - MONTH * 4 + DAY, NEWEST - MONTH * 3
    dates = f"from {start.day} {start:%B %Y} to {end.day} {end:%B %Y}"
    assert row["name"] == FLIGHTS and f"It got 20 {dates}." in row["why"]
    assert "the month before" not in row["why"]


@database
def test_steady_says_how_many_months_it_went_by(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    spread(site, {FLIGHTS: [100] * 6})
    lose(site, {NEWEST - MONTH * n for n in (2, 3, 4)})
    said = get(client, site, STEADY)
    assert "Level for 3 months." in said["card"]["sentence"] and "over 3 months" in said["rows"][0]["why"]


@database
@pytest.mark.parametrize("path", [SEARCHES, PAGES])
def test_what_isnt_shown_every_day_can_begin_in_a_gap_too(fixture_site, path):  # noqa: F811
    """Whichever day it happens to be shown on after the gap."""
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(CARS, "always", 1, 20, 5.0)] for n in range(84)}
    for n in range(34, 0, -3):
        days[NEWEST - DAY * n] += [(HOTELS, "every third day", 1, 10, 5.0)]
    # Shown as often, but not until the gap is long past.
    for n in range(12, 0, -3):
        days[NEWEST - DAY * n] += [(FLIGHTS, "new", 1, 10, 5.0)]
    hold(site, SITE, days)
    gone = {NEWEST - DAY * n for n in range(28, 35)}
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    said = get(client, site, path)
    assert [r["name"] for r in said["rows"]] == [FLIGHTS if path == PAGES else "new"]
    assert "1 page can't" in said["card"]["sentence"] or "1 search can't" in said["card"]["sentence"]
    # It could only have been new.
    lost = get(client, site, path, settings={"show": "lost"})
    assert "can't be judged" not in lost["card"]["sentence"]


@database
def test_a_search_split_between_properties_is_counted_whole(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    row = Site.objects.get(id=site["id"])
    SiteScope.objects.create(workspace=row.workspace, site=row, host="example.com", path="/nz")
    other = "https://example.com/nz/hotels"
    quiet = {NEWEST - DAY * n: [(FLIGHTS, "always", 1, 20, 5.0)] for n in range(56)}
    quiet[NEWEST - DAY] += [(FLIGHTS, "split", 1, 6, 5.0), (FLIGHTS, "too few", 1, 5, 5.0)]
    quiet[NEWEST - DAY] += [(FLIGHTS, "in both there", 1, 30, 5.0)]
    hold(site, f"{SITE}au/", quiet)
    rest = {
        NEWEST - DAY * n: [(other, "always", 1, 20, 5.0), (other, "in both there", 1, 1, 5.0)]
        for n in range(56)
    }
    rest[NEWEST - DAY] += [(other, "split", 1, 5, 5.0), (other, "too few", 1, 4, 5.0)]
    hold(site, f"{SITE}nz/", rest)
    said = get(client, site, SEARCHES)
    assert [(r["name"], r["values"]["impressions"]) for r in said["rows"]] == [("split", 11)]


@database
@pytest.mark.parametrize("path", [SEARCHES, PAGES])
@pytest.mark.parametrize("show", ["new", "lost"])
def test_what_is_only_shown_on_workdays_waits_over_weekends(fixture_site, path, show):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(CARS, "always", 1, 20, 5.0)] for n in range(70)}
    # The line between the two sets of dates is on a Monday, with the weekend before it.
    last = NEWEST - DAY * (NEWEST.isoweekday() % 7)
    days = {day: rows for day, rows in days.items() if day <= last}
    line = last - DAY * 27
    # The week that is missing is just before the line, or just after it.
    gone = {line + DAY * n for n in (range(-7, -2) if show == "new" else range(5))}
    for day, rows in days.items():
        began = day >= min(gone) if show == "new" else day <= max(gone)
        if began and day.isoweekday() < 6:
            rows += [(HOTELS, "workdays", 1, 10, 5.0)]
    hold(site, SITE, days)
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    said = get(client, site, path)
    assert said["rows"] == [] and "1 page can't" in said["card"]["sentence"].replace("search", "page")


@database
def test_a_page_shown_under_two_addresses_is_judged_as_one(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(CARS, "always", 1, 20, 5.0)] for n in range(56)}
    days[NEWEST - DAY * 26] += [(HOTELS, "one", 1, 10, 5.0)]
    days[NEWEST - DAY * 23] += [(f"{HOTELS}#rooms", "one", 1, 10, 5.0)]
    hold(site, SITE, days)
    lose(site, {NEWEST - DAY * n for n in range(28, 35)})
    said = get(client, site, PAGES)
    assert said["rows"] == [] and "1 page can't be judged" in said["card"]["sentence"]


@database
@pytest.mark.parametrize("path", [SEARCHES, PAGES])
def test_a_second_gap_does_not_make_a_daily_one_look_rare(fixture_site, path):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(CARS, "always", 1, 20, 5.0)] for n in range(70)}
    for n in range(25):
        days[NEWEST - DAY * n] += [(HOTELS, "new", 1, 10, 5.0)]
    hold(site, SITE, days)
    gone = {NEWEST - DAY * n for n in (28, 29, 30, 10, 11, 12, 13)}
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    assert get(client, site, path)["card"]["value"] == 1


@database
@pytest.mark.parametrize("path", [SEARCHES, PAGES])
def test_a_domain_that_is_behind_takes_nothing_from_a_site_with_its_own(fixture_site, path):  # noqa: F811
    """The domain property alone has the http half, which this site isn't on."""
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(CARS, "always", 1, 20, 5.0)] for n in range(70)}
    for n in range(27):
        days[NEWEST - DAY * n] += [(HOTELS, "new", 1, 10, 5.0)]
    hold(site, "sc-domain:example.com", days)
    gone = {NEWEST - DAY * n for n in range(28, 36)}
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    hold(site, SITE, days)
    said = get(client, site, path)
    assert said["card"]["value"] == 1 and "can't be judged" not in said["card"]["sentence"]


@database
@pytest.mark.parametrize("empty", [True, False])
def test_what_a_property_on_the_other_scheme_lacks_still_counts(fixture_site, empty):  # noqa: F811
    """The site is on http, and its https property has nothing or is for another part of it."""
    client, site, _, _ = fixture_site
    old = "http://example.com/au/old/page"
    days = {NEWEST - DAY * n: [(old, "began in the gap", 1, 10, 5.0)] for n in range(34)}
    days |= {NEWEST - DAY * n: [(f"{old}s", "always", 1, 20, 5.0)] for n in range(34, 70)}
    for n in range(34):
        days[NEWEST - DAY * n].append((f"{old}s", "always", 1, 20, 5.0))
    hold(site, "sc-domain:example.com" if empty else "http://example.com/au/old/", days)
    gone = {NEWEST - DAY * n for n in range(28, 34)}
    lose(site, gone)
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day__in=gone).delete()
    hold(site, SITE, {} if empty else {day: [(CARS, "cars", 1, 20, 5.0)] for day in days})
    said = get(client, site, SEARCHES)
    assert said["rows"] == [] and "1 search can't be judged yet" in said["card"]["sentence"]


@database
def test_a_folder_without_its_last_slash_has_its_own_property(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    SiteScope._base_manager.filter(site_id=site["id"]).update(path="/au")
    days = {NEWEST - DAY * n: [(FLIGHTS, "always", 1, 20, 5.0)] for n in range(70)}
    for n in range(27):
        days[NEWEST - DAY * n].append((HOTELS, "new", 1, 10, 5.0))
    hold(site, "sc-domain:example.com", days)
    lose(site, {NEWEST - DAY * n for n in range(28, 36)})
    hold(site, f"{SITE}au/", days)
    assert get(client, site, SEARCHES)["card"]["value"] == 1
