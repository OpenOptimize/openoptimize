"""Sites, their scopes and markets (docs/decisions/0053). Above all: a site is never a
permission boundary, only owners and admins change sites, and one workspace never sees or
uses another's."""

import json

import pytest

from accounts.models import Workspace
from briefs.models import Brief
from sites import addresses
from sites.addresses import Refused, public_host
from sites.models import Site, SiteMarket, SiteScope, SiteSource

from .helpers import send
from .test_workspace_access import _brief, _login, place  # noqa: F401 - a fixture
from .test_workspace_export_delete import _export

pytestmark = pytest.mark.django_db(transaction=True)


def body(name: str = "Example AU", **extra) -> dict:
    return {
        "name": name,
        "home": "https://example.com/au/",
        "markets": [{"country": "AU", "language": "en"}],
        **extra,
    }


def make(client, name: str = "Example AU", **extra) -> dict:
    response = send(client, "post", "/api/sites", body(name, **extra))
    assert response.status_code == 201, response.content
    return response.json()


def listed(client) -> dict:
    response = client.get("/api/sites")
    assert response.status_code == 200, response.content
    return response.json()


# --- the model ------------------------------------------------------------------


def test_a_site_left_without_scopes_covers_its_home_page(place):  # noqa: F811
    site = make(place["owner"])
    assert site["scopes"] == [{"host": "example.com", "path": "/au/", "kind": "include"}]
    assert site["markets"] == [{"country": "AU", "language": "en", "is_primary": True}]
    assert site["exclude"] == ["/tag/", "/author/", "/page/", "/category/"]
    assert site["rate"] == 2.0 and site["respect_robots"] is True


def test_overlapping_sites_and_exclude_scopes_are_kept_as_sent(place):  # noqa: F811
    whole = make(
        place["owner"],
        "Example",
        home="https://example.com/",
        scopes=[
            {"host": "example.com", "path": "/"},
            {"host": "help.example.com", "path": "/"},
            {"host": "example.com", "path": "/au/blog/", "kind": "exclude"},
        ],
    )
    au = make(place["owner"], "Example AU")
    assert [(s["host"], s["path"], s["kind"]) for s in whole["scopes"]] == [
        ("example.com", "/", "include"),
        ("help.example.com", "/", "include"),
        ("example.com", "/au/blog/", "exclude"),
    ]
    assert au["scopes"][0]["path"] == "/au/"
    assert SiteScope.objects.count() == 4


def test_a_site_has_exactly_one_primary_market(place):  # noqa: F811
    two = make(
        place["owner"],
        markets=[
            {"country": "AU", "language": "en"},
            {"country": "NZ", "language": "en", "is_primary": True},
        ],
    )
    assert [m["is_primary"] for m in two["markets"]] == [False, True]
    both = body(
        "Both", markets=[{"country": "AU", "is_primary": True}, {"country": "NZ", "is_primary": True}]
    )
    response = send(place["owner"], "post", "/api/sites", both)
    assert response.status_code == 400 and "one primary market" in response.json()["detail"]
    none = send(place["owner"], "post", "/api/sites", body("None", markets=[]))
    assert none.status_code == 422


@pytest.mark.parametrize(
    "markets",
    [
        [{"country": "XX"}],
        [{"country": "AU", "language": "fr"}],
        [{"country": "AU"}, {"country": "au"}],
    ],
)
def test_a_market_must_be_available_and_listed_once(place, markets):  # noqa: F811
    response = send(place["owner"], "post", "/api/sites", body(markets=markets))
    assert response.status_code == 400
    assert not Site.objects.exists()


