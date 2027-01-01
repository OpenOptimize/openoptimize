"""A site's groups, branded and anonymized queries through the public API: docs/decisions/0166. Every
address, search and number here is made up."""

import json

import pytest

from accounts.models import Membership
from filters.models import BrandWords
from googledata.models import SearchDay, SearchPart
from publicapi.models import ApiToken
from sites.models import Site

from .helpers import send
from .test_anonymized import D1, D3, SHOP, site  # noqa: F401 - a fixture
from .test_groups import filled, make, rule  # noqa: F401 - a fixture
from .test_search_console import fake  # noqa: F401 - a fixture
from .test_search_console_pages import FLIGHTS
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS, NEWEST
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def head(at: str, email: str = "") -> dict:
    """What an agent sends, with a token its owner made, or someone else."""
    workspace = Site.objects.get(id=at).workspace
    of = Membership.objects.filter(organisation=workspace.organisation)
    maker = of.get(user__email=email) if email else of.filter(role="owner").first()
    _token, secret = ApiToken.issue(workspace, "agent", maker.user)
    return {"Authorization": f"Bearer {secret}"}


@pytest.fixture
def read(client):
    def run(site: str, tail: str, status: int = 200, headers: dict | None = None, **asked) -> dict:  # noqa: F811
        said = client.get(f"/api/v1/sites/{site}/{tail}", asked, headers=headers or head(site))
        assert said.status_code == status, said.content
        return said.json()

    return run


@pytest.fixture
def query(client):
    def run(site: str, status: int = 200, **asked) -> dict:  # noqa: F811
        at = f"/api/v1/sites/{site}/search-console/query"
        said = client.post(at, asked, content_type="application/json", headers=head(site))
        assert said.status_code == status, said.content
        return said.json()

    return run


def test_groups_and_how_each_did(filled, read):  # noqa: F811
    app, made = filled
    id_ = made["id"]
    hotels = make(app, made, "page", "Hotels", rules=rule("address", "contains", "hotels"), priority=True)
    cheap = make(
        app, made, "query", "Cheap", rules=rule("query", "contains", "cheap"), added=["flights to example"]
    )
    said = read(id_, "groups")
    assert [(g["id"], g["kind"], g["name"], g["priority"], g["added"]) for g in said["groups"]] == [
        (hotels, "page", "Hotels", True, 0),
        (cheap, "query", "Cheap", False, 1),
    ]
    assert said["groups"][0]["rules"] == json.loads(rule("address", "contains", "hotels"))
    assert said["notes"] == []

    said = read(id_, "groups/figures", compare="previous")
    [one] = said["groups"]
    assert (one["name"], one["count"], one["figures"]["clicks"]) == ("Hotels", 1, 3)
    assert one["figures"]["previous"]["clicks"] == 9
    assert one["figures"]["change"]["clicks"] == -6
    assert (said["end"], said["compared_with"]["end"]) == (
        str(NEWEST),
        str(NEWEST - DAY * 28),
    )
    assert any("more than one group" in note for note in said["notes"])
    assert not any("whole" in note for note in said["notes"])

    # The same as the app's own screen says.
    shown = app.get(f"/api/sites/{id_}/groups/figures", {"kind": "query"}).json()["rows"]
    said = read(id_, "groups/figures", kind="query", compare="previous")
    [one] = said["groups"]
    assert one["figures"]["clicks"] == shown[0]["now"]["clicks"] == 11
    assert (one["count"], one["problem"]) == (shown[0]["count"], "")
    assert any("rare searches" in note for note in said["notes"])


def test_a_day_that_is_missing_is_said_and_nothing_compared(filled, read):  # noqa: F811
    app, made = filled
    make(app, made, "page", "Hotels", rules=rule("address", "contains", "hotels"))
    day = SearchDay.objects.get(day=NEWEST - DAY * 30)
    own = {"workspace_id": day.workspace_id, "property_id": day.property_id, "imported": day.imported}
    SearchPart.objects.create(**own, source="web", kind="total", day=day.day)
    day.delete()
    said = read(made["id"], "groups/figures", compare="previous")
    assert said["groups"][0]["figures"]["previous"] is None
    assert "Nothing is compared, because days are missing." in said["notes"]
    one_day = {"start": str(NEWEST - DAY * 30), "end": str(NEWEST - DAY * 30)}
    [one] = read(made["id"], "groups/figures", **one_day)["groups"]
    assert (one["figures"], one["problem"]) == (None, "None of these dates are imported.")


def test_dates_it_has_not_are_refused_or_said(filled, read):  # noqa: F811
    _, made = filled
    id_ = made["id"]
    assert (
        "only figures from"
        in read(id_, "groups/figures", 400, start="2020-01-01", end="2020-02-01")["detail"]
    )
    assert "after the last" in read(id_, "branded", 400, start="2026-12-02", end="2026-12-01")["detail"]
    said = read(id_, "groups/figures", start="2020-01-01")
    assert said["start"] > "2020-01-01"
    assert any("other days are not included" in note for note in said["notes"])
    # There is no year before to compare with, and nothing else is put in its place.
    said = read(id_, "groups/figures", compare="last_year")
    assert said["compared_with"] is None
    assert any(note.startswith("Not compared") for note in said["notes"])
    # A field that was only misspelled is not passed over.
    assert "begin" in read(id_, "groups/figures", 422, begin="2026-12-01")["detail"]
    assert "There are no figures for" in read(id_, "anonymized-queries", 400, source="image")["detail"]


