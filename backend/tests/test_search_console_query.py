"""Asking the public API about a site's Search Console figures: docs/decisions/0094. Every
address, query and number here is made up, and Google is the stand-in of `test_search_console`."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from importlib import import_module
from uuid import uuid4

import pytest
from django.apps import apps
from django.db import connection
from django.utils import timezone

from accounts.models import Membership, Workspace
from googledata import figures, kinds, query, sitepages
from googledata.models import (
    BrandDay,
    HourTotal,
    Property,
    PropertyTotal,
    SearchDay,
    SearchGap,
    SearchPart,
    Source,
)
from publicapi.models import ApiToken
from sites.addresses import page_key
from sites.models import Page, PageUrl, SiteScope

from .helpers import send
from .test_google_connection import connect
from .test_publicapi import make_workspace
from .test_search_console import (  # noqa: F401 - `fake` is a fixture
    AU,
    D1,
    D2,
    D3,
    DOMAIN,
    WWW,
    error,
    fake,
    fetch,
    site_for,
    use,
)
from .test_search_console_history import next_look
from .test_search_console_provisional import fetch as fetch_newest

pytestmark = pytest.mark.django_db(transaction=True)

GUIDE, SHOP = f"{WWW}guide", f"{WWW}shop"
FIRST = [
    (GUIDE, "gutter guard", "aus", 6, 60, 4.0, "MOBILE", ("VIDEO", "REVIEW_SNIPPET")),
    (GUIDE, "leaf blower", "nzl", 2, 20, 10.0, "DESKTOP", ("VIDEO",)),
    # One Google won't name.
    (SHOP, None, "aus", 4, 100, 2.0, "MOBILE", ()),
]
SECOND = [
    (GUIDE, "gutter guard", "aus", 1, 40, 8.0, "MOBILE", ()),
    (SHOP, "gutter guard", "aus", 9, 90, 1.0, "MOBILE", ()),
]


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST, D2: SECOND})
    site = site_for(owner)
    use(owner, site, WWW)
    # More than the 28 days asked about when none are named.
    fetch(owner, site, months=2)
    return site


@pytest.fixture
def ask(client, owner):
    """Ask as an agent does: with a token and no session."""
    workspace = Workspace.objects.get()
    maker = Membership.objects.get(organisation=workspace.organisation).user
    _token, secret = ApiToken.issue(workspace, "agent", maker)
    head = {"Authorization": f"Bearer {secret}"}

    def run(site: str, status: int = 200, **asked):
        at = f"/api/v1/sites/{site}/search-console/query"
        got = client.post(at, asked, content_type="application/json", headers=head)
        assert got.status_code == status, got.content
        return got.json()

    run.head = head
    return run


def rows(answer: dict, *names: str) -> list[tuple]:
    return [tuple(row[n] for n in names) for row in answer["rows"]]


def test_the_total_is_the_same_as_the_apps_and_whole(ask, site):
    said = ask(site)
    assert (said["start"], said["end"]) == (str(D2 - timedelta(days=27)), str(D2))
    assert (said["matched"]["clicks"], said["matched"]["impressions"]) == (22, 310)
    assert (said["counted"], said["partial"], said["final"], said["whole"]) == ("property", False, True, None)
    assert (said["rows"], said["days"]["held"], said["days"]["missing"]) == ([], 2, [])
    # Weighted by impressions, as Google does it.
    weighted = 60 * 4 + 20 * 10 + 100 * 2 + 40 * 8 + 90 * 1
    assert said["matched"]["position"] == round(weighted / 310, 2)
    assert said["matched"]["ctr"] == round(22 / 310, 4)


def test_a_split_says_it_is_short_of_the_total_and_gives_that_too(ask, site):
    said = ask(site, dimensions=["query"])
    assert rows(said, "query", "clicks", "impressions") == [("gutter guard", 16, 190), ("leaf blower", 2, 20)]
    assert said["partial"] and (said["matched"]["clicks"], said["whole"]["clicks"]) == (18, 22)
    assert any("rare searches" in note for note in said["notes"])
    # Only what was asked for is named.
    assert set(said["rows"][0]) == {"query", "clicks", "impressions", "ctr", "position", "previous", "change"}


def test_every_dimension_can_be_asked_for_together(ask, site):
    said = ask(site, dimensions=["day", "page", "query", "country", "device"])
    assert (str(D1), GUIDE, "leaf blower", "nzl", "desktop", 2) in rows(
        said, "day", "page", "query", "country", "device", "clicks"
    )
    assert said["total_rows"] == 4
    assert rows(ask(site, dimensions=["month"]), "clicks")
    week = ask(site, dimensions=["week"])
    assert sum(r["clicks"] for r in week["rows"]) == 22
    assert all(r["week"] <= str(D2) for r in week["rows"])


def test_pages_are_whole_and_a_page_by_country_is_not(ask, site):
    pages = ask(site, dimensions=["page"])
    assert rows(pages, "page", "clicks") == [(SHOP, 13), (GUIDE, 9)] and not pages["partial"]
    # The total is counted as the rows are, or the two couldn't be compared.
    assert (pages["counted"], pages["whole"]["counted"]) == ("page", "page")
    assert ask(site, dimensions=["query"])["whole"]["counted"] == "property"
    split = ask(site, dimensions=["page", "country"], filters=[{"dimension": "country", "values": ["AUS"]}])
    assert rows(split, "page", "clicks") == [(SHOP, 9), (GUIDE, 7)] and split["partial"]


@pytest.mark.parametrize(
    ("operator", "values", "found"),
    [
        ("equals", ["leaf blower"], {"leaf blower"}),
        ("equals", ["leaf blower", "gutter guard"], {"leaf blower", "gutter guard"}),
        ("not_equals", ["leaf blower"], {"gutter guard"}),
        ("contains", ["GUARD"], {"gutter guard"}),
        ("not_contains", ["guard", "leaf"], set()),
        ("starts_with", ["leaf"], {"leaf blower"}),
        ("not_starts_with", ["leaf"], {"gutter guard"}),
        ("matches", ["^(leaf|lawn) "], {"leaf blower"}),
        ("not_matches", ["blower$"], {"gutter guard"}),
        # Taken as they are, never as a pattern.
        ("contains", ["%"], set()),
    ],
)
def test_filters(ask, site, operator, values, found):
    filters = [{"dimension": "query", "operator": operator, "values": values}]
    said = ask(site, dimensions=["query"], filters=filters)
    assert {r["query"] for r in said["rows"]} == found


def test_a_filter_alone_adds_up_what_it_lets_through(ask, site):
    said = ask(site, filters=[{"dimension": "page", "values": [GUIDE]}])
    assert (said["matched"]["clicks"], said["whole"]["clicks"]) == (9, 22)
    both = [{"dimension": "page", "values": [GUIDE]}, {"dimension": "query", "values": ["gutter guard"]}]
    assert ask(site, filters=both)["matched"]["clicks"] == 7


def test_two_periods_are_compared_and_sorted_by_what_changed(ask, site):
    asked = {"start": str(D2), "end": str(D2), "compare": "previous", "dimensions": ["page"]}
    said = ask(site, **asked, sort="clicks_change", descending=False)
    assert said["compared_with"] == {"start": str(D1), "end": str(D1)}
    assert [(r["page"], r["previous"]["clicks"], r["change"]["clicks"]) for r in said["rows"]] == [
        (GUIDE, 8, -7),
        (SHOP, 4, 5),
    ]
    assert said["rows"][0]["change"]["position"] == round(8 - (60 * 4 + 20 * 10) / 80, 2)
    lost = ask(site, **asked, limits=[{"metric": "clicks_change", "at_most": -1}])
    assert rows(lost, "page") == [(GUIDE,)]
    # One that is gone is still there to see, with nothing in the later period.
    gone = ask(site, **{**asked, "dimensions": ["query"]}, sort="clicks_change", descending=False)
    assert ("leaf blower", 0, None) in rows(gone, "query", "clicks", "position")
    own = ask(
        site,
        start=str(D2),
        end=str(D2),
        compare={"start": str(D1), "end": str(D1)},
        dimensions=["page"],
        sort="clicks_change",
        descending=False,
    )
    assert own["rows"] == said["rows"]


def test_rows_are_limited_by_their_figures_and_given_a_page_at_a_time(ask, site):
    said = ask(site, dimensions=["query"], limits=[{"metric": "position", "at_least": 9}])
    assert rows(said, "query") == [("leaf blower",)] and said["total_rows"] == 1
    asked = {"dimensions": ["day", "page", "query"], "sort": "clicks"}
    every = ask(site, **asked)["rows"]
    paged = [ask(site, **asked, limit=1, offset=n) for n in range(len(every) + 1)]
    assert [r for page in paged for r in page["rows"]] == every
    # What matched is all of it, whichever page is asked for.
    assert {(p["matched"]["clicks"], p["total_rows"]) for p in paged} == {(18, len(every))}


def test_appearances_are_never_added_up(ask, site):
    said = ask(site, dimensions=["appearance"])
    assert rows(said, "appearance", "impressions") == [("VIDEO", 80), ("REVIEW_SNIPPET", 60)]
    assert said["matched"] is None
    one = [{"dimension": "appearance", "values": ["VIDEO"]}]
    assert rows(ask(site, dimensions=["query"], filters=one), "query", "clicks") == [
        ("gutter guard", 6),
        ("leaf blower", 2),
    ]
    two = [{"dimension": "appearance", "values": ["VIDEO", "REVIEW_SNIPPET"]}]
    assert "can't be added up" in ask(site, 400, filters=two)["detail"]


def test_hours(ask, site):
    said = ask(site, dimensions=["hour"])
    assert sum(r["clicks"] for r in said["rows"]) == 22 and not said["partial"]
    assert [r["hour"] for r in said["rows"]] == sorted(r["hour"] for r in said["rows"])
    assert said["rows"][0]["hour"].startswith(str(D1))
    assert ask(site, dimensions=["hour", "page"])["partial"]
    assert "no split" in ask(site, 400, dimensions=["hour", "query"])["detail"]


def test_brand(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST, D2: SECOND})
    fake.brands = {"leaf blower": "BRANDED"}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    said = ask(site, dimensions=["brand"])
    assert dict(rows(said, "brand", "clicks")) == {"branded": 2, "non_branded": 20}
    only = [{"dimension": "brand", "values": ["branded"]}]
    assert rows(ask(site, dimensions=["query"], filters=only), "query") == [("leaf blower",)]


def test_a_domain_is_only_the_sites_total_when_named(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {D1: [*FIRST, ("https://blog.example.com/", "blog", "aus", 50, 500, 1.0)]})
    site = site_for(owner)
    use(owner, site, DOMAIN)
    fetch(owner, site)
    said = ask(site)
    assert (said["counted"], said["matched"]["clicks"]) == ("page", 12)
    whole = str(Property.objects.get().id)
    said = ask(site, property_id=whole, dimensions=["query"])
    assert (said["counted"], said["whole"]["clicks"], said["rows"][0]["query"]) == ("property", 62, "blog")
    assert "no pages" in ask(site, 400, property_id=whole, dimensions=["page"])["detail"]
    assert "doesn't use" in ask(site, 400, property_id=str(uuid4()))["detail"]


def test_missing_days_and_days_not_yet_final_are_said(ask, site):
    SearchPart.objects.filter(kind="query-split", day=D1).delete()
    said = ask(site, dimensions=["page", "query", "country", "device"])
    assert (said["days"]["missing"], said["days"]["held"]) == ([str(D1)], 1)
    assert any("missing on 1 day" in note for note in said["notes"])
    late = ask(site, end=str(D3 + timedelta(days=5)))
    assert any(f"newest final day is {D2}" in note for note in late["notes"])
    assert late["days"]["last_final"] == str(D2)


def test_a_day_cut_short_is_said(ask, site):
    SearchDay.objects.filter(day=D2).update(capped=True)
    assert ask(site, dimensions=["page"])["days"]["cut_short"] == [str(D2)]


def test_the_newest_days_are_only_given_when_asked_for(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST, D2: SECOND})
    fake.final_until = D1
    site = site_for(owner)
    use(owner, site, WWW)
    fetch_newest(owner, site)
    assert ask(site)["matched"]["clicks"] == 12
    said = ask(site, newest=True, dimensions=["day"])
    assert (said["final"], said["partial"], rows(said, "day", "clicks")) == (False, True, [(str(D2), 10)])
    assert any("hasn't finished counting" in note for note in said["notes"])
    pages = ask(site, newest=True, dimensions=["page"])
    assert dict(rows(pages, "page", "clicks")) == {GUIDE: 1, SHOP: 9} and pages["counted"] == "page"
    assert "only kept by day and by page" in ask(site, 400, newest=True, dimensions=["query"])["detail"]


@pytest.mark.parametrize(
    ("asked", "why"),
    [
        ({"dimensions": ["day", "month"]}, "one of day"),
        ({"dimensions": ["page", "page"]}, "once"),
        ({"dimensions": ["page"], "sort": "query"}, "neither"),
        ({"dimensions": ["page"], "sort": "clicks_change"}, "Compare"),
        ({"dimensions": ["day"], "compare": "previous"}, "Leave out"),
        ({"start": "2026-02-02", "end": "2026-02-01"}, "after the last"),
        ({"source": "image"}, "no figures"),
        (
            {"filters": [{"dimension": "query", "operator": "matches", "values": ["("]}]},
            "regular expression",
        ),
    ],
)
def test_a_question_that_cant_be_answered_says_why(ask, site, asked, why):
    assert why in ask(site, 400, **asked)["detail"]


@pytest.mark.parametrize(
    "asked",
    [
        {"dimensions": ["planet"]},
        {"limit": 5001},
        {"filters": [{"dimension": "page", "values": []}]},
        {"start": "soon"},
    ],
)
def test_a_question_that_makes_no_sense_is_refused(ask, site, asked):
    ask(site, 422, **asked)


def test_one_that_takes_too_long_is_stopped(ask, site, monkeypatch):
    monkeypatch.setattr(query, "SECONDS", 0.3)
    monkeypatch.setattr(query, "of_site", lambda *a: slow())

    def slow():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_sleep(1)")

    assert "took too long" in ask(site, 400)["detail"]


def test_what_there_is_to_ask_for(ask, client, site):
    said = client.get(f"/api/v1/sites/{site}/search-console", headers=ask.head).json()
    [prop] = said["properties"]
    assert (prop["site_url"], prop["status"], prop["counts_as_site"]) == (WWW, "done", True)
    [web] = said["sources"]
    assert (web["source"], web["days"], web["first"], web["last"]) == ("web", 2, str(D1), str(D2))
    assert {"dimensions": [], "by_page": False, "days": 2, "first": str(D1), "last": str(D2)} in web["splits"]
    assert ["country", "device", "page", "query"] in [s["dimensions"] for s in web["splits"]]


def test_only_the_workspaces_own_sites_and_only_who_may(ask, client, owner, site):
    other, user = make_workspace("other@example.com")
    _token, secret = ApiToken.issue(other, "theirs", user)
    head = {"Authorization": f"Bearer {secret}"}
    assert client.get("/api/v1/sites", headers=head).json() == []
    for at in ("", "/query"):
        call = client.post if at else client.get
        full = f"/api/v1/sites/{site}/search-console{at}"
        assert call(full, {}, content_type="application/json", headers=head).status_code == 404
        assert call(full, {}, content_type="application/json").status_code == 401
    [mine] = client.get("/api/v1/sites", headers=ask.head).json()
    assert (mine["id"], mine["search_console"]) == (site, True)
    # Only while whoever made it is an owner or an admin, as in the app.
    ours = Workspace.objects.exclude(id=other.id).get()
    Membership.objects.filter(organisation=ours.organisation).update(role="member")
    assert client.get("/api/v1/sites", headers=ask.head).status_code == 401
    ask(site, 401)


def test_a_site_with_no_property_says_so(ask, owner):
    site = site_for(owner)
    assert "no Search Console property" in ask(site, 400)["detail"]
    assert send(owner, "get", f"/api/sites/{site}/search-console/figures").status_code == 200


def test_au_and_its_domain_are_never_added_together(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    row = (f"{AU}guide", "gutter guard", "aus", 3, 30, 2.0)
    for url in (DOMAIN, AU):
        fake.add(url, {D1: [row]})
    site = site_for(owner, AU)
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    for by in ([], ["page"], ["query"], ["page", "query", "country", "device"], ["day", "country"]):
        assert ask(site, dimensions=by)["matched"]["clicks"] == 3, by


def noon(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 20, tzinfo=UTC)


def pair(owner, fake, www: list, shop: list) -> str:  # noqa: F811
    """A site of two hosts, each its own property, with figures on those days."""
    connect(owner, fake)
    other = "https://shop.example.com/"
    fake.add(WWW, {d: [(f"{WWW}a", "q", "aus", 5, 50, 2.0)] for d in www})
    fake.add(other, {d: [(f"{other}b", "q", "aus", 7, 70, 2.0)] for d in shop})
    site = site_for(owner)
    own = {"workspace": Workspace.objects.get(), "site_id": site, "kind": "include"}
    SiteScope.objects.create(**own, host="shop.example.com", path="/")
    use(owner, site, WWW, other)
    fetch(owner, site, months=2)
    return site


@pytest.mark.parametrize("stopped", [True, False])
def test_a_property_without_a_period_is_never_passed_off_as_a_change(ask, owner, fake, stopped):  # noqa: F811
    site = pair(owner, fake, [D1, D2], [D1 if stopped else D2])
    shop = Property.objects.filter(site_url="https://shop.example.com/")
    # It was last imported before D2, or first asked for from D2 on.
    shop.update(**({"imported_at": noon(D2)} if stopped else {"since": D2, "looked_since": D2}))
    said = ask(site, start=str(D2), end=str(D2), compare="previous", dimensions=["page"])
    gone = D2 if stopped else D1
    assert said["partial"] and said["whole"]["partial"] and said["days"]["missing"] == [str(gone)]
    [note] = [n for n in said["notes"] if "shop.example.com" in n]
    assert "has no figures for 1 day" in note and f"of {gone} to {gone}" in note
    # Not said where both have the day.
    both = D1 if stopped else D2
    fine = ask(site, start=str(both), end=str(both), dimensions=["page"])
    assert not fine["partial"] and not any("shop.example.com" in n for n in fine["notes"])


def test_a_pages_searches_lack_only_the_days_its_own_property_does(owner, fake):  # noqa: F811
    site = pair(owner, fake, [D1, D2], [D2])
    Property.objects.filter(site_url="https://shop.example.com/").update(since=D2, looked_since=D2)
    workspace = Workspace.objects.get()
    for address, lacks in (("https://shop.example.com/b", {D1}), (f"{WWW}a", set())):
        seen = {"first_seen": timezone.now(), "last_seen": timezone.now()}
        page = Page.objects.create(workspace=workspace, address=address, **seen)
        key, host, path = page_key(address)
        PageUrl.objects.create(workspace=workspace, page=page, key=key, host=host, path=path)
        assert sitepages.queries_lack(workspace, site, page.id, [(D1, D2)], Source.WEB) == lacks


def test_a_day_a_broader_property_has_is_not_missing(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D2: SECOND})
    fake.add(DOMAIN, {D1: FIRST, D2: SECOND})
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site, months=2)
    said = ask(site, dimensions=["page"])
    assert (said["partial"], said["days"]["missing"], said["matched"]["clicks"]) == (False, [], 22)
    # Hours of the day only the domain has are gone by now, and then both are counted one way.
    SearchPart.objects.filter(kind__in=("hour", "hour-page"), day=D1).delete()
    HourTotal.objects.filter(day=D1).delete()
    said = ask(site, dimensions=["hour"])
    assert (said["counted"], said["whole"]["counted"]) == ("property", "property")
    assert said["partial"] and said["whole"]["partial"] and said["days"]["missing"] == [str(D1)]


def test_hours_missing_for_a_day_make_them_partial(ask, site):
    SearchPart.objects.filter(kind__in=("hour", "hour-page"), day=D1).delete()
    HourTotal.objects.filter(day=D1).delete()
    said = ask(site, dimensions=["hour"])
    assert said["partial"] and said["days"]["missing"] == [str(D1)] and not said["whole"]["partial"]


@pytest.mark.parametrize("short", [{"by_page": False}, {"short": 1}])
def test_a_total_that_lacks_pages_is_said_to(ask, owner, fake, short):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {D1: FIRST, D2: SECOND})
    site = site_for(owner)
    use(owner, site, DOMAIN)
    fetch(owner, site)
    SearchDay.objects.filter(day=D1).update(**short)
    pages, split = ask(site, dimensions=["page"]), ask(site, dimensions=["page", "query"])
    for said in (pages, split):
        assert said["whole"]["partial"] and said["days"]["cut_short"] == [str(D1)]
        assert any("total can be short too" in note for note in said["notes"])
    # Rare searches are only left out of a split.
    assert [any("rare searches" in n for n in said["notes"]) for said in (pages, split)] == [False, True]


def test_branded_searches_google_doesnt_tell_apart_are_unknown_not_none(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST, D2: SECOND})
    fake.brands = {"gutter guard": "BRANDED"}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    only = [{"dimension": "brand", "values": ["branded"]}]
    BrandDay.objects.filter(day=D1).delete()
    for said in (ask(site, filters=only), ask(site, dimensions=["day"], filters=only)):
        assert said["partial"] and said["days"]["missing"] == [str(D1)]
        assert any("unknown there, not 0" in note for note in said["notes"])


@pytest.mark.parametrize(
    "body",
    [
        '{"start": "0001-01-01", "end": "2026-12-01", "compare": "previous"}',
        '{"end": "0001-01-05"}',
        '{"end": "9999-12-31"}',
        '{"dimensions": ["page"], "offset": 9223372036854775808}',
        '{"dimensions": ["page"], "limits": [{"metric": "clicks", "at_least": 1e400}]}',
        '{"dimensions": ["page"], "limits": [{"metric": "clicks", "at_least": NaN}]}',
    ],
)
def test_numbers_and_days_out_of_reach_are_refused(ask, client, site, body):
    at = f"/api/v1/sites/{site}/search-console/query"
    assert client.post(at, body, content_type="application/json", headers=ask.head).status_code in (400, 422)


def test_odd_text_and_numbers_are_taken_for_what_they_are(ask, site):
    def by_country(value: str) -> int:
        filters = [{"dimension": "country", "operator": "matches", "values": [value]}]
        return ask(site, dimensions=["country"], filters=filters)["total_rows"]

    assert (by_country(r"^\D+$"), by_country(r"^\d+$")) == (2, 0)
    for value, status in (("\x00", 400), ("\ud800", 200)):
        ask(site, status, filters=[{"dimension": "query", "operator": "contains", "values": [value]}])
    same = {"start": str(D2), "end": str(D2), "compare": {"start": str(D2), "end": str(D2)}}
    lost = [{"metric": "clicks_change", "at_most": -0.5}]
    assert ask(site, **same, dimensions=["page"], limits=lost)["rows"] == []
    ask(site, dimensions=["page"], limits=[{"metric": "clicks", "at_least": 1e30}])
    assert rows(ask(site, dimensions=["page"], descending=False), "clicks") == [(9,), (13,)]
    assert rows(ask(site, dimensions=["day"], descending=True), "day") == [(str(D2),), (str(D1),)]


def test_part_of_a_month_is_said_to_be(ask, site):
    month = D2.replace(day=1)
    ends = (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    whole = ask(site, start=str(month), end=str(ends), dimensions=["month"])
    part = ask(site, start=str(month), end=str(ends - timedelta(days=1)), dimensions=["month"])
    said = [any("only part of one" in n for n in a["notes"]) for a in (whole, part)]
    assert said == [False, True]


def test_the_time_is_for_the_whole_answer(ask, site, monkeypatch):
    """Not for each of the many statements it takes."""
    monkeypatch.setattr(query, "SECONDS", 0.5)
    grouped = query._grouped

    def slow(*a):
        for _ in range(4):
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_sleep(0.2)")
        return grouped(*a)

    monkeypatch.setattr(query, "_grouped", slow)
    assert "took too long" in ask(site, 400)["detail"]


def quiet(said: dict) -> bool:
    """Whether nothing is said to be missing."""
    alarms = ("no figures", "too low", "short too", "less than Google")
    whole = said["whole"] is None or not said["whole"]["partial"]
    return whole and not said["days"]["missing"] and not any(a in n for a in alarms for n in said["notes"])


@pytest.mark.parametrize("days", [[], [D1]])
def test_a_property_with_nothing_to_show_is_only_quiet(ask, owner, fake, days):  # noqa: F811
    site = pair(owner, fake, [D1, D2], days)
    shop = Property.objects.filter(site_url="https://shop.example.com/")
    shop.update(imported_at=noon(D2 + timedelta(days=figures.SETTLED)))
    assert quiet(ask(site, dimensions=["page"])) and quiet(ask(site))
    # Imported when Google may not have been done with the day: said, and not taken for a loss.
    shop.update(imported_at=noon(D2 + timedelta(days=2)))
    said = ask(site, dimensions=["page"])
    assert not said["partial"] and not said["days"]["missing"]
    assert any("it had none, or because they aren't in yet" in n for n in said["notes"])
    # Google wouldn't say which days it has.
    shop.update(imported_at=noon(D2 + timedelta(days=figures.SETTLED)))
    own = {"workspace": Workspace.objects.get(), "property": shop.get()}
    SearchGap.objects.create(**own, source="web", kind="", why="refused")
    assert ask(site, dimensions=["page"])["partial"]


def test_days_another_property_has_in_full_are_no_loss(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    row = (GUIDE, "q", "aus", 5, 50, 2.0)
    fake.add(WWW, {D1: [row], D2: [row]})
    fake.add(DOMAIN, {D2: [row]})
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site, months=2)
    Property.objects.filter(site_url=DOMAIN).update(since=D2, looked_since=D2)
    assert quiet(ask(site, dimensions=["page"]))


def test_days_of_another_part_of_the_domain_are_not_the_sites(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    row, blog = (GUIDE, "q", "aus", 5, 50, 2.0), ("https://blog.example.com/", "b", "aus", 9, 90, 1.0)
    fake.add(WWW, {D2: [row]})
    fake.add(DOMAIN, {D1: [blog], D2: [row, blog]})
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site)
    said = ask(site, dimensions=["hour"], start=str(D1), end=str(D2))
    assert quiet(said) and not said["partial"]


def test_a_quiet_day_is_compared_as_it_is(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST, D3: SECOND})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    said = ask(site, start=str(D3), end=str(D3), compare="previous")
    assert said["matched"]["previous"]["clicks"] == 0 and not any("only that" in n for n in said["notes"])


def test_a_total_without_one_of_its_days_is_said_to_be_short(ask, site):
    PropertyTotal.objects.filter(day=D1).delete()
    SearchPart.objects.filter(kind="total", day=D1).delete()
    own = str(Property.objects.get().id)
    assert ask(site, property_id=own, dimensions=["query"])["whole"]["partial"]
    assert ask(site, property_id=own)["partial"]


def test_days_come_in_order_when_sorted_by(ask, site):
    assert rows(ask(site, dimensions=["day"], sort="day"), "day") == [(str(D1),), (str(D2),)]


def test_branded_pages_can_all_be_rare(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST, D2: SECOND})
    fake.brands = {"gutter guard": "BRANDED"}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    kinds.TABLES["brand-page"][0].objects.filter(day=D1).delete()
    assert not ask(site, dimensions=["brand", "page"])["days"]["missing"]


def test_an_old_http_property_never_hides_a_domain_that_stopped(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    http = "http://www.example.com/"
    old = (f"{http}old", "q", "aus", 1, 10, 2.0)
    fake.add(http, {D1: [old], D2: [old]})
    fake.add(DOMAIN, {D1: [old, (GUIDE, "q", "aus", 5, 50, 2.0)]})
    site = site_for(owner)
    use(owner, site, http, DOMAIN)
    fetch(owner, site)
    Property.objects.filter(site_url=DOMAIN).update(imported_at=noon(D2))
    for by in ([], ["page"]):
        said = ask(site, start=str(D2), end=str(D2), compare="previous", dimensions=by)
        assert said["partial"] and said["days"]["missing"] == [str(D2)], by
    # By the http property's own figures, too.
    alone = ask(site, start=str(D2), end=str(D2))
    assert alone["partial"] and any(DOMAIN in n for n in alone["notes"])


def test_days_only_asked_for_are_not_looked_at_yet(ask, owner, fake):  # noqa: F811
    site = pair(owner, fake, [D1, D2], [D2])
    shop = Property.objects.filter(site_url="https://shop.example.com/")
    assert shop.get().looked_since == shop.get().since
    # Someone asked to go further back, that failed, and an automatic import is on.
    shop.update(looked_since=D2, status="importing", by_itself=True)
    assert ask(site, dimensions=["page"])["days"]["missing"] == [str(D1)]


def test_upgrading_never_turns_quiet_days_into_missing_ones(ask, owner, fake):  # noqa: F811
    site = pair(owner, fake, [D1, D2], [])
    shop = Property.objects.filter(site_url="https://shop.example.com/")
    # As 1.7.0 left it. The import under way when it was upgraded never finished.
    shop.update(looked_since=None, imported_at=noon(D2 + timedelta(days=figures.SETTLED)))
    Property.objects.filter(site_url=WWW).update(looked_since=None, status="importing")
    import_module("googledata.migrations.0009_looked_since").fill(apps, None)
    assert Property.objects.get(site_url=WWW).looked_since is None
    shop.update(status="importing")
    assert quiet(ask(site, start=str(D1), dimensions=["page"]))


# --- docs/decisions/0117 ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("asked", "field"),
    [
        ({"filter": [{"dimension": "query", "values": ["a"]}]}, "filter"),
        ({"filters": [{"dimension": "query", "op": "contains", "values": ["a"]}]}, "op"),
        ({"dimensions": ["page"], "limits": [{"metric": "clicks", "min": 5}]}, "min"),
        ({"compare": {"start": str(D1), "end": str(D1), "until": str(D2)}}, "until"),
    ],
)
def test_a_misspelled_field_is_refused_by_name(ask, site, asked, field):
    said = ask(site, 422, **asked)["detail"]
    assert [e["msg"] for e in said if e["loc"][-1] == field] == ["Extra inputs are not permitted"]


def test_days_from_before_the_first_import_are_unknown_not_none(ask, site):
    since = Property.objects.get().looked_since
    own = str(Property.objects.get().id)
    before = {"start": str(since - timedelta(days=9)), "end": str(since - timedelta(days=1))}
    across = {"start": before["start"], "end": str(D2)}
    for asked in (before, across, {**across, "property_id": own}):
        said = ask(site, **asked)
        assert said["partial"], asked
        assert any(f"9 days between {before['start']} and {before['end']}" in n for n in said["notes"])
    split = ask(site, **across, dimensions=["page"])
    assert split["partial"] and split["whole"]["partial"] and split["whole"]["clicks"] == 22
    # They are only in the period compared with.
    days = {"start": str(D1), "end": str(D2)}
    assert not ask(site, **days)["partial"]
    then = {"start": before["start"], "end": str(since - timedelta(days=8))}
    said = ask(site, **days, compare=then, dimensions=["page"])
    assert said["partial"] and said["whole"]["partial"]


def test_quiet_days_and_days_google_hasnt_finished_are_not_partial(ask, site):
    since = Property.objects.get().looked_since
    said = ask(site, start=str(since), end=str(D3 + timedelta(days=9)), dimensions=["page"])
    assert quiet(said) and not said["partial"]


def test_days_since_an_import_that_stopped_are_unknown(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    old = D1 - timedelta(days=30)
    fake.add(WWW, {old: FIRST})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, months=3)
    asked = {"start": str(old), "end": str(old + timedelta(days=20))}
    assert not ask(site, **asked)["partial"]
    Property.objects.update(imported_at=noon(old + timedelta(days=3)))
    said = ask(site, **asked)
    assert said["partial"] and any("18 days between" in n for n in said["notes"])


def test_a_gap_two_imports_left_between_them_is_unknown(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    old = D1 - timedelta(days=80)
    fake.add(WWW, {old: FIRST, D1: SECOND})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, months=4)
    # One import listed both, so the days between were quiet.
    assert not ask(site, start=str(old), end=str(D1))["partial"]
    # Two did, and the later one is only known to have gone back a month.
    Property.objects.update(unbroken_since=None)
    first = noon(old + timedelta(days=3))
    SearchPart.objects.filter(kind="total", day=old).update(imported=first)
    said = ask(site, start=str(old), end=str(D1), dimensions=["page"])
    assert said["partial"] and said["whole"]["partial"]
    last = figures.first_day(figures.google_today(), 1)
    assert any(
        f"between {old + timedelta(days=1)} and {last - timedelta(days=1)}" in n for n in said["notes"]
    )
    # Unless others looked in the meantime, for whichever kind of search.
    own = {"workspace": Workspace.objects.get(), "property": Property.objects.get(), "kind": "total"}
    for n in range(6, 80, 20):
        at = old + timedelta(days=n)
        SearchPart.objects.create(**own, source="image", day=at, imported=noon(at), capped=False)
    assert not ask(site, start=str(old), end=str(D1))["partial"]


def test_a_gap_is_unknown_for_a_source_with_figures_on_one_side_of_it_only(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    old = D1 - timedelta(days=80)
    fake.add(WWW, {old: FIRST, D1: SECOND})
    fake.more[(WWW, "image", False)] = {D1: SECOND}
    fake.more[(WWW, "video", False)] = {old: FIRST}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, months=4)
    # The import under test is one an earlier version made: all it left is when each day came in.
    Property.objects.update(unbroken_since=None)
    gap = {"start": str(old + timedelta(days=10)), "end": str(old + timedelta(days=20))}
    sources = ("web", "image", "video")
    assert not any(ask(site, source=source, **gap)["partial"] for source in sources)
    SearchPart.objects.filter(kind="total", day=old).update(imported=noon(old + timedelta(days=3)))
    for source in sources:
        said = ask(site, source=source, **gap)
        assert said["partial"] and any("11 days between" in n for n in said["notes"]), source
    # The later one can have found nothing new at all.
    SearchPart.objects.filter(day=D1).delete()
    SearchDay.objects.filter(day=D1).delete()
    assert ask(site, **gap)["partial"]
    # Nor is it known of days held from before totals were kept.
    SearchPart.objects.all().delete()
    SearchDay.objects.filter(day=old).update(imported=noon(old + timedelta(days=3)))
    assert ask(site, **gap)["partial"]


def test_imports_that_meet_have_looked_at_every_day_between(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    old = D1 - timedelta(days=80)
    fake.add(WWW, {old: FIRST, D1: SECOND})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, months=4)
    since = Property.objects.get().unbroken_since
    assert since == Property.objects.get().looked_since
    quiet_days = {"start": str(old + timedelta(days=10)), "end": str(old + timedelta(days=20))}
    # As if each day had come in on its own, so that only the imports themselves can say.
    SearchPart.objects.filter(kind="total", day=old).update(imported=noon(old + timedelta(days=3)))
    # A shorter one continues from it, and so does one under way.
    fetch(owner, site)
    assert Property.objects.get().unbroken_since == since
    Property.objects.update(status="importing", by_itself=True)
    assert not ask(site, **quiet_days)["partial"]
    # After a long stop it doesn't.
    Property.objects.update(status="done", imported_at=noon(old + timedelta(days=3)))
    fetch(owner, site)
    assert Property.objects.get().unbroken_since > old + timedelta(days=20)
    assert ask(site, **quiet_days)["partial"]


def test_a_property_outside_the_sites_own_address_says_what_was_never_asked(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    other = "https://other.example.org/"
    fake.add(WWW, {D1: FIRST})
    fake.add(other, {D1: [(f"{other}a", "q", "aus", 1, 10, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW, other)
    fetch(owner, site)
    for found in Property.objects.all():
        asked = {"property_id": str(found.id), "start": str(D1 - timedelta(days=90)), "end": str(D1)}
        assert ask(site, **asked)["partial"], found.site_url


def test_a_broader_property_that_looked_stands_for_a_narrower_one(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D2: SECOND})
    fake.add(DOMAIN, {D2: SECOND})
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site)
    Property.objects.filter(site_url=WWW).update(looked_since=D2)
    asked = {"start": str(D1), "end": str(D2), "dimensions": ["page"]}
    assert not ask(site, **asked)["partial"]
    Property.objects.update(looked_since=D2)
    assert ask(site, **asked)["partial"]


def test_generative_ai_before_google_had_it_is_unknown(ask, owner, fake, monkeypatch):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST})
    fake.more[(WWW, "web", True)] = {D1: FIRST}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    asked = {"source": "web-ai", "start": str(D1 - timedelta(days=5)), "end": str(D1)}
    assert not ask(site, **asked)["partial"]
    spec = replace(kinds.SOURCES["web-ai"], since=D1)
    monkeypatch.setitem(kinds.SOURCES, "web-ai", spec)
    assert ask(site, **asked)["partial"]


def test_a_split_google_refuses_is_said_to_be_and_is_not_0(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST, D2: SECOND})
    fake.more[(WWW, "web", True)] = {D1: FIRST}
    fake.more[(WWW, "webMultimodal", False)] = {D1: FIRST}
    fake.on_query = lambda b: (
        error("invalidParameter", 400)
        if b["type"] == "webMultimodal" and "query" in b["dimensions"]
        else None
    )
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    own = str(Property.objects.get().id)
    for source in ("web-ai", "multimodal"):
        by_query = {"filters": [{"dimension": "query", "values": ["a"]}]}
        for asked in ({"dimensions": ["query"]}, {"dimensions": ["query", "page"]}, by_query):
            said = ask(site, 400, source=source, **asked)["detail"]
            assert "Google doesn't give" in said and "it refused when asked" in said
            assert "query" not in said.split("Its splits are:")[1]
        ask(site, 400, source=source, dimensions=["query"], property_id=own)
        assert ask(site, source=source, dimensions=["page"])["total_rows"] == 2
    # A split only had by page wasn't refused: a property has none of its own.
    said = ask(site, 400, property_id=own, dimensions=["appearance", "country"])["detail"]
    assert "There is no split" in said and "refused" not in said
    # Once Google has given any of it, a day without is missing.
    kept = {"workspace": Workspace.objects.get(), "property": Property.objects.get(), "imported": noon(D2)}
    SearchPart.objects.create(**kept, source="web-ai", kind="query", day=D2, capped=False)
    said = ask(site, source="web-ai", dimensions=["query"])
    assert said["partial"] and said["days"]["missing"] == [str(D1)]


def test_no_answer_doesnt_take_a_refusal_back(ask, owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: FIRST})
    fake.more[(WWW, "webMultimodal", False)] = {D1: FIRST}
    says = [error("invalidParameter", 400)]
    fake.on_query = lambda b: says[0] if b["type"] == "webMultimodal" and "query" in b["dimensions"] else None
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    asked = {"source": "multimodal", "dimensions": ["query"]}
    ask(site, 400, **asked)
    # Its rest is over, and Google has trouble with it.
    SearchGap.objects.update(until=timezone.now() - timedelta(days=1))
    says[0] = error("backendError", 503)
    fake.asked.clear()
    next_look()
    assert any(b["type"] == "webMultimodal" and "query" in b["dimensions"] for _s, b in fake.asked)
    ask(site, 400, **asked)
    # Once Google has given it, it is only the last answer that counts.
    gap = SearchGap.objects.get(kind="query")
    own = {"workspace": gap.workspace, "property": gap.property, "source": "multimodal", "kind": "query"}
    part = SearchPart.objects.create(**own, day=D2, imported=noon(D2), capped=False)
    SearchGap.objects.update(until=None)
    next_look()
    assert SearchGap.objects.get(kind="query").why == "no-answer"
    part.delete()
    # Another account may not be refused it.
    SearchGap.objects.update(until=None, grant="another")
    next_look()
    assert ask(site, **asked)["partial"]
