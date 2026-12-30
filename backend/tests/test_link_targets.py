"""The pages of its site a brief's draft could link to: docs/decisions/0122. Every site, query and
number here is made up."""

import json
from datetime import timedelta

import pytest
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import Workspace, hold_workspace
from briefs import links
from briefs.models import Brief, Draft, LinkTargets, ShareLink
from engine import scorer
from googledata.models import Property, QueryDay, SearchDay
from publishing.models import Publication, PublishConnection
from sites.models import Page, PageKeyword, PageUrl, Site, SitePage

from .helpers import send
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold, join
from .test_site_index import by_path, fixture_site, read  # noqa: F401 - a fixture
from .test_site_pages import make_site, site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture
from .test_workspace_export_delete import _export

pytestmark = pytest.mark.django_db(transaction=True)

TERMS = ("bali", "bali hotels", "car hire", "cheap flights")


def data(*terms: str, keyword: str = "bali holidays") -> dict:
    return {
        "keyword": keyword,
        "keywordTokens": keyword.split(),
        "terms": [
            {"id": t.replace(" ", "-"), "term": t, "variants": [t], "weight": 1, "min": 1, "max": 3}
            for t in terms
        ],
        "weights": {"coverage": 50, "usage": 20, "structure": 30},
        "checks": [],
        "competitors": [],
    }


@pytest.fixture
def ready(place, fixture_site):  # noqa: F811
    """The guest's brief, written for a site whose three pages have been read."""
    client, site, *_ = fixture_site
    read(client, site)
    brief = place["briefs"]["mine"]
    Brief.objects.filter(id=brief.id).update(site_id=site["id"], data=data(*TERMS), status="ready")
    return client, site, Brief.objects.get(id=brief.id)


def at(brief: Brief) -> str:
    return f"/api/briefs/{brief.id}/link-targets"


def got(client: Client, brief: Brief) -> dict:
    response = client.get(at(brief))
    assert response.status_code == 200, response.content
    return response.json()


def paths(said: dict) -> set[str]:
    return {t["address"].removeprefix("https://example.com/au/") for t in said["targets"]}


def skip(client: Client, brief: Brief, address: str, skipped: bool = True):
    body = {"address": address, "skipped": skipped}
    return send(client, "put", f"/api/briefs/{brief.id}/draft/links-skipped", body)


@pytest.fixture
def made(monkeypatch):
    """Each time the scorer was asked for a list."""
    calls = []
    real = scorer.link_targets
    monkeypatch.setattr(scorer, "link_targets", lambda *a: calls.append(a) or real(*a))
    return calls


def test_a_brief_with_a_site_gets_its_pages_and_keeps_them(ready, made):
    client, site, brief = ready
    said = got(client, brief)
    assert (said["state"], said["read"], said["related"]) == ("ready", 3, 3)
    assert said["site"] == {"id": site["id"], "name": site["name"], "home": site["home"]}
    assert paths(said) == {"flights", "hotels", "cars"}
    hotels = next(t for t in said["targets"] if t["address"].endswith("hotels"))
    assert hotels["title"] == "Bali hotels" and hotels["phrases"][0]["source"] == "title"
    assert got(client, brief) == said and len(made) == 1
    assert LinkTargets.objects.get().workspace_id == brief.workspace_id


