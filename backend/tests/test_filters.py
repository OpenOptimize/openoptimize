"""Filters joined by and or or: docs/decisions/0160. Every address, query and number here is made up."""

import json
from datetime import date

import pytest
from django.db import connection

from accounts.models import Workspace
from filters import patterns, tree
from filters.pages import matching
from filters.places import spelled
from filters.sql import Compiler, _edge
from googledata.models import QueryDay

from .test_google_connection import connect
from .test_search_console import D2, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_search_console_pages import FLIGHTS
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import HOTELS, NEWEST, fill, paths
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

GUIDE, SHOP, CAFE = f"{WWW}guide", f"{WWW}shop/gutters", f"{WWW}caf%C3%A9"
ROWS = [
    # Address, query, country, clicks, impressions, position, device.
    (GUIDE, "how to clean gutters", "aus", 6, 60, 3.2, "MOBILE", ()),
    (GUIDE, "gutter guard vs mesh", "nzl", 2, 20, 10.0, "DESKTOP", ()),
    (SHOP, "buy gutter guard", "aus", 9, 50, 2.0, "MOBILE", ()),
    (SHOP, "Gutter Guard", "aus", 1, 100, 14.0, "DESKTOP", ()),
    (CAFE, "coffee near me", "aus", 3, 30, 6.0, "MOBILE", ()),
    # One Google won't name.
    (SHOP, None, "aus", 4, 100, 2.0, "MOBILE", ()),
]


# --- reading them -------------------------------------------------------------------------


def said(*parts, join: str = "all") -> dict | list:
    keys = ("on", "operator", "value", "to")
    items = [p if isinstance(p, dict) else dict(zip(keys, p, strict=False)) for p in parts]
    return items if join == "all" else {join: items}


def test_lists_from_before_and_groups_are_both_read():
    old = tree.read('[{"on": "ctr", "operator": "between", "value": "5", "to": "10"}]', tree.CONSOLE)
    assert (old.join, old.items[0].low, old.items[0].high) == ("all", 0.05, 0.1)
    both = tree.from_json(said(("clicks", "at_least", "1"), {"all": []}, join="any"), tree.CONSOLE)
    # A group with nothing in it asks for nothing.
    assert [part.on for part in both.items] == ["clicks"]
    assert not tree.read("", tree.CONSOLE)


def test_groups_that_change_nothing_are_taken_out():
    a, b, c = (("query", "contains", word) for word in "abc")

    def read(found) -> tree.Group:
        return tree.from_json(found, tree.CONSOLE)

    assert read(said({"all": said(a, b)}, c)) == read(said(a, b, c))
    assert read(said({"any": said(a, b)}, join="any")) == read(said(a, b, join="any"))
    assert read(said({"all": said(a, b)}, join="any")) == read(said(a, b))
    assert read(said({"any": said(a)}, b)) == read(said(a, b))
    kept = read(said({"any": said(a, b)}, c))
    assert (kept.join, kept.items[0].join) == ("all", "any")


@pytest.mark.parametrize(
    "wrong",
    [
        "nope",
        "{}",
        "[" * 5000,
        '{"any": 1}',
        '{"any": [], "all": []}',
        '[{"all": [{"any": [{"on": "clicks", "operator": "at_least", "value": "1"}]}]}]',
        '[{"on": "weather", "operator": "is", "value": "x"}]',
        '[{"on": ["query"], "operator": "is", "value": "x"}]',
        '[{"on": "query", "operator": ["is"], "value": "x"}]',
        '[{"on": "query", "operator": "is", "value": " "}]',
        '[{"on": "query", "operator": "is", "value": "x", "or": 1}]',
        '[{"on": "query", "operator": "at_least", "value": "1"}]',
        '[{"on": "query", "operator": "in", "values": "x"}]',
        '[{"on": "query", "operator": "matches", "value": "(?=x)"}]',
        '[{"on": "device", "operator": "is", "value": "watch"}]',
        '[{"on": "clicks", "operator": "at_least", "value": "nan"}]',
        '[{"on": "clicks", "operator": "at_least", "value": 1' + "0" * 400 + "}]",
        '[{"on": "clicks", "operator": "at_least", "value": "inf"}]',
        '[{"on": "clicks", "operator": "at_least", "value": true}]',
        '[{"on": "clicks", "operator": "between", "value": "1"}]',
        '[{"on": "title", "operator": "is", "value": "Only pages have one"}]',
    ],
)
def test_what_makes_no_sense_is_refused(wrong):
    with pytest.raises(tree.Refused):
        tree.read(wrong, tree.CONSOLE)


