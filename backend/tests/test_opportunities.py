"""The Opportunities screen: docs/decisions/0114. Everything here is made up, and nothing is
searched for or paid for."""

import json
from uuid import uuid4

import pytest
from django.utils import timezone

from accounts.models import BriefAssignment, Membership, Workspace
from briefs import jobs
from briefs.models import Brief, Draft, Job
from googledata.models import Property, SearchDay, SearchPart
from sites.models import DismissedPage
from usage import budget
from usage.models import Budget

from .helpers import send
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import make_site, site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_target_keywords import choose
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

CARS = "https://example.com/au/cars"
BEFORE = NEWEST - DAY * 28
BUILD = budget.estimate_build("build_brief", None)
READ = budget.estimate_import()


def fill(site: dict, rows: dict, without=()) -> Property:
    """Both months held, with `rows` on their days, and nothing that counts on the others."""
    every = {NEWEST - DAY * n: [(CARS, "quiet", 0, 1, 1.0)] for n in range(56)}
    days = {day: found for day, found in {**every, **rows}.items() if day not in without}
    return hold(site, SITE, days)


def get(client, site: dict, status: int = 200, filters=(), **asked) -> dict:
    if filters:
        asked["filters"] = json.dumps(
            [dict(zip(("on", "operator", "value"), f, strict=True)) for f in filters]
        )
    said = client.get(f"/api/sites/{site['id']}/opportunities", asked)
    assert said.status_code == status, said.content
    return said.json()


def why(client, site: dict, **asked) -> dict[str, list[str]]:
    rows = get(client, site, **asked)["rows"]
    return {row["address"].removeprefix("https://example.com/au/"): row["why"] for row in rows}


def set_limits(client, site: dict, status: int = 200, **limits) -> dict:
    now = next(s for s in client.get("/api/sites").json()["sites"] if s["id"] == site["id"])
    body = {k: now[k] for k in ("name", "home", "scopes", "markets")} | {"limits": limits}
    said = send(client, "put", f"/api/sites/{site['id']}", body)
    assert said.status_code == status, said.content
    return said.json()


@pytest.mark.parametrize(
    ("before", "now", "other", "losing"),
    [
        (10, 5, 0, True),  # five fewer, and never less than five
        (10, 6, 0, False),
        (25, 20, 0, True),  # exactly a fifth
        (26, 21, 0, False),  # five fewer, but under a fifth
        (20, 14, 100, True),  # six is 5% of the site's 120
        (20, 15, 100, False),
        (20, 10, 5000, True),  # ten is always enough
        (20, 11, 5000, False),
    ],
)
def test_losing_clicks_at_its_limits(fixture_site, before, now, other, losing):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(
        site,
        {
            BEFORE: [(FLIGHTS, "flights", before, 50, 2.0), (HOTELS, "hotels", other, 6000, 2.0)],
            NEWEST: [(FLIGHTS, "flights", now, 50, 2.0), (HOTELS, "hotels", other, 6000, 2.0)],
        },
    )
    assert why(client, site) == ({"flights": ["losing"]} if losing else {})


@pytest.mark.parametrize(
    ("position", "impressions", "close"),
    [(4.0, 100, True), (20.0, 100, True), (3.9, 100, False), (20.1, 100, False), (8.0, 99, False)],
)
def test_close_to_the_top_at_its_limits(fixture_site, position, impressions, close):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, {NEWEST: [(FLIGHTS, "flights", 1, impressions, position)]})
    assert why(client, site) == ({"flights": ["close"]} if close else {})


def test_a_missing_day_is_never_a_fall(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    gone = NEWEST - DAY * 3
    rows = {
        gone - DAY * 28: [(FLIGHTS, "flights", 50, 90, 2.0)],
        NEWEST: [(FLIGHTS, "flights", 9, 60, 2.0)],
        BEFORE: [(FLIGHTS, "flights", 10, 60, 2.0)],
    }
    prop = fill(site, rows, without=[gone])
    # Google has figures for the day, and its pages never came in.
    own = {"workspace_id": prop.workspace_id, "property": prop, "imported": timezone.now()}
    SearchPart.objects.create(**own, source="web", kind="total", day=gone)
    said = get(client, site)
    assert said["search"]["missing"]["days"] == 1
    assert said["rows"] == []
    # With the day in and nothing on it, the same figures are one.
    hold(site, SITE, {gone: [(CARS, "quiet", 0, 1, 1.0)]})
    assert why(client, site) == {"flights": ["losing"]}


def test_a_month_alone_has_nothing_to_have_fallen_from(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "flights", 0, 10, 8.0)] for n in range(30)})
    said = get(client, site)
    assert said["search"]["before"] is None
    assert [row["why"] for row in said["rows"]] == [["close"]]


