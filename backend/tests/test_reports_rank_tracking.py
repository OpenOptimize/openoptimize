"""Rank tracking: docs/decisions/0157. Everything here is made up, and nothing is searched for."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from accounts.models import Membership
from googledata import tracked
from googledata.models import (
    Kind,
    OwnQueryDay,
    PageDay,
    QueryDay,
    SearchAddress,
    SearchPart,
    SearchQuery,
    Source,
)
from reports import following
from reports.models import FollowedSearch
from reports.words import percent, tenth
from sites.models import Page, PageKeyword, PageUrl, Site, SitePage

from .helpers import send
from .test_reports import database, get
from .test_reports_ctr_and_falls import lose
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

RANKS = "/rank-tracking"


def follow(client, site: dict, *searches: str, status: int = 204, **more) -> dict | None:
    said = send(client, "put", f"/api/sites/{site['id']}/followed", {"searches": list(searches), **more})
    assert said.status_code == status, said.content
    return said.json() if said.content else None


def is_followed(client, site: dict, search: str) -> bool:
    return client.get(f"/api/sites/{site['id']}/followed", {"search": search}).json()["followed"]


def days_of(client, site: dict, **asked) -> list[dict]:
    said = client.get(f"/api/sites/{site['id']}/followed/days", asked)
    assert said.status_code == 200, said.content
    return said.json()


def target(client, site: dict, address: str, keyword: str) -> Page:
    page = Page._base_manager.get(address=address)
    said = send(client, "put", f"/api/sites/{site['id']}/pages/{page.id}/keyword", {"keyword": keyword})
    assert said.status_code == 204, said.content
    return page


def test_a_search_is_kept_as_google_gives_it():
    assert tracked.asked("  Cheap\0 FLIGHTS  Straße ") == "cheap flights straße"


@database
def test_following_one_and_stopping(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    # From 12 to 6, with the newest day the best.
    days = {NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 10, 6.0 if n < 28 else 12.0)] for n in range(70)}
    days[NEWEST] = [(FLIGHTS, "trips", 1, 10, 2.0)]
    days[NEWEST - DAY * 3] = [(FLIGHTS, "trips", 0, 1, 40.0)]
    hold(site, SITE, days)
    assert get(client, site, RANKS)["rows"] == [] and not is_followed(client, site, "trips")
    follow(client, site, " Trips ", "never seen")
    follow(client, site, "trips")
    assert is_followed(client, site, "TRIPS") and FollowedSearch._base_manager.count() == 2
    said = get(client, site, RANKS)
    seen, unseen = said["rows"]
    assert (seen["name"], seen["address"], seen["follows"]) == ("trips", FLIGHTS, {"page": None})
    values = seen["values"]
    # Every time it was shown counts equally: 26 days of 6, one of 2, and one impression at 40.
    assert values["position"] == round((26 * 60 + 20 + 40) / 271, 2)
    assert (values["best"], values["worst"], values["days"], values["clicks"]) == (2, 40, 28, 27)
    assert values["change"] == round(12 - values["position"], 1)
    assert "40.0 on" in seen["why"] and "shown 1 time." in seen["why"] and "not a live check" in seen["why"]
    # Not seen isn't known to be 0.
    assert {unseen["values"][key] for key in ("position", "change", "days", "clicks", "impressions")} == {
        None
    }
    assert "Google leaves out rare searches" in unseen["why"]
    card = said["card"]
    assert (card["value"], card["label"]) == (1, "of 2 searches moved up a place or more")
    assert card["sentence"].startswith("0 moved down. 1 wasn’t seen.") and card == get(
        client, site, f"{RANKS}/card"
    )
    assert [r["name"] for r in get(client, site, RANKS, settings={"moved": "up"})["rows"]] == ["trips"]
    assert [r["name"] for r in get(client, site, RANKS, settings={"moved": "unseen"})["rows"]] == [
        "never seen"
    ]
    # Over everything stored, there is nothing before to compare with.
    whole = get(client, site, RANKS, range="all")
    assert whole["rows"][0]["values"]["days"] == 70 and whole["rows"][0]["values"]["change"] is None
    assert "change" not in [c["key"] for c in whole["columns"]] and whole["card"]["value"] == 1
    get(client, site, RANKS, range="all", sort="change")
    follow(client, site, "trips", "never seen", followed=False)
    assert not is_followed(client, site, "trips") and not FollowedSearch._base_manager.exists()


@database
def test_target_keywords_are_followed_until_someone_stops(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    rows = [(FLIGHTS, "trips", 2, 10, 4.0), (HOTELS, "trips", 0, 30, 20.0)]
    hold(site, SITE, {NEWEST - DAY * n: rows for n in range(60)})
    offer = get(client, site, RANKS)["offer"]
    assert offer["settings"]["suggested"] == "in" and offer["label"].startswith("Follow ")
    page = target(client, site, FLIGHTS, "Trips")
    (row,) = get(client, site, RANKS)["rows"]
    # For its own page, and not for the other that is shown for it.
    assert row["values"]["position"] == 4 and row["follows"] == {"page": str(page.id)}
    assert row["page"]["id"] == str(page.id) and "chosen for the page" in row["why"]
    follow(client, site, "trips")
    both = get(client, site, RANKS)
    assert both["columns"][0]["key"] == "of" and len({r["id"] for r in both["rows"]}) == 2
    positions = {r["values"]["of"]: r["values"]["position"] for r in both["rows"]}
    assert positions == {"This page": 4, "Whole site": 16}
    follow(client, site, "trips", followed=False)
    follow(client, site, "trips", page=str(page.id), followed=False)
    assert get(client, site, RANKS)["rows"] == []
    follow(client, site, "trips", address=HOTELS)
    follow(client, site, "trips", page=str(page.id))
    assert {r["address"] for r in get(client, site, RANKS)["rows"]} == {FLIGHTS, HOTELS}


@database
def test_a_page_never_shown_still_leads_to_optimize(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST - DAY * n: [(HOTELS, "hotels", 2, 10, 4.0)] for n in range(60)})
    page = target(client, site, FLIGHTS, "trips")
    (row,) = get(client, site, RANKS)["rows"]
    assert (row["address"], row["page"]["id"], row["values"]["position"]) == (FLIGHTS, str(page.id), None)


@database
def test_what_cant_be_followed(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    assert "at least one" in follow(client, site, " ", status=400)["detail"]
    assert "300" in follow(client, site, "a" * 301, status=400)["detail"]
    for address in ("not an address", "https://elsewhere.example/"):
        assert (
            "one of this site’s pages" in follow(client, site, "trips", address=address, status=400)["detail"]
        )
    other = Page._base_manager.create(
        workspace=Site.objects.get(id=site["id"]).workspace,
        address="https://elsewhere.example/a",
        first_seen=timezone.now(),
        last_seen=timezone.now(),
    )
    follow(client, site, "trips", page=str(other.id), status=404)
    assert not FollowedSearch._base_manager.exists()


@database
def test_each_day_is_seen_not_seen_or_not_in(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    days = {
        NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 10, 6.0), (HOTELS, "hotels", 1, 5, 2.0)] for n in range(120)
    }
    days[NEWEST - DAY] = [(HOTELS, "hotels", 1, 5, 2.0)]
    hold(site, SITE, days)
    gone = NEWEST - DAY * 5
    lose(site, {gone})
    for table in (QueryDay, OwnQueryDay):
        table._base_manager.filter(day=gone).delete()
    page = Page._base_manager.get(address=FLIGHTS)
    for more in ({}, {"page": str(page.id)}):
        points = days_of(client, site, search="Trips", **more)
        assert len(points) == 28 and points[-1]["now"]["position"] == 6
        assert points[-2]["now"]["position"] is None and points[-2]["now"]["impressions"] == 0
        assert points[-6]["now"] is None
        # By day however long it is.
        assert len(days_of(client, site, search="trips", range="all", **more)) == 120


@database
def test_the_table_and_the_days_are_counted_in_one_way(fixture_site):  # noqa: F811
    """One old day without the property's own searches decides it for both, whatever dates are shown."""
    client, site, _, _ = fixture_site
    row = Site.objects.get(id=site["id"])
    days = [NEWEST - DAY * n for n in range(84)]
    rows = [(FLIGHTS, "trips", 0, 10, 2.0), (HOTELS, "trips", 0, 10, 12.0)]
    prop = hold(site, "https://example.com/au/", {day: rows for day in days})
    own = {"workspace": row.workspace, "property": prop, "source": Source.WEB}
    query = SearchQuery._base_manager.get(property=prop, query="trips")
    parts = [SearchPart(**own, kind=Kind.TOTAL, day=day, imported=timezone.now()) for day in days]
    SearchPart.objects.bulk_create(parts, ignore_conflicts=True)
    for day in days[:-1]:
        SearchPart.objects.create(**own, kind=Kind.OWN_QUERY, day=day, imported=timezone.now())
        OwnQueryDay.objects.create(
            **own, query=query, day=day, clicks=0, impressions=10, position=2.0, country="aus"
        )
    follow(client, site, "trips")

    def said() -> set:
        (found,) = get(client, site, RANKS)["rows"]
        return {found["values"]["position"], days_of(client, site, search="trips")[-1]["now"]["position"]}

    assert said() == {7}
    SearchPart.objects.create(**own, kind=Kind.OWN_QUERY, day=days[-1], imported=timezone.now())
    # With them on every day, both go by those.
    assert said() == {2}


