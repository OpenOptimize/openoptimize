"""Page groups and keyword groups: docs/decisions/0164. Every address, search and number is made up."""

import json
import uuid

import pytest
from django.utils import timezone

from briefs.models import Brief, BriefTag, Tag
from filters.models import SiteGroup
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_search_console_pages import FLIGHTS, SITE, hold
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS, NEWEST, fill, paths
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

OLD = "https://example.com/au/old-flights"


def rule(on: str, operator: str, *values: str) -> str:
    return json.dumps([{"on": on, "operator": operator, "values": list(values)}])


def ask(client, method: str, site: dict, tail: str = "", body=None, status: int = 200):
    at = f"/api/sites/{site['id']}/groups{tail}"
    said = client.get(at, body or {}) if method == "get" else send(client, method, at, body or {})
    assert said.status_code == status, said.content
    return said.json() if said.content else None


def make(client, site: dict, kind: str, name: str, status: int = 201, **more) -> str:
    said = ask(client, "post", site, "", {"kind": kind, "name": name, **more}, status)
    return said.get("id") or said["detail"]


def get(client, site: dict, tail: str, status: int = 200, **asked) -> dict:
    said = client.get(f"/api/sites/{site['id']}/{tail}", asked)
    assert said.status_code == status, said.content
    return said.json()


def table(client, site: dict, by: str, filters: str, **more) -> dict[str, int]:
    said = get(client, site, "performance/table", by=by, filters=filters, **more)
    return {row["name"]: row["now"]["clicks"] for row in said["rows"]}


@pytest.fixture
def filled(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    before = NEWEST - DAY * 28
    fill(
        site,
        56,
        {
            NEWEST: [
                (FLIGHTS, "cheap flights", 6, 60, 2.0),
                (OLD, "flights to example", 2, 20, 8.0),
                (HOTELS, "cheap hotels", 3, 30, 5.0),
            ],
            before: [(HOTELS, "cheap hotels", 9, 90, 5.0)],
        },
    )
    # The flights page moved: Google still has its old address.
    page = Page.objects.get(address=FLIGHTS)
    PageUrl.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        key="example.com/au/old-flights",
        host="example.com",
        path="/au/old-flights",
        kind=PageUrl.Kind.FORMER,
    )
    return client, site


def test_a_page_group_is_the_same_pages_everywhere(filled):
    client, site = filled
    group = make(client, site, "page", "Flights", rules=rule("address", "is", "/au/flights"))
    inside, outside = rule("page_group", "is", group), rule("page_group", "is_not", group)
    assert paths(get(client, site, "pages", filters=inside)) == ["/au/flights"]
    assert set(paths(get(client, site, "pages", filters=outside))) == {"/au/cars", "/au/hotels"}
    # With the address it had before, though the rule is about the one it has now.
    both = table(client, site, "pages", inside)
    assert set(both) == {FLIGHTS, OLD}
    assert set(table(client, site, "pages", outside)) == {HOTELS}
    [said] = ask(client, "get", site, "/figures", {"kind": "page"})["rows"]
    [page] = get(client, site, "pages", filters=inside)["rows"]
    chart = get(client, site, "performance", filters=inside)["chart"]
    assert said["count"] == 1
    assert said["now"] == {m: page["now"][m] for m in said["now"]} == chart["now"]
    assert said["now"]["clicks"] == sum(both.values()) == 27 + 6 + 2
    assert said["before"] == {m: page["before"][m] for m in said["before"]}


def test_a_keyword_group_is_the_same_searches_everywhere(filled):
    client, site = filled
    group = make(client, site, "query", "Cheap", rules=rule("query", "contains", "cheap"))
    inside = rule("query_group", "is", group)
    assert table(client, site, "queries", inside) == {"cheap flights": 6, "cheap hotels": 3}
    assert "cheap flights" not in table(client, site, "queries", rule("query_group", "is_not", group))
    [said] = ask(client, "get", site, "/figures", {"kind": "query"})["rows"]
    chart = get(client, site, "performance", filters=inside)["chart"]
    assert (said["count"], said["now"]["clicks"], said["before"]["clicks"]) == (2, 9, 9)
    assert said["now"] == chart["now"]
    assert set(paths(get(client, site, "pages", filters=inside))) == {"/au/flights", "/au/hotels"}
    # Joined with a figure, as for any filter on queries.
    either = json.dumps(
        {"any": [json.loads(inside)[0], {"on": "clicks", "operator": "at_least", "value": 20}]}
    )
    assert set(table(client, site, "queries", either)) == {"cheap flights", "cheap hotels", "flights"}