def test_the_list_is_made_again_when_anything_it_came_from_changes(ready, made):
    client, site, brief = ready
    page = by_path("/au/cars")
    briefs = Brief.objects.filter(id=brief.id)
    own = {"workspace_id": brief.workspace_id}

    def again(change, expected: set[str]) -> None:
        before = len(made)
        change()
        assert paths(got(client, brief)) == expected
        assert len(made) == before + 1
        got(client, brief)
        assert len(made) == before + 1

    every = {"flights", "hotels", "cars"}
    again(lambda: None, every)
    again(lambda: briefs.update(data=data("car hire")), {"cars"})
    again(lambda: briefs.update(data=data(*TERMS)), every)
    again(lambda: Page.objects.filter(id=page.id).update(excluded=True), {"flights", "hotels"})
    again(lambda: Page.objects.filter(id=page.id).update(excluded=False), every)
    again(
        lambda: Page.objects.filter(id=page.id).update(profile={"anchors": [], "terms": []}), every - {"cars"}
    )
    again(lambda: Site.objects.filter(id=site["id"]).update(exclude=["/au/hotels"]), {"flights"})
    again(lambda: Site.objects.filter(id=site["id"]).update(exclude=[]), {"flights", "hotels"})
    # A target keyword puts a page in the list, and names it.
    again(
        lambda: PageKeyword.objects.create(
            **own, site_id=site["id"], page=by_path("/au/flights"), keyword="Bali airfares"
        ),
        {"flights", "hotels"},
    )
    flights = next(t for t in got(client, brief)["targets"] if t["address"].endswith("flights"))
    assert {"text": "Bali airfares", "source": "keyword", "sources": ["keyword"]} in flights["phrases"]
    again(
        lambda: PageUrl.objects.create(**own, page=page, key="example.com/x", host="example.com", path="/x"),
        {"flights", "hotels"},
    )
    again(lambda: SitePage.objects.filter(page=by_path("/au/hotels")).delete(), {"flights"})


def test_another_page_that_has_a_brief_is_named_by_its_keyword(ready):
    client, _, brief = ready
    other = Brief.objects.create(
        workspace_id=brief.workspace_id, keyword="Bali holidays", country="AU", page=by_path("/au/cars")
    )
    Draft.objects.create(workspace_id=brief.workspace_id, brief=other)
    said = got(client, brief)
    assert [t["address"] for t in said["targets"] if t.get("competes")] == ["https://example.com/au/cars"]


def test_the_drafts_own_page_is_left_out(ready):
    client, _, brief = ready
    Brief.objects.filter(id=brief.id).update(page=by_path("/au/hotels"))
    said = got(client, brief)
    assert paths(said) == {"flights", "cars"} and "https://example.com/au/hotels" in said["own"]


def test_the_site_can_change_and_go(ready):
    client, site, brief = ready
    hotels = "https://example.com/au/hotels"
    assert skip(client, brief, hotels).status_code == 200
    other = make_site(
        client, name="Other", home="https://example.org/", scopes=[{"host": "example.org", "path": "/"}]
    )
    changed = send(client, "patch", f"/api/briefs/{brief.id}", {"site": other["id"]})
    assert changed.status_code == 200, changed.content
    said = got(client, brief)
    assert (said["state"], said["site"]["name"], said["targets"]) == ("unread", "Other", [])
    assert skip(client, brief, hotels).status_code == 409
    send(client, "patch", f"/api/briefs/{brief.id}", {"site": None})
    said = got(client, brief)
    assert (said["state"], said["site"], said["targets"]) == ("no_site", None, [])
    # What was skipped is still, should the site come back.
    send(client, "patch", f"/api/briefs/{brief.id}", {"site": site["id"]})
    assert got(client, brief)["skipped"] == [hotels]


def test_a_brief_not_built_yet_has_none(ready):
    client, _, brief = ready
    Brief.objects.filter(id=brief.id).update(data=None)
    assert got(client, brief)["state"] == "no_brief"


def test_only_the_best_are_kept_and_all_are_counted(ready, monkeypatch):
    client, _, brief = ready
    monkeypatch.setattr(links, "KEPT", 2)
    said = got(client, brief)
    assert (len(said["targets"]), said["related"]) == (2, 3)


def test_a_failed_scorer_is_said_and_nothing_is_kept(ready, monkeypatch):
    client, _, brief = ready

    def fail(*_):
        raise scorer.ScorerError("no")

    monkeypatch.setattr(scorer, "link_targets", fail)
    assert client.get(at(brief)).status_code == 503
    assert not LinkTargets.objects.exists()


# --- who sees what ------------------------------------------------------------------------