def test_those_by_a_change_are_left_out_without_fair_dates():
    change, clicks = ("clicks_change", "at_least", "1"), ("clicks", "at_least", "1")
    group = tree.from_json(said(change, clicks, {"any": said(change)}), tree.CONSOLE)
    assert [part.on for part in tree.parts(tree.without_changes(group))] == ["clicks"]


@pytest.mark.parametrize(
    ("typed", "key", "path"),
    [
        ("https://www.example.com/shop/", "www.example.com/shop/", ""),
        ("www.example.com", "www.example.com/", ""),
        ("/café", "", "/caf%C3%A9"),
    ],
)
def test_addresses_are_read_as_pages_are_kept(typed, key, path):
    assert spelled(typed) == type(spelled(typed))(key, path)


def test_the_start_of_an_address_has_no_slash_yet():
    assert spelled("www.exam.com", whole=False).key == "www.exam.com"


# --- patterns -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "wrong", ["", "(?i)", r"(a)\1", "(?=a)", "(?<!a)", "(?P<n>a)", "a\\", r"\p{L}", "*a", "a" * 4097]
)
def test_patterns_that_are_not_offered_say_so(wrong):
    with pytest.raises(patterns.Unreadable):
        patterns.read(wrong)


@pytest.mark.django_db
def test_patterns_mean_what_they_do_in_search_console():
    texts = {"Red shoes", "red-shoe", "tired shoes", "size 10", "a]b", "tab\bx"}

    def found(pattern: str) -> set[str]:
        return matching(texts, [pattern])

    # Found anywhere, whatever the capitals, unless it says otherwise.
    assert found("RED") == {"Red shoes", "red-shoe", "tired shoes"}
    assert found("(?-i)Red") == {"Red shoes"}
    assert found(r"\bred\b") == {"Red shoes", "red-shoe"}
    assert found(r"\Bred") == {"tired shoes"}
    assert found(r"^size \d+$") == {"size 10"}
    assert found("[]x]b") == {"a]b"}
    assert found("red shoe|red-shoe") == {"Red shoes", "red-shoe", "tired shoes"}
    assert matching(texts, ["^size", "^a"]) == {"size 10", "a]b"}


@pytest.mark.django_db
@pytest.mark.parametrize("slow", ["(a+)+$", "(a|aa)+$", "(a*)*b", "(x+x+)+y", "(.*)(.*)(.*)(.*)(.*)z"])
def test_patterns_that_hang_elsewhere_end(slow):
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL statement_timeout = '5s'")
    assert matching({"a" * 5000 + "!", "x" * 5000}, [slow]) is not None


# --- Search Console -----------------------------------------------------------------------


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D2: ROWS})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 3)
    return site


def get(client, site: str, tail: str = "", status: int = 200, filters=(), **asked) -> dict:
    asked = {"compare": "none", "filters": json.dumps(filters), **asked}
    answer = client.get(f"/api/sites/{site}/performance{tail}", asked)
    assert answer.status_code == status, answer.content
    return answer.json()


def queries(client, site: str, *parts, join: str = "all") -> set[str]:
    return {row["name"] for row in get(client, site, "/table", filters=said(*parts, join=join))["rows"]}


CLEAN, MESH, BUY, GUARD, COFFEE = (row[1] for row in ROWS[:5])