def test_new_pages_and_searches_are_in_it_at_once(filled):
    client, site = filled
    query = rule(
        "query_group", "is", make(client, site, "query", "Cheap", rules=rule("query", "contains", "cheap"))
    )
    page = rule(
        "page_group", "is", make(client, site, "page", "All", rules=rule("address", "starts_with", "/au/"))
    )
    hold(site, SITE, {NEWEST + DAY: [("https://example.com/au/ferries", "cheap ferries", 5, 50, 3.0)]})
    assert "cheap ferries" in table(client, site, "queries", query)
    assert "https://example.com/au/ferries" in table(client, site, "pages", page)


def test_pages_and_searches_are_chosen_by_hand(filled):
    client, site = filled
    # By the address it had, and without a rule.
    by_hand = make(client, site, "page", "By hand", added=[OLD, "/au/cars", OLD])
    assert set(paths(get(client, site, "pages", filters=rule("page_group", "is", by_hand)))) == {
        "/au/flights",
        "/au/cars",
    }
    without = make(
        client, site, "page", "But one", rules=rule("address", "contains", "/au/"), removed=["/au/cars"]
    )
    assert set(paths(get(client, site, "pages", filters=rule("page_group", "is", without)))) == {
        "/au/flights",
        "/au/hotels",
    }
    queries = make(client, site, "query", "Two", added=["Cheap Hotels", "flights"], removed=["flights"])
    assert table(client, site, "queries", rule("query_group", "is", queries)) == {"cheap hotels": 3}
    assert make(client, site, "page", "Nothing", 400) == "Add a rule, or choose something by hand."
    assert "Add a rule" in ask(client, "patch", site, f"/{by_hand}", {"added": []}, 400)["detail"]


def test_a_tag_finds_the_pages_of_its_briefs(filled):
    client, site = filled
    page = Page.objects.get(address=HOTELS)
    tag = Tag.objects.create(workspace_id=page.workspace_id, name="Spring")
    brief = Brief.objects.create(workspace_id=page.workspace_id, keyword="hotels", country="AU", page=page)
    BriefTag.objects.create(workspace_id=page.workspace_id, brief=brief, tag=tag)
    group = make(client, site, "page", "Spring", rules=rule("tag", "is", str(tag.id)))
    for filters in (rule("page_group", "is", group), rule("tag", "is", str(tag.id))):
        assert paths(get(client, site, "pages", filters=filters)) == ["/au/hotels"]
        assert set(table(client, site, "pages", filters)) == {HOTELS}
    assert send(client, "delete", f"/api/tags/{tag.id}").status_code == 204
    assert (
        "tag was deleted"
        in get(client, site, "pages", 400, filters=rule("page_group", "is", group))["detail"]
    )
    # The others still show.
    make(client, site, "page", "Zebra", rules=rule("address", "contains", "/au/"))
    spring, zebra = ask(client, "get", site, "/figures", {"kind": "page"})["rows"]
    assert "tag was deleted" in spring["problem"] and spring["now"] is None and zebra["count"] == 3


def test_every_priority_at_once(filled):
    client, site = filled
    filters = rule("page_group", "is", "priority")
    assert "No page group is a priority yet" in get(client, site, "pages", 400, filters=filters)["detail"]
    for name in ("flights", "hotels", "cars"):
        make(client, site, "page", name, rules=rule("address", "contains", name), priority=name != "cars")
    assert set(paths(get(client, site, "pages", filters=filters))) == {"/au/flights", "/au/hotels"}
    listed = ask(client, "get", site)["groups"]
    assert [(g["name"], g["priority"]) for g in listed] == [
        ("flights", True),
        ("hotels", True),
        ("cars", False),
    ]


def test_a_group_that_is_gone_is_never_everything(filled):
    client, site = filled
    group = make(client, site, "page", "Flights", rules=rule("address", "contains", "flights"))
    assert ask(client, "get", site, f"/{group}")["name"] == "Flights"
    ask(client, "delete", site, f"/{group}", status=204)
    ask(client, "get", site, f"/{group}", status=404)
    for gone in (group, str(uuid.uuid4()), "not an id"):
        for tail in ("pages", "performance"):
            for operator in ("is", "is_not"):
                said = get(client, site, tail, 400, filters=rule("page_group", operator, gone))
                assert "was deleted" in said["detail"]


def test_a_groups_rules_are_about_its_own_kind(filled):
    client, site = filled
    group = make(client, site, "page", "Flights", rules=rule("address", "contains", "flights"))
    for rules in (
        rule("page_group", "is", group),
        rule("query", "contains", "a"),
        '[{"on":"clicks","operator":"at_least","value":1}]',
    ):
        assert "can't be filtered by" in make(client, site, "page", "Other", 400, rules=rules)
    assert "already a group" in make(client, site, "page", "FLIGHTS", 409, added=["/a"])
    make(client, site, "query", "Flights", added=["flights"])
    renamed = ask(client, "patch", site, f"/{group}", {"name": "Planes", "priority": True})
    assert (renamed["name"], renamed["priority"], json.loads(renamed["rules"])[0]["values"]) == (
        "Planes",
        True,
        ["flights"],
    )


