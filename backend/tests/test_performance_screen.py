"""The Search Console screen: docs/decisions/0113. Every address, query and number here is made up,
and Google is the stand-in of `test_search_console`."""

import json
from datetime import UTC, date, datetime, time, timedelta

import pytest
from django.db.models import Max
from django.utils import timezone

from accounts.models import Workspace
from googledata import figures, performance, sitepages
from googledata.models import PageDay, Property, PropertyTotal, SearchDay, SearchPart, Source
from googledata.performance import Asked, Listed
from googledata.properties import of_site
from sites.addresses import page_key
from sites.models import Page, PageUrl, SitePage, SiteScope

from .test_google_connection import connect
from .test_search_console import (  # noqa: F401 - `fake` is a fixture
    D2,
    WWW,
    error,
    fake,
    fetch,
    site_for,
    use,
)
from .test_search_console_provisional import fetch as fetch_newest
from .test_search_console_query import ask  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

GUIDE, SHOP = f"{WWW}guide", f"{WWW}shop"
DAY = timedelta(days=1)
BEFORE, FIRST = D2 - DAY * 28, D2 - DAY * 56
DAYS = {
    D2: [
        (GUIDE, "gutter guard", "aus", 6, 60, 3.2, "MOBILE", ()),
        (GUIDE, "leaf blower", "nzl", 2, 20, 10.0, "DESKTOP", ()),
        (SHOP, "gutter guard", "aus", 1, 50, 3.2, "MOBILE", ()),
        # One Google won't name.
        (SHOP, None, "aus", 4, 100, 2.0, "MOBILE", ()),
    ],
    BEFORE: [
        (GUIDE, "gutter guard", "aus", 1, 40, 8.0, "MOBILE", ()),
        (GUIDE, "leaf blower", "nzl", 5, 30, 25.0, "DESKTOP", ()),
    ],
    FIRST: [(GUIDE, "gutter guard", "aus", 1, 10, 8.0, "MOBILE", ())],
}


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, DAYS)
    fake.more[(WWW, "image", False)] = {BEFORE: [(GUIDE, "gutters", "aus", 0, 7, 9.0)]}
    fake.more[(WWW, "web", True)] = {D2: [(GUIDE, "gutter guard", "aus", 1, 30, 0.0)]}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 3)
    return site


def get(client, site: str, tail: str = "", status: int = 200, **asked) -> dict:
    said = client.get(f"/api/sites/{site}/performance{tail}", asked)
    assert said.status_code == status, said.content
    return said.json()


def names(said: dict) -> list[str]:
    return [row["name"] for row in said["rows"]]


def asked_never(site: str, source: str) -> set[date]:
    workspace = Workspace.objects.get()
    properties = of_site(workspace, site)
    days = figures.days_of(workspace, properties, Source(source))
    return figures.never_asked(workspace, site, properties, Source(source), days, [(FIRST, D2)])


def own_page(site: str, address: str) -> Page:
    """A page of the site at an address Google gives."""
    workspace = Workspace.objects.earliest("created")
    page = Page.objects.create(
        workspace=workspace,
        address=address,
        title="A guide to gutters",
        first_seen=timezone.now(),
        last_seen=timezone.now(),
    )
    key, host, path = page_key(address)
    PageUrl.objects.create(workspace=workspace, page=page, key=key, host=host, path=path)
    SitePage.objects.create(workspace=workspace, site_id=site, page=page)
    return page


