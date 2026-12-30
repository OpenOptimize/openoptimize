"""Internal links through the public API (issue #73). Every site, query and number here is made up."""

import json

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from briefs.models import Draft
from publicapi.models import ApiToken
from sites.models import Page

from .test_link_targets import data, ready  # noqa: F401 - a fixture
from .test_publicapi import bearer
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold, join
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

AU = "https://example.com/au/"


def doc(*paragraphs: str) -> dict:
    return {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paragraphs],
    }


@pytest.fixture
def api(ready):  # noqa: F811
    """A client for each person's token, and the brief, with a draft to link from."""
    _, site, brief = ready
    text = doc(
        "Find cheap flights to Bali. Then compare Bali hotels.", "Bali airfares rise. Our Bali hotels don't."
    )
    Draft.objects.filter(brief=brief).update(doc=text)

    def of(name: str):
        maker = get_user_model().objects.get(email=f"{name}@example.com")
        _, secret = ApiToken.issue(brief.workspace, name, maker)

        def call(method: str, path: str = "", body: dict | None = None):
            address = f"/api/v1/briefs/{brief.id}/links{path}"
            sent = json.dumps(body) if body is not None else ""
            return Client().generic(
                method, address, sent, content_type="application/json", headers=bearer(secret)
            )

        return call

    return of, site, brief


def by_page(said: dict) -> dict:
    return {p["address"].removeprefix(AU): p for p in said["pages"]}


def test_every_page_comes_with_its_reason_places_and_sentences(api):
    of, site, brief = api
    said = of("ada")("GET").json()
    assert (said["state"], said["site"], said["read"], said["related"]) == ("ready", site["name"], 3, 3)
    pages = by_page(said)
    assert {path: p["state"] for path, p in pages.items()} == {
        "flights": "good",
        "hotels": "good",
        "cars": "no_words",
    }
    hotels = pages["hotels"]
    assert "bali hotels" in hotels["terms"] and hotels["source"] == "title" and len(hotels["places"]) == 2
    assert said["places"][hotels["place"]] == {
        "words": "Bali hotels",
        "sentence": "Then compare Bali hotels.",
        "block": "p",
    }
    assert pages["cars"]["phrase"] == "car hire in Bali" and pages["cars"]["places"] == []
    assert of("ada")("GET").json() == said


def test_a_link_is_added_where_it_is_asked_for_and_only_once(api):
    of, _, brief = api
    call = of("mel")
    said = call("GET").json()
    second = by_page(said)["hotels"]["places"][1]
    add = {"address": AU + "hotels", "revision": said["revision"], "place": second}
    done = call("POST", body=add)
    assert done.status_code == 200, done.content
    assert done.json()["place"]["sentence"] == "Our Bali hotels don't."
    draft = Draft.objects.get(brief=brief)
    assert draft.revision == done.json()["revision"] == said["revision"] + 1
    assert (
        draft.doc["content"][0] == doc("Find cheap flights to Bali. Then compare Bali hotels.")["content"][0]
    )
    assert draft.doc["content"][1]["content"] == [
        {"type": "text", "text": "Bali airfares rise. Our "},
        {
            "type": "text",
            "text": "Bali hotels",
            "marks": [{"type": "link", "attrs": {"href": AU + "hotels"}}],
        },
        {"type": "text", "text": " don't."},
    ]
    now = call("GET").json()
    assert by_page(now)["hotels"]["state"] == "linked"
    # The old revision, the same page again, a page with no words, one that isn't there, and no such place.
    assert call("POST", body=add).status_code == 409
    for body, status in (
        ({"address": AU + "hotels"}, 409),
        ({"address": AU + "cars"}, 409),
        ({"address": AU + "nothing"}, 404),
        ({"address": AU + "flights", "place": "9:0-4"}, 409),
    ):
        refused = call("POST", body={"revision": now["revision"], **body})
        assert refused.status_code == status, body
    assert Draft.objects.get(brief=brief).revision == now["revision"]


def test_a_link_never_moves_the_score(api):
    of, _, brief = api
    call = of("ada")
    draft = Draft.objects.get(brief=brief)
    first = call("POST", body={"address": AU + "hotels", "revision": draft.revision}).json()
    second = call("POST", body={"address": AU + "flights", "revision": first["revision"]}).json()
    assert first["score"] is not None and (first["score"], first["words"]) == (
        second["score"],
        second["words"],
    )