def test_each_role_sees_what_it_may(ready, place):  # noqa: F811
    owner, site, brief = ready
    hold(site, SITE, {NEWEST: [(FLIGHTS, "bali airfares", 5, 50, 2.0)]})
    join(site)

    def words(said: dict) -> dict:
        flights = next(t for t in said["targets"] if t["address"].endswith("flights"))
        return next(p for p in flights["phrases"] if p["text"] == "bali airfares")

    for who in (owner, _login("ada@example.com")):
        assert words(got(who, brief)) == {
            "text": "bali airfares",
            "source": "search",
            "sources": ["search"],
            "impressions": 50,
        }
    link = ShareLink.objects.create(workspace=brief.workspace, brief=brief, can_edit=False)
    outside = Client().get(f"/api/shared/{link.token}/link-targets")
    assert outside.status_code == 200, outside.content
    mel, vic, gus = (got(_login(f"{who}@example.com"), brief) for who in ("mel", "vic", "gus"))
    for said in (mel, vic, gus, outside.json()):
        # Still offered the words, and told nothing of the figures.
        assert words(said) == {"text": "bali airfares", "source": "other", "sources": ["other"]}
        assert "impressions" not in json.dumps(said) and '"search"' not in json.dumps(said)
        assert said["site"]["name"] == site["name"] and len(said["targets"]) == 3

    def offered(said: dict) -> list:
        blocks = [{"type": "p", "text": "Compare bali airfares, then book car hire in Bali."}]
        op = {"op": "suggest_links", "targets": said["targets"], "blocks": blocks, "links": None}
        found = scorer.call({**op, "closed": None, "options": None})["suggestions"]
        return [(s["address"], s["state"], s.get("anchor")) for s in found]

    # The same words in the same places, whoever is writing.
    assert offered(mel) == offered(got(owner, brief))
    assert "bali airfares" in json.dumps(offered(mel))
    assert mel["site"]["id"] == vic["site"]["id"] == site["id"]
    assert gus["site"]["id"] is None and outside.json()["site"]["id"] is None
    # A guest has the briefs given to them and no others.
    Brief.objects.filter(id=place["briefs"]["theirs"].id).update(site_id=site["id"], data=data(*TERMS))
    assert _login("gus@example.com").get(at(place["briefs"]["theirs"])).status_code == 404


def test_new_searches_make_the_list_again(ready, made):
    client, site, brief = ready
    got(client, brief)
    hold(site, SITE, {NEWEST: [(FLIGHTS, "bali airfares", 5, 50, 2.0)]})
    join(site)
    said = got(client, brief)
    assert len(made) == 2 and "bali airfares" in json.dumps(said)
    hold(site, SITE, {NEWEST - timedelta(days=1): [(FLIGHTS, "island trips to bali", 90, 900, 1.0)]})
    join(site)
    assert "island trips to bali" in json.dumps(got(client, brief)) and len(made) == 3
    Property.objects.all().delete()
    got(client, brief)
    assert len(made) == 4


def test_a_day_read_again_makes_the_list_again(ready, made):
    client, site, brief = ready
    # Seen too seldom for the page's profile, and enough to be its suggested keyword.
    hold(site, SITE, {NEWEST: [(FLIGHTS, "cheap flights bali", 0, 5, 9.0)]})
    join(site)
    assert "cheap flights bali" in json.dumps(got(client, brief))
    QueryDay.objects.all().delete()
    SearchDay.objects.update(imported=timezone.now())
    assert "cheap flights bali" not in json.dumps(got(client, brief)) and len(made) == 2


def test_a_page_let_in_while_the_list_is_made_is_in_the_next(ready, monkeypatch):
    client, _, brief = ready
    cars = Page.objects.filter(id=by_path("/au/cars").id)
    cars.update(excluded=True)
    real = links._Pages._figures
    monkeypatch.setattr(links._Pages, "_figures", lambda self: (real(self), cars.update(excluded=False))[0])
    assert paths(got(client, brief)) == {"flights", "hotels"}
    monkeypatch.setattr(links._Pages, "_figures", real)
    assert paths(got(client, brief)) == {"flights", "hotels", "cars"}