def test_the_first_site_is_the_default_and_one_always_is(place):  # noqa: F811
    client = place["owner"]
    first = make(client, "First")
    second = make(client, "Second")
    assert (first["is_default"], second["is_default"]) == (True, False)

    # Making another the default moves it. Sending false changes nothing: an edit from a copy
    # read before someone else moved the default never takes it back.
    moved = send(client, "put", f"/api/sites/{second['id']}", body("Second", is_default=True))
    assert moved.status_code == 200 and moved.json()["is_default"]
    kept = send(client, "put", f"/api/sites/{second['id']}", body("Second renamed", is_default=False))
    assert kept.status_code == 200 and kept.json()["is_default"]
    stale = send(client, "put", f"/api/sites/{first['id']}", body("First renamed", is_default=False))
    assert stale.status_code == 200 and not stale.json()["is_default"]
    assert [s["name"] for s in listed(client)["sites"] if s["is_default"]] == ["Second renamed"]

    # Deleting the default makes the oldest site left the default.
    third = make(client, "Third")
    assert send(client, "delete", f"/api/sites/{second['id']}").status_code == 204
    defaults = Site.objects.filter(is_default=True).values_list("name", flat=True)
    assert list(defaults) == ["First renamed"]
    assert send(client, "delete", f"/api/sites/{first['id']}").status_code == 204
    left = Site.objects.get()
    assert str(left.id) == third["id"] and left.is_default


def test_a_new_site_can_take_the_default(place):  # noqa: F811
    make(place["owner"], "First")
    second = make(place["owner"], "Second", is_default=True)
    assert second["is_default"]
    assert Site.objects.filter(is_default=True).count() == 1


def test_names_are_unique_in_a_workspace_whatever_the_case(place):  # noqa: F811
    make(place["owner"], "Example AU")
    response = send(place["owner"], "post", "/api/sites", body("example au"))
    assert response.status_code == 409


def test_an_edit_replaces_scopes_markets_and_sources(place):  # noqa: F811
    client = place["owner"]
    site = make(client, sitemaps=["https://example.com/sitemap.xml"], pages=["example.com/au/a"])
    assert site["sitemaps"] == ["https://example.com/sitemap.xml"]
    assert site["pages"] == ["https://example.com/au/a"]
    changed = send(
        client,
        "put",
        f"/api/sites/{site['id']}",
        body(
            "Renamed",
            is_default=True,
            scopes=[{"host": "Example.COM.", "path": "au/"}],
            markets=[{"country": "NZ"}],
            sitemaps=["https://example.com/au/sitemap.xml", "https://example.com/au/sitemap.xml"],
            pages=[],
            rate=0.5,
            respect_robots=False,
            include=["/au/"],
            exclude=["/au/tag/"],
        ),
    ).json()
    assert changed["name"] == "Renamed"
    assert changed["scopes"] == [{"host": "example.com", "path": "/au/", "kind": "include"}]
    assert changed["markets"] == [{"country": "NZ", "language": "en", "is_primary": True}]
    assert changed["sitemaps"] == ["https://example.com/au/sitemap.xml"]
    assert changed["pages"] == []
    assert (changed["rate"], changed["respect_robots"]) == (0.5, False)
    assert (changed["include"], changed["exclude"]) == (["/au/"], ["/au/tag/"])
    assert SiteMarket.objects.count() == 1 and SiteSource.objects.count() == 1


# --- addresses --------------------------------------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "10.0.0.5",
        "[::1]",
        "::1",
        "2130706433.0",
        "localhost",
        "intranet",
        "printer.local",
        "db.internal",
        "router.home.arpa",
        "app.localhost",
        "https://example.com",
        "example.com/au",
        "example.com:8080",
        "user@example.com",
        "exa mple.com",
        "-bad-.example.com",
        "",
    ],
)
def test_a_scope_must_be_a_public_host_name(place, host):  # noqa: F811
    with pytest.raises(Refused):
        public_host(host)
    response = send(place["owner"], "post", "/api/sites", body(scopes=[{"host": host or " ", "path": "/"}]))
    assert response.status_code == 400, response.content
    assert not Site.objects.exists()


