"""Target keywords: docs/decisions/0111. Every address, query and number here is made up."""

from uuid import uuid4

import pytest
from django.db import transaction

from accounts.models import hold_workspace
from briefs.models import Brief, Draft
from googledata import keywords
from googledata.keywords import Searched
from sites.models import Page, PageKeyword, SitePage

from .helpers import send
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import make_site, site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS, pages, paths
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

HOME = "https://example.com/"


def suggest(*pages, taken=()) -> list[str]:
    """What each page of (path, title, searches) is given."""
    ids = [uuid4() for _ in pages]
    listed = [(i, title, HOME + path) for i, (path, title, _) in zip(ids, pages, strict=True)]
    found = {i: [Searched(*s) for s in searches] for i, (_, _, searches) in zip(ids, pages, strict=True)}
    said = keywords.suggested(listed, found, taken)
    # The order pages come in never matters.
    assert keywords.suggested(listed[::-1], found, taken) == said
    return [said.get(i, "") for i in ids]


def test_the_search_that_matches_the_title_comes_before_the_most_clicked():
    page = (
        "cheap-flights",
        "Cheap flights from Perth",
        [("perth", 50, 900, 3.0), ("cheap flights", 1, 9, 40.0)],
    )
    assert suggest(page) == ["cheap flights"]


def test_without_a_match_it_is_the_most_clicked_that_does_well():
    searches = [("red shoes", 9, 90, 25.0), ("blue shoes", 5, 50, 8.0), ("green shoes", 4, 900, 2.0)]
    assert suggest(("a-guide", "A guide", searches)) == ["blue shoes"]
    # One or two clicks is chance: the one shown more often wins.
    assert suggest(("a-guide", "A guide", [("one", 2, 20, 5.0), ("two", 0, 80, 9.0)])) == ["two"]


def test_ties_go_the_same_way_each_time():
    searches = [("b shoes", 5, 50, 8.0), ("a shoes", 5, 50, 8.0)]
    assert suggest(("guide", "", searches)) == suggest(("guide", "", searches[::-1])) == ["a shoes"]


def test_a_search_goes_to_one_page_and_never_one_already_taken():
    shared = [("hiking boots", 5, 50, 4.0), ("boots", 4, 40, 4.0)]
    pages_ = (("hiking-boots", "Hiking boots", shared), ("walking", "Walking", shared))
    assert suggest(*pages_) == ["hiking boots", "boots"]
    assert suggest(*pages_, taken=["Hiking  Boots"]) == ["boots", ""]


def test_a_page_with_nothing_to_go_by_has_none():
    assert suggest(("a", "A", [])) == [""]
    assert suggest(("a", "A", [("rare search", 1, 2, 60.0)])) == [""]
    assert suggest(("a", "A", [("site:example.com", 90, 900, 1.0), ('"a quote"', 90, 900, 1.0)])) == [""]


def test_another_is_only_better_when_clearly_so():
    found = [Searched("new", 25, 100, 2.0), Searched("mine", 10, 100, 2.0)]
    assert keywords.better("Mine", found) == "new"
    assert keywords.better("mine", [Searched("new", 19, 100, 2.0), found[1]]) == ""
    assert keywords.better("never shown", [Searched("new", 9, 100, 2.0)]) == ""
    assert keywords.better("new", found) == ""


# --- through the app ----------------------------------------------------------------------


def choose(client, site: dict, page: Page, keyword: str, status: int = 204) -> None:
    response = send(client, "put", f"/api/sites/{site['id']}/pages/{page.id}/keyword", {"keyword": keyword})
    assert response.status_code == status, response.content


def targets(client, site: dict) -> dict[str, tuple]:
    said = pages(client, site)
    return {
        path.removeprefix("/au/"): (row["keyword"], row["keyword_source"], row["keyword_position"])
        for path, row in zip(paths(said), said["rows"], strict=True)
    }


