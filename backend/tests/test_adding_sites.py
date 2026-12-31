"""Adding sites from a Search Console property or an address: docs/decisions/0096. Google is a
stand-in, and every address and number is made up."""

import pytest
from django.test import Client

from accounts.models import Organisation, User
from briefs.models import Job, Schedule
from googledata import adding, properties
from googledata.models import Property, SiteProperty
from sites.finding import JOB_KIND as FIND
from sites.models import Site

from .helpers import member_of, send
from .test_google_connection import connect
from .test_search_console import AU, D1, DOMAIN, fake, path, use  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db(transaction=True)

HOST = "https://www.example.com"
AUS = {"name": "Example AU", "home": f"{HOST}/au/", "country": "AU"}
NZL = {"name": "Example NZ", "home": f"{HOST}/nz/", "country": "NZ"}
SOURCE = {"level": "workspace", "site_url": DOMAIN}


def clicks(page: str, country: str, n: int) -> tuple:
    return (page, "q", country, n, n * 10, 3.0)


def about(client, site_url: str = DOMAIN) -> dict:
    response = send(client, "post", "/api/search-console/about", {"level": "workspace", "site_url": site_url})
    assert response.status_code == 200, response.content
    return response.json()


def add(client, *sites: dict, source: dict | None = None, status: int = 201):
    response = send(client, "post", "/api/new-sites", {"sites": list(sites), "property": source})
    assert response.status_code == status, response.content
    return response.json()


def queued(kind: str) -> int:
    return Job.objects.filter(kind=kind).count()


def test_an_address_and_a_country_are_enough(owner):
    [site] = add(owner, {"name": "Example", "home": "example.com", "country": "NZ"})
    assert (site["home"], site["is_default"], site["find_status"]) == ("https://example.com/", True, "queued")
    assert [(s["host"], s["path"]) for s in site["scopes"]] == [
        ("example.com", "/"),
        ("www.example.com", "/"),
    ]
    assert [(m["country"], m["is_primary"]) for m in site["markets"]] == [("NZ", True)]
    # Pages are looked for, which is free, and never read, which may not be.
    assert (queued(FIND), site["index_status"]) == (1, "idle")
    assert not Property.objects.exists()


def test_a_property_says_its_address_and_main_country(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {D1: [clicks(f"{HOST}/a", "nzl", 9), clicks("https://blog.example.com/b", "aus", 2)]})
    assert about(owner) == {"home": f"{HOST}/", "name": "Example", "country": "NZ", "folders": []}


def test_country_folders_are_offered_as_a_site_each(owner, fake):  # noqa: F811
    connect(owner, fake)
    pages = [
        ("/au/a", "aus", 5),
        ("/au/b", "aus", 4),
        ("/uk/a", "gbr", 7),
        ("/en-nz/a", "nzl", 1),
        ("/zz/a", "aus", 99),
    ]
    fake.add(DOMAIN, {D1: [clicks(HOST + p, c, n) for p, c, n in pages]})
    assert [(f["home"], f["name"], f["country"]) for f in about(owner)["folders"]] == [
        (f"{HOST}/au/", "Example AU", "AU"),
        (f"{HOST}/uk/", "Example GB", "GB"),
        (f"{HOST}/en-nz/", "Example NZ", "NZ"),
    ]


def test_a_property_that_is_a_country_folder_is_for_that_country(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(AU, {D1: [clicks(f"{AU}a", "nzl", 9)]})
    assert about(owner, AU) == {"home": AU, "name": "Example", "country": "AU", "folders": []}


def test_google_not_answering_still_gives_the_address(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.live.clear()
    assert about(owner) == {"home": "https://example.com/", "name": "Example", "country": None, "folders": []}


def test_sites_from_a_property_share_it_and_one_import_starts(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {})
    made = add(owner, AUS, NZL, source=SOURCE)
    assert [(s["name"], s["is_default"]) for s in made] == [("Example AU", True), ("Example NZ", False)]
    row = Property.objects.get()
    assert (row.site_url, row.status) == (DOMAIN, "queued")
    assert row.since == properties.first_day(properties.google_today(), properties.MONTHS_MAX)
    assert SiteProperty.objects.filter(property=row).count() == 2
    assert (queued(properties.IMPORT_JOB), queued(FIND)) == (1, 2)


def test_figures_can_wait_until_someone_asks_for_them(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {D1: [clicks(f"{HOST}/au/a", "aus", 9)]})
    wanted = {"sites": [AUS], "property": SOURCE, "import_figures": False}
    [site] = send(owner, "post", "/api/new-sites", wanted).json()
    assert queued(properties.IMPORT_JOB) == 0
    assert not Schedule.objects.filter(kind=properties.CHECK_JOB).exists()
    held = Property.objects.get()
    assert (held.first_asked_at, SiteProperty.objects.get().property) == (None, held)
    # Import on its own screen starts it.
    started = send(owner, "post", path(site["id"], "/import"), {"months": 16})
    assert started.status_code in (200, 202), started.content
    assert queued(properties.IMPORT_JOB) == 1


def test_a_property_another_site_uses_can_be_used_again(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {})
    add(owner, AUS, source=SOURCE)
    add(owner, NZL, source=SOURCE)
    assert (Property.objects.count(), SiteProperty.objects.count()) == (1, 2)
    assert queued(properties.IMPORT_JOB) == 1


def test_if_one_cannot_be_made_none_is(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {})
    add(owner, NZL)
    said = add(owner, AUS, {**NZL, "name": "example nz"}, source=SOURCE, status=409)
    assert said["detail"] == "There is already a site called example nz"
    assert add(owner, AUS, {**NZL, "name": "Other", "home": "localhost"}, status=400)
    assert add(owner, AUS, {**NZL, "name": "Other", "country": "FR"}, status=400)
    assert [s.name for s in Site.objects.all()] == ["Example NZ"]
    assert not Property.objects.exists()
    assert (queued(properties.IMPORT_JOB), queued(FIND)) == (0, 1)


def test_a_property_the_account_cannot_read_adds_nothing(owner, fake):  # noqa: F811
    connect(owner, fake)
    add(owner, AUS, source=SOURCE, status=400)
    assert not Site.objects.exists()


def test_search_console_can_be_linked_later_and_the_site_stays_as_it_was(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {})
    [site] = add(owner, AUS)
    use(owner, site["id"], DOMAIN)
    [now] = owner.get("/api/sites").json()["sites"]
    assert {k: now[k] for k in ("name", "home", "scopes", "markets")} == {
        k: site[k] for k in ("name", "home", "scopes", "markets")
    }


def test_only_owners_and_admins_add_sites(owner):
    person = User.objects.create_user(email="writer@example.com", password="a-long-password-1")
    member_of(person, Organisation.objects.get())
    writer = Client()
    writer.force_login(person)
    add(writer, AUS, status=403)
    assert send(writer, "post", "/api/search-console/about", SOURCE).status_code == 403


@pytest.mark.parametrize(
    ("host", "name"),
    [("www.example.com", "Example"), ("example.com.au", "Example"), ("shop.my-example.co.nz", "My Example")],
)
def test_a_website_is_named_after_its_domain(host, name):
    assert adding.named(host) == name


@pytest.mark.parametrize(
    ("home", "hosts"),
    [
        ("https://www.example.com.au/", ["www.example.com.au", "example.com.au"]),
        ("https://shop.example.com/", ["shop.example.com"]),
        ("https://help.example.com.au/", ["help.example.com.au"]),
    ],
)
def test_www_and_the_bare_domain_are_one_website(home, hosts):
    assert [s["host"] for s in adding.scopes_for(home)] == hosts
