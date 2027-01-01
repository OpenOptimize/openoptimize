"""Branded searches told apart by a site's own words: docs/decisions/0162. Every name and number here
is made up."""

import json
from datetime import timedelta
from time import monotonic

import pytest

from filters import brands
from filters.models import BrandWords
from googledata.kinds import Kind
from googledata.models import BrandDay, BrandPageDay, BrandQueryDay, Property, SearchGap, SearchPart

from .helpers import send
from .test_google_connection import connect
from .test_search_console import D1, D2, D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_search_console_pages import FLIGHTS
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import HOTELS, NEWEST, fill, paths
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

GUIDE, SHOP = f"{WWW}guide", f"{WWW}shop"
ROWS = [
    # Address, query, country, clicks, impressions, position, device.
    (GUIDE, "northwind gutters", "aus", 6, 60, 1.2, "MOBILE", ()),
    (GUIDE, "nortwhind", "aus", 3, 20, 1.0, "DESKTOP", ()),
    (SHOP, "northwind sucks", "aus", 1, 10, 4.0, "MOBILE", ()),
    (SHOP, "buy gutters", "nzl", 5, 100, 9.0, "MOBILE", ()),
    # One Google won't name.
    (SHOP, None, "aus", 4, 40, 2.0, "MOBILE", ()),
]


# --- the rule -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("brand", "query", "branded"),
    [
        ("Northwind", "northwind gutters", True),
        ("Northwind", "is NORTHWIND any good", True),
        # One letter wrong, missing, added or swapped.
        ("Northwind", "narthwind", True),
        ("Northwind", "northwnd", True),
        ("Northwind", "northwinds", True),
        ("Northwind", "norrthwind", True),
        ("Northwind", "nortwhind", True),
        # Two, or the first.
        ("Northwind", "narthwnd", False),
        ("Northwind", "sorthwind", False),
        # Not inside another word.
        ("Northwind", "northwindow", False),
        ("Acme", "acne cream", False),
        ("Acme", "acme", True),
        ("Example Flights", "exampleflights", True),
        ("Example Flights", "example-flights sale", True),
        ("Example Flights", "exmaple flight", True),
        ("Example Flights", "cheap flights", False),
        ("H&M", "h & m jackets", True),
        ("H&M", "hm jackets", True),
        ("日本", "新日本語", True),
        ("a.b*", "a b", True),
        ("a.b*", "axb", False),
        ("Café Ünder", "café under", False),
        ("Cafe\u0301", "café menu", True),
        # Vowel signs are part of a word.
        ("टाटा", "टाटा कार", True),
        ("टाटा", "टूटी सड़क", False),
        # A long name has to be spelled right.
        ("The Example Flights Group", "the example-flights group", True),
        ("The Example Flights Group", "the exmaple flights group", False),
    ],
)
def test_what_counts_as_the_brand(brand, query, branded):
    assert brands.matched([(1, query)], [brand], []) == ([1] if branded else [])


def test_some_can_never_count():
    queries = [(1, "apple pie"), (2, "apple phone"), (3, "applle phone")]
    assert brands.matched(queries, ["Apple"], ["apple pie"]) == [2, 3]
    assert brands.matched(queries, [], []) == brands.matched(queries, ["-"], []) == []


@pytest.mark.parametrize(
    ("name", "home", "words"),
    [
        ("Example Flights Pty Ltd", "https://www.example-flights.com.au/", ["Example Flights"]),
        ("example.com", "https://example.com/", ["example"]),
        ("Acme", "https://shop.northwind.co.uk/", ["Acme", "northwind"]),
        ("", "https://localhost/", []),
    ],
)
def test_words_are_suggested_from_the_name_and_address(name, home, words):
    assert brands.suggested(name, home) == words


def test_words_apart_and_together_are_two():
    assert brands.cleaned(["Northwind", "North Wind", "north-wind", "Co-op", "coop"]) == [
        "Northwind",
        "North Wind",
        "Co-op",
        "coop",
    ]
    assert brands.matched([(1, "north wind gutters")], ["Northwind", "North Wind"], []) == [1]


@pytest.mark.parametrize("word", ["banana", "aaaaa"])
def test_a_search_made_to_fit_does_not_keep_it_busy(word):
    began = monotonic()
    for times in range(2, 12):
        brands.matched([(1, word * times + "zzz"), (2, word[0] * 500)], [" ".join([word] * times)], [])
    assert monotonic() - began < 5