def test_the_order_of_searches_says_nothing_of_clicks():
    def phrase(text: str, *sources: str, **figures: int) -> dict:
        return {"text": text, "source": sources[0], "sources": list(sources), **figures}

    def said(*phrases: dict) -> list[dict]:
        return links.shown([{"phrases": list(phrases)}], False)[0]["phrases"]

    title, term = phrase("trips to bali", "title", "search", impressions=90), phrase("beach bars", "term")
    fly, fares = (
        phrase("fly bali", "search", impressions=50),
        phrase("bali fares", "search", "h2", impressions=9),
    )
    wifi = phrase("bali wi-fi fares", "search", impressions=70)
    plain = [
        phrase("trips to bali", "title", "other"),
        phrase("bali wi-fi fares", "other"),
        phrase("bali fares", "other", "h2"),
        phrase("fly bali", "other"),
        term,
    ]
    # Whichever was clicked more.
    assert said(title, wifi, fly, fares, term) == said(title, wifi, fares, fly, term) == plain
    assert links.shown([{"phrases": [title, fly]}], True) == [{"phrases": [title, fly]}]


def test_another_workspaces_pages_never_come_in(ready, place):  # noqa: F811
    client, site, brief = ready
    other = Workspace.objects.create(name="Theirs", organisation=place["a"].organisation)
    now = timezone.now()
    page = Page.objects.create(
        workspace=other,
        address="https://example.com/au/theirs",
        first_seen=now,
        last_seen=now,
        read_at=now,
        text_hash="x",
        profile_version=2,
        profile={"anchors": [{"text": "Bali hotels", "sources": ["title"]}], "terms": []},
    )
    SitePage.objects.create(workspace=other, site_id=site["id"], page=page)
    assert paths(got(client, brief)) == {"flights", "hotels", "cars"}
    theirs = Site.objects.create(workspace=other, name="Theirs", home="https://example.com/")
    Brief.objects.filter(id=brief.id).update(site=theirs)
    assert got(client, brief)["state"] == "no_site"
    assert client.get(at(place["briefs"]["elsewhere"])).status_code == 404


# --- skipping -----------------------------------------------------------------------------


def test_a_skipped_page_is_saved_with_the_draft_and_comes_back(ready, place):  # noqa: F811
    client, _, brief = ready
    hotels, cars = "https://example.com/au/hotels", "https://example.com/au/cars"
    assert skip(client, brief, hotels).json() == {"skipped": [hotels]}
    gus = _login("gus@example.com")
    assert skip(gus, brief, cars).json() == {"skipped": [hotels, cars]}
    assert skip(client, brief, cars).json() == {"skipped": [hotels, cars]}
    said = got(client, brief)
    # It stays in the list: the scorer is told to pass it over.
    assert said["skipped"] == [hotels, cars] and len(said["targets"]) == 3
    assert Draft.objects.get(brief=brief).revision == 0
    assert skip(client, brief, hotels, False).json() == {"skipped": [cars]}
    assert skip(client, brief, "https://example.com/elsewhere").status_code == 409
    assert skip(_login("vic@example.com"), brief, hotels).status_code == 403
    assert skip(gus, place["briefs"]["theirs"], hotels).status_code == 404


def test_a_skipped_page_that_moved_can_be_brought_back(ready, monkeypatch):
    client, _, brief = ready
    old, new = "https://example.com/au/hotels", "https://example.com/au/bali-hotels"
    skip(client, brief, old)
    page = by_path("/au/hotels")
    Page.objects.filter(id=page.id).update(address=new)
    PageUrl.objects.create(
        workspace=brief.workspace, page=page, key=new[8:], host="example.com", path="/au/bali-hotels"
    )
    # Known by either address, and kept once.
    assert skip(client, brief, new).json() == {"skipped": [new]}
    Draft.objects.filter(brief=brief).update(links_skipped=[old, "http://example.com/au/cars"])
    assert skip(client, brief, new, False).json() == {"skipped": ["http://example.com/au/cars"]}
    assert skip(client, brief, "https://example.com/au/cars", False).json() == {"skipped": []}
    # The scorer takes these for one page, so either brings it back.
    Draft.objects.filter(brief=brief).update(links_skipped=["https://www.example.com/au/cars/", old])
    assert skip(client, brief, "https://example.com/au/cars", False).json() == {"skipped": [old]}

    def fail(*_):
        raise scorer.ScorerError("no")

    monkeypatch.setattr(scorer, "address_keys", fail)
    assert skip(client, brief, "https://example.com/au/cars", False).status_code == 503


