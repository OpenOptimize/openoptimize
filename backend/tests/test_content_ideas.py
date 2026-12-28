"""Content ideas: docs/decisions/0115. Everything here is made up, and nothing is searched for or
paid for."""

from uuid import uuid4

import pytest

from briefs.models import Brief, Draft
from sites.models import DismissedIdea, Page
from usage import budget

from .helpers import send
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_target_keywords import choose
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)
BUILD = budget.estimate_build("build_brief", None)


def fill(site: dict, *rows) -> None:
    hold(
        site,
        SITE,
        {NEWEST: list(rows), **{NEWEST - DAY * n: [(FLIGHTS, "x", 0, 1, 1.0)] for n in range(1, 30)}},
    )


def get(client, site: dict, status: int = 200, **asked) -> dict:
    said = client.get(f"/api/sites/{site['id']}/ideas", asked)
    assert said.status_code == status, said.content
    return said.json()


def names(client, site: dict, **asked) -> list[str]:
    return [row["keyword"] for row in get(client, site, **asked)["rows"]]


def post(client, site: dict, path: str, status: int, *ideas, **more):
    body = {"ideas": list(ideas), **more}
    said = send(client, "post", f"/api/sites/{site['id']}/ideas/{path}", body)
    assert said.status_code == status, said.content
    return said.json() if said.content else None


@pytest.mark.parametrize(
    ("text", "impressions", "position", "listed"),
    [
        ("travel insurance", 10, 20.1, True),
        ("travel insurance", 10, 20.0, False),
        ("travel insurance", 9, 50.0, False),
        ("insurance", 90, 50.0, False),  # one word
        ("the insurance", 90, 50.0, False),  # and one that says nothing
        ("site:example.com insurance", 90, 50.0, False),
        ('"travel insurance"', 90, 50.0, False),
        ("travel insurance " * 8, 90, 50.0, False),  # longer than a brief's keyword
    ],
)
def test_which_searches_are_ideas(fixture_site, text, impressions, position, listed):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, (FLIGHTS, text.strip(), 0, impressions, position))
    assert names(client, site) == ([text] if listed else [])


def test_what_a_page_is_about_is_not_an_idea(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    Page.objects.filter(id=by_path("/au/hotels").id).update(title="Beach resorts for families")
    choose(client, site, by_path("/au/cars"), "van hire perth")
    asked = [
        "families beach resorts",  # its title, in any order
        "beach hotels",  # its title and its address
        "van hire perth",  # a target keyword
        "van hire",
        "beach hire",  # a word from each of two pages is neither
    ]
    fill(site, *[(FLIGHTS, text, 0, 50, 40.0) for text in asked])
    assert names(client, site) == ["beach hire"]


def test_an_idea_says_what_google_shows_and_the_brief_it_has(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    other = "https://example.com/au/not-listed"
    fill(
        site,
        (FLIGHTS, "travel insurance", 0, 30, 40.0),
        (HOTELS, "travel insurance", 0, 90, 30.0),
        (other, "lost luggage", 0, 80, 60.0),
    )
    insurance, luggage = get(client, site)["rows"]
    # The page shown most for it, and every page's figures together.
    assert insurance["address"] == HOTELS and insurance["page"] == str(by_path("/au/hotels").id)
    assert (insurance["impressions"], insurance["position"], insurance["brief"]) == (120, 32.5, None)
    assert (luggage["address"], luggage["page"]) == (other, None)
    said = send(client, "post", "/api/briefs", {"keyword": "Travel  Insurance", "site": site["id"]})
    assert get(client, site)["rows"][0]["brief"] == said.json()["id"]
    # Another site's, or none's, is not this site's.
    Brief._base_manager.update(site=None)
    assert get(client, site)["rows"][0]["brief"] is None


def test_ideas_are_searched_and_sorted(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, (FLIGHTS, "travel insurance", 0, 30, 40.0), (FLIGHTS, "lost luggage", 0, 80, 60.0))
    assert names(client, site) == ["lost luggage", "travel insurance"]
    assert names(client, site, sort="position") == ["travel insurance", "lost luggage"]
    assert names(client, site, sort="query", direction="desc") == ["travel insurance", "lost luggage"]
    assert names(client, site, q="LUGG") == ["lost luggage"]


def test_an_idea_is_dismissed_and_brought_back(place, fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, (FLIGHTS, "travel insurance", 0, 30, 40.0), (FLIGHTS, "lost luggage", 0, 80, 60.0))
    post(client, site, "dismiss", 204, "Lost  luggage", "lost luggage")
    said = get(client, site)
    assert (said["all"], said["dismissed"], said["rows"][0]["keyword"]) == (1, 1, "travel insurance")
    assert names(client, site, dismissed=True) == ["lost luggage"]
    post(client, site, "dismiss", 204, "lost luggage", back=True)
    assert len(names(client, site)) == 2
    mel = _login("mel@example.com")
    get(mel, site, 403)
    post(mel, site, "dismiss", 403, "lost luggage")
    post(client, {"id": uuid4()}, "dismiss", 404, "lost luggage")
    post(client, site, "dismiss", 204, "lost luggage")
    assert send(client, "delete", f"/api/sites/{site['id']}", {}).status_code == 204
    assert not DismissedIdea._base_manager.exists()


def test_several_ideas_get_a_brief_for_the_site_once_the_cost_is_agreed(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    asked = ["travel insurance", "lost luggage"]
    assert post(client, site, "cost", 200, *asked) == {
        "to_build": 2,
        "have_brief": 0,
        "cost": float(BUILD * 2),
    }
    post(client, site, "briefs", 409, *asked, agreed="0.01")
    before = Brief._base_manager.count()
    assert post(client, site, "briefs", 202, *asked, agreed=str(BUILD * 2)) == {"built": 2}
    made = list(Brief._base_manager.order_by("created"))[before:]
    assert [(b.keyword, str(b.site_id), b.page_id, b.country) for b in made] == [
        ("travel insurance", site["id"], None, "AU"),
        ("lost luggage", site["id"], None, "AU"),
    ]
    assert Draft._base_manager.filter(brief__in=made).count() == 2
    # Asked for again, there is nothing more to build or pay.
    assert post(client, site, "briefs", 202, *asked, agreed=0) == {"built": 0}
    assert post(client, site, "cost", 200, *asked)["have_brief"] == 2


def test_without_search_console_there_are_none(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    said = get(client, site)
    assert (said["search"]["state"], said["rows"], said["pages"]) == ("connect", [], 3)
