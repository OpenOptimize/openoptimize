"""Importing the rest of what Search Console has: docs/decisions/0081. Every address, query and
number here is made up, and Google is the stand-in of `test_search_console`."""

from datetime import date, timedelta
from urllib.parse import quote

import httpx
import pytest
from django.db.models import Sum
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Job
from googledata import console, figures, importing, kinds, pages, properties
from googledata.figures import By, Counted
from googledata.models import (
    SOURCE_FIGURES,
    AppearanceDay,
    AppearanceQueryDay,
    AppearanceSplitDay,
    AppearanceTotal,
    BrandDay,
    BrandPageDay,
    BrandQueryDay,
    HourPage,
    HourTotal,
    Kind,
    OwnQueryDay,
    OwnQueryDeviceDay,
    OwnQuerySplitDay,
    PageDay,
    PageDeviceDay,
    Property,
    PropertyDay,
    PropertyTotal,
    QueryDay,
    QueryDeviceDay,
    QuerySplitDay,
    SearchAddress,
    SearchDay,
    SearchGap,
    SearchPart,
    SiteProperty,
    Source,
    SourcePageDay,
    SourceQueryDay,
)
from sites.models import Page, PageUrl, SiteScope

from .helpers import send
from .test_google_connection import connect
from .test_search_console import (  # noqa: F401 - `fake` is a fixture
    AU,
    D1,
    D2,
    D3,
    DOMAIN,
    WWW,
    erase,
    error,
    fake,
    fetch,
    path,
    site_for,
    total,
    use,
    work,
)

pytestmark = pytest.mark.django_db(transaction=True)

GUIDE = f"{WWW}guide"
ROW = (GUIDE, "a", "aus", 1, 2, 1.0)
WEB_ROWS = [
    (GUIDE, "gutter guard", "aus", 3, 40, 4.0, "MOBILE", ("VIDEO", "REVIEW_SNIPPET")),
    (GUIDE, "gutter guard", "aus", 1, 10, 2.0, "DESKTOP", ("VIDEO",)),
    (GUIDE, None, "nzl", 1, 50, 9.0, "TABLET", ()),
    (WWW, "gutter guard", "aus", 0, 40, 6.0, "MOBILE", ()),
]


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: WEB_ROWS})
    site = site_for(owner)
    use(owner, site, WWW)
    return site


def again(client, site: str) -> dict:
    """Let a waiting import go on now."""
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    return client.get(path(site)).json()["properties"][0]


def sums(rows) -> tuple:
    found = rows.aggregate(c=Sum("clicks"), i=Sum("impressions"))
    return found["c"], found["i"]


def shown(body: dict) -> list[str]:
    """The appearance a request is filtered to, if it is."""
    return [f["expression"] for g in body.get("dimensionFilterGroups", []) for f in g["filters"]]


def kinds_asked(fake, day=D1) -> list[tuple]:  # noqa: F811
    return [
        (
            b["type"],
            b.get("scope"),
            (
                *b["dimensions"],
                *(f["expression"] for g in b.get("dimensionFilterGroups", []) for f in g["filters"]),
            ),
        )
        for _s, b in fake.asked
        if b["dimensions"] != ["date"] and b["startDate"] == str(day)
    ]


def test_web_search_is_split_every_way_google_gives(owner, fake, site):  # noqa: F811
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["stage"], row["days"]) == ("done", "rest", 1)
    guide = PageDeviceDay.objects.filter(address__address=GUIDE)
    assert set(guide.values_list("source", "country", "device", "clicks", "impressions", "position")) == {
        ("web", "aus", "mobile", 3, 40, 4.0),
        ("web", "aus", "desktop", 1, 10, 2.0),
    }
    # Without the search Google wouldn't name: the totals shown are made of `PageDay` alone.
    assert sums(PageDeviceDay.objects) == (4, 90) and sums(PageDay.objects) == total(site) == (5, 140)
    assert not SourcePageDay.objects.exists()
    asked = QueryDeviceDay.objects.filter(address__address=GUIDE, query__query="gutter guard")
    assert dict(asked.values_list("device", "impressions")) == {"mobile": 40, "desktop": 10}
    day = PropertyTotal.objects.get()
    assert (day.source, day.clicks, day.impressions) == ("web", 5, 140)
    assert set(PropertyDay.objects.values_list("country", "device", "impressions")) == {
        ("aus", "mobile", 80),
        ("aus", "desktop", 10),
        ("nzl", "tablet", 50),
    }
    assert set(AppearanceDay.objects.values_list("appearance", "address__address", "impressions")) == {
        ("VIDEO", GUIDE, 50),
        ("REVIEW_SNIPPET", GUIDE, 40),
    }
    # Web search by country is read once, and stays where it was.
    assert not SourceQueryDay.objects.exists()
    assert len(kinds_asked(fake)) == len(set(kinds_asked(fake)))


