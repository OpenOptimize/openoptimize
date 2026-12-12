import json

import pytest

from engine import build as build_mod
from engine import cache, fetch, scorer, terms
from engine.build import quantile
from engine.extract import extract

from .pages import URLS, pages

HTML = """<html><head><title>Sourdough guide | Site</title></head><body>
<nav><a href="/">Home</a><a href="/shop">Shop</a></nav>
<article><h1>Sourdough guide</h1>
<p>A sourdough starter is a mix of flour and water that ferments over about a week on the bench.</p>
<h2>Feeding your starter</h2>
<p>Feed the starter every day with equal weights of flour and water, and discard half before each feed.</p>
<ul><li>A clean jar with a loose lid</li><li>Whole wheat flour for the first days</li></ul>
<h3>When is it ready?</h3>
<p>It is ready when it doubles in size within a few hours of feeding and smells pleasantly sour.</p>
</article><footer>Copyright Site. All rights reserved. Privacy policy.</footer></body></html>"""


def test_extract_keeps_structure_and_drops_chrome():
    page = extract(HTML)
    types = [b["type"] for b in page.blocks]
    assert page.title == "Sourdough guide"
    assert types[0] == "h1" and "h2" in types and "h3" in types and "li" in types
    text = " ".join(b["text"] for b in page.blocks)
    assert "Privacy policy" not in text and "Shop" not in text
    assert page.subheadings == 2


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://localhost:8000/x",
        "http://169.254.169.254/latest",
        "ftp://example.com/",
        "http://[::1]/",
    ],
)
def test_fetch_refuses_private_addresses(url):
    with pytest.raises(fetch.Blocked):
        fetch.check_public(url)
    got = fetch.fetch(url)
    assert got.html is None and got.via == "none"


def test_cache_round_trip_and_spend_tally():
    assert cache.get("page", "k") is None
    cache.put("page", "k", {"a": 1})
    assert cache.get("page", "k") == {"a": 1}
    cache.record_spend("dataforseo", 0.002, "serp: x")
    cache.record_spend("firecrawl", 0.001, "scrape: y")
    assert cache.spend_total() == pytest.approx({"dataforseo": 0.002, "firecrawl": 0.001, "total": 0.003})


def test_quantile():
    assert quantile([1, 2, 3, 4], 0.5) == 2.5
    assert quantile([5], 0.25) == 5
    assert quantile([], 0.5) == 0


def test_specificity_separates_topic_words_from_everyday_words():
    assert terms.specificity("sourdough", 5000) > 0.8
    assert terms.specificity("time", 2000) < 0.2


def test_choose_finds_shared_topic_terms_and_drops_noise():
    chosen = [c.term for c in terms.choose(pages(), URLS, "how to make sourdough starter")]
    for wanted in ("sourdough starter", "wild yeast", "room temperature", "whole wheat flour", "discard"):
        assert wanted in chosen, chosen
    for noise in ("people", "time", "good idea", "acme bakery", "need"):
        assert noise not in chosen, chosen
    assert "sourdough starter" in chosen[:5]


def test_choose_is_deterministic():
    a = terms.choose(pages(), URLS, "how to make sourdough starter")
    b = terms.choose(pages(), URLS, "how to make sourdough starter")
    assert [(c.term, c.raw, c.variants) for c in a] == [(c.term, c.raw, c.variants) for c in b]


def test_keyword_tokens_keep_content_words():
    assert terms.keyword_tokens("how to make sourdough starter") == ["sourdough", "starter"]
    assert terms.keyword_tokens("how to") == ["how", "to"]


def test_scorer_bridge_counts_like_the_scorer():
    counts, words = scorer.count(
        [{"variants": ["sourdough starter"]}, {"variants": ["feed", "fed"]}],
        [[{"type": "p", "text": "Sourdough starters are fed. Feed it."}]],
    )
    assert counts == [[1, 2]] and words == [6]
    assert scorer.version()["schema"] == build_mod.SCHEMA_VERSION


def test_build_from_urls(monkeypatch):
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    brief = build_mod.build(
        "how to make sourdough starter", urls=URLS + ["https://www.youtube.com/watch?v=1"]
    )
    json.dumps(brief)  # serialisable
    assert brief["schema"] == 1 and brief["keywordTokens"] == ["sourdough", "starter"]
    by_term = {t["term"]: t for t in brief["terms"]}
    assert by_term["sourdough starter"]["usedBy"] == 4
    assert by_term["sourdough starter"]["tier"] == "essential"
    assert all(1 <= t["min"] <= t["max"] and len(t["uses"]) == 4 for t in brief["terms"])
    assert all(0.5 <= t["weight"] <= 3.0 for t in brief["terms"])
    comps = brief["competitors"]
    assert comps[-1]["excluded"].startswith("Not an article") and comps[-1]["score"] is None
    assert all(isinstance(c["score"], int) for c in comps[:4])
    # Same inputs, same brief (apart from the timestamp).
    again = build_mod.build(
        "how to make sourdough starter", urls=URLS + ["https://www.youtube.com/watch?v=1"]
    )
    brief.pop("fetchedAt"), again.pop("fetchedAt")
    assert brief == again


def test_build_needs_three_readable_pages(monkeypatch):
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None: fetch.Fetched(url, None, "none", "HTTP 403")
    )
    with pytest.raises(build_mod.BuildError, match="at least 3"):
        build_mod.build("anything", urls=URLS)
