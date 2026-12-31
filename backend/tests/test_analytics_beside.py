"""Google Analytics figures beside search (docs/decisions/0144). Everything here is made up."""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from accounts.models import Workspace
from analytics.models import AnalyticsPart, LandingDay, SiteAnalytics
from googledata.models import PageDay
from sites.models import Page, PageUrl, Site

from .test_analytics_screen import TODAY, Held
from .test_search_console_pages import FLIGHTS, NEWEST, SITE
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import fill, pages, paths
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.no_lock_order_check]

DAY = timedelta(days=1)
HOST = "example.com"


def back(day: date) -> int:
    """How many days ago, as `Held` counts them."""
    return (TODAY - day).days


NEW = back(NEWEST)


@pytest.fixture
def held(fixture_site):  # noqa: F811
    """56 days of both, up to the same day."""
    _, site, _, _ = fixture_site
    fill(site, 56)
    return Held(site["id"], days=range(NEW, NEW + 56))


def beside(client, site: dict, status: int = 200, **asked) -> dict:
    asked = {"start": NEWEST - DAY * 27, "end": NEWEST, **asked}
    said = client.get(f"/api/sites/{site['id']}/visits/beside", asked)
    assert said.status_code == status, said.content
    return said.json()


COMPARED = {"before_start": NEWEST - DAY * 55, "before_end": NEWEST - DAY * 28}


def row_of(said: dict, path: str) -> dict:
    return next(row for row in said["rows"] if row["address"].endswith(path))


# --- the list of pages --------------------------------------------------------------------


