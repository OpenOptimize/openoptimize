"""Internal links through the public API (decision 0209)."""

from __future__ import annotations

import pytest

from accounts.models import Membership
from publicapi.models import ApiToken
from sites.models import Site

from .test_link_report import linked_site  # noqa: F401 - a fixture
from .test_site_index import fixture_site, site_web  # noqa: F401 - fixtures
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def test_a_token_reads_the_links(fixture_site, linked_site):  # noqa: F811
    client = fixture_site[0]
    held = Site.objects.get(id=linked_site["id"])
    member = Membership.objects.filter(organisation=held.workspace.organisation, role="owner").first()
    _, secret = ApiToken.issue(held.workspace, "t", member.user)
    auth = {"HTTP_AUTHORIZATION": f"Bearer {secret}"}
    at = f"/api/v1/sites/{linked_site['id']}"
    report = client.get(f"{at}/internal-links", {"show": "broken"}, **auth).json()
    assert [r["values"]["status"] for r in report["rows"]] == [404]
    assert (report["pages_read"], report["pages_listed"]) == (3, 3)
    cars = {"address": "https://example.com/au/cars"}
    links = client.get(f"{at}/page-links", cars, **auth)
    assert links.status_code == 200, links.content
    assert links.json()["into"] == []
    assert client.get(f"{at}/page-linkers", cars, **auth).json()["state"] == "ready"
    assert client.get(f"{at}/page-links", {"address": "https://example.com/nope"}, **auth).status_code == 404
    assert client.get(f"{at}/internal-links").status_code == 401
