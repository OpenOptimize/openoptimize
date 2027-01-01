"""Every Search Console property a workspace can read, and the sites that use it: docs/decisions/0095."""

import pytest
from django.test import Client

from accounts.models import Organisation, User, Workspace
from googledata.models import Property, SiteProperty
from sites.models import Site

from .helpers import member_of
from .test_google_connection import connect
from .test_search_console import AU, DOMAIN, WWW, fake, site_for, use  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db(transaction=True)
PATH = "/api/search-console/properties"


def listed(client) -> dict:
    return {p["site_url"]: [s["name"] for s in p["sites"]] for p in client.get(PATH).json()["properties"]}


def test_each_property_names_the_sites_that_use_it(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {})
    fake.add(AU, {})
    fake.add("https://unverified.example/", {}, level="siteUnverifiedUser")
    use(owner, site_for(owner, name="Example AU"), DOMAIN)
    use(owner, site_for(owner, name="Example NZ"), DOMAIN)
    assert listed(owner) == {DOMAIN: ["Example AU", "Example NZ"], AU: []}


def test_one_a_site_uses_stays_listed_when_google_cannot_be_asked(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {})
    fake.add(AU, {})
    use(owner, site_for(owner), DOMAIN)
    fake.live.clear()
    found = owner.get(PATH).json()
    assert found["problems"] == [{"email": "sam@agency.example", "problem": "reconnect"}]
    assert [(p["site_url"], p["readable"]) for p in found["properties"]] == [(DOMAIN, False)]


def test_another_workspaces_properties_and_sites_are_never_listed(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {})
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    site = Site.objects.create(workspace=other, name="Not yours", home=WWW)
    for site_url in (DOMAIN, WWW):
        row = Property.objects.create(workspace=other, site_url=site_url, level="workspace")
        SiteProperty.objects.create(workspace=other, site=site, property=row)
    assert listed(owner) == {DOMAIN: []}


def test_only_owners_and_admins_see_them(owner):
    person = User.objects.create_user(email="writer@example.com", password="a-long-password-1")
    member_of(person, Organisation.objects.get())
    writer = Client()
    writer.force_login(person)
    assert writer.get(PATH).status_code == 403