def test_visits_are_in_the_list_only_when_asked_for(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.visit(NEW, "/au/flights", host=HOST, sessions=7, key_events=2, revenue=12.5)
    held.visit(NEW + 28, "/au/flights", host=HOST, sessions=3)
    without = pages(client, site)
    assert without["analytics"] and without["visits"] is None and without["rows"][0]["visits"] is None
    said = pages(client, site, visits=True)
    assert said["visits"] == {
        "measures": ["sessions", "key_events", "revenue"], "currency": "AUD", "revenue_unknown": "",
        "missing": 0, "short": 0, "compared": True,
    }  # fmt: skip
    flights = row_of(said, "/au/flights")
    assert [flights["visits"][m] for m in ("sessions", "key_events", "revenue")] == [7, 2, 12.5]
    assert flights["visits_before"]["sessions"] == 3
    # Days came in and nobody began a visit there.
    assert row_of(said, "/au/hotels")["visits"]["sessions"] == 0


def test_the_list_is_put_in_order_of_visits(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.visit(NEW, "/au/hotels", host=HOST, sessions=9)
    held.visit(NEW, "/au/cars", host=HOST, sessions=4)
    assert paths(pages(client, site, visits=True, sort="sessions")) == [
        "/au/hotels",
        "/au/cars",
        "/au/flights",
    ]
    assert paths(pages(client, site, sort="sessions", direction="asc"))[0] == "/au/flights"


def test_a_page_with_two_addresses_has_the_visits_of_both_in_the_list_and_its_panel(
    fixture_site,  # noqa: F811
    held,
):
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    PageUrl.objects.create(workspace=page.workspace, page=page, key=f"{HOST}/old", host=HOST, path="/old")
    held.visit(NEW, "/au/flights", host=HOST, sessions=7)
    held.visit(NEW, "/old", host=HOST, sessions=2)
    # Outside the site's scopes, so not counted for it.
    listed = row_of(pages(client, site, visits=True), "/au/flights")["visits"]["sessions"]
    assert listed == beside(client, site, page=page.id)["now"]["sessions"] == 7
    PageUrl.objects.filter(key=f"{HOST}/old").update(key=f"{HOST}/au/old")
    held.visit(NEW, "/au/old", host=HOST, sessions=5)
    listed = row_of(pages(client, site, visits=True), "/au/flights")["visits"]["sessions"]
    assert listed == beside(client, site, page=page.id)["now"]["sessions"] == 12


def test_a_page_told_apart_by_its_query_only_is_unknown(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.visit(NEW, "/au/flights", host=HOST, sessions=7)
    page = by_path("/au/flights").id
    PageUrl.objects.filter(page_id=page).update(key=f"{HOST}/au/flights?id=1")
    said = pages(client, site, visits=True)
    assert next(row for row in said["rows"] if row["id"] == str(page))["visits"] is None
    one = beside(client, site, page=page)
    assert one["connected"] and one["queried"] and one["now"] is None


def test_no_days_held_is_unknown_and_not_none_at_all(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, 56)
    Held(site["id"], days=range(NEW - 40, NEW - 30))
    said = pages(client, site, visits=True)
    assert said["visits"]["missing"] == 28 and not said["visits"]["compared"]
    assert {row["visits"] for row in said["rows"]} == {None}
    chart = beside(client, site, **COMPARED)
    assert chart["absent"] and chart["now"] is None and chart["before"] is None
    assert {p["now"] for p in chart["points"]} == {None}


def test_periods_with_a_day_missing_are_not_compared(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.visit(NEW, "/au/flights", host=HOST, sessions=7)
    held.visit(NEW + 30, "/au/flights", host=HOST, sessions=7)
    assert beside(client, site, **COMPARED)["before"]["sessions"] == 7
    AnalyticsPart.objects.filter(day=NEWEST - DAY * 40).delete()
    said = pages(client, site, visits=True)
    assert (said["visits"]["missing"], said["visits"]["compared"]) == (0, False)
    assert row_of(said, "/au/flights")["visits_before"] is None
    assert beside(client, site, **COMPARED)["before"] is None


def test_a_site_without_a_property_has_none(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, 56)
    said = pages(client, site, visits=True)
    assert said["visits"] is None and said["analytics"] is False
    assert beside(client, site)["connected"] is False


# --- the chart ----------------------------------------------------------------------------


def test_the_chart_has_the_very_points_of_search_consoles(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.visit(NEW + 3, "/au/flights", host=HOST, sessions=5)
    for span in (28, 56):
        first = NEWEST - DAY * (span - 1)
        search = client.get(
            f"/api/sites/{site['id']}/performance", {"range": f"{first}_{NEWEST}", "compare": "none"}
        )
        points = [(p["start"], p["end"]) for p in search.json()["chart"]["points"]]
        said = beside(client, site, start=first)
        assert [(p["start"], p["end"]) for p in said["points"]] == points
        assert sum(p["now"]["sessions"] for p in said["points"]) == said["now"]["sessions"] == 5


def test_days_that_may_change_are_after_the_period_and_in_no_total(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.parts(["landing"], [NEW - 1])
    held.visit(NEW - 1, "/au/flights", host=HOST, sessions=4)
    said = beside(client, site, until=NEWEST + DAY * 2)
    assert said["now"]["sessions"] == 0
    assert [(d["day"], d["sessions"]) for d in said["changing"]] == [
        (str(NEWEST + DAY), 4),
        # Not in yet, so not none at all.
        (str(NEWEST + DAY * 2), None),
    ]


@pytest.mark.parametrize(
    "dates",
    [
        {"start": NEWEST + DAY},
        {"start": "0001-01-01"},
        {"before_start": "2026-02-02", "before_end": "2026-02-01"},
        {"until": NEWEST - DAY},
        {"until": "9999-12-31"},
    ],
)
def test_odd_dates_are_refused(fixture_site, held, dates):  # noqa: F811
    client, site, _, _ = fixture_site
    beside(client, site, 400, **dates)


def test_the_first_and_last_dates_there_are_are_refused(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    beside(client, site, 400, start="0001-01-01", end="0001-01-03")
    beside(client, site, 400, start="9999-12-30", end="9999-12-31")


# --- who may see it -----------------------------------------------------------------------


def test_only_owners_and_admins_get_visits(place, fixture_site):  # noqa: F811
    _, site, _, _ = fixture_site
    fill(site, 56)
    held = Held(site["id"], days=range(NEW, NEW + 56))
    held.visit(NEW, "/au/flights", host=HOST, sessions=7)
    for who in ("mel", "vic"):
        them = _login(f"{who}@example.com")
        said = pages(them, site, visits=True, sort="sessions")
        assert (
            said["visits"] is None
            and not said["analytics"]
            and {row["visits"] for row in said["rows"]} == {None}
        )
        beside(them, site, 403)
    assert pages(_login("ada@example.com"), site, visits=True)["rows"][0]["visits"]["sessions"] == 7


def test_another_workspaces_pages_and_figures_stay_there(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    mine = Site.objects.get(id=site["id"]).workspace
    other = Workspace.objects.create(name="Other", organisation=mine.organisation)
    theirs = Site.objects.create(workspace=other, name="Theirs", home=SITE)
    now = timezone.now()
    page = Page.objects.create(workspace=other, address=FLIGHTS, first_seen=now, last_seen=now)
    beside(client, {"id": str(theirs.id)}, 404)
    beside(client, site, 404, page=page.id)
    beside(client, site, 404, page=uuid4())


def test_one_page_says_where_its_visits_came_from(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.visit(NEW, "/au/flights", host=HOST, sessions=7, key_events=1, event="sign_up")
    held.visit(NEW, "/au/hotels", host=HOST, sessions=9, channel="Direct")
    said = beside(client, site, page=by_path("/au/flights").id)
    assert [(r["name"], r["now"]["sessions"]) for r in said["channels"]] == [("Organic Search", 7)]
    assert [r["name"] for r in said["events"]] == ["sign_up"]


def test_nothing_ties_a_key_event_to_a_search(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.visit(NEW, "/au/flights", host=HOST, sessions=7, key_events=3)
    at = f"/api/sites/{site['id']}"
    page = by_path("/au/flights").id
    said = client.get(f"{at}/pages/{page}").json()["searches"]
    said += client.get(f"{at}/performance/table", {"by": "queries"}).json()["rows"]
    assert said and not any({"key_events", "sessions", "visits"} & set(row) for row in said)


def test_search_consoles_own_figures_are_the_same_with_visits(fixture_site, held):  # noqa: F811
    client, site, _, _ = fixture_site
    held.visit(NEW, "/au/flights", host=HOST, sessions=7)
    assert PageDay.objects.exists() and LandingDay.objects.exists() and SiteAnalytics.objects.exists()
    a, b = pages(client, site), pages(client, site, visits=True)
    assert [r["now"] for r in a["rows"]] == [r["now"] for r in b["rows"]] and a["search"] == b["search"]
