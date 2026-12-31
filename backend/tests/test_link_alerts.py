"""The alert checks for internal links (decision 0209)."""

from __future__ import annotations

import pytest

from alerts.models import Alert
from sites import link_alerts
from sites.models import Page, PageLink, Site, SitePage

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
    SitePage.objects.filter(page_id=cars.id).update(linked_on="2026-01-01")
    [found] = look(held, link_alerts.lost)
    assert [i.page for i in found.items] == [cars.id]
    assert Alert.objects.count() == 0


def test_a_page_that_could_not_be_read_loses_nobody_their_links(linked_site):  # noqa: F811
    held = Site.objects.get(id=linked_site["id"])
    SitePage.objects.filter(site=held).update(linked_on="2026-01-01")
    assert look(held, link_alerts.lost)
    # Every linking page fails once: what they linked to is not known to have lost anything.
    before = {i.page for f in look(held, link_alerts.lost) for i in f.items}
    Page.objects.update(mark="failed")
    after = {i.page for f in look(held, link_alerts.lost) for i in f.items}
    assert after <= before


def test_a_linking_page_that_could_not_be_read_stays_on_the_list_to_fix(linked_site):  # noqa: F811
    held = Site.objects.get(id=linked_site["id"])
    [found] = look(held, link_alerts.broken)
    [source] = {i.page for i in found.items}
    other = by_path("/au/flights")
    assert other.id != source
    address = PageLink.objects.filter(page_id=source, address__contains="gone").first().address
    PageLink.objects.create(workspace=held.workspace, page=other, address=address, place="text", position=99)
    Page.objects.filter(id=other.id).update(mark="failed")
    [found] = look(held, link_alerts.broken)
    assert {i.page for i in found.items} == {source, other.id}
