"""A change to a brief's terms reads the pages it already reads and searches for nothing."""

import pytest
from django.core.management import call_command

from briefs import sample
from briefs.models import Brief
from engine import build as build_mod
from engine import cache, fetch, serp

from .helpers import send
from .pages import URLS, pages

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def keys(monkeypatch, settings, no_network):
    """Search keys are set, so anything not kept would be bought if it were asked for."""
    settings.DEBUG = True
    monkeypatch.setenv("DATAFORSEO_LOGIN", "not-a-real-login")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "not-a-real-password")


def _add(owner, brief: Brief, *words: str) -> Brief:
    asked = {"off": brief.terms_off, "added": [*brief.terms_added, *words]}
    assert send(owner, "put", f"/api/briefs/{brief.id}/terms", asked).json()["status"] == "queued"
    call_command("runworker", "--once")
    brief.refresh_from_db()
    return brief


def test_a_brief_with_no_saved_search_keeps_its_pages_and_answers(owner, keys):
    call_command("sample")
    brief = Brief.objects.get()
    was = brief.data
    now = _add(owner, brief, "leaf blower", "gutter vacuum")
    assert (now.status, now.error, now.pages) == ("ready", "", [])
    assert {"leaf blower", "gutter vacuum"} <= {t["term"] for t in now.data["terms"]}
    # The same brief `urls` would build with the two words added: nothing else moved.
    again = build_mod.build(
        sample.KEYWORD,
        urls=sample.URLS,
        weights=was["weights"],
        given_answers=sample.sample_answers.asked(),
        use_google=False,
        add=["leaf blower", "gutter vacuum"],
    )
    assert {**now.data, "fetchedAt": ""} == {**again, "fetchedAt": ""}
    assert now.data["ai"] == was["ai"]
    # And a second change starts from the first.
    assert _add(owner, now, "ladder hook").status == "ready"


def test_a_failed_change_puts_everything_back(owner, keys):
    call_command("sample")
    brief = Brief.objects.get()
    was = brief.data
    for address in sample.URLS[2:]:
        cache.remove("page", address)
    now = _add(owner, brief, "leaf blower")
    assert now.status == "ready" and now.error
    assert (now.data, now.terms_added, now.terms_off, now.pages) == (was, [], [], [])


def test_saved_searches_are_used_and_a_missing_one_comes_from_the_brief(monkeypatch, no_network):
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html])
    monkeypatch.setattr(build_mod.answers, "ask", lambda *a, **k: build_mod.answers.Asked([], []))
    results = [
        serp.SerpResult(i + 1, u, build_mod._domain(u), f"Result {i + 1}", "What Google showed.")
        for i, u in enumerate(URLS)
    ]
    found = {"sourdough starter": results[:3], "levain": results[3:]}
    cached = set(found)

    def search(keyword, country, language, device, depth=10, cache_only=False, **_):
        if cache_only and (keyword not in cached or depth != build_mod.FIRST_DEPTH):
            return None
        assert cache_only or not paid_for, "searched again"
        return serp.Serp(keyword, country, language, device, found[keyword], ["Why?"], [], True)

    monkeypatch.setattr(serp, "search", search)
    paid_for: list[bool] = []
    asked = {"also": ["levain"], "use_google": False}
    first = build_mod.build("sourdough starter", **asked)
    paid_for.append(True)
    only = build_mod.pages_read(first)
    assert only == URLS
    for kept in (set(found), {"sourdough starter"}, {"levain"}, set()):
        cached.clear()
        cached.update(kept)
        again = build_mod.build("sourdough starter", **asked, only=only, saved=first)
        assert {**again, "fetchedAt": ""} == {**first, "fetchedAt": ""}, kept


def test_a_page_added_by_address_is_not_taken_for_a_search_result(monkeypatch):
    monkeypatch.setattr(serp, "search", lambda *a, **k: None)
    listed = {"domain": "site.example", "title": "A page", "description": "Shown.", "excluded": None}
    saved = {
        "competitors": [
            {**listed, "rank": 1, "url": "https://site.example/found"},
            {**listed, "rank": 0, "url": "https://site.example/mine", "added": True},
        ]
    }
    found, from_brief = build_mod._searched_before(["sourdough starter"], "AU", "en", "desktop", saved)
    assert from_brief and [r.url for r in found[0].results] == ["https://site.example/found"]
