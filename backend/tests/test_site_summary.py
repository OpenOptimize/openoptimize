"""A site in one line: docs/decisions/0116. Every figure is made up."""

import pytest
from django.utils import timezone

from sites.models import PageScore

from .test_opportunities import dismiss, fill
from .test_opportunities import get as opportunities
from .test_search_console_pages import FLIGHTS, NEWEST
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def summary(client, site: dict) -> dict:
    said = client.get(f"/api/sites/{site['id']}/summary")
    assert said.status_code == 200, said.content
    return said.json()


def test_without_search_console_it_counts_pages_and_scores(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    page = by_path("/au/flights")
    own = {"workspace_id": page.workspace_id, "site_id": site["id"], "tried": timezone.now()}
    PageScore.objects.create(**own, page=page, keyword="flights", score=61)
    PageScore.objects.create(**own, page=by_path("/au/cars"), error="It could not be read.")
    said = summary(client, site)
    assert (said["pages"], said["scored"], said["search"]["state"]) == (3, 1, "connect")
    assert said["now"] is said["before"] is said["opportunities"] is None


def test_each_number_is_that_of_the_screen_it_leads_to(place, fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(
        site,
        {
            NEWEST: [(FLIGHTS, "flights", 3, 200, 8.0), (HOTELS, "hotels", 4, 300, 9.0)],
            NEWEST - DAY * 28: [(FLIGHTS, "flights", 5, 200, 8.0)],
        },
    )
    said = summary(client, site)
    chart = client.get(f"/api/sites/{site['id']}/performance").json()["chart"]
    assert (said["now"], said["before"]) == (chart["now"], chart["before"])
    assert (said["now"]["clicks"], said["before"]["clicks"]) == (7, 5)
    assert said["opportunities"] == opportunities(client, site)["total"] == 2
    dismiss(client, site, by_path("/au/flights"))
    assert summary(client, site)["opportunities"] == 1
    # Figures are for owners and admins.
    said = summary(_login("mel@example.com"), site)
    assert (said["pages"], said["search"], said["now"], said["opportunities"]) == (3, None, None, None)
