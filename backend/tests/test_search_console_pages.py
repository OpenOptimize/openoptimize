"""Joining Search Console figures to a site's pages and their profiles: docs/decisions/0072.
Every address, query and number here is made up."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import transaction
from django.utils import timezone

from accounts.models import hold_workspace
from briefs import jobs
from engine import profile as profiling
from engine.profile import Search
from googledata import figures, importing, joining, pages, properties
from googledata.models import PageDay, Property, QueryDay, SearchAddress, SearchDay, SearchQuery, SiteProperty
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_site_index import by_path, fixture_site, profiles, read  # noqa: F401 - a fixture
from .test_site_pages import addresses_found, find, make_site, site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

SITE = "https://example.com/"
FLIGHTS = "https://example.com/au/flights"
NEWEST = date(2026, 3, 31)


def hold(site: dict, site_url: str, days: dict) -> Property:
    """Figures as an import leaves them: day -> [(address, query, clicks, impressions, position)].
    A query of None is a row Google gives for the page alone."""
    row = Site.objects.get(id=site["id"])
    with transaction.atomic():
        hold_workspace(row.workspace_id)
        Site.objects.select_for_update(no_key=True).get(id=row.id)
        prop, _ = Property.objects.get_or_create(
            workspace=row.workspace, site_url=site_url, defaults={"level": "workspace"}
        )
        SiteProperty.objects.get_or_create(workspace=row.workspace, site=row, property=prop)
    own = {"workspace_id": row.workspace_id, "property_id": prop.id}
    for day, rows in days.items():
        texts = {r[0] for r in rows}
        at = importing._numbers(SearchAddress, prop.id, row.workspace_id, texts, importing._address)
        asked = {r[1] for r in rows if r[1] is not None}
        said = importing._numbers(SearchQuery, prop.id, row.workspace_id, asked, lambda q: {"query": q})
        totals: dict = {}
        for address, query, clicks, impressions, position in rows:
            figures = {"clicks": clicks, "impressions": impressions, "position": position}
            named = {**own, "address_id": at[address], "day": day, "country": "aus"}
            if query is None:
                totals[address] = {**named, **figures}
            else:
                QueryDay.objects.create(**named, **figures, query_id=said[query])
                total = totals.setdefault(address, {**named, "clicks": 0, "impressions": 0, "position": 0})
                total["position"] = max(total["position"], position)
                total["clicks"] += clicks
                total["impressions"] += impressions
        PageDay.objects.bulk_create([PageDay(**t) for t in totals.values()])
        SearchDay.objects.create(**own, day=day, imported=timezone.now(), capped=False)
    return prop


def join(site: dict) -> None:
    row = Site.objects.get(id=site["id"])
    properties.queue_join(row.workspace, [row.id])
    while jobs.run_next((properties.JOIN_JOB,)):
        pass


def unmatched(client, site: dict, query: str = "") -> dict:
    response = client.get(f"/api/sites/{site['id']}/search-console/unmatched{query}")
    assert response.status_code == 200, response.content
    return response.json()


def searches(page: Page) -> dict[str, dict]:
    return {a["text"]: a for a in page.profile["anchors"] if "search" in a["sources"]}


# --- the rule for searches ------------------------------------------------------------


def found(text: str, clicks: int = 1, impressions: int = 10, position: str = "2") -> Search:
    return Search(text, clicks, impressions, Decimal(position))


def test_which_searches_count():
    kept = profiling.top_searches(
        [
            found("too rare", 0, 9),
            found("seen enough", 0, 10),
            found("clicked once", 1, 1),
            found("x" * 121, 5),
            found("site:example.com flights", 5),
            found("https://example.com/au", 5),
            found("www.example.com", 5),
            found("2026", 5),
            found("best time: july", 5),
            found("  ", 5),
        ]
    )
    assert [s.text for s in kept] == ["best time: july", "clicked once", "seen enough"]


def test_searches_that_read_the_same_are_one_and_join_the_pages_own_phrase():
    own = [{"text": "Cheap flights to Bali", "sources": ["title", "h1"]}]
    rows = [
        found("bali hotel", 3, 30, "1"),
        found("bali hotels", 5, 10, "5"),
        found("cheap flights to bali", 2, 20, "3"),
    ]
    (out,) = profiling.with_searches([(own, rows)])
    (again,) = profiling.with_searches([(own, rows[::-1])])
    assert out == again
    assert out == [
        {
            "text": "Cheap flights to Bali",
            "sources": ["title", "h1", "search"],
            "clicks": 2,
            "impressions": 20,
            "position": 3.0,
        },
        {"text": "bali hotels", "sources": ["search"], "clicks": 8, "impressions": 40, "position": 2.0},
    ]
    # Old searches go when the figures do, and the page's own phrases stay.
    assert profiling.with_searches([(out, [])]) == [own]


def test_a_page_keeps_its_top_twenty_searches():
    words = ["ant", "bee", "cat", "dog", "elk", "fox", "gnu", "hen", "ibis", "jay", "kiwi", "lynx", "mole"]
    rows = [found(f"{w} {end}", n) for n, w in enumerate(words, 1) for end in ("tours", "food")]
    (out,) = profiling.with_searches([([], rows)])
    assert len(out) == profiling.MAX_SEARCHES and out[0]["text"] == "mole food"


# --- profiles -------------------------------------------------------------------------


def test_a_pages_searches_and_figures_join_its_profile(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    before = by_path("/au/flights").profile
    assert before["search"] is None
    first = NEWEST - timedelta(days=89)
    hold(
        site,
        SITE,
        {
            NEWEST: [(FLIGHTS, "bali flight sale", 4, 40, 2.0), (f"{FLIGHTS}#deals", None, 1, 60, 7.0)],
            first: [("http://example.com/au/flights", "Cheap flights to Bali", 2, 20, 3.0)],
            first - timedelta(days=1): [(FLIGHTS, "too long ago", 9, 90, 1.0)],
        },
    )
    join(site)
    page = by_path("/au/flights")
    assert page.profile["search"] == {
        "first": str(first),
        "last": str(NEWEST),
        "clicks": 7,
        "impressions": 120,
        "position": 4.7,
    }
    assert set(searches(page)) == {"bali flight sale", "Cheap flights to Bali"}
    assert searches(page)["Cheap flights to Bali"]["sources"] == ["title", "h1", "search"]
    # Its own words and terms are as they were, and other pages are untouched.
    assert page.profile["terms"] == before["terms"]
    assert by_path("/au/cars").profile["search"] is None
    # Reading the pages again builds the same profile.
    joined = profiles()
    read(client, site, "?again=true")
    assert profiles() == joined
    Page.objects.update(profile={}, profile_version=None, etag="")
    read(client, site)
    assert profiles() == joined


def test_the_same_figures_give_the_same_profile_whatever_order_they_came_in(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    rows = [
        (FLIGHTS, f"flight {w}", c, 11, p)
        for w, c, p in (("sale", 2, 1.1), ("deal", 2, 3.3), ("map", 1, 7.7))
    ]
    days = [NEWEST - timedelta(days=n) for n in range(5)]
    hold(site, SITE, {d: rows for d in days})
    join(site)
    first = profiles()
    for model in (QueryDay, PageDay, SearchDay, SearchAddress, SearchQuery):
        model.objects.all().delete()
    hold(site, SITE, {d: rows[::-1] for d in days[::-1]})
    join(site)
    assert profiles() == first and by_path("/au/flights").profile["search"]["clicks"] == 25


def test_figures_for_an_old_address_belong_to_the_page_that_has_it_now(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    page = by_path("/au/flights")
    PageUrl.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        key="example.com/au/old-flights",
        host="example.com",
        path="/au/old-flights",
        kind="former",
    )
    key = importing._address("https://example.com/au/old-flights")["key"]
    PageUrl.objects.filter(kind="former").update(key=key)
    hold(site, SITE, {NEWEST: [("https://example.com/au/old-flights", "flight sale", 3, 30, 2.0)]})
    join(site)
    assert by_path("/au/flights").profile["search"]["clicks"] == 3
    assert unmatched(client, site)["total"] == 0


def test_a_marked_page_gets_no_profile_from_its_figures(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    Page.objects.filter(address=FLIGHTS).update(mark="noindex", profile={}, profile_version=None)
    hold(site, SITE, {NEWEST: [(FLIGHTS, "flight sale", 3, 30, 2.0)]})
    join(site)
    page = by_path("/au/flights")
    assert page.profile == {} and page.profile_version is None


def test_a_profile_from_before_searches_gains_them_without_being_read_again(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    for page in Page.objects.all():
        old = {k: v for k, v in page.profile.items() if k != "search"}
        Page.objects.filter(id=page.id).update(profile={**old, "version": 1}, profile_version=1)
    join(site)
    for page in Page.objects.all():
        assert page.profile["version"] == page.profile_version == profiling.PROFILE_VERSION
        assert page.profile["search"] is None


def test_a_profile_written_while_figures_were_read_is_done_again(fixture_site, monkeypatch):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    hold(site, SITE, {NEWEST: [(FLIGHTS, "flight sale", 3, 30, 2.0)]})
    of_pages, calls = pages.of_pages, []

    def meanwhile(workspace, ids):
        out = of_pages(workspace, ids)
        if not calls:
            page = by_path("/au/flights")
            Page.objects.filter(id=page.id).update(profile={**page.profile, "words": 12345})
        calls.append(ids)
        return out

    monkeypatch.setattr(joining.pages, "of_pages", meanwhile)
    join(site)
    page = by_path("/au/flights")
    assert calls[1] == [page.id]
    assert page.profile["words"] == 12345 and page.profile["search"]["clicks"] == 3


def test_a_page_in_two_properties_is_counted_once_and_loses_what_a_dropped_one_gave(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    rows = {NEWEST: [(FLIGHTS, "flight sale", 3, 30, 2.0)]}
    hold(site, SITE, rows)
    hold(site, "sc-domain:example.com", rows)
    join(site)
    assert by_path("/au/flights").profile["search"]["clicks"] == 3
    shown = client.get(f"/api/sites/{site['id']}/search-console").json()["properties"]
    seen = [{"id": p["id"], "level": p["level"]} for p in shown]
    body = {"properties": [], "seen": seen}
    assert send(client, "put", f"/api/sites/{site['id']}/search-console", body).status_code == 200
    while jobs.run_next((properties.JOIN_JOB,)):
        pass
    page = by_path("/au/flights")
    assert page.profile["search"] is None and not searches(page)


# --- the site -------------------------------------------------------------------------


def test_a_site_shows_its_last_28_days(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    path = f"/api/sites/{site['id']}/search-console/figures"
    assert client.get(path).json() == {"first": None, "last": None, "clicks": 0, "impressions": 0}
    first = NEWEST - timedelta(days=27)
    hold(
        site,
        SITE,
        {
            NEWEST: [(FLIGHTS, "a", 1, 10, 1.0), ("https://example.com/nz/", "a", 50, 500, 1.0)],
            first: [(FLIGHTS, "a", 2, 20, 1.0)],
            first - timedelta(days=1): [(FLIGHTS, "a", 4, 40, 1.0)],
        },
    )
    assert client.get(path).json() == {
        "first": str(first),
        "last": str(NEWEST),
        "clicks": 3,
        "impressions": 30,
    }


def test_addresses_that_match_no_page_are_listed_with_why(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    Site.objects.filter(id=site["id"]).update(exclude=["/private/"])
    page = by_path("/au/cars")
    Page.objects.filter(id=page.id).update(address="https://example.com/nz/cars")
    SitePage.objects.filter(page=page).delete()
    hold(
        site,
        SITE,
        {
            NEWEST: [
                (FLIGHTS, "a", 9, 90, 1.0),
                ("https://example.com/au/new", "a", 5, 50, 2.0),
                ("https://example.com/au/private/x", "a", 4, 40, 1.0),
                ("https://example.com/au/cars", "a", 3, 30, 1.0),
                ("android-app://com.example/x", "a", 2, 20, 1.0),
                ("https://example.com/au/seen", "a", 0, 10, 8.0),
                ("https://example.com/nz/", "a", 7, 70, 1.0),
            ]
        },
    )
    shown = unmatched(client, site)
    assert [(r["address"], r["clicks"], r["why"]) for r in shown["rows"]] == [
        ("https://example.com/au/new", 5, "not-yet"),
        ("https://example.com/au/private/x", 4, "left-out"),
        ("https://example.com/au/cars", 3, "leads-elsewhere"),
        ("android-app://com.example/x", 2, "not-a-page"),
        ("https://example.com/au/seen", 0, "no-clicks"),
    ]
    assert (shown["total"], shown["outside"]) == (5, 1)
    assert unmatched(client, site, "?offset=4")["rows"] == shown["rows"][4:]
    join(site)
    assert "https://example.com/au/new" in addresses_found()
    assert [r["why"] for r in unmatched(client, site)["rows"]] == [
        "left-out",
        "leads-elsewhere",
        "not-a-page",
        "no-clicks",
    ]


def test_a_page_with_clicks_stays_after_finding_pages_again(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    new = "https://example.com/au/new"
    hold(site, SITE, {NEWEST: [(new, "a", 5, 50, 2.0), ("https://example.com/nz/x", "a", 5, 50, 2.0)]})
    join(site)
    assert new in addresses_found() and "https://example.com/nz/x" not in addresses_found()
    find(client, site)
    assert new in addresses_found()
    # Without the clicks it is on no list Google or the sitemap gives, so it goes.
    PageDay.objects.update(clicks=0)
    find(client, site)
    assert new not in addresses_found()


def test_a_site_busy_with_its_pages_is_joined_later(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST: [("https://example.com/au/new", "a", 5, 50, 2.0)]})
    Site.objects.filter(id=site["id"]).update(find_status="queued")
    join(site)
    assert "https://example.com/au/new" not in addresses_found()
    waiting = jobs.Job.objects.get(kind=properties.JOIN_JOB, status="queued")
    assert waiting.payload["site_ids"] == [site["id"]] and waiting.run_after > timezone.now()
    Site.objects.filter(id=site["id"]).update(find_status="done")
    jobs.Job.objects.filter(id=waiting.id).update(run_after=timezone.now())
    while jobs.run_next((properties.JOIN_JOB,)):
        pass
    assert "https://example.com/au/new" in addresses_found()


def test_a_property_dropped_while_it_was_joined_leaves_nothing_behind(fixture_site, monkeypatch):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    new = "https://example.com/au/new"
    hold(site, SITE, {NEWEST: [(FLIGHTS, "flight sale", 3, 30, 2.0), (new, "a", 5, 50, 2.0)]})

    def dropped_after(name: str) -> None:
        real = getattr(pages, name)

        def then_dropped(*args):
            out = real(*args)
            with transaction.atomic():
                SiteProperty.objects.all().delete()
            return out

        monkeypatch.setattr(joining.pages, name, then_dropped)

    dropped_after("of_pages")
    row = Site.objects.get(id=site["id"])
    joining.refresh(row.workspace_id, pages.profiled(row.workspace_id))
    assert by_path("/au/flights").profile["search"] is None
    hold(site, SITE, {})
    dropped_after("clicked")
    join(site)
    assert new not in addresses_found()
    assert client.get(f"/api/sites/{site['id']}/search-console").json()["joining"] is True


def test_a_property_dropped_while_pages_were_found_adds_none_of_its_own(fixture_site, monkeypatch):  # noqa: F811
    client, site, _, _ = fixture_site
    new = "https://example.com/au/new"
    hold(site, SITE, {NEWEST: [(new, "a", 5, 50, 2.0)]})
    real = pages.clicked

    def then_dropped(*args):
        out = real(*args)
        with transaction.atomic():
            SiteProperty.objects.all().delete()
        return out

    monkeypatch.setattr(pages, "clicked", then_dropped)
    assert find(client, site)["find_status"] == "done"
    assert new not in addresses_found() and FLIGHTS in addresses_found()


def test_a_day_imported_while_a_page_is_read_counts_for_neither_its_totals_nor_its_searches(
    fixture_site,  # noqa: F811
    monkeypatch,
):
    client, site, _, _ = fixture_site
    read(client, site)
    hold(site, SITE, {NEWEST: [(FLIGHTS, None, 1, 10, 2.0), (FLIGHTS, "flight sale", 1, 10, 2.0)]})
    real = figures.workspace_days

    def then_imported(model, *args):
        if model is QueryDay:
            hold(site, SITE, {NEWEST - timedelta(days=1): [(FLIGHTS, "flight sale", 5, 50, 2.0)]})
        return real(model, *args)

    monkeypatch.setattr(figures, "workspace_days", then_imported)
    row = by_path("/au/flights")
    got = pages.of_pages(row.workspace_id, [row.id])[row.id]
    assert (got.clicks, [s.clicks for s in got.searches]) == (2, [1])


def test_properties_that_share_no_address_are_not_weighed_against_each_other():
    for narrower, broader, shared in (
        ("https://www.example.com/au/", "https://www.example.com/", True),
        ("https://www.example.com/", "sc-domain:example.com", True),
        ("sc-domain:au.example.com", "sc-domain:example.com", True),
        ("https://www.example.com/au/", "https://www.example.com/nz/", False),
        ("https://notexample.com/", "sc-domain:example.com", False),
        ("http://www.example.com/", "https://www.example.com/", False),
    ):
        assert figures._overlap(narrower, broader) is shared, (narrower, broader)


def test_an_average_position_keeps_its_decimals(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST: [("https://example.com/au/seen", None, 0, 30, 1.250033)]})
    assert unmatched(client, site)["rows"][0]["position"] == 1.3


def test_another_workspaces_figures_never_reach_a_page(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    mine = Site.objects.get(id=site["id"]).workspace
    other = type(mine).objects.create(name="Other", organisation=mine.organisation)
    theirs = Site.objects.create(workspace=other, name="Theirs", home=SITE)
    hold({"id": str(theirs.id)}, SITE, {NEWEST: [(FLIGHTS, "secret plan", 5, 50, 2.0)]})
    join(site)
    assert by_path("/au/flights").profile["search"] is None
    assert unmatched(client, site) == {"total": 0, "outside": 0, "rows": []}


def test_an_import_queues_the_join(fixture_site):  # noqa: F811
    _, site, _, _ = fixture_site
    prop = hold(site, SITE, {})
    row = Site.objects.get(id=site["id"])
    assert properties.users_of(row.workspace, [prop.id]) == [row.id]
    assert properties.JOIN_JOB in jobs.LONG_KINDS and properties.JOIN_JOB in jobs.HANDLERS


def test_the_home_of_two_sites_is_profiled_from_both_their_properties(place, fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    second = make_site(client, name="Second", home="https://example.com/au/flights")
    hold(second, FLIGHTS, {NEWEST: [(FLIGHTS, "flight sale", 3, 30, 2.0)]})
    join(site)
    assert by_path("/au/flights").profile["search"]["clicks"] == 3