def test_host_names_are_kept_in_one_spelling():
    assert public_host("Example.COM.") == "example.com"
    assert public_host("bücher.example") == "xn--bcher-kva.example"
    assert public_host("ｅｘａｍｐｌｅ.com") == "example.com"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("home", "http://127.0.0.1/"),
        ("home", "ftp://example.com/"),
        ("home", "https://example.com:8443/"),
        ("home", "https://user:pass@example.com/"),
        ("sitemaps", ["https://localhost/sitemap.xml"]),
        ("pages", ["http://192.168.1.1/a"]),
    ],
)
def test_the_home_page_and_sources_must_be_public_web_addresses(place, field, value):  # noqa: F811
    response = send(place["owner"], "post", "/api/sites", body(**{field: value}))
    assert response.status_code == 400, response.content
    assert not Site.objects.exists()


@pytest.mark.parametrize(
    "address", ["https://example.com/a\x00b", "https://example.com/a b", "https://example.com/a\tb"]
)
def test_an_address_with_a_space_or_control_character_is_a_400_not_a_500(place, address):  # noqa: F811
    response = send(place["owner"], "post", "/api/sites", body(pages=[address]))
    assert response.status_code == 400, response.content
    assert not Site.objects.exists()


@pytest.mark.parametrize(
    "extra",
    [
        {"scopes": [{"host": "example.com", "path": "/a\x00b"}]},
        {"include": ["/a\x00b"]},
        {"exclude": ["/a\x00b"]},
        {"pages": ["https://example.com/" + "".join(chr(0x20000 + n) for n in range(1900))]},
    ],
)
def test_a_null_in_a_path_or_an_address_too_long_in_bytes_is_a_400(place, extra):  # noqa: F811
    response = send(place["owner"], "post", "/api/sites", body(**extra))
    assert response.status_code == 400, response.content
    assert not Site.objects.exists()


def test_a_null_in_a_sites_name_is_a_400_not_a_500(place):  # noqa: F811
    response = send(place["owner"], "post", "/api/sites", body("Shop\x00"))
    assert response.status_code == 400, response.content
    assert not Site.objects.exists()


@pytest.mark.parametrize("path", ["/a?b=1", "/a#b", "/a b"])
def test_a_scope_path_has_no_query_fragment_or_space(place, path):  # noqa: F811
    response = send(
        place["owner"], "post", "/api/sites", body(scopes=[{"host": "example.com", "path": path}])
    )
    assert response.status_code == 400


def test_a_site_that_only_leaves_parts_out_covers_its_home_page(place):  # noqa: F811
    only_out = body(scopes=[{"host": "example.com", "path": "/au/careers/", "kind": "exclude"}])
    site = make(place["owner"], **{k: v for k, v in only_out.items() if k != "name"})
    assert site["scopes"] == [
        {"host": "example.com", "path": "/au/", "kind": "include"},
        {"host": "example.com", "path": "/au/careers/", "kind": "exclude"},
    ]


def test_leaving_out_the_home_page_itself_is_refused(place):  # noqa: F811
    same = body(scopes=[{"host": "example.com", "path": "/au/", "kind": "exclude"}])
    response = send(place["owner"], "post", "/api/sites", same)
    assert response.status_code == 400 and "listed twice" in response.json()["detail"]


@pytest.mark.parametrize("rate", [0, 0.05, 10.5])
def test_the_read_rate_stays_in_bounds(place, rate):  # noqa: F811
    assert send(place["owner"], "post", "/api/sites", body(rate=rate)).status_code == 400


# --- briefs -----------------------------------------------------------------------


def test_a_brief_is_given_a_site_and_loses_it_when_the_site_goes(place):  # noqa: F811
    client = place["owner"]
    site = make(client)
    brief = place["briefs"]["theirs"]
    response = send(client, "patch", f"/api/briefs/{brief.id}", {"site": site["id"]})
    assert response.status_code == 200, response.content
    assert response.json()["site"] == {"id": site["id"], "name": "Example AU", "host": "example.com"}
    before = Brief.objects.get(id=brief.id).updated
    listed_briefs = client.get("/api/briefs").json()["items"]
    assert next(b for b in listed_briefs if b["id"] == str(brief.id))["site"]["name"] == "Example AU"
    assert listed(client)["sites"][0]["briefs"] == 1

    assert send(client, "delete", f"/api/sites/{site['id']}").status_code == 204
    after = Brief.objects.get(id=brief.id)
    assert after.site_id is None and after.updated == before
    assert client.get(f"/api/briefs/{brief.id}").json()["site"] is None


