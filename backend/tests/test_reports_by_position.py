"""Searches by position: docs/decisions/0154. Everything is made up."""

from collections import Counter

from django.utils import timezone

from googledata import appearances
from googledata.models import Kind, OwnQueryDay, QueryDay, SearchDay, SearchPart, SearchQuery, Source
from reports.models import SearchCount
from sites.models import Site, SiteScope

from .test_reports import database, get
from .test_reports_ctr_and_falls import lose
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

REPORT = "/searches-by-position"
CHART = f"{REPORT}/chart"


def held() -> dict:
    """Three times 28 days. The averages of `edge` fall on either side of a group's edge."""
    days = {NEWEST - DAY * n: [(FLIGHTS, "top", 1, 20, 1.5), (HOTELS, "far", 0, 5, 30)] for n in range(84)}
    days[NEWEST] += [(FLIGHTS, "edge", 0, 1, 3.0), (FLIGHTS, "site:example.com", 0, 9, 1.0)]
    days[NEWEST - DAY] += [(FLIGHTS, "edge", 0, 3, 3.6)]
    days[NEWEST - DAY * 30] += [(FLIGHTS, "edge", 0, 4, 3.4), (FLIGHTS, "gone", 0, 2, 12.0)]
    return days


@database
def test_each_search_is_counted_once_at_its_average(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, held())
    said = get(client, site, REPORT)
    assert {r["name"]: (r["values"]["position"], r["values"]["before"]) for r in said["rows"]} == {
        "top": (1.5, 1.5),
        "far": (30, 30),
        "edge": (3.45, 3.4),
    }
    assert said["card"]["value"] == 3 and said["card"] == get(client, site, f"{REPORT}/card")
    assert said["card"]["sentence"] == (
        "2 are on the first page, at position 10 or higher. 1 fewer than the 28 days before."
    )
    chart = get(client, site, CHART)
    # The newest is last, and comes to what the table has.
    assert [s["values"] for s in chart["steps"]] == [[1, 0, 0, 1], [2, 0, 1, 1], [2, 0, 0, 1]]
    assert chart["steps"][-1]["end"] == NEWEST.isoformat() and not chart["steps"][-1]["part"]


