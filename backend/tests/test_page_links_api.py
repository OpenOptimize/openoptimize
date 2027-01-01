"""A page's links in its panel (decision 0207)."""

from __future__ import annotations

import httpx
import pytest

from .test_page_links import LINKING, check
from .test_site_index import HTML, by_path, fixture_site, read, site_web  # noqa: F401 - fixtures
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def test_a_pages_links_in_and_out_with_their_words(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    replies["/au/gone"] = httpx.Response(404)
    replies["/au/old"] = httpx.Response(301, headers={"location": "/au/flights"})
    replies["/au/hotels/"] = httpx.Response(301, headers={"location": "/au/hotels"})
    read(client, site)
    check()

    def links(path: str) -> dict:
        response = client.get(f"/api/sites/{site['id']}/pages/{by_path(path).id}/links")
        assert response.status_code == 200, response.content
        return response.json()

    hotels = links("/au/hotels")
    assert [(r["address"], r["words"], r["in_text"]) for r in hotels["into"]] == [
        ("https://example.com/au/cars", ["a hotel"], True),
        ("https://example.com/au/flights", ["Bali hotels"], False),
    ]
    assert (hotels["read"], hotels["listed"]) == (3, 3)
    out = links("/au/cars")["out"]
    assert [(r["address"], r["broken"], r["redirected"]) for r in out] == [
        ("https://example.com/au/gone", True, False),
        ("https://example.com/au/hotels/", False, True),
        ("https://example.com/au/old", False, True),
    ]
    assert out[2]["title"] == "Cheap flights to Bali"