def test_a_brief_leaves_its_site_when_sent_null_and_keeps_it_when_left_out(place):  # noqa: F811
    client = place["owner"]
    site = make(client)
    brief = place["briefs"]["theirs"]
    send(client, "patch", f"/api/briefs/{brief.id}", {"site": site["id"]})
    kept = send(client, "patch", f"/api/briefs/{brief.id}", {"title": "Renamed"}).json()
    assert kept["site"]["id"] == site["id"]
    cleared = send(client, "patch", f"/api/briefs/{brief.id}", {"site": None}).json()
    assert cleared["site"] is None


def test_a_new_brief_can_name_its_site(place, monkeypatch):  # noqa: F811
    monkeypatch.setattr("briefs.api._room_to_build", lambda workspace: None)
    site = make(place["owner"])
    response = send(place["owner"], "post", "/api/briefs", {"keyword": "gutter guards", "site": site["id"]})
    assert response.status_code == 201, response.content
    assert response.json()["site"]["id"] == site["id"]


def test_a_new_brief_that_names_no_site_is_written_for_the_default(place, monkeypatch):  # noqa: F811
    monkeypatch.setattr("briefs.api._room_to_build", lambda workspace: None)
    client = place["owner"]
    no_site = send(client, "post", "/api/briefs", {"keyword": "before any site"})
    assert no_site.status_code == 201 and no_site.json()["site"] is None
    make(client, "First")
    default = make(client, "Second", is_default=True)
    left_out = send(client, "post", "/api/briefs", {"keyword": "gutter guards"})
    assert left_out.status_code == 201, left_out.content
    assert left_out.json()["site"]["id"] == default["id"]
    # Null says none: the brief is written for no site.
    none = send(client, "post", "/api/briefs", {"keyword": "roof racks", "site": None})
    assert none.status_code == 201 and none.json()["site"] is None


def test_a_new_brief_waits_for_a_default_being_moved_and_gets_the_new_one(place):  # noqa: F811
    import threading

    from django.db import connection, transaction

    from sites import api as sites_api

    first = make(place["owner"], "First")
    second = make(place["owner"], "Second")
    workspace_id = place["a"].id
    moving, release, got = threading.Event(), threading.Event(), {}

    def move() -> None:
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"sites {workspace_id}"])
                list(Site.objects.select_for_update().filter(workspace_id=workspace_id).order_by("id"))
                Site.objects.filter(id=first["id"]).update(is_default=False)
                Site.objects.filter(id=second["id"]).update(is_default=True)
                moving.set()
                release.wait(10)
        finally:
            connection.close()

    def create() -> None:
        try:
            with transaction.atomic():
                got["site"] = sites_api.default_held(workspace_id)
        finally:
            connection.close()

    mover = threading.Thread(target=move)
    mover.start()
    assert moving.wait(10)
    creator = threading.Thread(target=create)
    creator.start()
    creator.join(0.5)
    assert creator.is_alive()
    release.set()
    mover.join(10)
    creator.join(10)
    assert str(got["site"]) == second["id"]