@pytest.mark.parametrize("role", ["member"])
@database
def test_only_for_those_who_see_the_figures(fixture_site, role):  # noqa: F811
    client, site, _, _ = fixture_site
    Membership.objects.update(role=role)
    follow(client, site, "trips", status=403)
    assert client.get(f"/api/sites/{site['id']}/followed", {"search": "trips"}).status_code == 403
    asked = client.get(f"/api/sites/{site['id']}/followed/days", {"search": "trips"})
    assert asked.status_code == 403


@database
def test_not_in_yet_is_never_said_to_be_not_seen(fixture_site):  # noqa: F811
    """A part of the site whose property stopped, beside one that is up to date."""
    client, site, _, _ = fixture_site
    hold(
        site,
        "https://example.com/au/hotels",
        {NEWEST - DAY * n: [(HOTELS, "rooms", 1, 9, 5.0)] for n in range(70)},
    )
    old = {NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 9, 5.0)] for n in range(40, 70)}
    hold(site, "https://example.com/au/flights", old)
    page = Page._base_manager.get(address=FLIGHTS)
    follow(client, site, "trips", page=str(page.id))
    said = get(client, site, RANKS)
    assert "There are no figures for the page on these dates" in said["rows"][0]["why"]
    assert (
        "Too few days have come in for 1." in said["card"]["sentence"]
        and "seen." not in said["card"]["sentence"]
    )
    assert get(client, site, RANKS, settings={"moved": "unseen"})["rows"] == []
    assert all(p["now"] is None for p in days_of(client, site, search="trips", page=str(page.id)))
    # Google never showed this one, and its own property is the one that stopped.
    SearchAddress._base_manager.filter(address=FLIGHTS).delete()
    assert "There are no figures for the page" in get(client, site, RANKS)["rows"][0]["why"]
    # With some of the dates before it stopped, it is most of them that are missing.
    span = f"{NEWEST - DAY * 48}_{NEWEST - DAY * 21}"
    assert (
        "Too few of these days have come in to say whether the page was seen"
        in (get(client, site, RANKS, range=span)["rows"][0]["why"])
    )