def test_what_rules_find_is_shown_before_they_are_saved(filled):
    client, site = filled
    said = ask(
        client,
        "post",
        site,
        "/preview",
        {"kind": "page", "rules": rule("address", "contains", "flights", "hotels")},
    )
    assert said["total"] == 2
    assert [(row["name"], row["clicks"]) for row in said["rows"]] == [(FLIGHTS, 35), (HOTELS, 3)]
    said = ask(
        client, "post", site, "/preview", {"kind": "query", "rules": rule("query", "starts_with", "cheap")}
    )
    assert (said["total"], [row["name"] for row in said["rows"]]) == (2, ["cheap flights", "cheap hotels"])
    assert ask(client, "post", site, "/preview", {"kind": "query"})["total"] == 0
    assert not SiteGroup.objects.exists()


def test_who_sees_and_changes_them(place, filled):  # noqa: F811
    owner, site = filled
    page = make(owner, site, "page", "Flights", rules=rule("address", "contains", "flights"))
    query = make(owner, site, "query", "Cheap", rules=rule("query", "contains", "cheap"))
    for who, may in (("mel", True), ("vic", False)):
        client = _login(f"{who}@example.com")
        assert [g["name"] for g in ask(client, "get", site)["groups"]] == ["Flights"]
        said = ask(client, "get", site, "/figures", {"kind": "page"})
        assert (said["search"], said["rows"][0]["count"], said["rows"][0]["now"]) == (None, 1, None)
        assert ask(client, "get", site, "/figures", {"kind": "query"})["rows"] == []
        ask(client, "get", site, f"/{query}", status=404)
        ask(client, "patch", site, f"/{page}", {"priority": True}, 200 if may else 403)
        make(client, site, "query", "Mine", 403, added=["a"])
        ask(client, "post", site, "/preview", {"kind": "query", "added": ["a"]}, 403)
        ask(client, "get", site, "/suggestions", {"kind": "query"}, 403)
        ask(client, "get", site, "/suggestions", {"kind": "page"}, 200 if may else 403)
    ask(_login("mel@example.com"), "delete", site, f"/{page}", status=204)


def test_folders_are_suggested_until_they_are_groups(filled):
    client, site = filled
    row = Site.objects.get(id=site["id"])
    for n in range(6):
        for folder in ("au/car-hire/deals", "nz"):
            page = Page.objects.create(
                workspace_id=row.workspace_id,
                address=f"https://example.com/{folder}/{n}",
                title="",
                first_seen=timezone.now(),
                last_seen=timezone.now(),
            )
            SitePage.objects.create(workspace_id=row.workspace_id, site=row, page=page)
    said = ask(client, "get", site, "/suggestions", {"kind": "page"})
    # Not /au/car-hire/, whose pages are all in the folder inside it. /au/ is 9 of the 15.
    assert [(s["name"], s["count"]) for s in said] == [("Au", 9), ("Deals", 6), ("Nz", 6)]
    for one in said:
        found = ask(client, "post", site, "/preview", {"kind": "page", "rules": one["rules"]})
        assert found["total"] == one["count"]
    make(client, site, "page", "New Zealand", rules=said[2]["rules"])
    make(client, site, "page", "deals", added=["/x"])
    said = ask(client, "get", site, "/suggestions", {"kind": "page"})
    assert [s["name"] for s in said] == ["Au", "/au/car-hire/deals/"]


def test_searches_that_share_words_and_pages_are_suggested(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    assert ask(client, "get", site, "/suggestions", {"kind": "query"}) == []
    towns = ("perth", "cairns", "hobart", "darwin", "sydney")
    hire = [(FLIGHTS, f"car hire {town}", 9, 90, 2.0) for town in towns]
    # The same word on pages that have nothing in common.
    colors = enumerate(("red", "blue", "green", "pink", "gold"))
    apart = [(f"https://example.com/p/{n}", f"{color} lights", 5, 50, 2.0) for n, color in colors]
    few = [(HOTELS, f"{word} rooms", 5, 50, 2.0) for word in ("big", "small", "quiet", "sunny")]
    fill(site, 28, {NEWEST: [*hire, *apart, *few]})
    [one] = ask(client, "get", site, "/suggestions", {"kind": "query"})
    assert (one["name"], one["count"]) == ("Car hire", 5)
    assert json.loads(one["rules"]) == [{"on": "query", "operator": "contains", "value": "car hire"}]
    assert one["examples"] == ["car hire cairns", "car hire darwin", "car hire hobart"]
    assert ask(client, "post", site, "/preview", {"kind": "query", "rules": one["rules"]})["total"] == 5
    make(client, site, "query", "Cars", rules=one["rules"])
    assert ask(client, "get", site, "/suggestions", {"kind": "query"}) == []