def test_a_query_can_ask_for_a_group_and_for_brand_words(filled, query):  # noqa: F811
    app, made = filled
    id_ = made["id"]
    hotels = make(app, made, "page", "Hotels", rules=rule("address", "contains", "hotels"), priority=True)
    group = {"on": "page_group", "operator": "is", "value": hotels}
    said = query(id_, dimensions=["page"], where=[group])
    assert [(r["page"], r["clicks"]) for r in said["rows"]] == [(HOTELS, 3)]
    either = {
        "any": [{**group, "value": "priority"}, {"on": "query", "operator": "is", "value": "cheap flights"}]
    }
    said = query(id_, dimensions=["page"], where=either)
    assert {r["page"]: r["clicks"] for r in said["rows"]} == {FLIGHTS: 6, HOTELS: 3}
    words = {"on": "query_words", "operator": "at_least", "value": 3}
    assert query(id_, where=[words])["matched"]["clicks"] == 2
    for number in (2024, 2024.0, 1234567890123456):
        year = {"on": "query", "operator": "contains", "value": number}
        assert query(id_, where=[year])["matched"]["clicks"] == 0
    # With the plain filters too, both must hold.
    also = [{"dimension": "query", "operator": "contains", "values": ["flights"]}]
    assert query(id_, where=[group], filters=also)["matched"]["clicks"] == 0

    workspace = Site.objects.get(id=id_).workspace
    BrandWords.objects.create(workspace=workspace, site_id=id_, words=["example"])
    said = query(id_, dimensions=["query"], where=[{"on": "branded", "operator": "is", "value": "yes"}])
    assert [r["query"] for r in said["rows"]] == ["flights to example"]


@pytest.mark.parametrize(
    ("status", "asked"),
    [
        (400, {"where": [{"on": "page_group", "operator": "is", "value": "0" * 32}]}),
        (400, {"where": [{"on": "query", "operator": "at_least", "value": 3}]}),
        (400, {"where": [{"on": "query", "operator": "matches", "value": "a{5,2}"}]}),
        (422, {"where": [{"on": "clicks", "operator": "at_least", "value": 3}]}),
        (422, {"where": [{"on": "query", "operator": "is", "valeu": "x"}]}),
        (422, {"where": {"any": [], "all": []}}),
        (422, {"where": {"any": []}}),
        (422, {"where": [{"any": []}]}),
    ],
)
def test_conditions_that_cant_be_used_are_refused(filled, query, status, asked):  # noqa: F811
    query(filled[1]["id"], status, **asked)


def test_a_property_whole_has_no_groups(filled, query):  # noqa: F811
    app, made = filled
    group = make(app, made, "page", "Hotels", rules=rule("address", "contains", "hotels"))
    held = SearchDay.objects.first().property_id
    where = [{"on": "page_group", "operator": "is", "value": group}]
    assert "property_id" in query(made["id"], 400, where=where, property_id=str(held))["detail"]


def test_only_owners_and_admins_see_searches(filled, read):  # noqa: F811
    app, made = filled
    id_ = made["id"]
    make(app, made, "page", "Hotels", rules=rule("address", "contains", "hotels"))
    make(app, made, "query", "Cheap", rules=rule("query", "contains", "cheap"))
    member = head(id_, "mel@example.com")
    said = read(id_, "groups", headers=member)
    assert [g["name"] for g in said["groups"]] == ["Hotels"]
    assert said["notes"]
    for tail in ("groups/figures", "branded", "anonymized-queries"):
        read(id_, tail, 403, headers=member)


def test_branded_and_anonymized_as_the_app_says(owner, site, read):  # noqa: F811
    span = {"start": str(D1), "end": str(D3)}
    said = read(site, "branded", **span)
    assert (said["branded"], said["other"], said["neither"]) == (None, None, None)
    assert said["why"].startswith("Add what people call this site")
    send(owner, "put", f"/api/sites/{site}/brand-words", {"words": ["gutter guard"]})
    said = read(site, "branded", **span)
    assert (said["branded"]["clicks"], said["other"]["clicks"]) == (18, 6)
    assert (said["neither"]["clicks"], said["why"]) == (12, "")
    assert any("rare searches" in note for note in said["notes"])
    # Google puts those on a side too.
    assert not any("rare searches" in note for note in read(site, "branded", by="google", **span)["notes"])

    said = read(site, "anonymized-queries", **span)
    assert said["total"] == {
        "clicks": 36,
        "impressions": 600,
        "anonymized_clicks": 12,
        "anonymized_impressions": 300,
    }
    assert [(p["page"], p["anonymized_clicks"]) for p in said["pages"]] == [(SHOP, 12)]
    assert (said["days_measured"], said["pages_total"], said["why"]) == (3, 1, "")


def test_another_workspaces_site_is_not_found(filled, read):  # noqa: F811
    mine = head(filled[1]["id"])
    for tail in ("groups", "groups/figures", "branded", "anonymized-queries"):
        read("0" * 32, tail, 404, headers=mine)