def test_the_totals_are_what_the_api_gives_for_the_same_question(owner, site, ask):  # noqa: F811
    said = get(owner, site)
    chart, search = said["chart"], said["search"]
    assert (search["period"]["end"], search["before"]["end"]) == (str(D2), str(BEFORE))
    same = ask(site, start=search["period"]["start"], end=search["period"]["end"], compare="previous")
    assert chart["now"] == {m: same["matched"][m] for m in chart["now"]}
    assert chart["before"] == same["matched"]["previous"]
    assert (chart["now"]["clicks"], chart["now"]["impressions"], chart["before"]["clicks"]) == (13, 230, 6)
    # What is drawn is what is added up.
    assert sum(p["now"]["clicks"] for p in chart["points"]) == 13
    assert sum(p["before"]["impressions"] for p in chart["points"]) == 70
    assert len(chart["points"]) == 28
    # A day Google doesn't list had nothing on it.
    assert chart["points"][0]["now"]["clicks"] == 0
    assert (search["missing"], chart["absent"]) == (None, False)
    for by, dimension in performance.LISTS.items():
        rows = get(owner, site, "/table", by=by)["rows"]
        given = ask(
            site,
            start=search["period"]["start"],
            end=search["period"]["end"],
            compare="previous",
            dimensions=[dimension],
        )["rows"]
        assert [(r["name"], r["now"]["clicks"], r["before"]["clicks"]) for r in rows] == [
            (r[dimension], r["clicks"], r["previous"]["clicks"]) for r in given
        ]


def test_a_country_and_a_device_change_the_chart_and_the_table(owner, site, ask):  # noqa: F811
    said = get(owner, site, country="nzl", device="desktop")
    assert (said["chart"]["now"]["clicks"], said["chart"]["before"]["clicks"]) == (2, 5)
    # Every country is still there to choose.
    assert said["countries"] == [["aus", "AU"], ["nzl", "NZ"]]
    # The one chosen too, with nothing on these dates.
    assert ["fra", "FR"] in get(owner, site, country="fra")["countries"]
    assert names(get(owner, site, "/table", country="nzl")) == ["leaf blower"]
    assert names(get(owner, site, "/table", country="nzl", by="pages")) == [GUIDE]
    [row] = get(owner, site, "/table", device="desktop", by="countries")["rows"]
    assert (row["name"], row["short"]) == ("nzl", "NZ")


def test_only_the_kinds_of_search_the_site_has_are_offered(owner, site):
    said = get(owner, site)
    assert said["types"] == [
        {"id": "web", "part_of": None},
        {"id": "web-ai", "part_of": "web"},
        {"id": "image", "part_of": None},
    ]
    # Images had something, only not on these dates: it stays in the menu, and says so.
    image = get(owner, site, type="image", compare="none")
    assert (image["type"], image["chart"]["now"]["impressions"], image["chart"]["before"]) == (
        "image",
        0,
        None,
    )
    # One the site has none of is web instead.
    assert get(owner, site, type="video")["type"] == "web"


def test_generative_ai_has_no_queries_and_no_position(owner, site):
    said = get(owner, site, type="web-ai")
    assert said["lists"] == ["pages", "countries", "devices", "dates"]
    assert (said["position"], said["chart"]["now"]["position"]) == (False, None)
    assert (said["chart"]["now"]["clicks"], said["chart"]["now"]["impressions"]) == (1, 30)
    get(owner, site, "/table", 400, type="web-ai", by="queries")
    [row] = get(owner, site, "/table", type="web-ai", by="pages")["rows"]
    assert (row["name"], row["now"]["clicks"]) == (GUIDE, 1)


def test_growing_and_declining_go_by_clicks_gained_or_lost(owner, site):
    assert names(get(owner, site, "/table", show="growing")) == ["gutter guard"]
    said = get(owner, site, "/table", show="declining")
    assert (names(said), said["total"]) == (["leaf blower"], 1)
    # Nothing to have grown from.
    assert len(names(get(owner, site, "/table", show="growing", compare="none"))) == 2


def test_queries_are_counted_by_how_far_down_they_came(owner, site):
    said = get(owner, site, "/table")
    assert said["bands"] == {"3": 1, "10": 1, "20": 0, "more": 0}
    few = get(owner, site, "/table", band="3")
    # The counts don't move with the one chosen.
    assert (names(few), few["bands"]) == (["gutter guard"], said["bands"])
    assert get(owner, site, "/table", band="10", q="gutter")["bands"]["10"] == 0