def test_only_a_page_that_can_be_suggested_is_skipped(ready):
    client, _, brief = ready
    cars = "https://example.com/au/cars"
    Page.objects.filter(id=by_path("/au/cars").id).update(excluded=True)
    assert skip(client, brief, cars).status_code == 409
    for nonsense in ("\0", "https://example.com/\0", "not an address", "https://example.com/au/gone"):
        assert skip(client, brief, nonsense).status_code == 409
        assert skip(client, brief, nonsense, False).json() == {"skipped": []}


def test_a_share_link_skips_only_when_it_can_edit(ready):
    client, _, brief = ready
    body = {"address": "https://example.com/au/cars", "skipped": True}
    for can_edit, status in ((False, 403), (True, 200)):
        link = ShareLink.objects.create(workspace=brief.workspace, brief=brief, can_edit=can_edit)
        assert (
            send(Client(), "put", f"/api/shared/{link.token}/draft/links-skipped", body).status_code == status
        )
    assert got(client, brief)["skipped"] == ["https://example.com/au/cars"]


def test_a_page_is_found_by_its_title_or_address(ready, monkeypatch):
    client, site, brief = ready

    def found(q: str, by: Client = client) -> list[str]:
        response = by.get(f"/api/briefs/{brief.id}/link-pages", {"q": q})
        assert response.status_code == 200, response.content
        return [p["address"].removeprefix("https://example.com/au/") for p in response.json()["pages"]]

    Page.objects.filter(id=by_path("/au/cars").id).update(title="Car hire in Perth | Example")
    # Not a page the brief shares a term with, so only this finds it.
    Page.objects.filter(id=by_path("/au/hotels").id).update(title="Contact  us", h1="Say hello")
    assert found("CONTACT") == found("us contact") == found("hello") == found("/au/hotels") == ["hotels"]
    # For words selected in the draft, any of them will do, most first.
    said = client.get(f"/api/briefs/{brief.id}/link-pages", {"q": "contact perth hire", "any_word": "true"})
    assert [p["address"].rsplit("/", 1)[1] for p in said.json()["pages"]] == ["cars", "hotels"]
    assert found("contact cars") == found("") == found("\0") == found("100%") == found("c_r") == []
    assert found("au/")[0] == "hotels" and len(found("au/")) == 3
    Page.objects.filter(id=by_path("/au/flights").id).update(title="Straße")
    assert found("Straße") == ["flights"]
    monkeypatch.setattr(links, "FOUND", 2)
    said = client.get(f"/api/briefs/{brief.id}/link-pages", {"q": "example.com"}).json()
    assert len(said["pages"]) == 2 and said["more"] is True

    # One left out by its owner is not offered, nor is the draft's own page.
    Page.objects.filter(id=by_path("/au/cars").id).update(excluded=True)
    assert found("car hire") == []
    Brief.objects.filter(id=brief.id).update(page_id=by_path("/au/hotels").id)
    assert found("contact") == []
    Brief.objects.filter(id=brief.id).update(page_id=None)
    sent = published(brief)
    # A post is known only by where it went, however that is spelled.
    for link in ("https://example.com/au/hotels", "https://www.example.com/au/hotels/"):
        sent.post_link = link
        sent.save()
        assert found("contact") == []
    sent.post_link = ""
    sent.save()
    assert found("contact") == ["hotels"]
    Brief.objects.filter(id=brief.id).update(site_id=None)
    assert found("flights") == []


def test_words_selected_find_whole_words_before_the_start_of_others(ready, monkeypatch):
    client, site, brief = ready

    def titles(q: str) -> list[str]:
        said = client.get(f"/api/briefs/{brief.id}/link-pages", {"q": q, "any_word": "true"}).json()
        return [p["title"] for p in said["pages"]]

    pages = [by_path(f"/au/{name}").id for name in ("cars", "hotels", "flights")]
    for id_, title in zip(pages, ("Cars for hire in Perth for visitors", "Care 1", "Scary"), strict=True):
        Page.objects.filter(id=id_).update(title=title, h1="")
    assert titles("car|cars") == ["Cars for hire in Perth for visitors", "Care 1"]
    monkeypatch.setattr(links, "CLOSE", 1)
    assert titles("car|cars") == ["Cars for hire in Perth for visitors"]
    Page.objects.filter(id=pages[1]).update(title="Café (new)")
    assert titles("cafe") == titles("café") == ["Café (new)"]
    Page.objects.filter(id=pages[2]).update(title="東京の寿司")
    assert titles("寿司") == ["東京の寿司"]
    assert titles("|") == titles("| ||") == []
    # No word breaks the pattern.
    assert titles("[ ( \\ * zzz") == ["Café (new)"]