@pytest.mark.django_db(transaction=True)
def test_every_way_to_filter_queries(owner, site):
    every = {CLEAN, MESH, BUY, GUARD, COFFEE}
    for part, found in {
        ("query", "contains", "GUARD"): {MESH, BUY, GUARD},
        ("query", "not_contains", "guard"): {CLEAN, COFFEE},
        ("query", "starts_with", "gutter"): {MESH, GUARD},
        ("query", "ends_with", "guard"): {BUY, GUARD},
        ("query", "is", "gutter guard"): {GUARD},
        ("query", "is_not", "gutter guard"): every - {GUARD},
        ("query", "matches", r"\bvs\b|^buy"): {MESH, BUY},
        ("query", "not_matches", r"gutter"): {COFFEE},
        ("query_is", "is", "question"): {CLEAN},
        ("query_is", "is", "comparison"): {MESH},
        ("query_is", "is", "buying"): {BUY},
        ("query_is", "is", "near_me"): {COFFEE},
        ("query_is", "is_not", "near_me"): every - {COFFEE},
        ("query_words", "at_least", "4"): {CLEAN, MESH},
        ("query_words", "between", "3", "3"): {BUY, COFFEE},
        ("query_words", "at_most", "2.5"): {GUARD},
        ("query_words", "at_most", "0"): set(),
        ("address", "contains", "shop"): {BUY, GUARD},
        ("address", "starts_with", "/shop"): {BUY, GUARD},
        ("address", "starts_with", WWW + "guide"): {CLEAN, MESH},
        ("address", "is", "/café"): {COFFEE},
        ("address", "is_not", GUIDE): {BUY, GUARD, COFFEE},
        ("address", "matches", "/(guide|shop)"): every - {COFFEE},
        ("country", "is", "NZL"): {MESH},
        ("country", "is_not", "nzl"): every - {MESH},
        ("clicks", "at_least", "6"): {CLEAN, BUY},
        ("position", "between", "4", "20"): {MESH, GUARD, COFFEE},
        ("ctr", "at_least", "10"): {CLEAN, MESH, BUY, COFFEE},
    }.items():
        assert queries(owner, site, part) == found, part
    pasted = {"on": "query", "operator": "in", "values": ["Buy Gutter Guard", " coffee near me ", ""]}
    assert queries(owner, site, pasted) == {BUY, COFFEE}
    assert queries(owner, site, {**pasted, "operator": "not_in"}) == {CLEAN, MESH, GUARD}
    # What a person types is never a pattern unless they say so.
    assert queries(owner, site, ("query", "contains", "%")) == set()


@pytest.mark.django_db(transaction=True)
def test_and_and_or(owner, site):
    guard, busy = ("query", "contains", "guard"), ("clicks", "at_least", "6")
    assert queries(owner, site, guard, busy) == {BUY}
    assert queries(owner, site, guard, busy, join="any") == {CLEAN, MESH, BUY, GUARD}
    nested = {"all": said(("query_is", "is", "comparison"), ("country", "is", "nzl"))}
    assert queries(owner, site, nested, ("address", "contains", "caf"), join="any") == {MESH, COFFEE}
    either = {"any": said(("query", "contains", "coffee"), ("position", "at_most", "2"))}
    assert queries(owner, site, ("country", "is", "aus"), either) == {BUY, COFFEE}


@pytest.mark.django_db(transaction=True)
def test_the_chart_and_the_table_come_to_the_same(owner, site):
    for parts in (
        said(("query", "contains", "guard")),
        said(("address", "contains", "shop"), ("query_words", "at_least", "3")),
        said(("query", "contains", "coffee"), ("address", "contains", "guide"), join="any"),
        said(("query", "contains", "gutter"), ("country", "is", "nzl"), join="any"),
    ):
        chart = get(owner, site, filters=parts)["chart"]
        assert chart["now"]["clicks"] > 0
        assert sum(p["now"]["clicks"] for p in chart["points"]) == chart["now"]["clicks"]
        for by in ("queries", "pages", "countries", "dates"):
            table = get(owner, site, "/table", filters=parts, by=by)
            assert table["clicks"] == chart["now"]["clicks"], (parts, by)
            assert sum(row["now"]["clicks"] for row in table["rows"]) == chart["now"]["clicks"], (parts, by)


@pytest.mark.django_db(transaction=True)
def test_the_chart_follows_an_and_inside_an_and_and_an_or_left_with_one(owner, site):
    guard, busy = ("query", "contains", "guard"), ("clicks", "at_least", "6")
    flat = get(owner, site, filters=said(guard, busy))["chart"]["now"]["clicks"]
    assert flat == 12
    assert get(owner, site, filters=said({"all": said(guard, busy)}))["chart"]["now"]["clicks"] == flat
    # With nothing to compare, the change isn't asked about, and what is left is not an "or" with a figure.
    change = ("clicks_change", "at_least", "1")
    either = said(guard, change, join="any")
    assert get(owner, site, filters=either)["chart"]["now"]["clicks"] == flat
    for by in ("queries", "pages"):
        assert get(owner, site, "/table", filters=either, by=by)["clicks"] == flat