def test_the_table_is_searched_filtered_and_sorted(owner, site):
    assert names(get(owner, site, "/table", q="BLOWER leaf")) == ["leaf blower"]
    ctr = '[{"on": "ctr", "operator": "at_least", "value": "10"}]'
    assert names(get(owner, site, "/table", filters=ctr)) == ["leaf blower"]
    without = '[{"on": "name", "operator": "not_contains", "value": "gutter"}]'
    assert names(get(owner, site, "/table", filters=without)) == ["leaf blower"]
    assert names(get(owner, site, "/table", sort="name", direction="asc")) == ["gutter guard", "leaf blower"]
    for wrong in ("nope", '[{"on": "ctr", "operator": "contains", "value": "1"}]', without):
        get(owner, site, "/table", 400, filters=wrong, by="countries")


def test_days_are_a_list_too(owner, site):
    said = get(owner, site, "/table", by="dates")
    assert (said["total"], said["rows"][0]["name"], said["rows"][0]["before"]["clicks"]) == (28, str(D2), 6)
    assert get(owner, site, "/table", by="dates", sort="clicks")["rows"][0]["name"] == str(D2)
    assert get(owner, site, "/table", by="dates", direction="asc")["rows"][-1]["name"] == str(D2)


def test_a_query_leads_to_the_page_that_got_the_most_from_it(owner, site):
    page = own_page(site, GUIDE)
    first, second = get(owner, site, "/table")["rows"]
    assert (first["name"], first["address"], first["page"]["id"]) == ("gutter guard", GUIDE, str(page.id))
    assert second["page"]["title"] == "A guide to gutters"
    guide, shop = get(owner, site, "/table", by="pages")["rows"]
    assert (guide["page"]["now"]["clicks"], guide["page"]["queries"]) == (8, None)
    # Google knows it and the site's list of pages doesn't.
    assert (shop["address"], shop["page"]) == (SHOP, None)
    one = get(owner, site, "/query", text="gutter guard")
    # Counted once for the property, however many of its pages were shown.
    assert (one["now"]["clicks"], one["before"]["clicks"]) == (7, 1)
    assert [(p["name"], p["now"]["clicks"]) for p in one["pages"]] == [(GUIDE, 6), (SHOP, 1)]
    get(owner, site, "/query", 400, text="gutter guard", type="web-ai")


def test_a_page_opens_with_the_figures_of_the_kind_shown(owner, site):
    page = own_page(site, GUIDE)
    said = owner.get(f"/api/sites/{site}/pages/{page.id}", {"type": "web-ai"}).json()
    assert (said["points"][-1]["now"]["clicks"], said["searches"]) == (1, [])


def test_a_day_that_never_came_in_is_a_gap_and_said(owner, site):
    gone = D2 - DAY * 3
    prop = Property.objects.get()
    imported = SearchDay.objects.aggregate(m=Max("imported"))["m"]
    SearchPart.objects.create(
        workspace_id=prop.workspace_id, property=prop, source="web", kind="total", day=gone, imported=imported
    )
    said = get(owner, site, country="aus")
    assert said["search"]["missing"] == {"days": 1, "first": str(gone), "last": str(gone)}
    [gap] = [p for p in said["chart"]["points"] if p["now"] is None]
    assert gap["start"] == str(gone)
    assert str(gone) not in names(get(owner, site, "/table", by="dates", country="aus"))