def published(brief: Brief) -> Publication:
    with transaction.atomic():
        hold_workspace(brief.workspace_id)
        connection = PublishConnection.objects.create(
            workspace=brief.workspace,
            site_id=brief.site_id,
            name="Blog",
            rest_root="https://example.com/wp-json/",
            password="abcdEFGH1234ijklMNOP5678",
        )
        return Publication.objects.create(workspace=brief.workspace, brief=brief, connection=connection)


def test_only_someone_who_can_write_finds_pages(ready):
    _, _, brief = ready
    at = f"/api/briefs/{brief.id}/link-pages?q=flights"
    assert [_login(f"{who}@example.com").get(at).status_code for who in ("mel", "gus", "vic")] == [
        200,
        200,
        403,
    ]
    for can_edit, status in ((True, 200), (False, 403)):
        link = ShareLink.objects.create(workspace=brief.workspace, brief=brief, can_edit=can_edit)
        assert Client().get(f"/api/shared/{link.token}/link-pages?q=flights").status_code == status


def test_a_copy_and_an_export_carry_what_was_skipped(ready):
    client, _, brief = ready
    skip(client, brief, "https://example.com/au/cars")
    got(client, brief)
    copy = send(client, "post", f"/api/briefs/{brief.id}/duplicate", {})
    assert copy.status_code == 201, copy.content
    assert got(client, Brief.objects.get(id=copy.json()["id"]))["skipped"] == ["https://example.com/au/cars"]
    files, _ = _export(client)
    assert {tuple(d["links_skipped"]) for d in json.loads(files["drafts.json"])} >= {
        ("https://example.com/au/cars",)
    }


