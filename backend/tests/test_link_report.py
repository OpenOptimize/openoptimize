"""What is worth fixing in a site's internal links (decision 0206)."""

from __future__ import annotations

import httpx
import pytest

from sites import linkreport
from sites.models import Site

from .test_page_links import LINKING, check
from .test_site_index import HTML, by_path, fixture_site, read, site_web  # noqa: F401 - fixtures
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def built(site: dict) -> linkreport.Built:
    held = Site.objects.get(id=site["id"])
    return linkreport.build(held.workspace_id, held)


def shown(found, which, **more) -> list[tuple[str, dict]]:
    _, rows = linkreport.show(found, None, which, **more)
    return [(row.address.removeprefix("https://example.com"), row.values) for row in rows]


@pytest.fixture
def linked_site(fixture_site):  # noqa: F811
    """Cars links, in its text, to a gone page, a moved one and the hotels. Only menus link to
    flights and hotels besides."""
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    replies["/au/gone"] = httpx.Response(404)
    replies["/au/old"] = httpx.Response(301, headers={"location": "/au/flights"})
    replies["/au/hotels/"] = httpx.Response(301, headers={"location": "/au/hotels"})
    Site.objects.filter(id=site["id"]).update(home="https://example.com/au/flights")
    read(client, site)
    check()
    return site


def test_pages_nothing_links_to_in_the_text_are_listed(linked_site):
    found = built(linked_site)
    # Flights is the home page. Cars has no link at all; the others have one in Cars' text.
    assert [address for address, _ in shown(found, "none")] == ["/au/cars"]
    assert dict(shown(found, "most"))["/au/hotels"]["in_text"] == 1
    assert found.nodes[by_path("/au/hotels").id].words == {"a hotel": 1}


def test_broken_and_redirected_links_name_the_page_to_fix(linked_site):
    found = built(linked_site)
    [(address, values)] = shown(found, "broken")
    assert address == "/au/cars"
    assert (values["link"], values["status"], values["place"]) == (
        "https://example.com/au/gone",
        404,
        "Text",
    )
    moved = {values["link"]: values["final"] for _, values in shown(found, "redirected")}
    assert moved == {
        "https://example.com/au/old": "https://example.com/au/flights",
        "https://example.com/au/hotels/": "https://example.com/au/hotels",
    }


def test_clicks_from_the_home_page_follow_any_link(linked_site):
    found = built(linked_site)
    depths = {path: found.nodes[by_path(f"/au/{path}").id].depth for path in ("flights", "hotels", "cars")}
    assert depths == {"flights": 0, "hotels": 1, "cars": None}
    assert [address for address, _ in shown(found, "deep", deep=1)] == ["/au/cars", "/au/hotels"]


def test_impressions_order_the_rows_and_a_page_google_has_nothing_on_has_none(linked_site):
    found = built(linked_site)
    hotels, flights = by_path("/au/hotels").id, by_path("/au/flights").id
    figures = {hotels: {"impressions": 5, "clicks": 1}, flights: {"impressions": 900, "clicks": 9}}
    columns, rows = linkreport.show(found, figures, "most")
    assert [c.key for c in columns][:2] == ["impressions", "clicks"]
    _, few = linkreport.show(found, figures, "few")
    assert [(r.page, r.values["impressions"]) for r in few] == [(flights, 900), (hotels, 5)]
    _, none = linkreport.show(found, figures, "none")
    assert none[0].values["impressions"] == 0
    columns, _ = linkreport.show(found, None, "most")
    assert "impressions" not in [c.key for c in columns]


def test_a_half_read_site_says_so(linked_site):
    found = built(linked_site)
    assert not any("Links are known for" in line for line in linkreport.left_out(found))
    from sites.models import Page

    Page.objects.filter(id=by_path("/au/cars").id).update(links_version=None)
    lines = linkreport.left_out(built(linked_site))
    assert lines[0].startswith("Links are known for 2 of 3 pages.")


def test_nothing_is_listed_before_any_page_is_read(linked_site):
    from sites.models import Page

    Page.objects.update(links_version=None)
    found = built(linked_site)
    assert shown(found, "none") == [] and found.home is None
