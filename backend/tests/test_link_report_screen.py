"""The internal links report on the Reports screen (decision 0206)."""

from __future__ import annotations

import json

import pytest

from .test_link_report import linked_site  # noqa: F401 - a fixture
from .test_site_index import fixture_site, site_web  # noqa: F401 - fixtures
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def test_it_is_a_report_without_search_console(fixture_site, linked_site):  # noqa: F811
    client = fixture_site[0]
    reports = f"/api/sites/{linked_site['id']}/reports"
    assert "internal-links" in [r["key"] for r in client.get(reports).json()["reports"]]
    answer = client.get(f"{reports}/internal-links").json()
    assert (answer["card"]["value"], answer["card"]["label"]) == (1, "page with no link in its text")
    assert [r["name"] for r in answer["rows"]] == ["/au/cars"]
    assert "impressions" not in [c["key"] for c in answer["columns"]]
    assert answer["rows"][0]["page"]["address"] == "https://example.com/au/cars"
    assert answer["on"] == "page"
    broken = client.get(f"{reports}/internal-links", {"settings": json.dumps({"show": "broken"})}).json()
    assert [r["name"] for r in broken["rows"]] == ["/au/cars → /au/gone"]
    assert broken["rows"][0]["values"]["status"] == 404
    for show in ("few", "redirected", "deep", "words", "most"):
        said = client.get(f"{reports}/internal-links", {"settings": json.dumps({"show": show})})
        assert said.status_code == 200, (show, said.content)
        assert said.json()["sort"] in ["name", *(c["key"] for c in said.json()["columns"])]
