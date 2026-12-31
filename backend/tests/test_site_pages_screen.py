"""The Pages screen: docs/decisions/0110. Every address, query and number here is made up."""

import json
import time as clock
from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4

import pytest
from django.db import connection
from django.utils import timezone

from accounts.models import Workspace
from briefs.models import Brief, Draft
from googledata import sitepages
from googledata.models import PageDay, Property, SearchAddress, SearchDay, SearchPart
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site, read  # noqa: F401 - a fixture
from .test_site_pages import make_site, site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

HOTELS = "https://example.com/au/hotels"
DAY = timedelta(days=1)


def pages(client, site: dict, status: int = 200, filters=(), **asked) -> dict:
    if filters:
        names = ("on", "operator", "value", "to")
        asked["filters"] = json.dumps([dict(zip(names, f, strict=False)) for f in filters])
    response = client.get(f"/api/sites/{site['id']}/pages", asked)
    assert response.status_code == status, response.content
    return response.json()


def paths(said: dict) -> list[str]:
    return [row["address"].removeprefix("https://example.com") for row in said["rows"]]


def fill(site: dict, days: int, rows: dict | None = None) -> None:
    """Every day back from the newest held, with something on it, and `rows` on theirs."""
    every = {NEWEST - DAY * n: [(FLIGHTS, "flights", 1, 10, 4.0)] for n in range(days)}
    hold(site, SITE, {**every, **(rows or {})})


def test_a_site_without_search_console_lists_its_pages_and_offers_to_connect(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    said = pages(client, site)
    assert paths(said) == ["/au/cars", "/au/flights", "/au/hotels"]
    assert (said["total"], said["all"], said["unread"]) == (3, 3, 3)
    assert said["search"]["state"] == "connect" and said["search"]["spans"] == {}
    assert {row["now"] for row in said["rows"]} == {row["queries"] for row in said["rows"]} == {None}
    assert said["cost"] > 0
    read(client, site)
    assert all(row["title"] for row in pages(client, site)["rows"])


def test_figures_are_beside_the_dates_before(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    before = NEWEST - DAY * 28
    fill(
        site,
        56,
        {
            NEWEST: [(FLIGHTS, "flights", 6, 60, 2.0), (FLIGHTS, "cheap flights", 4, 40, 7.0)],
            before: [(HOTELS, "hotels", 3, 30, 5.0)],
        },
    )
    said = pages(client, site)
    # Those with as many clicks go by their address.
    assert paths(said) == ["/au/flights", "/au/cars", "/au/hotels"]
    flights, cars, hotels = said["rows"]
    # 27 other days of one click each, and 27 before.
    assert (flights["now"]["clicks"], flights["before"]["clicks"], flights["queries"]) == (37, 27, 2)
    assert flights["now"]["position"] == round((27 * 10 * 4 + 100 * 7) / 370, 2)
    assert (hotels["now"]["clicks"], hotels["now"]["position"], hotels["before"]["clicks"]) == (0, None, 3)
    assert (cars["now"]["impressions"], cars["queries"]) == (0, 0)
    search = said["search"]
    assert (search["period"]["end"], search["before"]["end"]) == (str(NEWEST), str(before))
    assert {"7", "28", "all"} <= set(search["spans"]) and "91" not in search["spans"]
    assert (search["last"], search["empty"]) == (str(NEWEST), [])
    assert search["missing"] is None


def test_a_page_known_by_two_addresses_has_the_figures_of_both(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    old = "https://example.com/au/old-flights"
    key = PageUrl.objects.get(page=page).key.replace("flights", "old-flights")
    PageUrl.objects.create(
        workspace_id=page.workspace_id, page=page, key=key, host="example.com", path="/au/old-flights"
    )
    hold(site, SITE, {NEWEST: [(FLIGHTS, "flights", 2, 10, 1.0), (old, "flights", 3, 30, 5.0)]})
    row = pages(client, site)["rows"][0]
    assert (row["now"]["clicks"], row["now"]["impressions"], row["now"]["position"]) == (5, 40, 4.0)
    # The same search on both is one.
    assert row["queries"] == 1
    one = client.get(f"/api/sites/{site['id']}/pages/{page.id}").json()
    assert [(s["query"], s["clicks"]) for s in one["searches"]] == [("flights", 5)]
    assert one["points"][-1]["now"]["clicks"] == 5


def test_overlapping_properties_count_a_page_once(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST: [(FLIGHTS, "flights", 2, 10, 1.0)]})
    hold(site, "https://example.com/au/", {NEWEST: [(FLIGHTS, "flights", 2, 10, 1.0)]})
    assert pages(client, site)["rows"][0]["now"]["clicks"] == 2


def test_missing_days_are_said(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    held = {NEWEST - DAY * n: [(FLIGHTS, "flights", 1, 10, 1.0)] for n in range(28) if n != 3}
    prop = hold(site, SITE, held)
    gone = str(NEWEST - DAY * 3)
    # Google has figures for the day, and its pages never came in.
    own = {"workspace_id": prop.workspace_id, "property": prop, "imported": timezone.now()}
    SearchPart.objects.create(**own, source="web", kind="total", day=gone)
    assert pages(client, site)["search"]["missing"] == {"days": 1, "first": gone, "last": gone}
    one = client.get(f"/api/sites/{site['id']}/pages/{by_path('/au/flights').id}").json()
    assert [p["now"] is None for p in one["points"]].count(True) == 1 and one["points"][-4]["now"] is None


def test_days_no_import_reached_are_missing_too(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    ago = [*range(45), *range(50, 60)]
    prop = hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "flights", 1, 10, 1.0)] for n in ago})
    Property.objects.filter(id=prop.id).update(unbroken_since=None)
    # The older ones came in back then, and the next import didn't reach as far as them.
    then = datetime.combine(NEWEST - DAY * 47, time(20), UTC)
    SearchDay.objects.filter(property=prop, day__lte=NEWEST - DAY * 50).update(imported=then)
    first, last = NEWEST - DAY * 49, NEWEST - DAY * 45
    said = pages(client, site)["search"]
    assert said["missing"] == {"days": 5, "first": str(first), "last": str(last)}