def test_days_no_import_reached_are_a_gap(owner, fake):  # noqa: F811
    connect(owner, fake)
    # Leave room for a gap even when the latest import looks back 31 days.
    older = BEFORE - DAY * 7
    days = {FIRST: DAYS[FIRST], older: DAYS[BEFORE], D2: DAYS[D2]}
    fake.add(WWW, days)
    fake.more[(WWW, "image", False)] = {day: [(GUIDE, "gutters", "aus", 1, 7, 9.0)] for day in days}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 3)
    # The two older days came in back then, and the import after them went back a month only.
    Property.objects.update(unbroken_since=None)
    then = datetime.combine(older + DAY * 3, time(20), UTC)
    SearchPart.objects.filter(kind="total", day__lte=older).update(imported=then)
    unknown = set(asked_never(site, "image"))
    assert older + DAY in unknown and D2 - DAY not in unknown
    page = own_page(site, GUIDE)
    for source in ("web", "image"):
        said = get(owner, site, type=source, range="all", compare="none")
        drawn = {p["start"]: p["now"] for p in said["chart"]["points"]}
        gaps = {day for day, now in drawn.items() if now is None}
        assert gaps == {str(day) for day in unknown if str(day) in drawn}, source
        assert gaps and said["search"]["missing"]["first"] == min(gaps), source
        assert gaps.isdisjoint(names(get(owner, site, "/table", by="dates", type=source, range="all")))
    one = owner.get(f"/api/sites/{site}/pages/{page.id}", {"type": "image", "range": "all"}).json()
    assert {p["start"] for p in one["points"] if p["now"] is None} == gaps

    # Dates with nothing known of any day are never 0, nor something to have risen from.
    dates, lit = f"{older + DAY}_{older + DAY}", f"{D2}_{D2}"
    said = get(owner, site, range=dates, compare="none")
    assert (said["chart"]["absent"], said["search"]["missing"]["days"]) == (True, 1)
    assert get(owner, site, "/table", range=dates, by="pages")["absent"]
    said = get(owner, site, range=lit, compare=dates)
    assert (said["chart"]["absent"], said["chart"]["now"]["clicks"]) == (False, 13)
    assert (said["chart"]["before"], said["search"]["before"]) == (None, None)
    rows = get(owner, site, "/table", range=lit, compare=dates, by="pages")["rows"]
    assert rows and all(row["before"] is None for row in rows)
    # So nothing is asked of a change either.
    change = json.dumps([{"on": "clicks_change", "operator": "at_most", "value": "-1", "to": ""}])
    for more in ({"show": "growing"}, {"show": "declining"}, {"filters": change}):
        assert get(owner, site, "/table", range=lit, compare=dates, by="pages", **more)["rows"] == rows
    # Known the other way round, the dates chosen are still the unknown ones.
    assert get(owner, site, range=dates, compare=lit)["chart"]["absent"]


def test_a_property_with_nothing_yet_does_not_hide_what_another_has(owner, fake):  # noqa: F811
    connect(owner, fake)
    other = "https://shop.example.com/"
    fake.add(WWW, DAYS)
    fake.add(other, {D2: [(f"{other}a", "gutters", "aus", 1, 7, 9.0)]})
    site = site_for(owner)
    own = Workspace.objects.get()
    SiteScope.objects.create(workspace=own, site_id=site, kind="include", host="shop.example.com", path="/")
    use(owner, site, WWW, other)
    fetch(owner, site, 3)
    second = Property.objects.get(site_url=other)
    for model in (SearchPart, SearchDay, PageDay, PropertyTotal):
        model.objects.filter(property=second).delete()
    Property.objects.filter(id=second.id).update(imported_at=None, looked_since=None, unbroken_since=None)
    said = get(owner, site)
    assert said["search"]["missing"] and said["search"]["partial"]
    assert (said["chart"]["absent"], said["chart"]["now"]["clicks"]) == (False, 13)
    assert said["chart"]["before"]["clicks"] == 6
    for by in performance.LISTS:
        assert not get(owner, site, "/table", by=by)["absent"], by


def test_a_split_google_refuses_is_not_there(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, DAYS)
    fake.more[(WWW, "image", False)] = {D2: [(GUIDE, "gutters", "aus", 1, 7, 9.0)]}
    fake.on_query = lambda b: (
        error("invalidParameter", 400)
        if b["type"] == "image" and {"country", "query"} & set(b["dimensions"])
        else None
    )
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 3)
    whole = get(owner, site, type="image")
    assert (whole["chart"]["absent"], whole["chart"]["now"]["clicks"], whole["countries"]) == (False, 1, [])
    cut = get(owner, site, type="image", country="aus")
    assert cut["chart"]["absent"] and cut["search"]["missing"] is None
    for by in performance.lists(Source.IMAGE):
        said = get(owner, site, "/table", type="image", country="aus", by=by)
        assert (said["absent"], said["rows"]) == (True, []), by
    assert get(owner, site, "/table", type="image", by="queries")["absent"]


def test_a_split_that_is_not_in_yet_says_so(owner, site):
    SearchPart.objects.filter(kind__in=("own-query-split", "query-split")).delete()
    said = get(owner, site, "/table", country="aus", device="mobile")
    assert (said["absent"], said["bands"]) == (True, None)
    assert not get(owner, site, "/table", country="aus")["absent"]