@database
def test_a_page_no_property_covers_is_unknown(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(
        site,
        "https://example.com/au/hotels",
        {NEWEST - DAY * n: [(HOTELS, "rooms", 1, 9, 5.0)] for n in range(70)},
    )
    page = str(Page._base_manager.get(address=FLIGHTS).id)
    follow(client, site, "trips", page=page)
    said = get(client, site, RANKS)
    assert "There are no figures for the page on these dates" in said["rows"][0]["why"]
    assert "Too few days have come in for 1." in said["card"]["sentence"]
    assert all(p["now"] is None for p in days_of(client, site, search="trips", page=page))


@database
@pytest.mark.parametrize("stopped_first", [True, False])
def test_one_followed_for_a_merged_page_wins_over_a_stop(fixture_site, stopped_first):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 10, 6.0)] for n in range(60)})
    hotels = target(client, site, HOTELS, "trips")
    flights = Page._base_manager.get(address=FLIGHTS)
    decisions = [(hotels, False), (flights, True)]
    for page, on in decisions if stopped_first else decisions[::-1]:
        follow(client, site, "trips", page=str(page.id), followed=on)
    PageUrl._base_manager.filter(page=flights).update(page=hotels)
    assert [r["follows"]["page"] for r in get(client, site, RANKS)["rows"]] == [str(hotels.id)]