def test_everything_at_once_adds_up_to_the_splits_it_is_finer_than(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    whole = set(QuerySplitDay.objects.values_list("address__address", "country", "device", "impressions"))
    assert whole == {(GUIDE, "aus", "mobile", 40), (GUIDE, "aus", "desktop", 10), (WWW, "aus", "mobile", 40)}
    assert sums(QuerySplitDay.objects) == sums(QueryDay.objects) == sums(QueryDeviceDay.objects)
    assert set(OwnQuerySplitDay.objects.values_list("query__query", "country", "device", "impressions")) == {
        ("gutter guard", "aus", "mobile", 80),
        ("gutter guard", "aus", "desktop", 10),
    }


def test_how_results_looked_is_split_as_far_as_google_goes(owner, fake, site):  # noqa: F811
    fake.more[(WWW, "discover", False)] = {D1: [WEB_ROWS[0]]}
    fetch(owner, site)
    web = AppearanceTotal.objects.filter(source="web")
    assert dict(web.values_list("appearance", "impressions")) == {"VIDEO": 50, "REVIEW_SNIPPET": 40}
    split = AppearanceSplitDay.objects.filter(source="web", appearance="VIDEO")
    assert set(split.values_list("country", "device", "impressions")) == {
        ("aus", "mobile", 40),
        ("aus", "desktop", 10),
    }
    asked = AppearanceQueryDay.objects.filter(appearance="VIDEO", query__query="gutter guard")
    assert dict(asked.values_list("device", "impressions")) == {"mobile": 40, "desktop": 10}
    # Discover has no searches and no devices.
    discover = AppearanceSplitDay.objects.filter(source="discover")
    assert set(discover.values_list("country", "device")) == {("aus", "")}
    assert not AppearanceQueryDay.objects.filter(source="discover").exists()


def test_branded_searches_are_told_apart_where_google_does(owner, fake, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kinds, "BRAND_SINCE", D2)
    fake.rows[WWW][D2] = [ROW, (GUIDE, "acme", "aus", 5, 9, 1.0)]
    fake.brands = {"acme": "BRANDED"}
    row = fetch(owner, site)["properties"][0]
    # None from before Google began, and that isn't a day missing.
    [part] = [p for p in row["parts"] if (p["source"], p["kind"]) == ("web", "brand")]
    assert (part["days"], part["of"], part["why"]) == (1, 1, "")
    for model in (BrandDay, BrandPageDay):
        assert dict(model.objects.values_list("brand", "clicks")) == {"branded": 5, "non_branded": 1}
    assert dict(BrandQueryDay.objects.values_list("query__query", "brand")) == {
        "acme": "branded",
        "a": "non_branded",
    }


def test_hours_are_kept_for_the_days_google_has_them(owner, fake, site):  # noqa: F811
    old = properties.google_today() - timedelta(days=20)
    fake.rows[WWW][old] = [ROW]
    row = fetch(owner, site)["properties"][0]
    assert not {d for *_, d in kinds_asked(fake, old)} & {("hour",), ("page", "hour")}
    [part] = [p for p in row["parts"] if (p["source"], p["kind"]) == ("web", "hour")]
    assert (part["days"], part["of"], part["short"], part["why"]) == (1, 1, 0, "")
    assert sums(HourTotal.objects) == (5, 140)
    # Stored as the moment it was, under Google's own day.
    hour = HourTotal.objects.earliest("hour")
    assert hour.day == D1 and hour.hour.utcoffset() == timedelta(0) and hour.hour.hour in (17, 18, 19)
    # Rare searches go missing beside a page, as ever.
    assert sums(HourPage.objects) == (4, 90)


def test_hours_come_before_older_days_as_google_drops_them_first(owner, fake, site):  # noqa: F811
    fake.rows[WWW] = {d: [ROW] for d in (properties.google_today() - timedelta(days=90), D1, D2)}
    fetch(owner, site, months=4)
    first = (["date"], ["page"], ["page", "query", "country"])
    hours = ["hour" in b["dimensions"] for _s, b in fake.asked if b["dimensions"] not in first]
    assert sum(hours) == 4 and all(hours[:4])


@pytest.mark.parametrize("status", [400, 503])
def test_old_hours_google_never_gives_dont_hold_back_the_newer_ones(
    owner,
    fake,  # noqa: F811
    site,
    monkeypatch,
    status,
):
    monkeypatch.setattr(console, "RETRIES", ())
    recent = [properties.google_today() - timedelta(days=n) for n in (8, 7, 6, 5, 4, 3)]
    fake.rows[WWW] = {d: [ROW] for d in recent}
    bad = {str(d) for d in recent[:3]}
    no = error("invalidParameter", 400) if status == 400 else httpx.Response(status)
    fake.on_query = lambda b: no if b["dimensions"] == ["hour"] and b["startDate"] in bad else None
    row = fetch(owner, site)["properties"][0]
    held = SearchPart.objects.filter(kind="hour", source="web")
    assert set(held.values_list("day", flat=True)) == set(recent[3:])
    # The ones missing are said to be, though a later day came in since.
    [part] = [p for p in row["parts"] if (p["source"], p["kind"]) == ("web", "hour")]
    assert (part["days"], part["of"], bool(part["why"])) == (3, 6, True)


def test_hours_without_an_answer_are_asked_for_again_by_the_next_job(owner, fake, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(console, "RETRIES", ())
    monkeypatch.setattr(importing, "SLICE_SECONDS", 0)
    older = [properties.google_today() - timedelta(days=n) for n in (60, 50, 40)]
    fake.rows[WWW] = {d: [ROW] for d in (*older, D1)}
    failed = []

    def answer(body: dict) -> httpx.Response | None:
        if body["dimensions"] == ["hour"] and not failed:
            failed.append(1)
            return httpx.Response(503)
        return None

    fake.on_query = answer
    row = fetch(owner, site, months=4)["properties"][0]
    asked = [b["dimensions"] for _s, b in fake.asked]
    again = asked.index(["hour"], asked.index(["hour"]) + 1)
    # Not left until all the older days are in.
    assert again < max(n for n, d in enumerate(asked) if d == ["query", "device"])
    assert (row["status"], sums(HourTotal.objects)) == ("done", (1, 2))


def test_one_bad_day_of_hours_never_comes_first_in_every_job(owner, fake, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(console, "RETRIES", ())
    # Every job hands over as soon as it can: between the bad day failing and the next one, too.
    monkeypatch.setattr(importing, "SLICE_SECONDS", 0)
    recent = [properties.google_today() - timedelta(days=n) for n in (8, 7, 6, 5, 4, 3)]
    fake.rows[WWW] = {d: [ROW] for d in recent}
    fake.on_query = lambda b: (
        httpx.Response(503) if b["dimensions"] == ["hour"] and b["startDate"] == str(recent[0]) else None
    )
    fetch(owner, site)
    held = SearchPart.objects.filter(kind="hour", source="web")
    assert set(held.values_list("day", flat=True)) == set(recent[1:])


def test_an_hour_too_old_by_now_is_not_waited_for(owner, fake, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(console, "RETRIES", ())
    monkeypatch.setattr(importing, "SLICE_SECONDS", 0)
    today = properties.google_today()
    old = today - timedelta(days=8)
    fake.rows[WWW] = {old: [ROW], D1: [ROW]}

    def answer(body: dict) -> httpx.Response | None:
        if body["dimensions"] == ["hour"] and body["startDate"] == str(old):
            # Google's day turns before the next job.
            monkeypatch.setattr(importing, "google_today", lambda: today + timedelta(days=1))
            return httpx.Response(503)
        return None

    fake.on_query = answer
    assert fetch(owner, site)["properties"][0]["status"] == "done"


def test_hours_are_never_left_alone_for_longer_than_google_keeps_them(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: error("invalidParameter", 400) if "hour" in b["dimensions"] else None
    fake.rows[WWW] = {properties.google_today() - timedelta(days=n): [ROW] for n in (6, 5, 4)}
    fetch(owner, site)
    gaps = SearchGap.objects.filter(kind__in=("hour", "hour-page"), until__isnull=False)
    assert gaps.exists()
    assert all(g.until - timezone.now() <= importing.GAP_SHORT for g in gaps)


def test_no_pages_by_hour_for_a_day_that_had_searches_is_said(owner, fake, site):  # noqa: F811
    empty = httpx.Response(200, json={"rows": []})
    fake.on_query = lambda b: empty if b["dimensions"] == ["page", "hour"] else None
    row = fetch(owner, site)["properties"][0]
    [part] = [p for p in row["parts"] if (p["source"], p["kind"]) == ("web", "hour-page")]
    assert (part["days"], part["short"]) == (1, 1)
    # Too few to tell: every search could have been a rare one.
    fake.rows[WWW][D2] = [(GUIDE, None, "aus", 0, 50, 4.0)]
    fetch(owner, site)
    assert not SearchPart.objects.get(kind="hour-page", source="web", day=D2).short


@pytest.mark.parametrize("hour", ["2026-12-01T09:00:00", "nine"])
def test_an_hour_that_could_be_any_is_no_answer(owner, fake, site, hour):  # noqa: F811
    said = httpx.Response(
        200, json={"rows": [{"keys": [hour], "clicks": 1, "impressions": 2, "position": 1}]}
    )
    fake.on_query = lambda b: said if b["dimensions"] == ["hour"] else None
    fetch(owner, site)
    assert not HourTotal.objects.exists() and HourPage.objects.exists()


def test_the_property_is_counted_as_search_consoles_chart_counts_it(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    for _site, body in fake.asked:
        by_page = "page" in body["dimensions"] or body["dimensions"] == ["searchAppearance"]
        by_property = body["type"] not in ("discover", "googleNews") and "scope" not in body and not by_page
        assert (body.get("aggregationType") == "byProperty") is by_property, body


def test_each_other_source_is_kept_apart_and_has_no_made_up_position(owner, fake, site):  # noqa: F811
    seen = (GUIDE, "x", "aus", 7, 70, 5.0, "MOBILE", ("VIDEO",))
    rare = (f"{WWW}rare", None, "aus", 2, 30, 5.0, "MOBILE", ())
    for name in kinds.SOURCES:
        feed = kinds.SOURCES[name].feed
        if name != Source.WEB:
            fake.more[(WWW, feed.type, feed.ai)] = {D1: [seen, rare]}
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "done"
    assert total(site) == (5, 140) and total(site, figures.query_days) == (4, 90)
    ws = Workspace.objects.get()
    for name, spec in kinds.SOURCES.items():
        if name == Source.WEB:
            continue
        found = figures.source_days(SourcePageDay, ws, site, name)
        assert sums(found) == (9, 100), name
        # Split, they lack the page with no search Google would name.
        assert sums(figures.source_days(PageDeviceDay, ws, site, name)) == (7, 70), name
        split = figures.property_totals(PropertyDay, ws, row["id"], name).get()
        assert split.device == ("mobile" if spec.devices else ""), name
        chart = figures.property_totals(PropertyTotal, ws, row["id"], name).get()
        assert (split.clicks, chart.clicks) == (9, 9), name
        for figure in (*found, split, chart):
            assert figure.position == (5.0 if spec.feed.position else None), name
    searched = set(SourceQueryDay.objects.values_list("source", flat=True))
    assert searched == {"image", "video", "news", "multimodal"}
    # Google wouldn't name the searches of generative AI, and that is all that is missing.
    assert {(p["source"], p["kind"], p["why"]) for p in row["parts"] if p["why"]} == {
        (source, kind, "refused")
        for source in ("web-ai", "multimodal-ai")
        for kind in ("query", "own-query", "own-query-device", "query-split", "own-query-split")
    }


def test_a_part_held_already_is_never_asked_for_again(owner, fake, site):  # noqa: F811
    fake.more[(WWW, "discover", False)] = {D2: [ROW]}
    fetch(owner, site)
    fake.asked.clear()
    fake.rows[WWW][D3] = [ROW]
    row = fetch(owner, site)["properties"][0]
    assert not kinds_asked(fake, D1) and not kinds_asked(fake, D2)
    assert (row["days"], row["days_done"], row["days_total"]) == (2, 1, 1)


def test_days_imported_before_gain_the_rest_and_ones_google_dropped_are_kept(owner, fake, site):  # noqa: F811
    fake.rows[WWW][D2] = [ROW]
    fetch(owner, site)
    # As an install left it before there was anything else.
    for model in (*SOURCE_FIGURES, SearchPart, SearchGap):
        model.objects.all().delete()
    Property.objects.update(stage="")
    before = list(PageDay.objects.order_by("id").values()) + list(QueryDay.objects.order_by("id").values())
    shown = total(site)
    del fake.rows[WWW][D1]
    fake.asked.clear()
    fetch(owner, site)
    after = list(PageDay.objects.order_by("id").values()) + list(QueryDay.objects.order_by("id").values())
    assert after == before and total(site) == shown
    assert set(SearchPart.objects.values_list("day", flat=True)) == {D2}
    # What was held is not read again.
    assert not {d for *_, d in kinds_asked(fake, D2)} & {("page",), ("page", "query", "country")}


def test_a_kind_added_later_is_filled_in_alone(owner, fake, site, monkeypatch):  # noqa: F811
    fewer = kinds.Spec(console.WEB, (Kind.PROPERTY, Kind.PAGE))
    with monkeypatch.context() as patched:
        patched.setitem(kinds.SOURCES, Source.WEB, fewer)
        fetch(owner, site)
    fake.asked.clear()
    fetch(owner, site)
    by_appearance = (("page",), ("page", "country", "device"), ("page", "query", "country", "device"))
    assert {d for *_, d in kinds_asked(fake)} == {
        ("query", "country"),
        ("query", "device"),
        ("page", "query", "device"),
        ("page", "query", "country", "device"),
        ("query", "country", "device"),
        ("searchAppearance",),
        *((*dims, shown) for shown in ("VIDEO", "REVIEW_SNIPPET") for dims in by_appearance),
        ("hour",),
        ("page", "hour"),
        ("brandedClassification", "country", "device"),
        ("page", "brandedClassification", "country", "device"),
        ("query", "brandedClassification"),
    }


def test_the_rest_comes_after_web_search_with_the_day_google_drops_next_first(owner, fake, site):  # noqa: F811
    fake.rows[WWW] = {d: [ROW] for d in (D1, D2, D3)}
    fetch(owner, site)
    order = [
        (b["dimensions"] in (["page"], ["page", "query", "country"]), b["startDate"])
        for _s, b in fake.asked
        if b["dimensions"] != ["date"] and "hour" not in b["dimensions"]
    ]
    web = [day for first, day in order if first]
    rest = [day for first, day in order if not first]
    assert order == [(True, d) for d in web] + [(False, d) for d in rest]
    assert web == sorted(web, reverse=True) and rest == sorted(rest)


def test_a_kind_google_refuses_is_left_alone_and_never_stops_the_others(owner, fake, site):  # noqa: F811
    days = [date.today() - timedelta(days=n) for n in range(4, 10)]
    fake.rows[WWW] = {d: [ROW] for d in days}
    split = ["page", "query", "device"]
    fake.on_query = lambda b: error("invalidParameter", 400) if b["dimensions"] == split else None
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "done" and row["error"] == ""
    assert sum(b["dimensions"] == split for _s, b in fake.asked) == importing.GAP_TIMES
    held = {(p["source"], p["kind"]): p for p in row["parts"]}
    assert held["web", "page"]["days"] == held["web", "appearance"]["days"] == 6
    assert (held["web", "query-device"]["days"], held["web", "query-device"]["why"]) == (0, "refused")
    gap = SearchGap.objects.get()
    assert timedelta(days=29) < gap.until - timezone.now() <= importing.GAP_LONG
    # Asked for by hand, it is tried again, and once Google gives it nothing is left of the gap.
    fake.on_query = lambda b: None
    fetch(owner, site)
    assert SearchPart.objects.filter(kind="query-device").count() == 6 and not SearchGap.objects.exists()


def test_one_bad_day_of_a_kind_costs_only_that_day(owner, fake, site):  # noqa: F811
    fake.rows[WWW] = {d: [ROW] for d in (D1, D2, D3)}
    bad = (["country", "device"], str(D2))
    fake.on_query = lambda b: (
        error("invalidParameter", 400) if (b["dimensions"], b["startDate"]) == bad else None
    )
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "done"
    assert set(SearchPart.objects.filter(kind="property").values_list("day", flat=True)) == {D1, D3}
    # The day after it came, and why this one is missing is still said.
    why = {p["kind"]: p["why"] for p in row["parts"]}
    assert why == {**dict.fromkeys(why, ""), "property": "refused"} and len(why) == 17
    fake.on_query = lambda b: None
    row = fetch(owner, site)["properties"][0]
    assert not any(p["why"] for p in row["parts"])


def test_a_source_google_wont_list_is_said_and_skipped(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: error("invalidParameter", 400) if b["type"] == "webMultimodal" else None
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "done"
    refused = {(p["source"], p["kind"]) for p in row["parts"] if p["why"] == "refused"}
    assert refused == {("multimodal", ""), ("multimodal-ai", "")}


def test_one_source_forbidden_is_not_the_whole_property(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: error("forbidden") if b["type"] == "video" else None
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "done" and row["days"] == 1
    assert SearchGap.objects.get().source == "video"


def test_access_lost_part_way_stops_the_import_and_blames_no_kind(owner, fake, site):  # noqa: F811
    lost = []

    def lose(body: dict):
        if lost or body["dimensions"] == ["country", "device"]:
            lost.append(1)
            return error("forbidden")

    fake.on_query = lose
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["error"]) == ("failed", importing.NO_ACCESS)
    assert not SearchGap.objects.exists()


@pytest.mark.parametrize(
    "answer", [httpx.Response(503), httpx.Response(200, json={"rows": [{"keys": ["VIDEO"]}]})]
)
def test_one_day_without_a_usable_answer_waits_for_the_rest_then_a_day(owner, fake, site, answer):  # noqa: F811
    fake.rows[WWW] = {d: [(*ROW, "MOBILE", ("VIDEO",))] for d in (D1, D2, D3)}
    bad = (["searchAppearance"], "web", str(D1))
    fake.on_query = lambda b: answer if (b["dimensions"], b["type"], b["startDate"]) == bad else None
    row = fetch(owner, site)["properties"][0]
    # Every other day and kind is in before it pauses to try that one again.
    assert row["status"] == "waiting"
    held = {(p["source"], p["kind"]): p["days"] for p in row["parts"]}
    assert (held["web", "query-device"], held["web", "appearance"]) == (3, 2)
    # The day put off isn't counted as done.
    assert (row["days_done"], row["days_total"]) == (2, 3)
    Property.objects.update(misses=importing.UNREACHABLE_MAX - 1)
    for status in ("waiting", "waiting", "done"):
        assert again(owner, site)["status"] == status
    gaps = SearchGap.objects.all()
    # Every kind that starts from the list of appearances.
    assert {g.kind for g in gaps} == {k.value for k in kinds.TABLES if kinds.by_appearance(k)}
    assert all(g.why == "no-answer" and g.until <= timezone.now() + importing.GAP_SHORT for g in gaps)


def test_a_kind_that_never_answers_is_left_for_a_day(owner, fake, site):  # noqa: F811
    fake.rows[WWW] = {D1 - timedelta(days=n): [ROW] for n in range(5)}
    fake.on_query = lambda b: httpx.Response(503) if b["dimensions"] == ["searchAppearance"] else None
    row = fetch(owner, site)["properties"][0]
    # Its newest day left is asked for once more, in case only the old ones have trouble.
    assert row["status"] == "done"
    assert set(SearchGap.objects.values_list("times", flat=True)) == {importing.GAP_TIMES + 1}
    held = {(p["source"], p["kind"]): p["days"] for p in row["parts"]}
    assert (held["web", "query-device"], held["web", "appearance"]) == (5, 0)


def test_daily_totals_are_kept_even_when_a_later_question_uses_up_the_quota(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: error("quotaExceeded") if b["dimensions"] == ["page"] else None
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["days"]) == ("waiting", 0)
    assert PropertyTotal.objects.get().impressions == 140
    # What isn't in yet is said, not left out.
    assert {p["kind"]: p["days"] for p in row["parts"]} == {
        "total": 1,
        **dict.fromkeys(kinds.SOURCES[Source.WEB].kinds, 0),
    }


def test_google_down_for_everything_pauses_at_once_and_blames_no_kind(owner, fake, site):  # noqa: F811
    down = []

    def halt(body: dict):
        if down or body["dimensions"] == ["country", "device"]:
            down.append(1)
            return httpx.Response(503)

    fake.on_query = halt
    assert fetch(owner, site)["properties"][0]["status"] == "waiting"
    assert not SearchGap.objects.exists()


def test_a_propertys_daily_totals_are_kept_when_google_wont_split_them(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: (
        error("invalidParameter", 400) if b["dimensions"] == ["country", "device"] else None
    )
    row = fetch(owner, site)["properties"][0]
    assert PropertyTotal.objects.get().impressions == 140 and not PropertyDay.objects.exists()
    held = {(p["source"], p["kind"]): p["days"] for p in row["parts"]}
    assert (held["web", "total"], held["web", "property"]) == (1, 0)


def test_short_turns_never_go_round_without_importing_and_count_each_day_once(
    owner,
    fake,  # noqa: F811
    site,
    monkeypatch,
):
    fake.rows[WWW] = {d: [ROW] for d in (D1, D2, D3)}
    bad = (["country", "device"], str(D1))
    fake.on_query = lambda b: (
        error("invalidParameter", 400) if (b["dimensions"], b["startDate"]) == bad else None
    )
    # Every job has already had its time when it starts.
    monkeypatch.setattr(importing, "SLICE_SECONDS", -1)
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "done"
    assert (row["days_done"], row["days_total"]) == (3, 3)
    assert SearchPart.objects.filter(kind="query-device").count() == 3


def test_a_full_quota_waits_in_the_rest_too_and_says_which_stage(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: error("quotaExceeded") if b["dimensions"] == ["searchAppearance"] else None
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["stage"], row["days_done"], row["days_total"]) == ("waiting", "rest", 0, 1)
    # Web search is in and can be used meanwhile, and a pause is no fault of the kind.
    assert row["days"] == 1 and not SearchGap.objects.exists()
    # Once for the property being chosen, and once for web search.
    assert Job.objects.filter(kind=properties.JOIN_JOB).count() == 2
    fake.on_query = lambda b: None
    row = again(owner, site)
    assert (row["status"], row["days_done"], row["days_total"]) == ("done", 1, 1)
    # Nothing new came for web search, so pages are not matched again.
    assert Job.objects.filter(kind=properties.JOIN_JOB).count() == 2


def test_a_day_put_off_stays_put_off_when_another_job_carries_on(owner, fake, site, monkeypatch):  # noqa: F811
    """A long import is many jobs, and each starts from the oldest day."""
    monkeypatch.setattr(importing, "SLICE_SECONDS", 0)
    fake.rows[WWW] = {d: [(*ROW, "MOBILE", ("VIDEO",))] for d in (D1, D2, D3)}
    bad = (["searchAppearance"], "web", str(D1))

    def refuse(b: dict) -> httpx.Response | None:
        if (b["dimensions"], b["type"], b["startDate"]) != bad:
            return None
        return httpx.Response(503)

    fake.on_query = refuse
    missed, gap = [], importing._gap
    monkeypatch.setattr(importing, "_gap", lambda *args: (missed.append(args), gap(*args)))
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "waiting" and len(missed) == len({kind for *_, kind, _why, _when in missed}) == 4
    held = {(p["source"], p["kind"]): p["days"] for p in row["parts"]}
    assert (held["web", "query-device"], held["web", "appearance"]) == (3, 2)


def test_old_days_google_never_gives_dont_hold_back_the_newer_ones(owner, fake, site):  # noqa: F811
    old = [D1 - timedelta(days=n) for n in range(5, 1, -1)]
    fake.more[WWW, "image", False] = {d: [ROW] for d in (*old, D1)}
    fake.on_query = lambda b: (
        error("invalidParameter", 400)
        if b["type"] == "image" and b["dimensions"] != ["date"] and b["startDate"] in map(str, old)
        else None
    )
    fake.more[WWW, "image", False][D2] = [ROW]
    fetch(owner, site)
    images = SearchPart.objects.filter(source="image", kind="page").order_by("day")
    assert list(images.values_list("day", flat=True)) == [D1, D2]


def test_no_answer_for_the_newest_day_leaves_the_one_before_it_to_ask_for(owner, fake, site):  # noqa: F811
    old = [D1 - timedelta(days=n) for n in range(5, 1, -1)]
    fake.more[WWW, "image", False] = {d: [ROW] for d in (*old, D1, D2)}

    def answer(body: dict):
        if body["type"] != "image" or body["dimensions"] == ["date"]:
            return None
        if body["startDate"] in map(str, old):
            return error("invalidParameter", 400)
        return error("backendError", 503) if body["startDate"] == str(D2) else None

    fake.on_query = answer
    fetch(owner, site)
    assert SearchPart.objects.filter(source="image", kind="page", day=D1).exists()


def test_a_refused_day_is_asked_for_once_however_many_jobs_the_import_takes(owner, fake, site):  # noqa: F811
    fake.rows[WWW] = {d: [ROW] for d in (D1, D2, D3)}
    split = ["country", "device"]

    def answer(body: dict) -> httpx.Response | None:
        if (body["dimensions"], body["startDate"]) == (split, str(D1)):
            return error("invalidParameter", 400)
        return error("quotaExceeded") if body["dimensions"] == ["page", "country", "device"] else None

    fake.on_query = answer
    assert fetch(owner, site)["properties"][0]["status"] == "waiting"
    for _ in range(importing.GAP_TIMES):
        assert again(owner, site)["status"] == "waiting"
    asked = [b for _s, b in fake.asked if (b["dimensions"], b["startDate"]) == (split, str(D1))]
    assert len(asked) == 1 and SearchGap.objects.get().until is None
    fake.on_query = lambda b: None
    assert again(owner, site)["status"] == "done"
    assert set(SearchPart.objects.filter(kind="property").values_list("day", flat=True)) == {D2, D3}


def test_a_source_that_cant_be_listed_again_still_gets_the_days_it_had(owner, fake, site):  # noqa: F811
    fake.more[WWW, "image", False] = {D1 - timedelta(days=n): [ROW] for n in range(4)}
    split = ("image", ["country", "device"])
    answers = iter([None, None, *[error("quotaExceeded")] * 99])
    fake.on_query = lambda b: next(answers) if (b["type"], b["dimensions"]) == split else None
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["days_done"], row["days_total"]) == ("waiting", 2, 4)
    lists = ("image", ["date"])
    fake.on_query = lambda b: httpx.Response(503) if (b["type"], b["dimensions"]) == lists else None
    row = again(owner, site)
    # All of them are in, and it comes back for any it hasn't been told of.
    assert (row["status"], row["days_done"], row["days_total"]) == ("waiting", 4, 4)
    assert SearchPart.objects.filter(source="image", kind="property").count() == 4
    fake.on_query = lambda b: None
    assert again(owner, site)["status"] == "done"


def test_days_that_cant_be_checked_never_hold_up_the_ones_after_them(owner, fake, site):  # noqa: F811
    old = properties.first_day(properties.google_today(), 16)
    fake.more[WWW, "image", False] = {old + timedelta(days=n): [ROW] for n in range(8)}
    checks = lambda b: b["type"] == "image" and b["dimensions"] == ["date"] and b["startDate"] == b["endDate"]  # noqa: E731
    fake.on_query = lambda b: httpx.Response(503) if checks(b) else None
    assert fetch(owner, site, months=16)["properties"][0]["status"] == "waiting"
    held = SearchPart.objects.filter(source="image", kind="page").values_list("day", flat=True)
    assert set(held) == {old + timedelta(days=n) for n in range(4, 8)} and not SearchGap.objects.exists()
    fake.on_query = lambda b: None
    assert again(owner, site)["status"] == "done" and held.all().count() == 8


def test_a_day_of_web_search_without_an_answer_never_holds_up_the_older_ones(owner, fake, site):  # noqa: F811
    fake.add(WWW, {D1: WEB_ROWS, D3: WEB_ROWS})
    fake.more[WWW, "image", False] = {D1: [ROW]}
    split = ("web", ["page", "query", "country"], str(D3))
    fake.on_query = lambda b: (
        httpx.Response(503) if (b["type"], b["dimensions"], b["startDate"]) == split else None
    )
    row = fetch(owner, site)["properties"][0]
    days = SearchDay.objects.values_list("day", flat=True)
    assert row["status"] == "waiting" and D3 not in days and D1 in days
    assert SearchPart.objects.filter(source="image").exists()
    for _ in range(importing.WAITS_MAX):
        row = again(owner, site)
    assert (row["status"], row["error"]) == ("failed", importing.UNREACHABLE)
    fake.on_query = lambda b: None
    assert fetch(owner, site)["properties"][0]["status"] == "done" and D3 in days.all()


def test_an_import_ends_without_a_day_that_never_can_be_checked(owner, fake, site):  # noqa: F811
    old = properties.first_day(properties.google_today(), 16)
    fake.more[WWW, "image", False] = {old: [ROW]}
    checks = lambda b: b["type"] == "image" and b["dimensions"] == ["date"] and b["startDate"] == b["endDate"]  # noqa: E731
    fake.on_query = lambda b: httpx.Response(503) if checks(b) else None
    row = fetch(owner, site, months=16)["properties"][0]
    for _ in range(importing.WAITS_MAX):
        assert row["status"] == "waiting"
        row = again(owner, site)
    assert row["status"] == "done"
    assert SearchGap.objects.filter(source="image", why="no-answer").exists()


def test_a_day_google_lets_go_of_part_way_is_not_asked_for_again(owner, fake, site):  # noqa: F811
    old = properties.first_day(properties.google_today(), 16)
    days = {old: [ROW], D1: [ROW]}
    fake.more[WWW, "image", False] = days

    def answer(body: dict) -> None:
        if body["type"] == "image" and body["dimensions"] != ["date"]:
            days.pop(old, None)

    fake.on_query = answer
    assert fetch(owner, site, months=16)["properties"][0]["status"] == "done"
    asked = [b["startDate"] for _s, b in fake.asked if b["type"] == "image" and b["dimensions"] != ["date"]]
    # Those by appearance start from one list, and it is empty.
    asked_once = [k for k in kinds.SOURCES[Source.IMAGE].kinds if not kinds.by_appearance(k)] + ["the list"]
    assert asked.count(str(old)) == 1 and asked.count(str(D1)) >= len(asked_once)


def test_a_day_google_lets_go_of_is_not_waited_for_either(owner, fake, site):  # noqa: F811
    old = properties.first_day(properties.google_today(), 16)
    days = {old: [ROW], D1: [ROW]}
    fake.more[WWW, "image", False] = days
    first = kinds.split(Source.IMAGE, kinds.SOURCES[Source.IMAGE].kinds[0])

    def answer(body: dict):
        if body["type"] != "image" or body["dimensions"] == ["date"] or body["startDate"] != str(old):
            return None
        if body["dimensions"] == first:
            return error("backendError", 503)
        days.pop(old, None)

    fake.on_query = answer
    assert fetch(owner, site, months=16)["properties"][0]["status"] == "done"


def test_a_day_put_off_that_google_has_dropped_since_is_not_waited_for(owner, fake, site):  # noqa: F811
    old = properties.first_day(properties.google_today(), 16)
    fake.on_query = lambda b: error("quotaExceeded") if b["dimensions"] == ["country", "device"] else None
    assert fetch(owner, site, months=16)["properties"][0]["status"] == "waiting"
    # As the job that continues is told, of a day that was there when the last one looked.
    job = Job.objects.get(kind=properties.IMPORT_JOB, status="queued")
    job.payload["later"] = [["web", "property", str(old)]]
    job.save()
    fake.on_query = lambda b: None
    assert again(owner, site)["status"] == "done"


def test_pages_are_joined_before_the_rest_is_imported(owner, fake, site):  # noqa: F811
    send(owner, "post", path(site, "/import"), {"months": 1})
    Job.objects.filter(kind=properties.JOIN_JOB).delete()
    assert jobs.run_next((properties.IMPORT_JOB,))
    queued = Job.objects.filter(status="queued").exclude(kind__in=jobs.ALERT_KINDS)
    waiting = queued.order_by("created").values_list("kind", flat=True)
    assert list(waiting) == [properties.JOIN_JOB, properties.IMPORT_JOB]


def test_a_pause_while_the_other_sources_are_listed_is_part_of_the_rest(owner, fake, site):  # noqa: F811
    fake.on_query = lambda b: error("quotaExceeded") if b["type"] == "image" else None
    row = fetch(owner, site)["properties"][0]
    assert (row["status"], row["stage"], row["days"]) == ("waiting", "rest", 1)


@pytest.mark.parametrize("split", [["page"], ["country", "device"]])
def test_a_day_google_drops_while_it_is_read_never_passes_for_whole(owner, fake, site, split):  # noqa: F811
    old = properties.first_day(properties.google_today(), 16)
    fake.rows[WWW][old] = [ROW]

    def drop(body: dict) -> None:
        if body["dimensions"] == split and body["startDate"] == str(old):
            fake.rows[WWW].pop(old, None)

    fake.on_query = drop
    row = fetch(owner, site, months=16)["properties"][0]
    assert row["status"] == "done"
    # Only what was read whole before it went, and its total, which came with the list.
    assert set(SearchPart.objects.filter(day=old).values_list("kind", flat=True)) == {"total"}
    assert SearchDay.objects.filter(day=old).exists() is (split == ["country", "device"])
    assert not SearchGap.objects.exists()


def test_stopping_in_the_rest_keeps_each_kind_whole_and_carries_on(owner, fake, site):  # noqa: F811
    def halt(body: dict) -> None:
        if body["dimensions"] == ["page", "query", "device"]:
            fake.on_query = lambda b: None
            send(owner, "post", path(site, "/stop"), {})

    fake.on_query = halt
    row = fetch(owner, site)["properties"][0]
    assert row["status"] == "stopped"
    assert not QueryDeviceDay.objects.exists()
    assert {p["kind"] for p in row["parts"] if p["days"]} == {
        "total",
        "property",
        "own-query",
        "own-query-device",
        "page",
        "hour",
        "hour-page",
    }
    fake.asked.clear()
    assert fetch(owner, site)["properties"][0]["status"] == "done"
    assert ("web", None, ("page", "country", "device")) not in kinds_asked(fake)


def test_what_google_cuts_short_is_marked_for_that_kind_alone(owner, fake, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(console, "PAGE_ROWS", 4)
    monkeypatch.setattr(console, "DAY_ROWS", 4)
    # Three rows by country, and four once split by device.
    fake.rows[WWW][D1] = [(f"{WWW}{n}", "a", "aus", 1, 2, 1.0, "MOBILE", ()) for n in range(3)] + [
        (f"{WWW}0", "a", "aus", 1, 2, 1.0, "DESKTOP", ())
    ]
    row = fetch(owner, site)["properties"][0]
    assert row["capped"] == 0
    capped = {(p["source"], p["kind"]) for p in row["parts"] if p["capped"]}
    assert capped == {("web", "page"), ("web", "query-device"), ("web", "query-split")}


def test_generative_ai_is_never_asked_for_before_it_began(owner, fake, site):  # noqa: F811
    fetch(owner, site, months=16)
    starts = {b["startDate"] for _s, b in fake.asked if b.get("scope")}
    assert starts == {str(kinds.AI_SINCE)}
    assert not SearchGap.objects.filter(kind="").exists()


def test_other_sources_count_an_address_once_across_properties(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {})
    fake.add(AU, {})
    row = (f"{AU}gutters", "a", "aus", 5, 50, 1.0)
    other = ("https://www.example.com/blog", "b", "aus", 1, 10, 1.0)
    fake.more = {
        (DOMAIN, "image", False): {D1: [row, other], D2: [row, other]},
        (AU, "image", False): {D2: [row]},
    }
    # Held for one source says nothing of another: this day of web search takes nothing away.
    fake.rows[AU][D1] = [row]
    site = site_for(owner)
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    ws = Workspace.objects.get()
    for model in (SourcePageDay, PageDeviceDay, SourceQueryDay, QueryDeviceDay):
        assert sums(figures.source_days(model, ws, site, Source.IMAGE)) == (12, 120), model


def test_an_address_seen_only_in_another_source_never_moves_a_pages_days(owner, fake):  # noqa: F811
    """A page's days count back from the newest held by a property that shows it in web search."""
    connect(owner, fake)
    old = D1 - timedelta(days=20)
    fake.add(WWW, {old: [ROW]})
    fake.add(DOMAIN, {D3: [(WWW, "b", "aus", 1, 2, 1.0)]})
    fake.more[(DOMAIN, "image", False)] = {D3: [ROW]}
    site = site_for(owner)
    use(owner, site, WWW, DOMAIN)
    fetch(owner, site)
    assert SearchAddress.objects.filter(address=GUIDE).count() == 2
    ws = Workspace.objects.get()
    when = timezone.now()
    page = Page.objects.create(workspace=ws, address=GUIDE, first_seen=when, last_seen=when)
    PageUrl.objects.create(
        workspace=ws, page=page, key="www.example.com/guide", host="www.example.com", path="/guide"
    )
    assert pages.of_pages(ws, [page.id])[page.id].last == old


def test_a_property_goes_with_days_that_only_other_sources_had(owner, fake, site):  # noqa: F811
    fake.more[(WWW, "discover", False)] = {D3: [(f"{WWW}only-discover", None, "aus", 1, 2, 1.0)]}
    fake.more[(WWW, "image", False)] = {D3: [ROW]}
    fetch(owner, site)
    assert SearchPart.objects.filter(day=D3).exists() and not SearchDay.objects.filter(day=D3).exists()
    use(owner, site)
    erase(owner)
    work()
    assert not Job.objects.filter(kind=properties.REMOVE_JOB, status="queued").exists()
    for model in (*SOURCE_FIGURES, SearchPart, SearchGap, SearchAddress, Property):
        assert not model.objects.exists(), model


def chosen(site: str, by: By = By.NOTHING, source: Source = Source.WEB, first=D1, last=D3):
    found = figures.site_figures(Workspace.objects.get(), site, source, by, first, last)
    return found.counted, sums(found.rows)


def test_a_split_says_when_it_leaves_rare_searches_out(owner, fake):  # noqa: F811
    site = overlapping(owner, fake)
    ws = Workspace.objects.get()

    def said() -> dict:
        found = {by: figures.site_figures(ws, site, Source.WEB, by, D1, D3) for by in By}
        return {by: (f.counted, f.partial) for by, f in found.items()}

    use(owner, site, DOMAIN)
    fetch(owner, site)
    page = Counted.PAGE
    assert said() == {by: (page, by != By.NOTHING) for by in By}
    # The property's own by country and device names no page, so it is whole.
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    own = Counted.PROPERTY
    assert said() == {by: (own, by in (By.QUERY_COUNTRY, By.QUERY_DEVICE)) for by in By}


TWO = [
    # One search shows two of its pages: once for the property, twice by page.
    (f"{AU}a", "gutter guard", "aus", 1, 10, 2.0, "MOBILE", ("VIDEO",)),
    (f"{AU}b", "gutter guard", "aus", 1, 10, 4.0, "MOBILE", ()),
]
BLOG = ("https://www.example.com/blog", "blog", "aus", 5, 50, 1.0, "MOBILE", ())


@pytest.fixture
def once(fake):  # noqa: F811
    """Google counting by property: half of what the same rows are by page, in `TWO`."""

    def answer(body):
        if {"page", "searchAppearance"} & set(body["dimensions"]) or "dimensionFilterGroups" in body:
            return None
        fake.on_query = lambda b: None
        url = f"{console.BASE}/{quote(fake.asked[-1][0], safe='')}/searchAnalytics/query"
        said = fake.answer(
            None,
            httpx.Request("POST", url, json=body, headers={"authorization": "Bearer ya29.sentinel"}),
        )
        fake.on_query = answer
        fake.asked.pop()
        if said.status_code != 200:
            return said
        halved = [
            {**r, "clicks": r["clicks"] // 2, "impressions": r["impressions"] // 2}
            for r in said.json().get("rows", [])
        ]
        return httpx.Response(200, json={"rows": halved})

    fake.on_query = answer


def overlapping(owner, fake, *more) -> str:  # noqa: F811
    connect(owner, fake)
    for url in (DOMAIN, AU):
        fake.add(url, {D1: [*TWO, *(more if url == DOMAIN else ())]})
        for name, spec in kinds.SOURCES.items():
            if name != Source.WEB:
                fake.more[url, spec.feed.type, spec.feed.ai] = {D1: [*TWO, *(more if url == DOMAIN else ())]}
    return site_for(owner, AU)


@pytest.mark.usefixtures("once")
def test_a_sites_totals_are_its_own_propertys_and_never_two_added_together(owner, fake):  # noqa: F811
    site = overlapping(owner, fake, BLOG)
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    ws = Workspace.objects.get()
    for source, spec in kinds.SOURCES.items():
        for by in By:
            named = Kind.OWN_QUERY in spec.kinds and not spec.feed.ai
            if by in (By.QUERY_COUNTRY, By.QUERY_DEVICE) and not named:
                assert chosen(site, by, source) == (Counted.PAGE, (None, None)), (source, by)
            else:
                assert chosen(site, by, source) == (Counted.PROPERTY, (1, 10)), (source, by)
        # Search appearance is only had by page, and here too an address is counted once.
        shown = figures.source_days(AppearanceDay, ws, site, source)
        assert sums(shown) == ((1, 10) if Kind.APPEARANCE in spec.kinds else (None, None)), source
        # What each property says of itself is all still there.
        for url, own in ((DOMAIN, (3, 35)), (AU, (1, 10))):
            prop = Property.objects.get(site_url=url)
            for model in (PropertyTotal, PropertyDay):
                assert sums(figures.property_totals(model, ws, prop.id, source)) == own, (source, url)
            if Kind.OWN_QUERY in spec.kinds and not spec.feed.ai:
                named = figures.property_totals(OwnQueryDay, ws, prop.id, source)
                assert sums(named) == own, (source, url)


@pytest.mark.usefixtures("once")
def test_a_property_that_is_more_than_the_site_is_never_its_total(owner, fake):  # noqa: F811
    site = overlapping(owner, fake, BLOG)
    use(owner, site, DOMAIN)
    fetch(owner, site)
    for source, spec in kinds.SOURCES.items():
        assert chosen(site, By.NOTHING, source) == (Counted.PAGE, (2, 20)), source
        if Kind.QUERY_DEVICE in spec.kinds:
            assert chosen(site, By.QUERY_DEVICE, source) == (Counted.PAGE, (2, 20)), source


@pytest.mark.usefixtures("once")
def test_the_same_site_counts_by_page_for_a_day_its_own_property_lacks(owner, fake):  # noqa: F811
    site = overlapping(owner, fake)
    fake.rows[DOMAIN][D2] = TWO
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    assert chosen(site, last=D1) == (Counted.PROPERTY, (1, 10))
    # The domain fills in D2, so both days are counted one way.
    assert chosen(site) == (Counted.PAGE, (4, 40))
    assert chosen(site, first=D3) == (Counted.PAGE, (None, None))
    # Still so while the domain has only the pages of that day and none of its searches.
    SearchPart.objects.filter(day=D2, kind="query-device").delete()
    QueryDeviceDay.objects.filter(day=D2).delete()
    assert chosen(site, By.QUERY_DEVICE)[0] == Counted.PAGE


@pytest.mark.usefixtures("once")
def test_one_kind_not_in_yet_is_never_passed_off_as_whole(owner, fake):  # noqa: F811
    site = overlapping(owner, fake)
    use(owner, site, AU)
    fetch(owner, site)
    assert chosen(site, By.QUERY_COUNTRY) == (Counted.PROPERTY, (1, 10))
    SearchPart.objects.filter(kind="own-query").delete()
    assert chosen(site, By.QUERY_COUNTRY) == (Counted.PAGE, (2, 20))
    assert chosen(site, By.QUERY_DEVICE) == (Counted.PROPERTY, (1, 10))


@pytest.mark.usefixtures("once")
def test_a_day_only_search_appearance_shows_is_never_dropped_without_a_word(owner, fake):  # noqa: F811
    site = overlapping(owner, fake)
    use(owner, site, DOMAIN, AU)
    fake.more[DOMAIN, "image", False][D2] = [(*BLOG[:7], ("AMP_BLUE_LINK",))]
    fetch(owner, site)
    # The other property's day has nothing of the site's.
    assert chosen(site, source=Source.IMAGE) == (Counted.PROPERTY, (1, 10))
    named = AppearanceDay.objects.filter(day=D2, source="image")
    assert named.exists()
    named.update(address=SearchAddress.objects.get(property__site_url=DOMAIN, address=f"{AU}b"))
    assert chosen(site, source=Source.IMAGE)[0] == Counted.PAGE
    assert chosen(site, source=Source.IMAGE, last=D1) == (Counted.PROPERTY, (1, 10))


@pytest.mark.usefixtures("once")
def test_a_site_with_http_pages_is_more_than_its_https_property(owner, fake):  # noqa: F811
    site = overlapping(owner, fake)
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    assert chosen(site) == (Counted.PROPERTY, (1, 10))
    fake.rows[DOMAIN][D2] = [("http://www.example.com/au/old", "x", "aus", 1, 2, 1.0)]
    fetch(owner, site)
    # With that day in from both, only the page tells.
    fake.rows[AU][D2] = TWO
    fetch(owner, site)
    assert chosen(site) == (Counted.PAGE, (5, 42))
    assert chosen(site, last=D1) == (Counted.PROPERTY, (1, 10))


@pytest.mark.usefixtures("once")
@pytest.mark.parametrize("source", [Source.WEB, Source.IMAGE])
def test_an_http_page_only_search_appearance_names_is_still_a_sign_of_one(owner, fake, source):  # noqa: F811
    old = ("http://www.example.com/au/old", "x", "aus", 1, 2, 1.0, "MOBILE", ("AMP_BLUE_LINK",))
    site = overlapping(owner, fake, old)
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    # As when Google refused the domain's pages and searches and gave the rest.
    given = (PageDay, QueryDay, SourcePageDay, PageDeviceDay, SourceQueryDay, QueryDeviceDay)
    for model in (*given, QuerySplitDay, HourPage):
        model.objects.filter(address__address__startswith="http://").delete()
    assert chosen(site, source=source) == (Counted.PAGE, (2, 20))
    # Nor does a property for them change that, when Google left the page out of what it gave.
    ws, holder = Workspace.objects.get(), Property.objects.get(site_url=DOMAIN)
    narrow = Property.objects.create(workspace=ws, site_url="http://www.example.com/au/", level=holder.level)
    SiteProperty.objects.create(workspace=ws, site_id=site, property=narrow)
    for part in SearchPart.objects.filter(property=holder):
        part.pk, part.property = None, narrow
        part.save(force_insert=True)
    assert chosen(site, source=source) == (Counted.PAGE, (2, 20))
    for model in (AppearanceDay, AppearanceSplitDay, AppearanceQueryDay):
        model.objects.filter(address__address__startswith="http://").delete()
    assert chosen(site, source=source) == (Counted.PROPERTY, (1, 10))


@pytest.mark.parametrize(
    ("url", "scopes", "same"),
    [
        ("https://a.com/au/", ["a.com/au/"], True),
        ("https://a.com/au/", ["a.com/au"], True),
        ("https://a.com/au", ["a.com/au"], False),
        ("https://a.com/au/", ["a.com/"], False),
        ("https://a.com/", ["a.com/au/"], False),
        ("https://a.com/", ["a.com/", "a.com/au/"], True),
        ("https://a.com/", ["a.com/", "b.com/"], False),
        ("https://a.com/", ["a.com/", "-a.com/blog/"], False),
        ("https://a.com/au/", ["a.com/au/", "-a.com/blog/"], True),
        ("https://a.com/au/", ["a.com/au/", "-a.com/"], False),
        ("https://a.com/au/", ["a.com/au/", "a.com/us/shop/", "b.com/", "-a.com/us/", "-b.com/"], True),
        ("https://a.com/au/", ["a.com/au/", "a.com/us", "-a.com/us/"], False),
        ("https://www.a.com/", ["a.com/"], False),
        ("sc-domain:a.com", ["a.com/"], False),
    ],
)
def test_which_properties_are_the_same_part_of_the_web_as_a_site(url, scopes, same):
    def scope(text: str) -> SiteScope:
        host, slash, path = text.lstrip("-").partition("/")
        return SiteScope(host=host, path=slash + path, kind="exclude" if text[0] == "-" else "include")

    assert figures._same_folder(url, [scope(s) for s in scopes]) is same


def test_searches_of_the_whole_property_are_kept_beside_those_by_page(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    ws, own = Workspace.objects.get(), Property.objects.get()
    named = figures.property_totals(OwnQueryDay, ws, own.id, Source.WEB)
    assert list(named.values_list("query__query", "country", "clicks", "impressions")) == [
        ("gutter guard", "aus", 4, 90)
    ]
    split = figures.property_totals(OwnQueryDeviceDay, ws, own.id, Source.WEB)
    assert dict(split.values_list("device", "impressions")) == {"mobile": 80, "desktop": 10}
    asked = [b for _s, b in fake.asked if b["dimensions"] in (["query", "country"], ["query", "device"])]
    assert len(asked) == 2 and all(b["aggregationType"] == "byProperty" for b in asked)


# --- days with nothing in them (docs/decisions/0117) ------------------------------------------


def quiet_days(fake, days, type_="image") -> None:  # noqa: F811
    """Have Google list these days of a source with nothing in them, as it does."""
    zero = [{"keys": [str(d)], "clicks": 0, "impressions": 0, "position": 0} for d in sorted(days)]
    row = {"keys": [str(D1)], "clicks": 1, "impressions": 2, "position": 1}

    def answer(body: dict) -> httpx.Response | None:
        if (body["type"], body["dimensions"], body.get("scope")) != (type_, ["date"], None):
            return None
        within = [r for r in (*zero, row) if body["startDate"] <= r["keys"][0] <= body["endDate"]]
        return httpx.Response(200, json={"rows": within})

    fake.more[(WWW, type_, False)] = {**dict.fromkeys(days, []), D1: [ROW]}
    fake.on_query = answer


def kept_parts() -> set[tuple]:
    return set(SearchPart.objects.values_list("source", "kind", "day", "capped", "short"))


def image_asked(fake) -> dict[date, int]:  # noqa: F811
    """How many splits of images were asked for, by day, hours aside."""
    found: dict[date, int] = {}
    for _site, body in fake.asked:
        if body["type"] == "image" and body["dimensions"] != ["date"] and "hour" not in body["dimensions"]:
            day = date.fromisoformat(body["startDate"])
            found[day] = found.get(day, 0) + 1
    return found


def test_a_day_with_nothing_in_it_is_held_without_asking(owner, fake, site, monkeypatch):  # noqa: F811
    empty = [D1 - timedelta(days=n) for n in (12, 11, 10)]
    quiet_days(fake, empty)
    row = fetch(owner, site)["properties"][0]
    asked = image_asked(fake)
    # The first is asked for, to hear that Google gives each kind, and then only a day with figures.
    assert set(asked) == {empty[0], D1}
    held = kept_parts()
    assert row["status"] == "done"
    # Nothing is left to ask for, now or later.
    fake.asked.clear()
    fetch(owner, site)
    assert not image_asked(fake) and kept_parts() == held
    # Asking for all of it, as before, comes to the same.
    figures_held = {m: m.objects.filter(source="image").count() for m in SOURCE_FIGURES}
    SearchPart.objects.filter(source="image").exclude(kind="total").delete()
    for model in SOURCE_FIGURES:
        if model is not PropertyTotal:
            model.objects.filter(source="image").delete()
    monkeypatch.setattr(importing, "_empty", lambda *a: set())
    fetch(owner, site)
    assert set(image_asked(fake)) == {*empty, D1} and kept_parts() == held
    assert {m: m.objects.filter(source="image").count() for m in SOURCE_FIGURES} == figures_held


def test_a_day_is_asked_for_when_nothing_in_it_is_not_certain(owner, fake, site):  # noqa: F811
    today = properties.google_today()
    edge = properties.first_day(today, properties.MONTHS_MAX) + timedelta(days=1)
    first, second, third = (D1 - timedelta(days=n) for n in (12, 11, 10))
    new = today - timedelta(days=figures.SETTLED - 1)
    quiet_days(fake, [edge, first, second, third, new])
    fetch(owner, site, months=16)
    # At the edge of what Google keeps, and while the day is new. `first` only for branded searches, which
    # Google hadn't begun to tell apart at the edge.
    asked = image_asked(fake)
    assert set(asked) == {edge, first, D1, new} and asked[first] == len(kinds.BRAND)
    # And when an earlier import was told of figures.
    PropertyTotal.objects.filter(source="image", day=second).update(clicks=3, impressions=9)
    SearchPart.objects.filter(source="image").exclude(kind="total").exclude(day=D1).delete()
    fake.asked.clear()
    fetch(owner, site, months=16)
    assert set(image_asked(fake)) == {edge, second, new}


def test_hours_of_a_day_with_nothing_in_it_are_still_asked_for(owner, fake, site):  # noqa: F811
    today = properties.google_today()
    recent = [today - timedelta(days=n) for n in (8, 7)]
    quiet_days(fake, recent)
    fetch(owner, site)
    hours = [b["startDate"] for _s, b in fake.asked if b["type"] == "image" and b["dimensions"] == ["hour"]]
    assert {str(d) for d in recent} <= set(hours)


def test_a_kind_google_refuses_is_not_held_for_days_with_nothing_in_them(owner, fake, site):  # noqa: F811
    empty = [D1 - timedelta(days=n) for n in range(10, 16)]
    quiet_days(fake, empty)
    listed = fake.on_query
    fake.on_query = lambda b: (
        error("invalidParameter", 400)
        if b["type"] == "image" and b["dimensions"] == ["query", "country"]
        else listed(b)
    )
    fetch(owner, site)
    assert not SearchPart.objects.filter(source="image", kind="own-query").exists()
    gap = SearchGap.objects.get(source="image", kind="own-query")
    assert (gap.times, gap.why) == (importing.GAP_TIMES, "refused") and gap.until
    # One given before and refused by now: the empty days it is held for don't take the refusal back.
    SearchPart.objects.create(
        workspace=gap.workspace,
        property=gap.property,
        source="image",
        kind="own-query",
        day=empty[0],
        imported=timezone.now(),
        capped=False,
    )
    fetch(owner, site)
    held = SearchPart.objects.filter(source="image", kind="own-query")
    assert set(held.values_list("day", flat=True)) == set(empty)
    assert SearchGap.objects.get(source="image", kind="own-query").times == 1