def test_days_google_may_change_are_apart_from_the_rest(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(
        WWW,
        {
            D2 - DAY: [(GUIDE, "gutter guard", "aus", 1, 10, 4.0)],
            D2: DAYS[D2],
            D2 + DAY: [(GUIDE, "gutter guard", "aus", 3, 30, 4.0)],
        },
    )
    fake.final_until = D2
    site = site_for(owner)
    use(owner, site, WWW)
    fetch_newest(owner, site)
    said = get(owner, site)
    assert [(d["day"], d["clicks"]) for d in said["chart"]["changing"]] == [(str(D2 + DAY), 3)]
    assert (said["search"]["period"]["end"], said["chart"]["now"]["clicks"]) == (str(D2), 14)
    # Google doesn't give them by country, so there is nothing to draw.
    assert get(owner, site, country="aus")["chart"]["changing"] == []
    # Nor when the dates end before the last final day.
    assert get(owner, site, range=f"{D2 - DAY}_{D2 - DAY}")["chart"]["changing"] == []


def test_the_whole_table_is_exported(owner, site):
    response = owner.get(f"/api/sites/{site}/performance.csv", {"by": "countries"})
    lines = response.content.decode("utf-8-sig").splitlines()
    assert lines[0].startswith("Country,Clicks,Impressions,CTR,Position,Clicks before")
    assert lines[1].startswith("AU,11,210,")
    ai = owner.get(f"/api/sites/{site}/performance.csv", {"by": "pages", "type": "web-ai", "compare": "none"})
    assert ai.content.decode("utf-8-sig").splitlines()[0] == "Page,Clicks,Impressions,CTR"


def test_without_figures_it_says_how_the_site_stands(owner):
    site = site_for(owner)
    said = get(owner, site)
    assert (said["search"]["state"], said["chart"], said["countries"]) == ("connect", None, [])
    get(owner, site, "/table", 400)


def test_a_long_table_is_given_a_page_at_a_time(owner, site, monkeypatch):
    monkeypatch.setattr("googledata.performance_api.PAGE_SIZE", 1)
    first, second = (get(owner, site, "/table", page=n) for n in (1, 2))
    assert (names(first), names(second), first["total"]) == (["gutter guard"], ["leaf blower"], 2)
    assert get(owner, site, "/table", page=9)["page"] == 2


def test_sixteen_months_can_be_asked_for():
    def offered(days: int, compare: str = "previous"):
        found = sitepages.dates(D2 - DAY * (days - 1), D2, "487", compare)
        return found.range, found.compare, "all" in found.spans, len(found.periods)

    assert offered(487) == ("487", "", False, 1)
    assert offered(600) == ("487", "", True, 1)
    assert offered(2000, "none")[1:] == ("none", True, 1)


def test_a_search_for_everything_uses_no_filter():
    asked = Asked(Source.WEB, [(FIRST, D2)])
    assert performance._question(asked, Listed("devices", search="mobile")).filters == []


def test_uneven_dates_say_nothing_of_what_grew():
    now, week, day = (FIRST, D2), (FIRST - DAY * 9, FIRST - DAY * 3), (FIRST - DAY, FIRST - DAY)
    listed = Listed("pages", show="declining")
    length = (D2 - FIRST).days + 1
    same = (FIRST - DAY * length, FIRST - DAY)
    assert performance._question(Asked(Source.WEB, [now, same]), listed).limits
    for other in (week, day):
        assert not performance._question(Asked(Source.WEB, [now, other]), listed).limits
    assert not Asked(Source.WEB, [now]).even


def test_a_filter_by_a_change_waits_for_fair_dates(owner, site):
    lost = '[{"on": "clicks_change", "operator": "at_most", "value": "-1"}]'
    assert names(get(owner, site, "/table", filters=lost)) == ["leaf blower"]
    uneven = f"{BEFORE - DAY * 3}_{BEFORE}"
    assert len(names(get(owner, site, "/table", filters=lost, compare=uneven))) == 2