def test_a_page_is_skipped_and_brought_back(api):
    of, _, _ = api
    call = of("gus")
    asked = {"address": AU + "hotels", "skipped": True}
    assert call("PUT", "/skipped", asked).json() == {"skipped": [AU + "hotels"]}
    said = call("GET").json()
    assert by_page(said)["hotels"]["state"] == "skipped"
    assert call("POST", body={"address": AU + "hotels", "revision": said["revision"]}).status_code == 409
    assert call("PUT", "/skipped", {**asked, "skipped": False}).json() == {"skipped": []}
    assert by_page(call("GET").json())["hotels"]["state"] == "good"


def test_a_token_does_what_its_maker_may(api, place):  # noqa: F811
    of, site, brief = api
    hold(site, SITE, {NEWEST: [(FLIGHTS, "bali airfares", 5, 50, 2.0)]})
    join(site)
    # The search is the only thing left that fits.
    Draft.objects.filter(brief=brief).update(doc=doc("Bali airfares rise in July."))
    owner = by_page(of("ada")("GET").json())["flights"]
    assert (owner["state"], owner["phrase"], owner["source"], owner["impressions"]) == (
        "good",
        "bali airfares",
        "search",
        50,
    )
    for name in ("mel", "vic", "gus"):
        said = by_page(of(name)("GET").json())["flights"]
        assert said == {**owner, "source": "other", "impressions": None}, name
    # A viewer reads and changes nothing.
    vic = of("vic")
    assert vic("POST", body={"address": AU + "flights", "revision": 0}).status_code == 403
    assert vic("PUT", "/skipped", {"address": AU + "flights", "skipped": True}).status_code == 403
    # A guest has only the briefs given to them.
    maker = get_user_model().objects.get(email="gus@example.com")
    _, secret = ApiToken.issue(brief.workspace, "more", maker)
    theirs = f"/api/v1/briefs/{place['briefs']['theirs'].id}/links"
    assert Client().get(theirs, headers=bearer(secret)).status_code == 404


def test_a_revoked_token_changes_nothing(api, monkeypatch):
    of, _, brief = api
    from publicapi import api as public

    real = public.scorer.add_link

    def revoked_meanwhile(*args):
        ApiToken.objects.update(revoked="2026-01-01T00:00:00Z")
        return real(*args)

    monkeypatch.setattr(public.scorer, "add_link", revoked_meanwhile)
    call = of("ada")
    revision = Draft.objects.get(brief=brief).revision
    assert call("POST", body={"address": AU + "hotels", "revision": revision}).status_code == 403
    assert Draft.objects.get(brief=brief).revision == revision


def test_a_page_skipped_meanwhile_is_not_linked(api, monkeypatch):
    of, _, brief = api
    from publicapi import api as public

    call, real = of("ada"), public.scorer.add_link

    def skipped_meanwhile(*args):
        assert call("PUT", "/skipped", {"address": AU + "hotels", "skipped": True}).status_code == 200
        return real(*args)

    monkeypatch.setattr(public.scorer, "add_link", skipped_meanwhile)
    revision = Draft.objects.get(brief=brief).revision
    assert call("POST", body={"address": AU + "hotels", "revision": revision}).status_code == 409
    assert Draft.objects.get(brief=brief).revision == revision


def test_a_loose_fit_needs_its_place(api):
    of, _, brief = api
    Draft.objects.filter(brief=brief).update(doc=doc("Our car hire team can help."))
    title = "Guides to Bali and car hire for families"
    profile = {"anchors": [{"text": title, "sources": ["title", "h1"]}], "terms": []}
    Page.objects.filter(address=AU + "cars").update(title=title, h1=title, profile=profile)
    call = of("ada")
    said = call("GET").json()
    cars = by_page(said)["cars"]
    assert cars["state"] == "check", cars
    body = {"address": AU + "cars", "revision": said["revision"]}
    refused = call("POST", body=body)
    assert refused.status_code == 409 and "loose fit" in refused.json()["detail"]
    assert call("POST", body={**body, "place": cars["place"]}).status_code == 200


def test_a_brief_without_a_site_or_data_says_so(api):
    of, _, brief = api
    call = of("ada")
    type(brief).objects.filter(id=brief.id).update(data=None)
    assert call("GET").json()["state"] == "no_brief"
    type(brief).objects.filter(id=brief.id).update(data=data("bali"), site=None)
    said = call("GET").json()
    assert (said["state"], said["site"], said["pages"], said["places"]) == ("no_site", None, [], {})
    assert call("POST", body={"address": AU + "hotels", "revision": 0}).status_code == 404