def test_the_longest_list_is_quick():
    words = [f"{chr(97 + n % 26) * 3}{n:03}{'longbrandname' * 2} {'another' * 4}"[:80] for n in range(100)]
    queries = [(n, f"a search for something {n} " + "a" * 60) for n in range(2_000)]
    began = monotonic()
    assert brands.matched(queries, words, words) == []
    assert monotonic() - began < 20


# --- on a site ----------------------------------------------------------------------------


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D2: ROWS})
    fake.brands = {"northwind gutters": "BRANDED", "northwind sucks": "BRANDED"}
    made = site_for(owner)
    use(owner, made, WWW)
    fetch(owner, made, 3)
    return made


def get(client, site: str, tail: str, status: int = 200, **asked) -> dict:
    said = client.get(f"/api/sites/{site}/{tail}", asked)
    assert said.status_code == status, said.content
    return said.json()


def put(client, site: str, words, never=(), status: int = 200) -> dict:
    said = send(client, "put", f"/api/sites/{site}/brand-words", {"words": words, "never": list(never)})
    assert said.status_code == status, said.content
    return said.json()


def branded(value: str = "yes", operator: str = "is") -> str:
    return json.dumps([{"on": "branded", "operator": operator, "value": value}])


def queries(client, site: str, filters: str) -> set[str]:
    return {row["name"] for row in get(client, site, "performance/table", filters=filters)["rows"]}


@pytest.mark.django_db(transaction=True)
def test_nothing_is_branded_until_someone_says_what_is(owner, site):
    said = get(owner, site, "brand-words")
    assert said["words"] == [] and said["suggested"]
    assert get(owner, site, "performance/brand/words")["branded"] is None
    refused = get(owner, site, "performance", 400, filters=branded())
    assert "brand words first" in refused["detail"]


@pytest.mark.django_db(transaction=True)
def test_a_change_to_the_words_counts_at_once(owner, site):
    assert put(owner, site, [" Northwind ", "north wind", ""])["words"] == ["Northwind", "north wind"]
    ours = {"northwind gutters", "nortwhind", "northwind sucks"}
    assert queries(owner, site, branded()) == queries(owner, site, branded("no", "is_not")) == ours
    assert queries(owner, site, branded("no")) == {"buy gutters"}
    put(owner, site, ["Northwind"], ["northwind sucks"])
    assert queries(owner, site, branded("no")) == {"buy gutters", "northwind sucks"}
    chart = get(owner, site, "performance", filters=branded())["chart"]
    assert (chart["now"]["clicks"], chart["rare_left_out"]) == (9, True)


@pytest.mark.django_db(transaction=True)
def test_what_words_would_find_is_shown_before_they_are_saved(owner, site):
    at = f"/api/sites/{site}/brand-words/preview"
    said = send(owner, "post", at, {"words": ["Northwind"], "never": ["sucks"]}).json()
    assert [(r["query"], r["misspelled"]) for r in said["rows"]] == [
        ("northwind gutters", False),
        ("nortwhind", True),
    ]
    assert (said["total"], said["clicks"], said["last"]) == (2, 9, str(D2))
    assert not BrandWords.objects.exists()
    assert send(owner, "post", at, {"words": []}).json()["rows"] == []


@pytest.mark.django_db(transaction=True)
def test_both_ways_of_telling_them_apart(owner, site):
    put(owner, site, ["Northwind"])
    mine = get(owner, site, "performance/brand/words")
    assert (mine["branded"]["now"]["clicks"], mine["other"]["now"]["clicks"]) == (10, 5)
    # The one Google wouldn't name.
    assert mine["neither"] == {"clicks": 4, "impressions": 40}
    google = get(owner, site, "performance/brand/google")
    # Google counts the rare one, and doesn't know the misspelling here.
    assert (google["branded"]["now"]["clicks"], google["other"]["now"]["clicks"]) == (7, 12)
    assert google["neither"] == {"clicks": 0, "impressions": 0}
    assert google["since"] == "2026-02-21"


@pytest.mark.django_db(transaction=True)
def test_google_says_why_it_has_none(owner, site):
    put(owner, site, ["Northwind"])
    only = json.dumps([{"on": "query", "operator": "contains", "value": "gutters"}])
    said = get(owner, site, "performance/brand/google", filters=only)
    assert (said["branded"]["now"]["clicks"], said["other"]["now"]["clicks"]) == (6, 5)
    assert said["neither"] is None
    said = get(owner, site, "performance/brand/google", filters=only, country="aus")
    assert said["branded"] is None and "these filters" in said["why"]
    mine = get(owner, site, "performance/brand/words", filters=only)
    assert (mine["branded"]["now"]["clicks"], mine["other"]["now"]["clicks"]) == (6, 5)
    # Of the named ones alone, so there is nothing to say of the rest.
    assert mine["neither"] is None