def rows_read() -> int:
    """How many rows Postgres has read from every table so far."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_stat_force_next_flush()")
        cursor.execute("SELECT SUM(seq_tup_read + COALESCE(idx_tup_fetch, 0)) FROM pg_stat_user_tables")
        return int(cursor.fetchone()[0])


def test_the_work_grows_in_line_with_the_pages(ready, made):
    """Counted, not timed, as a busy machine can take many times longer. The suite's own time limit
    stops a run that hangs. A join of the pages to the site's list is looked for by name: Postgres
    may do it quickly or compare every page with every listing, by what it last knew of their sizes."""
    client, site, brief = ready
    own = {"workspace_id": brief.workspace_id}
    now = timezone.now()

    def profile(n: int) -> dict:
        words = [f"bali {w} {n}" for w in ("villas", "tours", "beaches", "temples", "markets", "surfing")]
        heads = [{"text": w, "sources": ["h2"]} for w in words]
        return {
            "anchors": [{"text": f"Guide {n} to Bali", "sources": ["title", "h1"]}, *heads],
            "terms": [{"text": w, "key": w, "uses": 3, "pages": 1, "weight": 1.5} for w in words],
            "candidates": [{"text": w, "uses": 3} for w in words * 3],
        }

    def add(numbers: range) -> None:
        many = [
            Page(
                **own,
                address=f"https://example.com/au/p{n}",
                title=f"Guide {n} to Bali",
                first_seen=now,
                last_seen=now,
                read_at=now,
                text_hash="x",
                profile_version=2,
                profile=profile(n),
            )
            for n in numbers
        ]
        with transaction.atomic():
            hold_workspace(brief.workspace_id)
            Page.objects.bulk_create(many, batch_size=1000)
            SitePage.objects.bulk_create(
                [SitePage(**own, site_id=site["id"], page=p) for p in many], batch_size=1000
            )

    def work(ask, whole: bool = True) -> tuple[int, int]:
        """The queries it takes, and the rows they read. Only one that reads the `whole` list must not
        join it: a join for one address starts from that page."""
        before = rows_read()
        with CaptureQueriesContext(connection) as queries:
            ask()
        both = [q["sql"] for q in queries if '"sites_page"' in q["sql"] and '"sites_sitepage"' in q["sql"]]
        assert not (whole and both), both[0][:500]
        return len(queries), rows_read() - before

    def opened(pages: int) -> list[tuple[int, int]]:
        said: list[dict] = []
        calls = len(made)
        first = work(lambda: said.append(got(client, brief)))
        assert len(made) == calls + 1
        later = work(lambda: said.append(got(client, brief)))
        # Nothing has changed, so nothing is ranked again.
        assert said[0] == said[1] and len(made) == calls + 1
        assert (said[0]["read"], said[0]["related"], len(said[0]["targets"])) == (pages, pages, 500)
        found = work(lambda: links.find(brief, "guide bali"))
        return [first, later, found]

    # What is only looked up once is out of the way first.
    got(client, brief)
    links.find(brief, "guide bali")
    add(range(1_000))
    small = opened(1_003)
    add(range(1_000, 10_000))
    large = opened(10_003)
    for (few, read_few), (many, read_many) in zip(small, large, strict=True):
        # Ten times the pages: a few more rows are fine, a hundred times as many are not.
        assert many == few and read_many < 15 * read_few, (small, large)
        assert read_many < 20 * 10_003, (small, large)
    address = "https://example.com/au/p5000"
    _, read_one = work(lambda: links.skipping(brief, [], address, True), whole=False)
    assert read_one < 20 * 10_003
    assert links.skipping(brief, [], address, True) == [address]


# --- what the brief is for ----------------------------------------------------------------


def change(client: Client, brief: Brief, **body):
    return send(client, "patch", f"/api/briefs/{brief.id}", body)


def test_the_page_a_draft_is_for_is_not_suggested(ready):
    client, site, brief = ready
    hotels = "https://example.com/au/hotels"
    assert got(client, brief)["page"] is None
    answer = change(client, brief, page=hotels)
    assert answer.status_code == 200, answer.content
    said = got(client, brief)
    assert said["page"] == hotels and hotels in said["own"] and paths(said) == {"flights", "cars"}
    # Another change leaves it, and so does the same site.
    change(client, brief, target=80)
    change(client, brief, site=site["id"])
    assert got(client, brief)["page"] == hotels
    assert change(client, brief, page=None).status_code == 200
    said = got(client, brief)
    assert said["page"] is None and paths(said) == {"flights", "cars", "hotels"}


def test_the_page_goes_with_a_site_that_does_not_have_it(ready):
    client, site, brief = ready
    hotels = "https://example.com/au/hotels"
    change(client, brief, page=hotels)
    other = make_site(
        client, name="Other", home="https://example.org/", scopes=[{"host": "example.org", "path": "/"}]
    )
    # Not one of the other site's.
    assert change(client, brief, site=other["id"], page=hotels).status_code == 400
    assert Brief.objects.get(id=brief.id).site_id == Site.objects.get(id=site["id"]).id
    # No site says nothing of the page, and the same site has it.
    change(client, brief, site=None)
    change(client, brief, site=site["id"])
    assert got(client, brief)["page"] == hotels
    assert change(client, brief, site=other["id"]).status_code == 200
    assert got(client, brief)["page"] is None
    for page in ("https://example.org/none", "https://nowhere.example/", "not an address"):
        assert change(client, brief, page=page).status_code == 400
    assert change(client, brief, page="").status_code == 422
    change(client, brief, site=None)
    assert change(client, brief, page=hotels).status_code == 400


def test_only_someone_who_can_change_the_brief_says_what_it_is_for(ready):
    _, site, brief = ready
    hotels = "https://example.com/au/hotels"
    assert change(_login("mel@example.com"), brief, page=hotels, site=site["id"]).status_code == 200
    for who in ("vic", "gus"):
        for body in ({"page": None}, {"site": None}):
            assert change(_login(f"{who}@example.com"), brief, **body).status_code == 403
    assert Brief.objects.get(id=brief.id).page.address == hotels