def test_a_brief_made_through_the_api_is_written_for_the_default_site(place, monkeypatch):  # noqa: F811
    monkeypatch.setattr("publicapi.api._room_to_build", lambda workspace: None)
    from publicapi.models import ApiToken

    default = make(place["owner"])
    _, secret = ApiToken.issue(place["a"], "token", place["people"]["owner"])
    made = place["owner"].post(
        "/api/v1/briefs",
        {"keyword": "rye"},
        content_type="application/json",
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert made.status_code == 201, made.content
    assert str(Brief.objects.get(id=made.json()["id"]).site_id) == default["id"]
    # The public API never names sites (decision 0053).
    assert "site" not in made.json()


def test_webhooks_and_the_public_api_never_carry_the_site(place):  # noqa: F811
    from publicapi import shapes

    site = make(place["owner"])
    brief = place["briefs"]["theirs"]
    Brief.objects.filter(id=brief.id).update(site_id=site["id"])
    summary = shapes.summary(Brief.objects.get(id=brief.id))
    assert "site" not in summary
    assert "folder" in summary and "tags" in summary


def test_a_brief_cannot_be_given_another_workspaces_site(place):  # noqa: F811
    theirs = Site.objects.create(
        workspace=place["b"], name="B's site", home="https://b.example/", is_default=True
    )
    brief = place["briefs"]["theirs"]
    response = send(place["owner"], "patch", f"/api/briefs/{brief.id}", {"site": str(theirs.id)})
    assert response.status_code == 400
    assert Brief.objects.get(id=brief.id).site_id is None


def test_a_duplicate_keeps_the_site(place):  # noqa: F811
    client = place["owner"]
    site = make(client)
    brief = place["briefs"]["theirs"]
    Brief.objects.filter(id=brief.id).update(status="ready", data={"terms": []}, site_id=site["id"])
    copy = send(client, "post", f"/api/briefs/{brief.id}/duplicate")
    assert copy.status_code == 201, copy.content
    assert copy.json()["site"]["id"] == site["id"]


# --- who can do what ------------------------------------------------------------------


def test_an_admin_changes_sites(place):  # noqa: F811
    client = _login("ada@example.com")
    site = make(client)
    assert (
        send(client, "put", f"/api/sites/{site['id']}", body("Changed", is_default=True)).status_code == 200
    )
    assert send(client, "delete", f"/api/sites/{site['id']}").status_code == 204


@pytest.mark.parametrize("email", ["mel@example.com", "vic@example.com"])
def test_members_and_viewers_see_sites_but_change_none(place, email):  # noqa: F811
    site = make(place["owner"])
    client = _login(email)
    seen = listed(client)
    assert seen["can_manage"] is False and [s["id"] for s in seen["sites"]] == [site["id"]]
    assert send(client, "post", "/api/sites", body("Theirs")).status_code == 403
    assert (
        send(client, "put", f"/api/sites/{site['id']}", body("Changed", is_default=True)).status_code == 403
    )
    assert send(client, "delete", f"/api/sites/{site['id']}").status_code == 403
    assert Site.objects.get().name == "Example AU"


def test_a_member_gives_a_brief_a_site(place):  # noqa: F811
    site = make(place["owner"])
    client = _login("mel@example.com")
    brief = place["briefs"]["theirs"]
    response = send(client, "patch", f"/api/briefs/{brief.id}", {"site": site["id"]})
    assert response.status_code == 200 and response.json()["site"]["id"] == site["id"]


def test_a_guest_sees_no_sites(place):  # noqa: F811
    site = make(place["owner"])
    mine = place["briefs"]["mine"]
    Brief.objects.filter(id=mine.id).update(site_id=site["id"])
    client = _login("gus@example.com")
    assert client.get("/api/sites").status_code == 403
    # Not through a brief given to them either: the brief and the list show no site.
    opened = send(client, "get", f"/api/briefs/{mine.id}")
    assert opened.status_code == 200 and opened.json()["site"] is None
    rows = send(client, "get", "/api/briefs").json()["items"]
    assert [r["site"] for r in rows if r["id"] == str(mine.id)] == [None]
    # A member opening the same brief sees it.
    member = send(_login("mel@example.com"), "get", f"/api/briefs/{mine.id}")
    assert member.json()["site"]["id"] == site["id"]


def test_a_long_home_path_with_no_scopes_is_a_400_not_a_500(place):  # noqa: F811
    long = "https://example.com/" + "a" * 600
    response = send(place["owner"], "post", "/api/sites", body(home=long, scopes=[]))
    assert response.status_code == 400, response.content


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("http://example.com:443/au/", "http://example.com:443/au/"),
        ("https://example.com:80/au/", "https://example.com:80/au/"),
        ("https://example.com:443/au/", "https://example.com/au/"),
        ("http://example.com:80/", "http://example.com/"),
    ],
)
def test_a_port_is_kept_unless_it_is_the_schemes_own(typed, kept):
    assert addresses.page_address(typed) == kept