@pytest.mark.django_db(transaction=True)
def test_google_has_none_for_a_site_with_too_few_searches(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D2: ROWS})
    made = site_for(owner)
    use(owner, made, WWW)
    fetch(owner, made, 3)
    said = get(owner, made, "performance/brand/google")
    assert said["branded"] is None and "enough searches" in said["why"]


@pytest.mark.django_db(transaction=True)
def test_a_page_is_branded_when_a_branded_search_showed_it(fixture_site):  # noqa: F811
    owner, made, _, _ = fixture_site
    site = made["id"]
    fill(made, 28, {NEWEST: [(FLIGHTS, "northwind", 6, 60, 2.0), (HOTELS, "cheap hotels", 3, 30, 5.0)]})
    assert "brand words first" in get(owner, site, "pages", 400, filters=branded())["detail"]
    put(owner, site, ["Northwind"])
    assert paths(get(owner, site, "pages", filters=branded())) == ["/au/flights"]
    assert "/au/hotels" in paths(get(owner, site, "pages", filters=branded("no")))


@pytest.mark.django_db(transaction=True)
def test_only_owners_and_admins_see_and_set_them(place, fixture_site):  # noqa: F811
    owner, made, _, _ = fixture_site
    site = made["id"]
    put(owner, site, ["Northwind"])
    for who in ("mel", "vic", "gus"):
        them = _login(f"{who}@example.com")
        put(them, site, ["Mine"], status=403)
        for tail in ("brand-words", "performance/brand/words", "performance/brand/google"):
            get(them, site, tail, 403)
    assert get(owner, site, "brand-words")["words"] == ["Northwind"]
    put(owner, site, ["x" * 81], status=400)


@pytest.mark.django_db(transaction=True)
def test_branded_or_a_figure(owner, site):
    put(owner, site, ["Northwind"])
    five = {"on": "clicks", "operator": "at_least", "value": "5"}
    ours = {"northwind gutters", "nortwhind", "northwind sucks"}
    for value, found in (("yes", {*ours, "buy gutters"}), ("no", {"northwind gutters", "buy gutters"})):
        either = json.dumps({"any": [{"on": "branded", "operator": "is", "value": value}, five]})
        assert queries(owner, site, either) == found


@pytest.mark.django_db(transaction=True)
def test_anonymized_queries_are_not_said_to_be_none(owner, site):
    put(owner, site, ["Northwind"])
    country = json.dumps([{"on": "country", "operator": "is", "value": "aus"}])
    assert get(owner, site, "performance/brand/words")["neither"]["clicks"] == 4
    said = get(owner, site, "performance/brand/words", filters=country)
    assert said["neither"] is None or said["neither"]["clicks"] == 4


@pytest.mark.django_db(transaction=True)
def test_a_part_of_the_dates_is_not_compared_with_all_of_those_before(owner, fake):  # noqa: F811
    connect(owner, fake)
    days = [D3 - timedelta(days=n) for n in range(4)]
    fake.add(WWW, {day: ROWS for day in days})
    fake.brands = {"northwind gutters": "BRANDED"}
    made = site_for(owner)
    use(owner, made, WWW)
    fetch(owner, made, 3)
    dates = {"range": f"{days[1]}_{days[0]}", "compare": f"{days[3]}_{days[2]}"}
    assert get(owner, made, "performance/brand/google", **dates)["branded"]["before"]["clicks"] == 12
    SearchPart.objects.filter(day=D3, kind__startswith="brand").delete()
    said = get(owner, made, "performance/brand/google", **dates)
    assert (said["branded"]["before"], said["missing"]) == (None, 1)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("words", "said"), [([f"brand {n}" for n in range(101)], "100 lines"), (["a" * 81], "80 characters")]
)
def test_a_list_too_long_says_so(owner, site, words, said):
    assert said in put(owner, site, words, status=400)["detail"]


