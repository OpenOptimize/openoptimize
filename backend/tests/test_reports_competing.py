"""Pages competing for one search: docs/decisions/0152. Everything is made up."""

import pytest
from django.utils import timezone

from googledata.models import Kind, OwnQueryDay, Property, QueryDay, SearchPart, SearchQuery, Source
from sites.models import PageUrl, Site, SiteScope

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
    assert said["offer"]["label"] == "Show 2 other searches" and said["offer"]["settings"]["harmless"] == "in"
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


def own(prop: Property, impressions: int) -> None:
    """The site's own count of the search on each of the 28 days, whichever pages were shown."""
    of = {"workspace_id": prop.workspace_id, "property": prop}
    asked = SearchQuery._base_manager.get(query="trips")
    figures = {"country": "aus", "query": asked, "clicks": 2, "position": 8.0}
    for day in (NEWEST - DAY * n for n in range(28)):
        OwnQueryDay.objects.create(**of, source=Source.WEB, day=day, impressions=impressions, **figures)
        for kind in (Kind.TOTAL, Kind.OWN_QUERY):
            part = {"source": Source.WEB, "kind": kind, "day": day}
            SearchPart.objects.create(**of, **part, imported=timezone.now())


@database
def test_pages_in_the_same_results_are_shown_together(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = swap()
    own(hold(site, f"{SITE}au/", days), 40)
    (row,) = get(client, site, REPORT)["rows"]
    assert (row["values"]["impressions"], row["values"]["position"]) == (1120, 8.0)
    # Shown 30 times a day, and both of the pages in 10 of those. That is still mostly one or the other.
    OwnQueryDay._base_manager.update(impressions=30)
    assert len(get(client, site, REPORT)["rows"]) == 1
    # Both in 15 of 25.
    OwnQueryDay._base_manager.update(impressions=25)
    (row,) = get(client, site, ALL)["rows"]
    assert (row["values"]["verdict"], row["values"]["impressions"]) == ("Shown together", 700)
    # Never both, and never two in one day.
    QueryDay._base_manager.filter(impressions=10).delete()
    OwnQueryDay._base_manager.update(impressions=30)
    assert [r["values"]["verdict"] for r in get(client, site, REPORT)["rows"]] == ["Taking turns"]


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


def rotate(others: list[tuple]) -> dict:
    """Two pages that are never shown together, each on every other day, with others alongside."""
    pages = (FLIGHTS, HOTELS)
    return {NEWEST - DAY * n: [(pages[n % 2], "trips", 2, 30, 5.0), *others] for n in range(28)}


@database
def test_small_pages_alongside_are_not_the_two_together(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    small = [(f"https://example.com/au/small/{n}", "trips", 0, 4, 5.0) for n in range(4)]
    own(hold(site, f"{SITE}au/", rotate(small)), 30)
    assert [r["values"]["verdict"] for r in get(client, site, ALL)["rows"]] == ["Taking turns"]


@database
def test_a_small_page_that_leads_is_the_one_settled_on(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(CARS, "trips", 0, 1, 5.0)] for n in range(4, 28)}
    for n in range(4):
        days[NEWEST - DAY * n] = [((FLIGHTS, HOTELS)[n % 2], "trips", 7, 100, 5.0)]
    hold(site, SITE, days)
    assert get(client, site, REPORT)["rows"] == []
    (row,) = get(client, site, ALL)["rows"]
    assert row["values"]["verdict"] == "Settled on one"
    assert "another page was first on 24 of 28 days" in row["why"]


def whole(days: dict) -> dict:
    """With another search on the days without any, so they are held and only this one is missing."""
    return {NEWEST - DAY * n: [(CARS, "other", 0, 1, 9.0)] for n in range(28)} | days


@database
def test_a_page_with_many_addresses_is_one_that_competes(fixture_site):  # noqa: F811
    """None of them had enough alone, near the fewest a search can be shown."""
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    others = [f"/au/flights/{n}/" for n in range(3)]
    for path in others:
        where = {"key": f"example.com{path}", "host": "example.com", "path": path}
        PageUrl.objects.create(workspace=page.workspace, page=page, **where)
    days = {NEWEST - DAY * n: [(HOTELS, "trips", 1, 9, 5.0)] for n in range(10)}
    for n, path in enumerate(others):
        days |= {NEWEST - DAY * (10 + n): [(f"https://example.com{path}", "trips", 1, 9, 5.0)]}
    hold(site, SITE, whole(days))
    (row,) = get(client, site, REPORT)["rows"]
    assert (row["values"]["pages"], row["values"]["impressions"]) == (2, 117)


@database
def test_a_page_with_a_small_share_is_only_one_of_the_others(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = swap()
    for n, day in enumerate(days):
        # First on one day, and hardly there otherwise.
        days[day].append((CARS, "trips", 1, 50 if n == 3 else 1, 9.0))
        days[day].append((CARS, "site:example.com", 0, 40, 1.0))
        days[day].append((HOTELS, "site:example.com", 0, 40, 1.0))
    hold(site, SITE, days)
    (row,) = get(client, site, REPORT)["rows"]
    assert row["values"]["pages"] == 2 and "of 28 days" in row["why"]
    # All the site got from it, whichever page it was.
    assert (row["values"]["clicks"], row["values"]["impressions"]) == (84, 1197)
    led = row["turns"]["led"]
    assert (led.count(0) + led.count(1), led.count(2)) == (27, 1)


@database
def test_too_few_days_say_nothing(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, whole(dict(list(swap().items())[:4])))
    said = get(client, site, REPORT)
    assert (said["rows"], said["card"]["value"]) == ([], None)
    assert "too few days to tell" in said["empty"] and said["offer"]["label"] == "Show 1 other search"
    (row,) = get(client, site, ALL)["rows"]
    assert row["values"]["verdict"] == "Too few days to tell" and "too few days" in row["why"]


@database
@pytest.mark.parametrize(("lacks", "verdict"), [(14, "Too few days to tell"), (5, "Settled on one")])
def test_a_page_isnt_led_by_default(fixture_site, lacks, verdict):  # noqa: F811
    """The hotels would lead every day, and some of its days haven't come in."""
    client, site, _, _ = fixture_site
    row = Site.objects.get(id=site["id"])
    SiteScope.objects.create(workspace=row.workspace, site=row, host="example.com", path="/nz")
    hold(site, f"{SITE}au/", {NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 30, 8.0)] for n in range(28)})
    other = "https://example.com/nz/hotels"
    days = {NEWEST - DAY * n: [(other, "trips", 2, 40, 8.0)] for n in range(28 - lacks)}
    hold(site, f"{SITE}nz/", days)
    assert get(client, site, REPORT)["rows"] == []
    (row,) = get(client, site, ALL)["rows"]
    assert row["values"]["verdict"] == verdict
    assert row["turns"]["led"].count(None) == lacks


@database
def test_a_small_site_has_too_few_to_say(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    few = {NEWEST - DAY * n: [([FLIGHTS, HOTELS][n % 2], "trips", 1, 3, 5.0)] for n in range(28)}
    hold(site, SITE, few)
    said = get(client, site, REPORT)
    assert (said["rows"], said["card"]["value"]) == ([], 0)
    assert "None shown at least 100 times" in said["card"]["sentence"]
    lower = get(client, site, REPORT + '?settings={"impressions":50}')
    assert [r["name"] for r in lower["rows"]] == ["trips"]


@database
def test_a_site_with_no_addresses_of_its_own_has_nothing_shared(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 20, 5.0)] for n in range(28)})
    SiteScope._base_manager.filter(site=site["id"]).delete()
    assert get(client, site, REPORT)["rows"] == []