@pytest.mark.django_db(transaction=True)
def test_a_chosen_keyword_stays_through_a_new_import(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST: [(FLIGHTS, "flights now", 5, 50, 2.0), (FLIGHTS, "cheap flights", 3, 30, 6.0)]})
    assert targets(client, site)["flights"] == ("flights now", "suggested", 2.0)
    page = by_path("/au/flights")
    choose(client, site, page, "  Cheap   Flights ")
    # Its position changes at once, and Google's spelling of a search is found by any other.
    assert targets(client, site)["flights"] == ("Cheap Flights", "chosen", 6.0)
    hold(site, "https://example.com/au/", {NEWEST - DAY: [(FLIGHTS, "flights now", 90, 900, 1.0)]})
    row = pages(client, site)["rows"][0]
    assert (row["keyword"], row["keyword_source"], row["keyword_better"]) == (
        "Cheap Flights",
        "chosen",
        "flights now",
    )
    choose(client, site, page, "")
    assert targets(client, site)["flights"][:2] == ("flights now", "suggested")


@pytest.mark.django_db(transaction=True)
def test_a_page_with_a_brief_has_its_keyword_and_two_the_same_are_flagged(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    page = by_path("/au/cars")
    brief = Brief.objects.create(
        workspace_id=page.workspace_id, keyword="Car hire", country="AU", site_id=site["id"], page=page
    )
    Draft.objects.create(workspace_id=page.workspace_id, brief=brief)
    # Without Search Console the rest start empty.
    assert targets(client, site) == {
        "cars": ("Car hire", "brief", None),
        "flights": ("", "", None),
        "hotels": ("", "", None),
    }
    choose(client, site, by_path("/au/hotels"), "car  hire")
    assert [row["keyword_shared"] for row in pages(client, site)["rows"]] == [True, False, True]
    assert paths(pages(client, site, filters=[("keyword", "contains", "HIRE")])) == ["/au/cars", "/au/hotels"]
    # Those without one come last either way.
    assert paths(pages(client, site, sort="keyword", direction="desc"))[-1] == "/au/flights"
    csv = client.get(f"/api/sites/{site['id']}/pages.csv").content.decode("utf-8-sig").splitlines()
    assert csv[0].startswith("Title,Address,Target keyword") and ",Car hire" in csv[1]


@pytest.mark.django_db(transaction=True)
def test_a_page_in_two_sites_has_a_keyword_in_each(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    other = make_site(client, name="Other", scopes=[{"host": "example.com", "path": "/au/flights"}])
    with transaction.atomic():
        assert hold_workspace(page.workspace_id)
        SitePage.objects.create(workspace_id=page.workspace_id, site_id=other["id"], page=page)
    choose(client, site, page, "flights")
    choose(client, other, page, "airfares")
    assert targets(client, site)["flights"][0] == "flights"
    assert targets(client, other)["flights"][0] == "airfares"
    assert send(client, "delete", f"/api/sites/{other['id']}", {}).status_code == 204
    assert [k.keyword for k in PageKeyword._base_manager.all()] == ["flights"]


@pytest.mark.django_db(transaction=True)
def test_who_can_choose_and_who_sees_a_suggestion(place, fixture_site):  # noqa: F811
    owner, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST: [(FLIGHTS, "secret plan", 5, 50, 2.0)]})
    vic, mel = _login("vic@example.com"), _login("mel@example.com")
    page = by_path("/au/flights")
    assert targets(owner, site)["flights"] == ("secret plan", "suggested", 2.0)
    # Made from figures they may not see.
    assert targets(mel, site)["flights"] == targets(vic, site)["flights"] == ("", "", None)
    choose(vic, site, page, "mine", 403)
    choose(_login("gus@example.com"), site, page, "mine", 403)
    choose(owner, site, Page(id=uuid4()), "mine", 404)
    choose(mel, site, page, "mine")
    assert targets(vic, site)["flights"] == ("mine", "chosen", None)


@pytest.mark.django_db(transaction=True)
def test_positions_are_the_pages_own(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(
        site,
        SITE,
        {
            NEWEST: [(FLIGHTS, "travel", 1, 10, 3.0), (HOTELS, "travel", 5, 90, 9.0)],
            NEWEST - DAY: [(FLIGHTS, "travel", 1, 30, 7.0)],
        },
    )
    choose(client, site, by_path("/au/flights"), "travel")
    assert targets(client, site)["flights"] == ("travel", "chosen", 6.0)
    # Hotels would be given it, had it not been chosen for another page.
    assert targets(client, site)["hotels"] == ("", "", None)