@database
def test_not_seen_is_said_of_the_days_that_came_in(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    assert days_of(client, site, search="gone") == []
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 10, 6.0)] for n in range(60)})
    follow(client, site, "gone")
    said = get(client, site, RANKS)
    assert "wasn't seen for it on these dates" in said["rows"][0]["why"]
    assert "1 wasn’t seen. " in said["card"]["sentence"]
    lose(site, {NEWEST - DAY * n for n in range(5, 12)})
    said = get(client, site, RANKS)
    assert "wasn't seen for it on the days that have come in" in said["rows"][0]["why"]
    assert "1 wasn’t seen on the days that have come in." in said["card"]["sentence"]


@database
def test_a_quiet_day_is_not_a_missing_one(fixture_site):  # noqa: F811
    """Google lists no day on which nothing on the site was shown."""
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(FLIGHTS, "trips", 0, 2, 5.0)] for n in range(60) if n % 3 == 0}
    prop = hold(site, SITE, days)
    type(prop)._base_manager.filter(id=prop.id).update(looked_since=NEWEST - DAY * 200)
    page = str(Page._base_manager.get(address=FLIGHTS).id)
    for asked in ({}, {"page": page}):
        said = days_of(client, site, search="trips", **asked)
        assert not [p for p in said if p["now"] is None]
        assert sum(1 for p in said if p["now"]["position"] is None) == 28 - 10


@database
def test_a_page_that_left_the_site_can_be_stopped_and_a_merged_one_moves(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    rows = [(FLIGHTS, "trips", 1, 10, 6.0), (HOTELS, "rooms", 1, 10, 6.0)]
    hold(site, SITE, {NEWEST - DAY * n: rows for n in range(60)})
    flights, hotels = (Page._base_manager.get(address=a) for a in (FLIGHTS, HOTELS))
    follow(client, site, "trips", "gone", page=str(flights.id))
    SitePage._base_manager.filter(page=flights).delete()
    assert {r["name"] for r in get(client, site, RANKS)["rows"]} == {"trips", "gone"}
    follow(client, site, "new", page=str(flights.id), status=404)
    follow(client, site, "gone", page=str(flights.id), followed=False)
    # It leads to the other page now, which has all its addresses.
    PageUrl._base_manager.filter(page=flights).update(page=hotels)
    (row,) = get(client, site, RANKS)["rows"]
    assert (row["follows"], row["address"], row["values"]["position"]) == (
        {"page": str(hotels.id)},
        HOTELS,
        6,
    )
    follow(client, site, "trips", page=str(hotels.id), followed=False)
    assert get(client, site, RANKS)["rows"] == []
    # What is left only counts against suggestions.
    assert FollowedSearch._base_manager.get().only_suggested


@database
def test_only_a_decision_against_what_happens_anyway_is_kept(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 10, 6.0)] for n in range(60)})
    page = str(Page._base_manager.get(address=FLIGHTS).id)

    def names() -> list[str]:
        return [r["name"] for r in get(client, site, RANKS)["rows"]]

    follow(client, site, "trips", page=page)
    follow(client, site, "trips", page=page, followed=False)
    # It is what the figures suggest for the page, so that much is kept: it isn't followed as a suggestion.
    assert names() == [] and FollowedSearch._base_manager.get().only_suggested
    assert get(client, site, RANKS, settings={"suggested": "in"})["rows"] == []
    target(client, site, FLIGHTS, "trips")
    assert names() == ["trips"]
    follow(client, site, "trips", page=page, followed=False)
    assert names() == []
    follow(client, site, "trips", page=page)
    assert names() == ["trips"] and not FollowedSearch._base_manager.exists()
    target(client, site, FLIGHTS, "other")
    assert names() == ["other"]