@pytest.mark.parametrize(
    ("filters", "found"),
    [
        ([("address", "contains", "HOTEL")], ["/au/hotels"]),
        ([("address", "not_contains", "hotel"), ("clicks", "at_least", "1")], ["/au/flights"]),
        ([("clicks_change", "at_most", "-1")], ["/au/hotels"]),
        ([("position", "between", "4", "6")], ["/au/flights"]),
        # As it is shown, in percent.
        ([("ctr", "at_least", "9.9")], ["/au/flights"]),
        ([("queries", "at_most", "0")], ["/au/cars", "/au/hotels"]),
        ([("step", "is", "continue")], ["/au/cars"]),
    ],
)
def test_filters_all_have_to_hold(fixture_site, filters, found):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, 56, {NEWEST - DAY * 28: [(HOTELS, "hotels", 3, 30, 5.0)]})
    cars = by_path("/au/cars")
    brief = Brief.objects.create(workspace_id=cars.workspace_id, keyword="cars", page=cars)
    said = pages(client, site, filters=filters, sort="address")
    assert paths(said) == found and (said["total"], said["all"]) == (len(found), 3)
    assert {row["brief"] for row in said["rows"]} <= {str(brief.id), None}


def test_a_filter_that_makes_no_sense_is_refused(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    pages(client, site, status=400, filters=[("clicks", "at_least", "many")])
    pages(client, site, status=400, filters=[("clicks", "contains", "1")])
    assert client.get(f"/api/sites/{site['id']}/pages", {"filters": "["}).status_code == 400


def test_it_is_searched_sorted_and_exported(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, 10, {NEWEST: [(HOTELS, "hotels", 9, 90, 2.0)]})
    assert paths(pages(client, site, q="au CARS")) == ["/au/cars"]
    # No position comes last whichever way it goes.
    assert paths(pages(client, site, sort="position")) == ["/au/hotels", "/au/flights", "/au/cars"]
    down = pages(client, site, sort="position", direction="desc")
    assert paths(down) == ["/au/flights", "/au/hotels", "/au/cars"]
    # By title goes by address when that is what the list shows.
    Page.objects.filter(id=by_path("/au/cars").id).update(title="Zoom")
    Page.objects.filter(id=by_path("/au/hotels").id).update(title="Beds")
    assert paths(pages(client, site, sort="title")) == ["/au/hotels", "/au/flights", "/au/cars"]
    assert paths(pages(client, site, sort="title", titles="false")) == [
        "/au/cars",
        "/au/flights",
        "/au/hotels",
    ]
    Page.objects.filter(id=by_path("/au/cars").id).update(title="=HYPERLINK(1)")
    file = client.get(f"/api/sites/{site['id']}/pages.csv", {"sort": "address"})
    lines = file.content.decode("utf-8-sig").splitlines()
    assert (
        lines[0] == "Title,Address,Target keyword,Content score,Scored for,Scored on,"
        "Keyword position,Clicks,Impressions,CTR,Position,Queries"
    )
    # A spreadsheet would run it otherwise.
    assert lines[1].startswith("'=HYPERLINK(1),https://example.com/au/cars,,,,,,0,0,")
    # What it covers comes after the rows.
    assert (len(lines[: lines.index("")]), lines[lines.index("") + 1].startswith("Site,")) == (4, True)


def test_only_dates_the_figures_can_answer_are_offered():
    last = date(2026, 11, 20)

    def offered(days: int, wanted: str = "28", compare: str = "previous"):
        found = sitepages.dates(last - DAY * (days - 1), last, wanted, compare)
        return found.range, found.compare, list(found.spans), len(found.periods)

    assert offered(10) == ("28", "", ["7", "28"], 1)
    assert offered(55) == ("28", "", ["7", "28", "this_month", "last_month", "all"], 1)
    assert offered(56, "91") == ("28", "previous", ["7", "28", "this_month", "last_month", "all"], 2)
    assert offered(182, "91", "last_year")[:2] == ("91", "previous")
    assert offered(28 + 364, "28", "last_year")[1] == "last_year"
    assert offered(480, "all")[:2] == ("all", "")
    # Every day held is one of those with a name, so it isn't there twice.
    assert "all" not in offered(182)[2]
    found = sitepages.dates(date(2025, 1, 1), last, "last_month", "previous")
    assert found.periods == [
        (date(2026, 10, 1), date(2026, 10, 31)),
        (date(2026, 8, 31), date(2026, 9, 30)),
    ]
    assert found.spans["this_year"] == (date(2026, 1, 1), last)


def test_any_two_days_can_be_asked_for_and_compared():
    first, last = date(2026, 6, 1), date(2026, 11, 20)

    def asked(wanted: str, compare: str = "none"):
        found = sitepages.dates(first, last, wanted, compare)
        return found.range, found.compare, found.periods

    days = (date(2026, 7, 3), date(2026, 7, 9))
    assert asked("2026-07-03_2026-07-09") == ("2026-07-03_2026-07-09", "none", [days])
    assert asked("2026-07-03_2026-07-09", "previous")[2][1] == (date(2026, 6, 26), date(2026, 7, 2))
    beside = (date(2026, 6, 1), date(2026, 6, 20))
    # Kept to what is held.
    assert asked("2026-07-03_2026-07-09", "2026-05-01_2026-06-20") == (
        "2026-07-03_2026-07-09",
        "2026-06-01_2026-06-20",
        [days, beside],
    )
    assert asked("2026-11-10_2027-01-01")[2] == [(date(2026, 11, 10), last)]
    # Not two days that can be used, so the usual ones.
    for wrong in ("2025-01-01_2025-02-01", "2026-07-09_2026-07-03", "2026-02-30_2026-07-03"):
        assert asked(wrong)[0] == "28"
    # Without enough before it, nothing is compared.
    assert asked("2026-06-02_2026-06-20", "previous")[1:] == ("", [(date(2026, 6, 2), date(2026, 6, 20))])


def test_dates_of_uneven_length_are_drawn_side_by_side(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, 40)
    at = f"/api/sites/{site['id']}/pages/{by_path('/au/flights').id}"
    span = f"{NEWEST - DAY * 9}_{NEWEST}"
    shorter = f"{NEWEST - DAY * 30}_{NEWEST - DAY * 27}"
    points = client.get(f"{at}?range={span}&compare={shorter}").json()["points"]
    assert len(points) == 10
    assert [p["before_start"] for p in points[:5]] == [
        *(str(NEWEST - DAY * n) for n in (30, 29, 28, 27)),
        None,
    ]
    assert [p["before"] is None for p in points] == [False] * 4 + [True] * 6
    assert client.get(f"{at}?range=yesterday").status_code == 422
    lost = [("clicks_change", "at_most", "-1")]
    assert pages(client, site, range=span, filters=lost)["total"] == 0
    assert pages(client, site, range=span, compare=shorter, filters=lost)["total"] == 3
    # One day in the middle has nothing, and the calendar can say so.
    SearchDay.objects.filter(day=NEWEST - DAY * 3).delete()
    assert pages(client, site)["search"]["empty"] == [str(NEWEST - DAY * 3)]


def test_a_compared_week_cut_short_is_not_drawn_as_a_fall(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, 130)
    span, shorter = f"{NEWEST - DAY * 104}_{NEWEST}", f"{NEWEST - DAY * 125}_{NEWEST - DAY * 110}"
    at = f"/api/sites/{site['id']}/pages/{by_path('/au/flights').id}?range={span}&compare={shorter}"
    weeks = client.get(at).json()["points"]
    assert len(weeks) == 15
    assert [w["before"]["clicks"] for w in weeks if w["before"]] == [7, 7]


def test_a_long_time_is_drawn_by_the_week_with_the_newest_whole(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, 110)
    one = client.get(f"/api/sites/{site['id']}/pages/{by_path('/au/flights').id}?range=all").json()
    first, *_, last = one["points"]
    assert (last["start"], last["end"], last["now"]["clicks"]) == (str(NEWEST - DAY * 6), str(NEWEST), 7)
    assert (first["now"]["clicks"], first["part"], last["part"]) == (110 % 7, True, False)
    # A week it is beside can be short too.
    hold(site, SITE, {NEWEST - DAY * 200: [(FLIGHTS, "early", 1, 10, 2.0)]})
    span, back = f"{NEWEST - DAY * 104}_{NEWEST}", f"{NEWEST - DAY * 200}_{NEWEST - DAY * 96}"
    at = f"/api/sites/{site['id']}/pages/{by_path('/au/flights').id}?range={span}&compare={back}"
    beside = [w["part_before"] for w in client.get(at).json()["points"] if w["before"]]
    assert beside[0] and not beside[-1]


def test_only_those_who_may_see_figures_get_them(place, fixture_site):  # noqa: F811
    _, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST: [(FLIGHTS, "secret plan", 5, 50, 2.0)]})
    page = by_path("/au/flights")
    for who in ("mel", "vic"):
        them = _login(f"{who}@example.com")
        said = pages(them, site)
        assert said["search"] is None and {row["now"] for row in said["rows"]} == {None}
        assert them.get(f"/api/sites/{site['id']}/pages/{page.id}").json() == {
            "points": [],
            "searches": [],
        }
        assert b"Clicks" not in them.get(f"/api/sites/{site['id']}/pages.csv").content
    pages(_login("gus@example.com"), site, status=403)
    assert pages(_login("ada@example.com"), site)["rows"][0]["now"]["clicks"] == 5