@pytest.mark.django_db(transaction=True)
def test_a_figure_is_compared_as_it_is_shown(owner, fake):  # noqa: F811
    connect(owner, fake)
    shown = [(WWW, "one", "aus", 1, 996, 3.0, "MOBILE", ()), (WWW, "one", "nzl", 1, 4, 4.0, "MOBILE", ())]
    fake.add(WWW, {D2: shown})
    site = site_for(owner)  # noqa: F811
    use(owner, site, WWW)
    fetch(owner, site, 3)
    # 3.004, which the screen calls 3.
    for by in ("queries", "pages", "dates"):
        rows = get(owner, site, "/table", filters=said(("position", "at_most", "3")), by=by)["rows"]
        assert [row["now"]["position"] for row in rows] == [3.0], by
        assert not get(owner, site, "/table", filters=said(("position", "at_least", "3.01")), by=by)["rows"]
    # However it is typed, the home page is the home page.
    for typed in ("https://www.example.com", "www.example.com", "/"):
        assert queries(owner, site, ("address", "is", typed)) == {"one"}, typed
        assert queries(owner, site, ("address", "is_not", typed)) == set(), typed


@pytest.mark.django_db(transaction=True)
def test_a_filter_on_queries_says_rare_ones_are_left_out(owner, site):
    whole = get(owner, site)
    assert (whole["chart"]["now"]["clicks"], whole["chart"]["rare_left_out"]) == (25, False)
    # Everything Google names, which isn't everything.
    named = get(owner, site, filters=said(("query_words", "at_least", "1")))
    assert (named["chart"]["now"]["clicks"], named["chart"]["rare_left_out"]) == (21, True)
    # A page's own figures have those searches in them.
    shop = get(owner, site, filters=said(("address", "contains", "shop")))
    assert (shop["chart"]["now"]["clicks"], shop["chart"]["rare_left_out"]) == (14, False)


@pytest.mark.django_db(transaction=True)
def test_figures_pick_rows_and_leave_the_chart(owner, site):
    busy = said(("clicks", "at_least", "6"))
    assert get(owner, site, filters=busy)["chart"]["now"]["clicks"] == 25
    pages = get(owner, site, "/table", filters=busy, by="pages")
    assert [row["name"] for row in pages["rows"]] == [SHOP, GUIDE]
    # Every day has to pass it too, and only one had any.
    days = get(owner, site, "/table", filters=busy, by="dates")
    assert [(row["name"], row["now"]["clicks"]) for row in days["rows"]] == [(str(D2), 25)]
    assert days["clicks"] == 25


@pytest.mark.django_db(transaction=True)
def test_or_with_a_figure_needs_the_list_to_be_of_the_other(owner, site):
    mixed = said(("query", "contains", "coffee"), ("clicks", "at_least", "9"), join="any")
    assert queries(owner, site, *mixed["any"], join="any") == {BUY, COFFEE}
    refused = get(owner, site, "/table", 400, filters=mixed, by="pages")
    assert "Query" in refused["detail"]
    on_pages = said(("address", "contains", "caf"), ("clicks", "at_least", "10"), join="any")
    found = get(owner, site, "/table", filters=on_pages, by="pages")
    assert {row["name"] for row in found["rows"]} == {CAFE, SHOP}
    # The chart has no such rows, so it stays as it is.
    assert get(owner, site, filters=mixed)["chart"]["now"]["clicks"] == 25


@pytest.mark.django_db(transaction=True)
def test_a_pattern_postgres_cannot_read_is_said(owner, site):
    wrong = said(("query", "matches", "(gutter"))
    assert "regular expression" in get(owner, site, "", 400, filters=wrong)["detail"]
    get(owner, site, "/table", 400, filters=wrong)


@pytest.mark.django_db(transaction=True)
def test_another_workspace_finds_none_of_it(owner, site):
    mine = Workspace.objects.get()
    other = Workspace.objects.create(name="Other", organisation=mine.organisation)
    group = tree.from_json(said(("query", "contains", "guard")), tree.CONSOLE)
    found = {w: QueryDay.objects.filter(Compiler(w, site).counted(group).rows).count() for w in (mine, other)}
    assert found[mine] > 0 and found[other] == 0


