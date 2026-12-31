"""Pages that could link to a page or a draft (decision 0208)."""

from __future__ import annotations

import httpx
import pytest

from briefs.models import Brief, Draft
from sites import inbound
from sites.models import Page, Site

from .test_site_index import HTML, by_path, fixture_site, page, read, site_web  # noqa: F401 - fixtures
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

CARS = page(
    "Car hire in Bali | Example",
    "Car hire in Bali",
    ("Scooter rental", "Before you pick up a car, look for cheap flights to Bali and book those first."),
)


@pytest.fixture
def mentioned(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=CARS)
    read(client, site)
    return client, site


def linkers(client, site, path: str) -> dict:
    response = client.get(f"/api/sites/{site['id']}/pages/{by_path(path).id}/linkers")
    assert response.status_code == 200, response.content
    return response.json()


def test_a_page_that_writes_the_name_and_does_not_link_is_listed_with_its_sentence(mentioned):
    client, site = mentioned
    found = linkers(client, site, "/au/flights")
    assert found["state"] == "ready" and (found["read"], found["listed"]) == (3, 3)
    [match] = found["matches"]
    assert match["page"] == str(by_path("/au/cars").id)
    assert match["words"].lower() == "cheap flights to bali"
    assert match["sentence"].startswith("Before you pick up a car")
    assert match["impressions"] is None


def test_a_draft_that_is_not_published_is_found_by_what_it_calls_itself(mentioned):
    client, site = mentioned
    held = Site.objects.get(id=site["id"])
    brief = Brief.objects.create(
        workspace_id=held.workspace_id, status=Brief.Status.READY, keyword="cheap flights to bali", site=held
    )
    Draft.objects.create(workspace_id=held.workspace_id, brief=brief)
    response = client.get(f"/api/briefs/{brief.id}/linkers")
    assert response.status_code == 200, response.content
    addresses = [m["address"] for m in response.json()["matches"]]
    assert "https://example.com/au/cars" in addresses


def test_no_site_and_another_workspaces_page(mentioned):
    client, site = mentioned
    held = Site.objects.get(id=site["id"])
    brief = Brief.objects.create(workspace_id=held.workspace_id, status=Brief.Status.READY, keyword="x")
    Draft.objects.create(workspace_id=held.workspace_id, brief=brief)
    assert client.get(f"/api/briefs/{brief.id}/linkers").json()["state"] == "no_site"
    other = f"/api/sites/{held.id}/pages/{brief.id}/linkers"
    assert client.get(other).status_code == 404
    assert inbound.find(held.workspace, held, by_path("/au/hotels").id).state == "ready"


def test_a_draft_is_not_offered_itself_and_unread_links_are_not_offered(mentioned):
    client, site = mentioned
    held = Site.objects.get(id=site["id"])
    brief = Brief.objects.create(
        workspace_id=held.workspace_id,
        status=Brief.Status.READY,
        keyword="cheap flights to bali",
        site=held,
        imported_from="https://www.example.com/au/cars/?utm_source=news",
    )
    Draft.objects.create(workspace_id=held.workspace_id, brief=brief)
    assert client.get(f"/api/briefs/{brief.id}/linkers").json()["matches"] == []
    Page.objects.filter(id=by_path("/au/cars").id).update(links_version=None)
    assert linkers(client, site, "/au/flights")["matches"] == []
    Page.objects.filter(id=by_path("/au/flights").id).update(mark="noindex")
    assert linkers(client, site, "/au/flights")["state"] == "not_listed"