@database
def test_stopping_reads_no_figures(fixture_site, django_assert_max_num_queries):  # noqa: F811
    """Working out the site's suggestions takes seconds on a large one."""
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, "trips", 1, 10, 6.0)] for n in range(60)})
    page = str(target(client, site, FLIGHTS, "flights").id)
    follow(client, site, "anything", page=page)
    with django_assert_max_num_queries(60) as asked:
        follow(client, site, "anything", "flights", page=page, followed=False)
    read = " ".join(q["sql"] for q in asked.captured_queries)
    assert PageKeyword._meta.db_table in read
    assert QueryDay._meta.db_table not in read and PageDay._meta.db_table not in read
    kept = dict(FollowedSearch._base_manager.values_list("search", "only_suggested"))
    assert kept == {"anything": True, "flights": False}
    assert get(client, site, RANKS)["rows"] == []


@database
@pytest.mark.parametrize("had_it", [False, True])
def test_an_older_database_gets_the_column(fixture_site, had_it):  # noqa: F811
    """0003 has been out both with and without it."""
    _, site, _, _ = fixture_site
    table = FollowedSearch._meta.db_table
    of = Site._base_manager.get(id=site["id"])

    def migrate(to=None) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(to or executor.loader.graph.leaf_nodes())

    migrate([("reports", "0003_followed_searches")])
    try:
        with connection.cursor() as cursor:
            for search, on in (("trips", True), ("rooms", False)):
                cursor.execute(
                    f"INSERT INTO {table} (id, workspace_id, site_id, search, followed, decided)"
                    " VALUES (gen_random_uuid(), %s, %s, %s, %s, now())",
                    [of.workspace_id, of.id, search, on],
                )
            if had_it:
                cursor.execute(
                    f"ALTER TABLE {table} ADD COLUMN only_suggested boolean NOT NULL DEFAULT false"
                )
                cursor.execute(f"ALTER TABLE {table} ALTER COLUMN only_suggested DROP DEFAULT")
    finally:
        migrate()
    rows = FollowedSearch._base_manager.values_list("search", "followed", "only_suggested")
    assert set(rows) == {("trips", True, False), ("rooms", False, False)}
    assert [one.search for one in following.followed(of.workspace, of.id, None)] == ["trips"]


@database
def test_text_that_cant_be_stored_is_cleaned(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    follow(client, site, "a\ud800b")
    follow(client, site, "ok", address="https://example.com/au/\ud800", status=400)
    assert FollowedSearch._base_manager.get().search == "a?b"


def test_a_sentence_rounds_as_the_table_does():
    assert [tenth(v) for v in (6.25, 8.25, 6.249, 6.35)] == ["6.3", "8.3", "6.3", "6.3"]
    assert [percent(v) for v in (0.0095238, 0.0605)] == ["0.9%", "6.0%"]