# --- Pages --------------------------------------------------------------------------------


def pages(client, site: dict, *parts, join: str = "all", status: int = 200, **asked) -> list[str]:
    asked["filters"] = json.dumps(said(*parts, join=join))
    answer = client.get(f"/api/sites/{site['id']}/pages", {"sort": "address", **asked})
    assert answer.status_code == status, answer.content
    return paths(answer.json()) if status == 200 else []


CARS, FLIGHTS_, HOTELS_ = "/au/cars", "/au/flights", "/au/hotels"


@pytest.mark.django_db(transaction=True)
def test_every_way_to_filter_pages(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    day: date = NEWEST
    fill(
        site,
        28,
        {
            day: [
                (FLIGHTS, "cheap flights", 6, 60, 2.0),
                (FLIGHTS, "how to fly", 1, 30, 9.0),
                (HOTELS, "cheap hotels", 3, 30, 5.0),
            ]
        },
    )
    for part, found in {
        ("address", "ends_with", "s"): [CARS, FLIGHTS_, HOTELS_],
        ("address", "starts_with", "/au/h"): [HOTELS_],
        ("address", "starts_with", "example.com/au/f"): [FLIGHTS_],
        ("address", "is", HOTELS): [HOTELS_],
        ("address", "is_not", HOTELS_): [CARS, FLIGHTS_],
        ("address", "matches", "(cars|hotels)$"): [CARS, HOTELS_],
        ("address", "not_matches", "(cars|hotels)$"): [FLIGHTS_],
        ("query", "contains", "cheap"): [FLIGHTS_, HOTELS_],
        ("query_is", "is", "question"): [FLIGHTS_],
        # Shown for at least one that doesn't.
        ("query", "not_contains", "cheap"): [FLIGHTS_],
        ("score_state", "is_not", "none"): [],
        ("clicks", "at_least", "4"): [FLIGHTS_],
    }.items():
        assert pages(client, site, part) == found, part
    # Both of the same query, and no page was shown for one.
    assert pages(client, site, ("query", "contains", "cheap"), ("query_is", "is", "question")) == []
    # Nor inside a group with a figure in it.
    both = {
        "all": said(
            ("query", "contains", "cheap"), ("query_is", "is", "question"), ("clicks", "at_least", "1")
        )
    }
    assert pages(client, site, both, ("title", "contains", "zzz"), join="any") == []
    either = (("query", "contains", "hotels"), ("clicks", "at_most", "0"))
    assert pages(client, site, *either, join="any") == [CARS, HOTELS_]
    listed = {"on": "address", "operator": "in", "values": [CARS, HOTELS]}
    assert pages(client, site, listed) == [CARS, HOTELS_]
    pages(client, site, ("country", "is", "aus"), status=400)
    pages(client, site, ("address", "matches", "(cars"), status=400)


@pytest.mark.django_db(transaction=True)
def test_a_person_without_figures_learns_nothing_of_them(place, fixture_site):  # noqa: F811
    _, site, _, _ = fixture_site
    fill(site, 28, {NEWEST: [(FLIGHTS, "cheap flights", 6, 60, 2.0)]})
    member = _login("mel@example.com")
    assert pages(member, site) == [CARS, FLIGHTS_, HOTELS_]
    for part in (
        ("query", "contains", "cheap"),
        ("query", "not_contains", "cheap"),
        ("clicks", "at_least", "1"),
        ("clicks", "at_most", "0"),
        ("queries", "at_least", "0"),
    ):
        assert pages(member, site, part) == [], part


def test_a_limit_takes_in_just_the_figures_rounded_into_it():
    for on, places in (("position", 2), ("ctr", 4)):
        unit = 10**-places
        for limit in (0.0, 3.0, 3.12, 3.125, 3.005, 0.057, 0.05705, 10.01, -1.0):
            high, low = _edge(on, limit, up=True), _edge(on, limit, up=False)
            for n in range(-300, 301):
                figure = limit + n * unit / 100
                assert (figure <= high) == (round(figure, places) <= limit), (on, limit, figure)
                assert (figure >= low) == (round(figure, places) >= limit), (on, limit, figure)
    # Eight impressions at 3.125, which is shown as 3.12.
    assert 3.125 <= _edge("position", 3.12, up=True) < 3.13
    assert _edge("clicks", 4.5, up=True) == 4.5