@database
def test_choosing_a_group_and_what_moved(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = held()
    days[NEWEST] += [(FLIGHTS, "up", 0, 5, 2.0), (FLIGHTS, "down", 0, 5, 40.0)]
    days[NEWEST - DAY * 40] += [(FLIGHTS, "up", 0, 5, 8.0), (FLIGHTS, "down", 0, 5, 15.0)]
    hold(site, SITE, days)

    def named(**settings) -> set[str]:
        return {r["name"] for r in get(client, site, REPORT, settings=settings)["rows"]}

    assert named(band="3") == {"top", "edge", "up"} and named(band="20") == set()
    assert named(moved="up") == {"up"} and named(moved="down") == {"down"}
    assert named(moved="up", band="more") == set()
    # What is shown too little is in neither the table nor the columns.
    assert named(impressions=100) == {"top", "far"}
    chart = get(client, site, CHART, settings={"impressions": 100})
    assert [s["values"] for s in chart["steps"]] == [[1, 0, 0, 1]] * 3


@database
def test_a_column_with_too_much_missing_is_a_gap(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, held())
    lose(site, {NEWEST - DAY * n for n in (*range(30, 40), 60)})
    steps = get(client, site, CHART)["steps"]
    assert [(s["values"] is None, s["part"]) for s in steps] == [(False, True), (True, True), (False, False)]
    said = get(client, site, REPORT)
    # And nothing is said against it.
    assert "than" not in said["card"]["sentence"] and all(r["values"]["before"] is None for r in said["rows"])
    weeks = get(client, site, CHART, settings={"step": "7"})["steps"]
    assert len(weeks) == 11 and weeks[-1]["values"][3] == 1


@database
def test_a_search_in_two_properties_is_one(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    row = Site.objects.get(id=site["id"])
    SiteScope.objects.create(workspace=row.workspace, site=row, host="example.com", path="/nz")
    hold(site, f"{SITE}au/", {NEWEST - DAY * n: [(FLIGHTS, "trips", 0, 10, 2.0)] for n in range(56)})
    other = "https://example.com/nz/hotels"
    hold(site, f"{SITE}nz/", {NEWEST - DAY * n: [(other, "trips", 0, 10, 12.0)] for n in range(56)})
    (found,) = get(client, site, REPORT)["rows"]
    assert (found["values"]["position"], found["values"]["impressions"]) == (7, 560)
    assert [s["values"] for s in get(client, site, CHART)["steps"]] == [[0, 1, 0, 0]] * 2


@database
def test_too_little_for_a_chart_has_none(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    assert get(client, site, CHART) is None
    hold(site, SITE, dict(list(held().items())[:30]))
    assert get(client, site, CHART) is None and get(client, site, REPORT)["card"]["value"] == 3
    # Most reports have nothing to draw.
    assert get(client, site, "/close-to-the-top/chart") is None


@database
def test_counts_are_kept_until_their_days_change(fixture_site, monkeypatch):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, held())
    asked, count = [], appearances._count
    monkeypatch.setattr(appearances, "_count", lambda *args: asked.append(args[3]) or count(*args))
    first = get(client, site, CHART)
    assert get(client, site, CHART) == first and [len(periods) for periods in asked] == [3]
    # A day is read again, and only what it is in is counted again.
    day = NEWEST - DAY * 30
    SearchDay._base_manager.filter(day=day).update(imported=timezone.now())
    QueryDay._base_manager.filter(day=day, query__query="gone").delete()
    steps = get(client, site, CHART)["steps"]
    assert [len(periods) for periods in asked] == [3, 1]
    assert [s["values"] for s in steps] == [[1, 0, 0, 1], [2, 0, 0, 1], [2, 0, 0, 1]]
    # Another fewest is another count, and isn't kept in its place.
    get(client, site, CHART, settings={"impressions": 100})
    assert get(client, site, CHART)["steps"] == steps and len(asked) == 3
    assert SearchCount._base_manager.count() == 3


@database
def test_what_is_part_of_the_site_changes_its_counts(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, held())
    get(client, site, CHART)
    SiteScope._base_manager.filter(site=site["id"]).update(path="/elsewhere")
    assert [s["values"] for s in get(client, site, CHART)["steps"]] == [[0, 0, 0, 0]] * 3


@database
def test_the_28_days_of_the_day_before_arent_kept(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = held()
    hold(site, SITE, {day: rows for day, rows in days.items() if day != NEWEST})
    get(client, site, CHART), get(client, site, CHART, settings={"step": "7"})
    weeks = [r for r in SearchCount._base_manager.values_list("start", "end") if (r[1] - r[0]).days == 6]
    assert all(start.isoweekday() == 1 for start, _end in weeks)
    hold(site, SITE, {NEWEST: days[NEWEST]})
    get(client, site, CHART)
    kept = set(SearchCount._base_manager.values_list("start", "end"))
    assert set(weeks) <= kept
    assert {end for start, end in kept if (end - start).days == 27} == {
        NEWEST - DAY * 28 * n for n in range(3)
    }


@database
def test_the_columns_and_the_table_are_counted_in_one_way(fixture_site):  # noqa: F811
    """One old day without the property's own searches decides it for both."""
    client, site, _, _ = fixture_site
    row = Site.objects.get(id=site["id"])
    days = [NEWEST - DAY * n for n in range(84)]
    rows = [(FLIGHTS, "trips", 0, 10, 2.0), (HOTELS, "trips", 0, 10, 12.0)]
    prop = hold(site, f"{SITE}au/", {day: rows for day in days})
    own = {"workspace": row.workspace, "property": prop, "source": Source.WEB}
    query = SearchQuery._base_manager.get(property=prop, query="trips")
    figures = {"clicks": 0, "impressions": 10, "position": 2.0, "country": "aus"}
    parts = [SearchPart(**own, kind=Kind.TOTAL, day=day, imported=timezone.now()) for day in days]
    SearchPart.objects.bulk_create(parts, ignore_conflicts=True)
    for day in days[:-1]:
        SearchPart.objects.create(**own, kind=Kind.OWN_QUERY, day=day, imported=timezone.now())
        OwnQueryDay.objects.create(**own, query=query, day=day, **figures)

    def said() -> tuple:
        (found,) = get(client, site, REPORT)["rows"]
        return found["values"]["band"], [s["values"] for s in get(client, site, CHART)["steps"]]

    assert said() == ("4 to 10", [[0, 1, 0, 0]] * 3)
    assert "once for each page" in get(client, site, REPORT)["left_out"][0]
    SearchPart.objects.create(**own, kind=Kind.OWN_QUERY, day=days[-1], imported=timezone.now())
    assert said() == ("1 to 3", [[1, 0, 0, 0]] * 3)
    assert "once for each page" not in get(client, site, REPORT)["left_out"][0]


@database
def test_an_average_just_on_an_edge_is_in_one_group(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = held()
    days[NEWEST] += [(FLIGHTS, "tied", 0, 101, 10.0)]
    days[NEWEST - DAY] += [(FLIGHTS, "tied", 0, 99, 11.0)]
    hold(site, SITE, days)
    rows = Counter(r["values"]["band"] for r in get(client, site, REPORT)["rows"])
    last = get(client, site, CHART)["steps"][-1]["values"]
    assert [rows[name] for name in ("1 to 3", "4 to 10", "11 to 20", "21 and lower")] == last
