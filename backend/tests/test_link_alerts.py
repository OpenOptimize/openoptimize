"""The alert checks for internal links (decision 0209)."""

from __future__ import annotations

import pytest

from alerts.models import Alert
from sites import link_alerts
from sites.models import Page, Site

from .test_link_report import linked_site  # noqa: F401 - a fixture
from .test_site_index import by_path, fixture_site, site_web  # noqa: F401 - fixtures
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def look(held: Site, check):
    from alerts.registry import Look

    settings = link_alerts.Broken() if check is link_alerts.broken else link_alerts.Lost()
    day = link_alerts.newest(held.workspace, held.id)
    return check(Look(held.workspace, held, day, settings))


def test_a_broken_link_is_found_with_the_page_to_fix(linked_site):  # noqa: F811
    held = Site.objects.get(id=linked_site["id"])
    [found] = look(held, link_alerts.broken)
    assert found.title == "A broken link"
    assert [i.page for i in found.items] and len(found.members) == 1


def test_only_a_page_that_had_a_link_can_lose_its_links(linked_site):  # noqa: F811
    held = Site.objects.get(id=linked_site["id"])
    assert look(held, link_alerts.lost) == []
    cars = by_path("/au/cars")
    Page.objects.filter(id=cars.id).update(linked_on="2026-01-01")
    [found] = look(held, link_alerts.lost)
    assert [i.page for i in found.items] == [cars.id]
    assert Alert.objects.count() == 0