@pytest.mark.django_db(transaction=True)
def test_figures_that_are_not_in_are_not_none(owner, site):
    put(owner, site, ["Northwind"])
    assert get(owner, site, "performance/brand/words", device="mobile")["branded"] is not None
    # As in a first import, where searches by device come after the rest.
    SearchPart.objects.filter(kind__contains="query").delete()
    said = get(owner, site, "performance/brand/words", device="mobile")
    assert said["branded"] is None and said["other"] is None and "aren't in" in said["why"]


@pytest.mark.django_db(transaction=True)
def test_google_is_not_blamed_for_an_import_that_goes_on(owner, site, monkeypatch):
    # Asked for and not told apart, against never asked for.
    for kind in (BrandDay, BrandPageDay, BrandQueryDay):
        kind.objects.all().delete()
    assert "enough searches" in get(owner, site, "performance/brand/google")["why"]
    SearchPart.objects.filter(kind__contains="brand").delete()
    assert "aren't in" in get(owner, site, "performance/brand/google")["why"]
    monkeypatch.setattr("googledata.performance.filling", lambda *_: True)
    assert "aren't in" in get(owner, site, "performance/brand/google")["why"]


@pytest.mark.django_db(transaction=True)
def test_either_side_beside_another_filter_is_everything(owner, site):
    put(owner, site, ["Northwind"])
    every = {row["name"] for row in get(owner, site, "performance/table", by="queries")["rows"]}
    both = {"on": "branded", "operator": "in", "values": ["yes", "no"]}
    other = {"on": "query", "operator": "contains", "value": "northwind"}
    said = get(owner, site, "performance/table", by="queries", filters=json.dumps([{"any": [both, other]}]))
    assert len(every) > 1 and {row["name"] for row in said["rows"]} == every


def refuse(*kinds: Kind) -> None:
    prop = Property.objects.get()
    for kind in kinds:
        # One Google ever answered for isn't refused.
        SearchPart.objects.filter(kind=kind).delete()
        SearchGap.objects.create(
            workspace_id=prop.workspace_id, property=prop, source="web", kind=kind, why="refused"
        )


@pytest.mark.django_db(transaction=True)
def test_google_is_not_said_to_need_a_whole_property_when_a_day_is_missing(owner, site):
    refuse(Kind.BRAND_PAGE)
    assert get(owner, site, "performance/brand/google")["branded"] is not None
    SearchPart.objects.filter(kind=Kind.BRAND, day=D2).delete()
    for more in ({}, {"device": "mobile"}):
        assert "aren't in for these dates" in get(owner, site, "performance/brand/google", **more)["why"]


@pytest.mark.django_db(transaction=True)
def test_one_day_of_several_without_the_split_says_so(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: ROWS, D2: ROWS, D3: ROWS})
    fake.brands = {"northwind gutters": "BRANDED"}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 3)
    refuse(Kind.BRAND_PAGE)
    assert get(owner, site, "performance/brand/google")["branded"] is not None
    SearchPart.objects.filter(kind=Kind.BRAND, day=D2).delete()
    for more in ({}, {"device": "mobile"}):
        assert "every one of these dates" in get(owner, site, "performance/brand/google", **more)["why"]


@pytest.mark.django_db(transaction=True)
def test_a_filter_google_refuses_is_not_put_down_to_few_searches(owner, site):
    refuse(Kind.BRAND_PAGE, Kind.BRAND_QUERY)
    assert get(owner, site, "performance/brand/google")["branded"] is not None
    for on, value in (("address", "guide"), ("query", "gutters")):
        only = json.dumps([{"on": on, "operator": "contains", "value": value}])
        assert "these filters" in get(owner, site, "performance/brand/google", filters=only)["why"]


@pytest.mark.django_db(transaction=True)
def test_figures_outside_the_site_are_not_blamed_for_quiet_days(owner, fake):  # noqa: F811
    connect(owner, fake)
    # Google listed nothing on the day between.
    fake.add(WWW, {D1: ROWS, D3: ROWS})
    fake.brands = {"northwind gutters": "BRANDED"}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 3)
    refuse(Kind.BRAND_PAGE)
    only = json.dumps([{"on": "query", "operator": "contains", "value": "gutters"}])
    asked = {"range": f"{D2}_{D2}", "compare": "none", "filters": only}
    assert "aren't in for these dates" in get(owner, site, "performance/brand/google", **asked)["why"]
    SearchPart.objects.filter(kind=Kind.BRAND_QUERY, day=D3).delete()
    asked["range"] = f"{D1}_{D3}"
    assert "every one of these dates" in get(owner, site, "performance/brand/google", **asked)["why"]