def test_potential_clicks_wait_for_enough_to_go_by(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    choose(client, site, by_path("/au/flights"), "cheap flights")
    rows = [
        (FLIGHTS, "cheap flights", 10, 500, 8.0),
        (HOTELS, "hotels", 1, 900, 9.0),
    ]
    fill(site, {NEWEST: rows})
    said = get(client, site)
    assert (said["rate"], [row["estimate"] for row in said["rows"]]) == (None, [None, None])
    # So those shown most come first.
    assert [row["now"]["impressions"] for row in said["rows"]] == [900, 500]
    # A tenth of those who saw the site third clicked.
    SearchDay.objects.filter(day=NEWEST - DAY).delete()
    hold(site, SITE, {NEWEST - DAY: [(CARS, "cars", 100, 1000, 3.0)]})
    said = get(client, site)
    assert said["rate"] == pytest.approx(0.1)
    hotels, flights = said["rows"]
    assert flights["estimate"] == {
        "clicks": 40,
        "lost": 0,
        "impressions": 500,
        "now": 10,
        "position": 8.0,
        "then": 50,
    }
    # Its keyword is the one suggested for it.
    assert (hotels["keyword"], hotels["estimate"]["clicks"]) == ("hotels", 89)


def test_potential_clicks_are_the_larger_of_the_two(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    choose(client, site, by_path("/au/flights"), "cheap flights")
    fill(
        site,
        {
            BEFORE: [(FLIGHTS, "cheap flights", 90, 500, 2.0), (HOTELS, "hotels", 30, 500, 2.0)],
            NEWEST: [
                (FLIGHTS, "cheap flights", 10, 500, 8.0),
                (HOTELS, "hotels", 5, 500, 2.0),
                (CARS, "cars", 100, 1000, 3.0),
            ],
        },
    )
    flights, hotels = get(client, site)["rows"]
    # 80 lost, and 40 to gain: not 120.
    assert (flights["why"], flights["estimate"]["clicks"]) == (["losing", "close"], 80)
    # Above third already, so only what it lost.
    assert (hotels["estimate"]["clicks"], hotels["estimate"]["then"]) == (25, None)


def test_the_limits_are_the_sites_own(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, {NEWEST: [(FLIGHTS, "flights", 1, 50, 8.0)]})
    assert why(client, site) == {}
    assert set_limits(client, site, close_impressions=50)["limits"]["close_impressions"] == 50
    assert why(client, site) == {"flights": ["close"]}
    # Left out, they stay.
    body = {"name": "Renamed", "home": site["home"], "markets": [{"country": "AU"}]}
    assert send(client, "put", f"/api/sites/{site['id']}", body).json()["limits"]["close_impressions"] == 50
    set_limits(client, site, 400, close_from=9, close_to=8)
    set_limits(client, site, 400, losing_least=11)
    set_limits(client, site, 422, losing_percent=0)


def test_the_list_is_searched_filtered_and_sorted(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(
        site,
        {
            BEFORE: [(HOTELS, "hotels", 40, 300, 2.0)],
            NEWEST: [(FLIGHTS, "flights", 9, 200, 8.0), (HOTELS, "hotels", 1, 300, 2.0)],
        },
    )
    assert list(why(client, site)) == ["hotels", "flights"]
    assert list(why(client, site, sort="clicks")) == ["flights", "hotels"]
    assert list(why(client, site, why="close")) == ["flights"]
    assert list(why(client, site, q="hotel")) == ["hotels"]
    assert list(why(client, site, filters=[("position", "at_least", "5")])) == ["flights"]
    assert (get(client, site, why="close")["total"], get(client, site, why="close")["all"]) == (1, 2)
    get(client, site, 400, filters=[("position", "at_least", "x")])
    assert list(why(client, site, sort="title", titles="false")) == ["flights", "hotels"]
    # Those without a title are counted across the site, whatever the list is narrowed to.
    said = get(client, site, why="close")
    assert (said["unread"], said["pages"]) == (3, 3)


def dismiss(client, site: dict, *found, back=False, status: int = 204) -> None:
    body = {"pages": [str(p.id) for p in found], "back": back}
    said = send(client, "post", f"/api/sites/{site['id']}/opportunities/dismiss", body)
    assert said.status_code == status, said.content


def test_a_page_is_dismissed_in_one_site_and_brought_back(place, fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, {NEWEST: [(FLIGHTS, "flights", 1, 200, 8.0), (HOTELS, "hotels", 1, 300, 9.0)]})
    page = by_path("/au/flights")
    dismiss(client, site, page)
    dismiss(client, site, page)
    said = get(client, site)
    assert (len(said["rows"]), said["all"], said["dismissed"]) == (1, 1, 1)
    assert list(why(client, site, dismissed=True)) == ["flights"]
    dismiss(client, site, page, back=True)
    assert list(why(client, site)) == ["hotels", "flights"]
    # Figures and what is made of them are for owners and admins.
    mel = _login("mel@example.com")
    get(mel, site, 403)
    dismiss(mel, site, page, status=403)
    dismiss(client, {"id": uuid4()}, page, status=404)
    dismiss(client, site, page)
    assert send(client, "delete", f"/api/sites/{site['id']}", {}).status_code == 204
    assert not DismissedPage._base_manager.exists()


def optimise(client, site: dict, *found, status: int = 202, agreed=100, tail="", **more) -> dict:
    body = {"pages": [str(p.id) for p in found], "agreed": agreed, **more}
    said = send(client, "post", f"/api/sites/{site['id']}/optimise{tail}", body)
    assert said.status_code == status, said.content
    return said.json()


def test_several_pages_get_a_brief_once_the_cost_is_agreed(place, fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    flights, hotels, cars = (by_path(f"/au/{n}") for n in ("flights", "hotels", "cars"))
    choose(client, site, flights, "cheap flights")
    choose(client, site, hotels, "beach hotels")
    body = {"pages": [str(p.id) for p in (flights, hotels, cars)]}
    said = send(client, "post", f"/api/sites/{site['id']}/optimise/cost", body).json()
    most = (BUILD + READ) * 2
    assert said == {"to_build": 2, "have_brief": 0, "without_keyword": 1, "cost": float(most)}
    optimise(client, site, flights, hotels, agreed="0.01", status=409)
    Budget.objects.create(workspace=Workspace.objects.get(id=flights.workspace_id), usd="0.01")
    optimise(client, site, flights, hotels, status=409)
    assert not Brief._base_manager.filter(page=flights).exists()
    said = optimise(client, site, flights, hotels, agreed=str(most), tail="?over_budget=true")
    assert said == {"built": 2, "given": 0}
    made = {b.page_id: b for b in Brief._base_manager.filter(page__in=[flights, hotels])}
    assert (made[flights.id].keyword, str(made[flights.id].site_id)) == ("cheap flights", site["id"])
    assert Draft._base_manager.filter(brief__in=made.values()).count() == 2
    # Asked for again, there is nothing left to build.
    optimise(client, site, flights, hotels, status=400)
    optimise(_login("vic@example.com"), site, cars, status=403)


def test_a_batch_holds_up_no_brief_asked_for_on_its_own(place, fixture_site, settings):  # noqa: F811
    client, site, _, _ = fixture_site
    settings.MAX_BRIEFS_IN_FLIGHT = 1
    found = [by_path("/au/flights"), by_path("/au/hotels")]
    for page in found:
        choose(client, site, page, page.address[-6:])
    Job.objects.all().delete()
    Brief._base_manager.update(status=Brief.Status.READY)
    optimise(client, site, *found)
    own = send(client, "post", "/api/briefs", {"keyword": "on its own"})
    assert own.status_code == 201, own.content
    order = [jobs.claim(("build_brief",)).payload["brief_id"] for _ in range(3)]
    assert order[0] == own.json()["id"]
    assert [Brief._base_manager.get(id=i).page_id for i in order[1:]] == [p.id for p in found]


def test_pages_are_given_to_a_writer_with_the_briefs_they_have(place, fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    flights, cars = by_path("/au/flights"), by_path("/au/cars")
    choose(client, site, flights, "cheap flights")
    own = {"workspace_id": cars.workspace_id}
    brief = Brief.objects.create(**own, keyword="cars", country="AU", site_id=site["id"], page=cars)
    Draft.objects.create(**own, brief=brief)
    here = Membership.objects.filter(organisation__workspaces=cars.workspace_id)
    gus, mel = (here.get(user__email=f"{name}@example.com") for name in ("gus", "mel"))
    optimise(client, site, flights, cars, writer=str(mel.user_id), status=404)
    assert not Brief._base_manager.filter(page=flights).exists()
    assert optimise(client, site, flights, cars, writer=str(gus.user_id)) == {"built": 1, "given": 2}
    assert optimise(client, site, flights, cars, writer=str(gus.user_id)) == {"built": 0, "given": 2}
    given = BriefAssignment.objects.filter(membership=gus, brief__page__in=[flights, cars])
    assert given.count() == 2


def test_pages_of_another_site_are_passed_over(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    other = make_site(client, name="Other", scopes=[{"host": "example.com", "path": "/nz"}])
    optimise(client, other, by_path("/au/flights"), status=400)