def test_another_workspaces_site_and_figures_stay_there(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    mine = Site.objects.get(id=site["id"]).workspace
    other = Workspace.objects.create(name="Other", organisation=mine.organisation)
    theirs = Site.objects.create(workspace=other, name="Theirs", home=SITE)
    hold({"id": str(theirs.id)}, SITE, {NEWEST: [(FLIGHTS, "secret plan", 5, 50, 2.0)]})
    pages(client, {"id": str(theirs.id)}, status=404)
    assert pages(client, site)["search"]["state"] == "connect"
    assert client.get(f"/api/sites/{site['id']}/pages/{uuid4()}").status_code == 404


def test_optimize_makes_a_brief_for_the_page_and_brings_it_in(fixture_site, monkeypatch):  # noqa: F811
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    asked = {"keyword": "cheap flights", "site": site["id"], "page": str(page.id)}
    made = send(client, "post", "/api/briefs", asked)
    assert made.status_code == 201, made.content
    assert pages(client, site, q="flights")["rows"][0]["brief"] == made.json()["id"]
    # Not until it is built, and never once something was written.
    assert made.json()["bring_in"] is None
    brief = Brief.objects.get(id=made.json()["id"])
    Brief.objects.filter(id=brief.id).update(status="ready", data={})
    at = f"/api/briefs/{brief.id}"
    assert client.get(at).json()["bring_in"] == page.address
    Draft.objects.filter(brief=brief).update(revision=1)
    assert client.get(at).json()["bring_in"] is None


def test_a_page_of_another_site_is_refused(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    other = make_site(client, name="Other", home="https://example.org/")
    page = str(by_path("/au/flights").id)
    before = Brief.objects.count()
    for wrong in ({"site": other["id"], "page": page}, {"site": site["id"], "page": str(uuid4())}):
        assert send(client, "post", "/api/briefs", {"keyword": "flights", **wrong}).status_code == 400
    assert Brief.objects.count() == before


def test_five_thousand_pages_are_listed(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    workspace_id = Site.objects.get(id=site["id"]).workspace_id
    prop = hold(site, SITE, {NEWEST: [(FLIGHTS, "flights", 1, 10, 1.0)]})
    own = {"workspace_id": workspace_id}
    now = timezone.now()
    many = [
        Page(**own, address=f"https://example.com/au/p{n}", title=f"Page {n}", first_seen=now, last_seen=now)
        for n in range(5000)
    ]
    Page.objects.bulk_create(many)
    SitePage.objects.bulk_create(SitePage(**own, site_id=site["id"], page=p) for p in many)
    urls = [
        PageUrl(**own, page=p, key=f"example.com/au/p{n}", host="example.com", path=f"/au/p{n}")
        for n, p in enumerate(many)
    ]
    PageUrl.objects.bulk_create(urls)
    found = [
        SearchAddress(
            **own, property=prop, digest=u.key, address=p.address, key=u.key, host=u.host, path=u.path
        )
        for p, u in zip(many, urls, strict=True)
    ]
    SearchAddress.objects.bulk_create(found)
    days = [NEWEST - DAY * n for n in range(1, 8)]
    SearchDay.objects.bulk_create(SearchDay(**own, property=prop, day=d, imported=now) for d in days)
    PageDay.objects.bulk_create(
        PageDay(
            **own, property=prop, address=a, day=d, country="aus", clicks=n % 7, impressions=10, position=3
        )
        for n, a in enumerate(found)
        for d in days
    )
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE")
    began = clock.monotonic()
    said = pages(client, site, page=3, sort="impressions")
    print(f"5,003 pages: {clock.monotonic() - began:.2f} s")
    assert (said["total"], len(said["rows"]), said["page"]) == (5003, 50, 3)
    assert said["rows"][0]["now"]["impressions"] == 70