def test_an_owner_sees_only_this_workspaces_sites(place):  # noqa: F811
    Site.objects.create(workspace=place["b"], name="B's site", home="https://b.example/", is_default=True)
    mine = make(place["owner"])
    assert [s["id"] for s in listed(place["owner"])["sites"]] == [mine["id"]]


def test_a_site_change_refuses_someone_demoted_while_it_waited(place, monkeypatch):  # noqa: F811
    from accounts import access
    from accounts.models import Membership

    client = _login("ada@example.com")
    original = access.held_can

    def demoted(user_id, action, workspace, brief_id=None):
        Membership.objects.filter(user__email="ada@example.com").update(role="member")
        return original(user_id, action, workspace, brief_id)

    monkeypatch.setattr(access, "held_can", demoted)
    assert send(client, "post", "/api/sites", body()).status_code == 403
    assert not Site.objects.exists()


# --- export and delete ------------------------------------------------------------------


def test_the_export_carries_sites_and_each_briefs_site(place):  # noqa: F811
    client = place["owner"]
    site = make(
        client,
        scopes=[
            {"host": "example.com", "path": "/au/"},
            {"host": "example.com", "path": "/au/tag/", "kind": "exclude"},
        ],
        sitemaps=["https://example.com/sitemap.xml"],
    )
    brief = place["briefs"]["theirs"]
    send(client, "patch", f"/api/briefs/{brief.id}", {"site": site["id"]})
    files, _ = _export(client)
    sites = json.loads(files["sites.json"])
    assert len(sites) == 1
    exported = sites[0]
    assert exported["name"] == "Example AU" and exported["is_default"] is True
    scopes = json.loads(files["site-scopes.json"])
    assert [(s["site"], s["path"]) for s in scopes] == [(site["id"], "/au/"), (site["id"], "/au/tag/")]
    assert [m["country"] for m in json.loads(files["site-markets.json"])] == ["AU"]
    assert [s["value"] for s in json.loads(files["site-sources.json"])] == ["https://example.com/sitemap.xml"]
    briefs = {b["id"]: b for b in json.loads(files["briefs.json"])}
    assert briefs[str(brief.id)]["site"] == site["id"]
    assert json.loads(files["manifest.json"])["counts"]["sites"] == 1
    readme = files["README.txt"].decode()
    assert all(
        f in readme for f in ("sites.json", "site-scopes.json", "site-markets.json", "site-sources.json")
    )


def test_a_short_install_key_never_redacts_a_sites_country_or_language(place, monkeypatch):  # noqa: F811
    """Decision 0040: fixed values are kept from short-key matching, as in every other table."""
    make(place["owner"])
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "en")
    files, _ = _export(place["owner"])
    markets = json.loads(files["site-markets.json"])
    assert [(m["country"], m["language"]) for m in markets] == [("AU", "en")]


def test_deleting_the_workspace_deletes_its_sites_and_no_others(place):  # noqa: F811
    client = place["owner"]
    make(client, sitemaps=["https://example.com/sitemap.xml"])
    kept = Site.objects.create(
        workspace=place["b"], name="B's site", home="https://b.example/", is_default=True
    )
    workspace = Workspace.objects.get(id=place["a"].id)
    response = send(
        client, "post", "/api/workspace/delete", {"workspace": str(workspace.id), "name": workspace.name}
    )
    assert response.status_code == 204, response.content
    assert list(Site.objects.values_list("id", flat=True)) == [kept.id]
    assert (
        not SiteScope.objects.exists() and not SiteMarket.objects.exists() and not SiteSource.objects.exists()
    )


def test_briefs_in_the_same_workspace_keep_working_without_a_site(place):  # noqa: F811
    """A site is optional: nothing about a brief needs one."""
    brief = _brief(place["a"], "no site at all")
    response = place["owner"].get(f"/api/briefs/{brief.id}")
    assert response.status_code == 200 and response.json()["site"] is None
