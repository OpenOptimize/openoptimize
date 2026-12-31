"""Pages competing for one search: docs/decisions/0152. Everything is made up."""

from django.utils import timezone

from googledata.models import Kind, OwnQueryDay, QueryDay, SearchPart, SearchQuery, Source
from sites.models import PageUrl

from .test_opportunities import CARS
from .test_reports import database, get
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

REPORT = "/competing-pages"
ALL = REPORT + '?settings={"harmless":"in"}'


def swap(first: str = FLIGHTS, second: str = HOTELS, query: str = "trips", every: int = 2, at=8.0) -> dict:
    """28 days, with the second page first on one in so many of them."""
    days = {}
    for n in range(28):
        most, least = (second, first) if n % every == 0 else (first, second)
        days[NEWEST - DAY * n] = [(most, query, 2, 30, at), (least, query, 0, 10, at + 1)]
    return days


@database
def test_pages_that_take_turns_and_which_led_each_day(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, swap())
    said = get(client, site, REPORT)
    (row,) = said["rows"]
    # Level on days and on impressions, so it is by address.
    assert (row["name"], row["on"], row["address"]) == ("trips", "query", FLIGHTS)
    assert row["values"] == {
        "verdict": "Taking turns",
        "clicks": 56,
        "impressions": 1120,
        "pages": 2,
        "first": 0.5,
        "position": 8.25,
    }
    assert row["turns"]["addresses"] == [FLIGHTS, HOTELS]
    assert row["turns"]["start"] == (NEWEST - DAY * 27).isoformat()
    # The newest day is last, and it was the second page's.
    assert row["turns"]["led"] == [0, 1] * 14
    assert "first on 14 of 28 days" in row["why"]
    assert row["page"]["id"] == str(by_path("/au/flights").id)
    assert (said["card"]["value"], said["card"]["label"]) == (56, "clicks at stake in 28 days")
    assert said["card"] == get(client, site, f"{REPORT}/card")
    # This site's searches come by page, and that has a limit worth saying.
    assert "only gives this site's searches by page" in said["left_out"][-1]


@database
def test_the_harmless_ones_are_counted_and_can_be_listed(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = swap(query="settled", every=6)
    for day, rows in swap(query="best", at=1.5).items():
        days[day] += rows
    hold(site, SITE, days)
    said = get(client, site, REPORT)
    assert (said["rows"], said["card"]["value"]) == ([], 0)
    assert said["card"]["sentence"] == "2 searches have more than one page, and that is harmless."
    assert said["offer"]["label"] == "Show 2 harmless ones" and said["offer"]["settings"]["harmless"] == "in"
    listed = {r["name"]: r for r in get(client, site, ALL)["rows"]}
    assert {name: r["values"]["verdict"] for name, r in listed.items()} == {
        "settled": "Settled on one",
        "best": "All at the top",
    }
    assert "unless it is the wrong page" in listed["settled"]["why"]


@database
def test_a_page_for_each_country_is_harmless(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, swap())
    QueryDay._base_manager.filter(address__address=HOTELS).update(country="nzl")
    (row,) = get(client, site, ALL)["rows"]
    assert row["values"]["verdict"] == "One for each country"
    # With both seen in both, there is nothing to tell them apart by.
    QueryDay._base_manager.filter(impressions=10).update(country="nzl")
    QueryDay._base_manager.filter(impressions=30).update(country="aus")
    (row,) = get(client, site, ALL)["rows"]
    assert row["values"]["verdict"] == "Taking turns"


@database
def test_pages_in_the_same_results_are_shown_together(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = swap()
    prop = hold(site, f"{SITE}au/", days)
    own = {"workspace_id": prop.workspace_id, "property": prop}
    asked = SearchQuery._base_manager.get(query="trips")
    figures = {"country": "aus", "query": asked, "clicks": 2, "position": 8.0}
    for day in days:
        OwnQueryDay.objects.create(**own, source=Source.WEB, day=day, impressions=40, **figures)
        for kind in (Kind.TOTAL, Kind.OWN_QUERY):
            part = {"source": Source.WEB, "kind": kind, "day": day}
            SearchPart.objects.create(**own, **part, imported=timezone.now())
    (row,) = get(client, site, REPORT)["rows"]
    assert (row["values"]["impressions"], row["values"]["position"]) == (1120, 8.0)
    # Shown 30 times in all, and one of the pages 10 times of those.
    OwnQueryDay._base_manager.update(impressions=30)
    (row,) = get(client, site, ALL)["rows"]
    assert (row["values"]["verdict"], row["values"]["impressions"]) == ("Shown together", 840)


@database
def test_two_addresses_of_one_page_dont_compete(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    key = "example.com/au/flights/"
    PageUrl.objects.create(
        workspace=page.workspace, page=page, key=key, host="example.com", path="/au/flights/"
    )
    hold(site, SITE, swap(FLIGHTS, f"{FLIGHTS}/"))
    assert get(client, site, ALL)["rows"] == []


@database
def test_a_page_with_a_small_share_isnt_counted(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = swap()
    for n, day in enumerate(days):
        # First on one day, and hardly there otherwise.
        days[day].append((CARS, "trips", 0, 50 if n == 3 else 1, 9.0))
        days[day].append((CARS, "site:example.com", 0, 40, 1.0))
        days[day].append((HOTELS, "site:example.com", 0, 40, 1.0))
    hold(site, SITE, days)
    (row,) = get(client, site, REPORT)["rows"]
    assert row["values"]["pages"] == 2 and "of 27 days" in row["why"]
    # The day it led is no one's here, so what is drawn adds up to what is said.
    assert row["turns"]["led"].count(None) == 1
    assert row["turns"]["led"].count(0) + row["turns"]["led"].count(1) == 27


@database
def test_a_small_site_has_too_few_to_say(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    few = {NEWEST - DAY * n: [([FLIGHTS, HOTELS][n % 2], "trips", 1, 3, 5.0)] for n in range(28)}
    hold(site, SITE, few)
    said = get(client, site, REPORT)
    assert (said["rows"], said["card"]["value"]) == ([], 0)
    lower = get(client, site, REPORT + '?settings={"impressions":50}')
    assert [r["name"] for r in lower["rows"]] == ["trips"]
