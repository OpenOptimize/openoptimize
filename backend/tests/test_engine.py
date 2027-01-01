import json
import math

import pytest

from engine import BUILDER_VERSION, cache, fetch, scorer, terms
from engine import build as build_mod
from engine.build import count_range, quantile
from engine.extract import Page, extract

from .pages import URLS, pages, pages_from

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


def test_extract_reads_a_line_break_as_a_new_line():
    filler = " ".join(["Gutter cleaning keeps water away from the walls and stops damp getting in."] * 8)
    page = extract(
        f"<html><head><title>T</title></head><body><article><h1>Gutter cleaning<br>cost</h1><p>{filler}</p>"
        "<p>Most homes need rye flour<br>and water twice a year.<br> <br>Second <b>line<br></b>here.</p>"
        "<h2>What it costs<br>this year</h2>"
        "<table><tr><th>Job</th><th>Cost</th></tr><tr><td>Price<br>range</td>"
        "<td><p>From $150<br>to $300</p><p>single storey</p></td></tr></table>"
        f"<p>{filler}</p></article></body></html>"
    )
    texts = [b["text"] for b in page.blocks]
    # Words either side of a break stay two words, and the break is kept as a new line.
    assert "Most homes need rye flour\nand water twice a year.\nSecond line\nhere." in texts
    assert "What it costs\nthis year" in texts
    # A title and an outline heading are shown on one line.
    assert page.title == "Gutter cleaning cost"
    assert page.outline == [{"level": 2, "text": "What it costs this year"}]
    # The extractor turns a break in a bare table cell into a paragraph, and
    # indents its output: neither joins two words nor invents a break.
    assert "Price range" in texts
    assert "From $150\nto $300 single storey" in texts
    assert not any("flourand" in t or "coststhis" in t or "Pricerange" in t for t in texts)


def test_a_term_does_not_run_across_a_line_break():
    toks = terms._tokens(terms._nlp()("Most homes need rye flour\nand water"))
    assert [t.text if t else None for t in toks] == [
        "most",
        "homes",
        "need",
        "rye",
        "flour",
        None,
        "and",
        "water",
    ]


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
    cache.record_spend("dataforseo", 0.002, "serp: x", kind="search")
    cache.record_spend("firecrawl", 0.001, "scrape: y", kind="pages")
    assert cache.spend_total() == pytest.approx({"dataforseo": 0.002, "firecrawl": 0.001, "total": 0.003})


def test_cache_files_follow_the_same_permissions_as_other_new_files(tmp_path):
    ordinary = tmp_path / "ordinary"
    ordinary.write_text("test")
    cache.put("page", "k", {"a": 1})
    (entry,) = (cache.cache_dir() / "page").glob("*.json")
    assert entry.stat().st_mode == ordinary.stat().st_mode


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
    assert [(c.term, c.tfidf, c.variants) for c in a] == [(c.term, c.tfidf, c.variants) for c in b]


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
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    brief = build_mod.build(
        "how to make sourdough starter", urls=URLS + ["https://www.youtube.com/watch?v=1"]
    )
    json.dumps(brief)  # serializable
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
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, None, "none", "HTTP 403")
    )
    with pytest.raises(build_mod.BuildError, match="at least 3"):
        build_mod.build("anything", urls=URLS)


def _task(urls):
    items = [
        {"type": "organic", "url": u, "title": f"T{i}", "domain": "google.com"} for i, u in enumerate(urls)
    ]
    items.insert(1, {"type": "people_also_ask", "items": [{"title": "Why discard?"}]})
    return {"result": [{"items": items}]}


def test_serp_parses_results_and_questions_from_cache():
    from engine import serp

    key = "sourdough starter|AU|en|desktop|20"
    cache.put("serp", key, _task(["https://www.a.example/x?srsltid=abc&p=1", "https://b.example/y"]))
    found = serp.search("Sourdough  Starter", "AU", depth=20)
    assert found.cached and found.questions == ["Why discard?"]
    assert [(r.rank, r.url, r.domain) for r in found.results] == [
        (1, "https://www.a.example/x?p=1", "a.example"),
        (2, "https://b.example/y", "b.example"),
    ]


def test_serp_uses_converted_links_and_flags_the_rest():
    from engine import serp

    key = "kw|AU|en|desktop|20"
    wrapped = ["https://google.com/goto?url=AAA", "https://google.com/goto?url=BBB"]
    cache.put("serp", key, _task(wrapped))
    cache.put("serp-links", key, {wrapped[0]: "https://c.example/z?srsltid=1"})
    found = serp.search("kw", "AU", depth=20)
    assert (found.results[0].url, found.results[0].domain, found.results[0].unresolved) == (
        "https://c.example/z",
        "c.example",
        False,
    )
    assert found.results[1].unresolved


def test_serp_without_credentials_fails_clearly():
    from engine import serp

    with pytest.raises(serp.SerpError, match="not set"):
        serp.search("never cached keyword", "AU")


def _chosen(bodies, keyword, headings=None):
    urls = [f"https://site{i}.example/page" for i in range(len(bodies))]
    return [c.term for c in terms.choose(pages_from(bodies, headings), urls, keyword)]


def test_choose_drops_the_piece_of_a_longer_name_but_keeps_a_term_with_many_neighbors():
    bodies = [
        "A hot water system needs a licensed plumber. Call a pest control company before the hot water "
        "system is fitted. A gas hot water system costs more. Pest control keeps the hot water system clear.",
        "Your hot water system has a tank. A pest control service can check it. Pick a gas hot water system "
        "for a big home. The hot water system lasts ten years with pest control each spring.",
        "Replace the hot water system when the tank leaks. A pest control expert looks at the roof space. "
        "A gas hot water system heats fast. Every hot water system needs a valve. Book pest control early.",
        "The hot water system sits outside. Pest control treatment protects the wiring. A gas hot water "
        "system needs a gas line. Service the hot water system each year, and ask about pest control.",
    ]
    chosen = _chosen(bodies, "hot water system cost")
    assert "hot water system" in chosen, chosen
    assert "gas hot water system" in chosen, chosen
    assert "water system" not in chosen, chosen
    assert "pest control" in chosen, chosen
    assert "pest" not in chosen and "water" not in chosen, chosen


def test_choose_folds_a_plural_read_as_a_name_into_its_singular():
    bodies = [
        "Laptop repair takes a day. We quote every laptop repair up front.",
        "Ask for laptop repair near you. A laptop repair can save the drive.",
        "Most laptop repair is done on site. Laptop repair starts with a check.",
        "Laptop repair is cheaper than a new machine. Book a laptop repair today.",
    ]
    chosen = _chosen(bodies, "fixing a screen", headings=["Laptop Repairs And Prices"] * 4)
    assert "laptop repair" in chosen, chosen
    assert "laptop repairs" not in chosen, chosen


def test_choose_leaves_out_a_lone_verb_from_the_keyword():
    bodies = [
        "To get rid of a wasp nest, wear a veil. Get rid of wasps at dusk. The wasp nest is quiet then.",
        "You can get rid of a wasp nest with a spray. Get rid of the queen and the wasp nest dies.",
        "Get rid of wasps early in spring. A small wasp nest is easy to get rid of with a spray.",
        "Never get rid of a wasp nest alone. Get rid of it with help, and seal the wasp nest hole.",
    ]
    chosen = _chosen(bodies, "how to get rid of a wasp nest")
    assert "wasp nest" in chosen, chosen
    assert "rid" not in chosen and "get" not in chosen, chosen


def test_choose_adds_two_page_phrases_as_a_long_tail_after_the_main_terms():
    common = "Gutter cleaning keeps a gutter clear. Gutter cleaning is due before winter. "
    bodies = [
        common + "Terracotta tiles crack with age. Check the whole thing each year.",
        common + "Homes with terracotta tiles need more visits. The whole thing can cost more.",
        common + "A downpipe can block.",
        common + "A downpipe may need flushing.",
        common + "Check each downpipe.",
        common + "Clear the downpipe too.",
    ]
    urls = [f"https://site{i}.example/page" for i in range(len(bodies))]
    chosen = terms.choose(pages_from(bodies), urls, "gutter cleaning cost")
    tail = [c.term for c in chosen if c.long_tail]
    main = [c.term for c in chosen if not c.long_tail]
    assert "gutter cleaning" in main, main
    assert tail == ["terracotta tiles"], tail
    assert [c.long_tail for c in chosen] == sorted(c.long_tail for c in chosen)


def test_build_searches_further_when_one_site_fills_the_results(monkeypatch):
    from engine import serp

    page = pages()
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: page[len(html) % len(page)])

    def result(rank, domain):
        return serp.SerpResult(rank, f"https://{domain}/p{rank}", domain, f"T{rank}", "")

    first = [result(1, "a.example"), result(2, "b.example"), result(3, "c.example")]
    first += [result(r, "a.example") for r in range(4, 20)]
    further = first + [result(r, f"site{r}.example") for r in range(20, 30)]
    depths = []

    def search(keyword, country, language, device, depth, **_):
        depths.append(depth)
        return serp.Serp(keyword, country, language, device, first if depth == 20 else further, [], [], True)

    monkeypatch.setattr(build_mod.serp, "search", search)
    brief = build_mod.build("how to make sourdough starter")
    assert depths == [20, 50]
    read = [c for c in brief["competitors"] if c["score"] is not None]
    assert len(read) == 10 and len({c["domain"] for c in read}) == 10
    assert len(brief["competitors"]) == len(further)

    # Enough readable pages in the first results: no second search.
    depths.clear()
    plenty = [result(r, f"site{r}.example") for r in range(1, 13)]
    monkeypatch.setattr(
        build_mod.serp,
        "search",
        lambda k, c, lang, d, depth, **_: (
            depths.append(depth) or serp.Serp(k, c, lang, d, plenty, [], [], True)
        ),
    )
    build_mod.build("how to make sourdough starter")
    assert depths == [20]


def test_choose_leaves_out_a_place_name_on_its_own_but_keeps_it_in_a_phrase():
    common = "Pipe relining fixes a cracked pipe. Pipe relining Sydney plumbers quote first. "
    bodies = [
        common + f"We work across Sydney. Sydney homes have old pipes. Call our Sydney team {i}."
        for i in range(6)
    ]
    urls = [f"https://site{i}.example/page" for i in range(len(bodies))]
    chosen = [c.term for c in terms.choose(pages_from(bodies), urls, "pipe relining cost")]
    assert "sydney" not in chosen, chosen
    assert any("sydney" in t and " " in t for t in chosen), chosen


def test_choose_keeps_a_place_that_is_part_of_the_keyword():
    bodies = [
        f"A plumber fixes pipes. Across Sydney a plumber costs more. Rates in Sydney vary. Sydney is big {i}."
        for i in range(6)
    ]
    urls = [f"https://site{i}.example/page" for i in range(len(bodies))]
    chosen = [c.term for c in terms.choose(pages_from(bodies), urls, "plumber sydney")]
    assert "sydney" in chosen, chosen


def _stub_web(monkeypatch):
    page = pages()
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: page[len(html) % len(page)])


def _results():
    from engine import serp

    def result(rank, domain):
        return serp.SerpResult(rank, f"https://{domain}/p{rank}", domain, f"T{rank}", "")

    found = [result(1, "a.example"), result(2, "youtube.com"), result(3, "a.example")]
    found += [result(r, f"site{r}.example") for r in range(4, 16)]
    found.append(serp.SerpResult(16, "https://www.google.com/goto?url=x", "google.com", "T16", "", True))
    return found


def test_find_pages_lists_the_results_and_suggests_what_a_build_would_read(monkeypatch):
    from engine import serp

    monkeypatch.setattr(
        build_mod.serp,
        "search",
        lambda k, c, lang, d, depth, **_: serp.Serp(k, c, lang, d, _results(), [], [], True),
    )
    found = build_mod.find_pages("  sourdough   starter ").pages
    assert [f["rank"] for f in found] == list(range(1, 17))
    assert found[1]["note"].startswith("Not an article") and found[1]["choosable"]
    assert found[2]["note"].startswith("Second result") and not found[2]["suggested"]
    assert found[-1]["note"].startswith("Address") and not found[-1]["choosable"]
    suggested = [f["rank"] for f in found if f["suggested"]]
    assert suggested == [1, 4, 5, 6, 7, 8, 9, 10, 11, 12]


def test_build_reads_exactly_the_chosen_pages(monkeypatch):
    from engine import serp

    _stub_web(monkeypatch)
    depths = []
    monkeypatch.setattr(
        build_mod.serp,
        "search",
        lambda k, c, lang, d, depth, **_: (
            depths.append(depth) or serp.Serp(k, c, lang, d, _results(), ["Q?"], [], True)
        ),
    )
    # Two from one site and a video: a person's choice overrides the usual rules.
    only = [
        "https://a.example/p1",
        "https://a.example/p3",
        "https://youtube.com/p2",
        "https://site4.example/p4",
    ]
    brief = build_mod.build("how to make sourdough starter", only=only)
    read = [c["url"] for c in brief["competitors"] if c["score"] is not None]
    assert sorted(read) == sorted(only)
    assert {c["excluded"] for c in brief["competitors"] if c["url"] not in only} == {
        "Not chosen",
        "Address could not be worked out",
    }
    # Four pages is fewer than a build normally settles for, but no deeper search is made.
    assert depths == [20]
    assert brief["questions"] == ["Q?"] and [c["rank"] for c in brief["competitors"]] == list(range(1, 17))


def test_also_cover_keywords_become_terms_whatever_the_pages_say(monkeypatch):
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    keyword = "how to make sourdough starter"
    plain = build_mod.build(keyword, urls=URLS)
    also = ["Room  Temperature", "banana bread recipe", "room temperature", keyword]
    brief = build_mod.build(keyword, urls=URLS, also=also)
    assert brief["also"] == ["room temperature", "banana bread recipe"]
    # The main keyword leads, with its longest part (it is over four words),
    # then the "also cover" keywords.
    assert [t["term"] for t in brief["terms"][:2]] == [keyword, "sourdough starter"]
    first, second = brief["terms"][2:4]
    # One the pages use: its range and evidence come from them.
    assert first["term"] == "room temperature" and first["added"] and first["usedBy"] >= 2
    assert first["tier"] == "essential" and first["weight"] >= 2.0
    # One no page uses: kept, to be used once or twice.
    assert second["term"] == "banana bread recipe" and second["usedBy"] == 0
    assert (second["min"], second["max"], second["weight"]) == (1, 2, 2.0)
    assert second["variants"] == ["banana bread recipe", "banana bread recipes"]
    assert [t["term"] for t in brief["terms"]].count("room temperature") == 1
    # Without them the brief is what it always was.
    assert "also" not in plain and not any(t.get("added") for t in plain["terms"])
    assert not brief["terms"][0].get("added")


def _two_searches(monkeypatch, fail=None):
    """A main keyword with twelve sites, and a second keyword that shares one page and one site with it."""
    from engine import serp

    def result(rank, domain, path="p"):
        return serp.SerpResult(rank, f"https://{domain}/{path}", domain, f"T{rank}", "")

    main = [result(r, f"main{r}.example") for r in range(1, 13)]
    extra = [result(1, "main1.example"), result(2, "main2.example", "other")]
    extra += [result(r, f"extra{r}.example") for r in range(3, 12)]
    asked = []

    def search(keyword, country, language, device, depth, **_):
        asked.append((keyword, depth))
        if keyword == fail:
            raise serp.SerpError("DataForSEO: no results")
        results = main if keyword == "how to make sourdough starter" else extra
        return serp.Serp(keyword, country, language, device, results, [f"About {keyword}?"], [], True)

    monkeypatch.setattr(build_mod.serp, "search", search)
    return asked


def test_each_also_cover_keyword_gets_its_own_search_and_pages(monkeypatch):
    _stub_web(monkeypatch)
    asked = _two_searches(monkeypatch)
    brief = build_mod.build("how to make sourdough starter", also=["Rye Starter"])
    assert sorted(asked) == [("how to make sourdough starter", 20), ("rye starter", 20)]
    comps = brief["competitors"]
    read = [(c["keyword"], c["domain"]) for c in comps if c["score"] is not None]
    # Ten for the main keyword. The second keyword already has one of them, so it adds four.
    assert read[:10] == [("how to make sourdough starter", f"main{r}.example") for r in range(1, 11)]
    assert read[10:] == [("rye starter", f"extra{r}.example") for r in range(3, 7)]
    extra = {c["url"]: c["excluded"] for c in comps if c["keyword"] == "rye starter"}
    assert "https://main1.example/p" not in extra  # listed once, under the main keyword
    assert extra["https://main2.example/other"] == "Second result from the same site"
    assert extra["https://extra7.example/p"].startswith("Not needed")
    assert brief["also"] == ["rye starter"] and brief["terms"][2]["term"] == "rye starter"
    assert all(len(t["uses"]) == 14 for t in brief["terms"])
    assert brief["questions"] == ["About how to make sourdough starter?", "About rye starter?"]


def test_a_failed_search_for_an_also_cover_keyword_names_it(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch, fail="rye starter")
    with pytest.raises(build_mod.BuildError, match='no results \\(searching for "rye starter"\\)'):
        build_mod.build("how to make sourdough starter", also=["rye starter"])


def test_find_pages_groups_results_by_keyword(monkeypatch):
    _two_searches(monkeypatch)
    found = build_mod.find_pages("how to make sourdough starter", also=["rye starter"]).pages
    assert [f["keyword"] for f in found] == ["how to make sourdough starter"] * 12 + ["rye starter"] * 11
    extra = found[12:]
    assert (
        extra[0]["note"] == 'Already listed under "how to make sourdough starter"'
        and not extra[0]["choosable"]
    )
    assert extra[1]["note"].startswith("Second result") and extra[1]["choosable"]
    assert [f["rank"] for f in found[:12] if f["suggested"]] == list(range(1, 11))
    assert [f["rank"] for f in extra if f["suggested"]] == [3, 4, 5, 6]


def test_chosen_pages_can_come_from_any_keyword(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    only = ["https://main1.example/p", "https://main2.example/other", "https://extra9.example/p"]
    brief = build_mod.build("how to make sourdough starter", also=["rye starter"], only=only)
    read = [c["url"] for c in brief["competitors"] if c["score"] is not None]
    assert sorted(read) == sorted(only)


def test_extract_counts_images_in_the_article_only():
    html = HTML.replace(
        "</article>",
        '<figure><img src="/a.jpg" alt="A jar"></figure>'
        '<p><img src="/b.png"> and <img src="/a.jpg"></p></article>',
    ).replace("<footer>", '<footer><img src="/logo.png">')
    page = extract(html, "https://site.example/guide")
    plain = extract(HTML)
    images = [b for b in page.blocks if b["type"] == "image"]
    # Two addresses in the article; the repeat and the footer logo are not counted.
    assert len(images) == 2 and all(b["text"] == "" for b in images)
    assert not [b for b in plain.blocks if b["type"] == "image"]
    # Counting images leaves the text exactly as it was.
    assert [b for b in page.blocks if b["type"] != "image"][: len(plain.blocks)] == plain.blocks
    assert page.words >= plain.words


def test_count_range_runs_from_the_lower_quartile_to_the_second_highest_page():
    assert count_range([4, 6, 8, 10, 40]) == (6, 10)
    assert count_range([0, 0, 0, 3, 9]) == (0, 3)
    assert count_range([5, 7]) == (6, 7)
    assert count_range([]) == (0, 0)


def test_scorer_bridge_counts_shapes():
    doc = [
        {"type": "h1", "text": "T"},
        {"type": "h2", "text": "a"},
        {"type": "p", "text": "x"},
        {"type": "li", "text": "y"},
        {"type": "image", "text": ""},
    ]
    assert scorer.shapes([doc, []]) == [
        {"subheadings": 1, "paragraphs": 1, "images": 1},
        {"subheadings": 0, "paragraphs": 0, "images": 0},
    ]


def _build_with(monkeypatch, made, **kw):
    by_url = dict(zip(URLS, made, strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    return build_mod.build("how to make sourdough starter", urls=URLS, **kw)


def test_build_sets_ranges_for_subheadings_paragraphs_and_images(monkeypatch):
    made = pages()
    for page, extra_heads, images in zip(made, [0, 1, 2, 5], [0, 2, 3, 9], strict=True):
        page.blocks += [{"type": "h3", "text": f"More {n}"} for n in range(extra_heads)]
        page.blocks += [{"type": "image", "text": ""}] * images
    brief = _build_with(monkeypatch, made)
    checks = {c["id"]: c for c in brief["checks"]}
    assert list(checks) == [
        "title",
        "intro",
        "subheadings",
        "heading-terms",
        "paragraphs",
        "images",
        *META_CHECKS,
    ]
    assert checks["subheadings"] == {
        "id": "subheadings",
        "kind": "subheading_range",
        "min": 2,
        "max": 3,
        "weight": 1,
    }
    assert checks["images"] == {"id": "images", "kind": "image_range", "min": 2, "max": 3, "weight": 1}
    paragraphs = [sum(1 for b in p.blocks if b["type"] == "p") for p in made]
    assert checks["paragraphs"]["kind"] == "paragraph_range"
    assert (checks["paragraphs"]["min"], checks["paragraphs"]["max"]) == count_range(paragraphs)
    # The title counts as much as the other five checks on the draft together.
    assert [c["weight"] for c in brief["checks"][:6]] == [5, 1, 1, 1, 1, 1]
    comps = brief["competitors"]
    assert [c["images"] for c in comps] == [0, 2, 3, 9]
    assert [c["paragraphs"] for c in comps] == paragraphs
    # The scorer explains each range against a page's own counts.
    result = scorer.score_blocks(brief, made[3].blocks)
    labels = {c["id"]: (c["label"], c["pass"]) for c in result["checks"]}
    assert labels["images"] == ("Images: 2 to 3 (this draft has 9)", False)
    assert labels["subheadings"] == ("Subheadings: 2 to 3 (this draft has 6)", False)
    # The page with the most paragraphs sits above the range; the next one down is the top of it.
    assert labels["paragraphs"][1] is False
    assert {c["id"]: c["pass"] for c in scorer.score_blocks(brief, made[2].blocks)["checks"]}["paragraphs"]


def test_build_leaves_out_the_image_check_when_the_pages_have_none(monkeypatch):
    brief = _build_with(monkeypatch, pages())
    assert [c["id"] for c in brief["checks"]] == [
        "title",
        "intro",
        "subheadings",
        "heading-terms",
        "paragraphs",
        *META_CHECKS,
    ]
    # Still five points for the title and five shared by the rest.
    assert [c["weight"] for c in brief["checks"][:5]] == [5, 1.25, 1.25, 1.25, 1.25]


META_CHECKS = ["seo-title", "seo-title-length", "description", "description-length"]


def test_a_new_brief_checks_the_seo_title_and_description_for_15_points(monkeypatch):
    brief = _build_with(monkeypatch, pages())
    assert brief["builder"] == BUILDER_VERSION
    assert brief["weights"] == {"coverage": 0.65, "usage": 0.1, "structure": 0.25}
    meta = {c["id"]: c for c in brief["checks"] if c["id"] in META_CHECKS}
    assert [c["kind"] for c in meta.values()] == [
        "keyword_in_seo_title",
        "seo_title_length",
        "keyword_in_description",
        "description_length",
    ]
    assert [c["weight"] for c in meta.values()] == [6, 3, 3, 3]
    # Read from addresses, there is no search to measure: the general guides.
    assert (meta["seo-title-length"]["min"], meta["seo-title-length"]["max"]) == build_mod.TITLE_GUIDE
    assert (meta["description-length"]["min"], meta["description-length"]["max"]) == (
        build_mod.DESCRIPTION_GUIDE
    )
    # Weights are points at the default split: 25 for structure, 15 of them for the four.
    assert sum(c["weight"] for c in brief["checks"]) == 25
    empty = scorer.score_doc(brief, {"type": "doc", "content": []})
    gains = {c["id"]: c["gain"] for c in empty["checks"]}
    assert sum(gains[i] for i in META_CHECKS) == pytest.approx(15)
    keyword = "how to make sourdough starter"
    good = scorer.score_doc(
        brief,
        {"type": "doc", "content": []},
        title=f"{keyword.capitalize()}: a beginner's guide",
        description=f"{keyword.capitalize()} at home with flour and water. " + "x" * 80,
    )
    assert all(c["pass"] for c in good["checks"] if c["id"] in META_CHECKS)
    assert good["score"] - empty["score"] == 15


def test_title_and_description_lengths_come_from_the_search_results(monkeypatch):
    from engine import serp

    made = pages()
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: made[int(html[-1]) % len(made)])
    titles = ["t" * n for n in (40, 50, 55, 58, 62, 70)]
    descriptions = ["d" * n for n in (110, 140, 150, 155, 158, 300)]
    found = [
        serp.SerpResult(i + 1, f"https://site{i}.example/{i}", f"site{i}.example", t, d)
        for i, (t, d) in enumerate(zip(titles, descriptions, strict=True))
    ]
    monkeypatch.setattr(
        build_mod.serp,
        "search",
        lambda k, c, lang, d, depth, **_: serp.Serp(k, c, lang, d, found, [], [], True),
    )
    brief = build_mod.build("how to make sourdough starter")
    checks = {c["id"]: c for c in brief["checks"]}
    # First quartile to the second-highest, as for every other range.
    assert (checks["seo-title-length"]["min"], checks["seo-title-length"]["max"]) == count_range(
        [len(t) for t in titles]
    )
    assert (checks["description-length"]["min"], checks["description-length"]["max"]) == (
        count_range([len(d) for d in descriptions])
    )
    # Set by the search results, so not marked as the general guide.
    assert "general" not in checks["seo-title-length"] and "general" not in checks["description-length"]
    # Each page keeps the description it was found with, as evidence.
    assert [c["description"] for c in brief["competitors"]] == descriptions


def _meta_web(monkeypatch):
    made = pages()
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: made[int(html[-1]) % len(made)])


def _result(rank, domain, title="", description=""):
    from engine import serp

    return serp.SerpResult(rank, f"https://{domain}/{rank}", domain, title, description)


def test_ranking_pages_are_scored_with_their_search_title_and_description(monkeypatch):
    from engine import serp

    _meta_web(monkeypatch)
    keyword = "how to make sourdough starter"
    title = f"{keyword.capitalize()} at home"
    description = f"Learn {keyword} with flour and water, a jar and a week of feeding. " + "x" * 70
    found = [_result(r, f"site{r}.example", title, description) for r in range(1, 7)]
    monkeypatch.setattr(
        build_mod.serp,
        "search",
        lambda k, c, lang, d, depth, **_: serp.Serp(k, c, lang, d, found, [], [], True),
    )
    seen = []
    real = scorer.score_blocks

    def spy(brief, blocks, title="", description=""):
        seen.append((title, description))
        return real(brief, blocks, title, description)

    monkeypatch.setattr(build_mod.scorer, "score_blocks", spy)
    brief = build_mod.build(keyword)
    assert seen and all(s == (title, description) for s in seen)
    # A page with the keyword in a title and description of the right length gets the 15 points.
    meta = {"seo-title", "seo-title-length", "description", "description-length"}
    for comp in brief["competitors"]:
        if comp["score"] is not None:
            assert comp["score"] > real(brief, [])["score"] + 14
    assert {c["id"] for c in brief["checks"]} >= meta


def test_also_cover_results_never_set_the_title_and_description_lengths(monkeypatch):
    from engine import serp

    _meta_web(monkeypatch)
    main = [_result(r, f"main{r}.example", "T", "D") for r in range(1, 7)]
    extra = [_result(r, f"extra{r}.example", "t" * 40, "d" * 130) for r in range(1, 7)]

    def search(keyword, country, language, device, depth, **_):
        results = main if keyword == "how to make sourdough starter" else extra
        return serp.Serp(keyword, country, language, device, results, [], [], True)

    monkeypatch.setattr(build_mod.serp, "search", search)
    only = [r.url for r in extra[:3]]
    brief = build_mod.build("how to make sourdough starter", also=["rye starter"], only=only)
    checks = {c["id"]: c for c in brief["checks"]}
    # No main-keyword page was read, so the general guides apply.
    assert (checks["seo-title-length"]["min"], checks["seo-title-length"]["max"]) == build_mod.TITLE_GUIDE
    assert (checks["description-length"]["min"], checks["description-length"]["max"]) == (
        build_mod.DESCRIPTION_GUIDE
    )
    # Marked, so the editor does not say the ranking pages set it.
    assert checks["seo-title-length"]["general"] and checks["description-length"]["general"]


def test_a_rebuild_keeps_the_search_title_and_description_of_deeper_results(monkeypatch):
    from engine import serp

    _meta_web(monkeypatch)
    deep = [_result(r, f"site{r}.example", "t" * (40 + r), "d" * (130 + r)) for r in range(1, 51)]
    asked = []

    def search(keyword, country, language, device, depth, cache_only=False, **_):
        asked.append((depth, cache_only))
        return serp.Serp(keyword, country, language, device, deep[:depth], [], [], True)

    monkeypatch.setattr(build_mod.serp, "search", search)
    only = [deep[0].url, deep[1].url, deep[20].url]
    brief = build_mod.build("how to make sourdough starter", only=only)
    # The deeper search is read from the cache only: a rebuild never pays for it.
    assert (build_mod.DEEPER_DEPTH, True) in asked and (build_mod.DEEPER_DEPTH, False) not in asked
    comps = {c["url"]: c for c in brief["competitors"]}
    assert comps[deep[20].url]["rank"] == 21 and comps[deep[20].url]["description"] == "d" * 151
    checks = {c["id"]: c for c in brief["checks"]}
    assert (checks["seo-title-length"]["min"], checks["seo-title-length"]["max"]) == count_range(
        [41.0, 42.0, 61.0]
    )


def test_a_rebuild_without_the_deeper_search_cached_reads_the_page_by_its_address(monkeypatch):
    from engine import serp

    _meta_web(monkeypatch)
    first = [_result(r, f"site{r}.example", "t" * 45, "d" * 140) for r in range(1, 21)]

    def search(keyword, country, language, device, depth, cache_only=False, **_):
        if depth == build_mod.DEEPER_DEPTH:
            assert cache_only
            return None
        return serp.Serp(keyword, country, language, device, first, [], [], True)

    monkeypatch.setattr(build_mod.serp, "search", search)
    gone = "https://gone.example/7"
    brief = build_mod.build("how to make sourdough starter", only=[first[0].url, first[1].url, gone])
    assert gone in [c["url"] for c in brief["competitors"] if c["score"] is not None]


def test_serp_can_be_read_from_the_cache_alone():
    from engine import serp

    assert serp.search("never cached keyword", "AU", depth=50, cache_only=True) is None
    key = "cached only kw|AU|en|desktop|50"
    wrapped = ["https://google.com/goto?url=CCC", "https://d.example/q"]
    cache.put("serp", key, _task(wrapped))
    # Links it cannot resolve from the cache are flagged, not sent to the paid converter.
    found = serp.search("cached only kw", "AU", depth=50, cache_only=True)
    assert found is not None and found.results[0].unresolved and found.results[1].url == wrapped[1]


def test_scorer_bridge_measures_lengths_like_the_scorer():
    assert scorer.chars(["  Sourdough   starter ", "Crème brûlée", ""]) == [17, 12, 0]


def test_added_terms_are_kept_without_a_search_and_terms_can_be_left_out(monkeypatch):
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    keyword = "how to make sourdough starter"
    plain = build_mod.build(keyword, urls=URLS)
    names = [t["term"] for t in plain["terms"]]

    brief = build_mod.build(keyword, urls=URLS, add=["banana bread recipe"], off=[names[1], "not a term"])
    # Added like an "also cover" keyword, but it is not one: no search, no `also`.
    assert [t["term"] for t in brief["terms"] if t.get("added")] == ["banana bread recipe"]
    assert "also" not in brief
    assert names[1] not in [t["term"] for t in brief["terms"]]
    assert [t["term"] for t in brief["off"]] == [names[1]]

    # Leaving out and bringing back is exact, and the scorer never sees `at`.
    again = build_mod.leave_out(build_mod.leave_out(dict(plain), [names[0], names[3]]), [])
    assert again["terms"] == plain["terms"] and "off" not in again


def test_tf_is_averaged_over_every_page_and_idf_over_every_word():
    # 2 in 100 words, none in 50, 1 in 200: (0.02 + 0 + 0.005) / 3.
    assert terms.tf([2, 0, 1], [100, 50, 200]) == pytest.approx(0.025 / 3)
    table, floor = terms._background()
    flour, water = table["flour"], table["water"]
    assert terms.idf(["flour"]) == pytest.approx(math.log(1e6 / flour))
    assert terms.idf(["flour", "water"]) == pytest.approx((math.log(1e6 / flour) + math.log(1e6 / water)) / 2)
    # A word the list does not have is rarer than any it does.
    assert terms.idf(["notawordatall"]) == pytest.approx(math.log(1e6 / floor))
    assert terms.idf(["notawordatall"]) > terms.idf(["flour"]) > terms.idf(["water"])


def test_weights_tiers_and_order_follow_tf_idf(monkeypatch):
    brief = _build_with(monkeypatch, pages())
    assert brief["terms"] == _build_with(monkeypatch, pages())["terms"]
    _, words = scorer.count([{"variants": ["starter"]}], [p.blocks for p in pages()])
    chosen = [t for t in brief["terms"] if t["tier"] != "longtail"]
    for t in chosen:
        assert t["tfidf"]["tf"] == pytest.approx(terms.tf(t["uses"], words), abs=1e-6), t
        assert abs(t["weight"] - (0.5 + 2.5 * t["tfidf"]["share"] ** 0.5)) < 0.06 or t["weight"] == 2.0, t
    assert max(t["tfidf"]["share"] for t in chosen) == 1.0
    assert max(t["weight"] for t in chosen) == 3.0
    # The keyword and its longest part lead the list; everything after them is in order.
    rest = [t["tfidf"]["share"] for t in chosen if t["weight"] != 2.0]
    assert rest == sorted(rest, reverse=True)


def test_a_term_on_too_few_pages_does_not_weigh_on_the_ones_kept(monkeypatch):
    plain = _build_with(monkeypatch, pages())
    made = pages()
    made[0].blocks.append({"type": "p", "text": "Use a banneton. " * 60})
    made[1].blocks.append({"type": "p", "text": "Use a banneton."})
    brief = _build_with(monkeypatch, made)
    assert "banneton" not in [t["term"] for t in brief["terms"]]
    assert max(t["tfidf"]["share"] for t in brief["terms"]) == 1.0
    assert max(t["weight"] for t in brief["terms"]) == 3.0
    tiers = {t["term"]: t["tier"] for t in brief["terms"]}
    assert tiers["discard"] == next(t["tier"] for t in plain["terms"] if t["term"] == "discard")
    # Asked for, it is kept, but two pages are too few for it to set the top.
    asked = _build_with(monkeypatch, made, add=["banneton"])
    weights = {t["term"]: t["weight"] for t in asked["terms"] if t["term"] != "banneton"}
    assert weights == {t["term"]: t["weight"] for t in brief["terms"]}


def test_adding_a_common_word_never_moves_the_other_terms_weights(monkeypatch):
    plain = _build_with(monkeypatch, pages())
    typed = _build_with(monkeypatch, pages(), add=["the"])
    the = next(t for t in typed["terms"] if t["term"] == "the")
    assert the["weight"] >= 2.0 and the["tfidf"]["share"] <= 1.0
    before = {t["term"]: t["weight"] for t in plain["terms"]}
    assert {t["term"]: t["weight"] for t in typed["terms"] if t["term"] != "the"} == before
    # A term the pages already share still sets the top when someone also asks for it.
    top = max(plain["terms"], key=lambda t: t["tfidf"]["share"])
    asked = _build_with(monkeypatch, pages(), add=[top["term"]])
    assert {t["term"]: t["tfidf"]["share"] for t in asked["terms"]} == {
        t["term"]: t["tfidf"]["share"] for t in plain["terms"]
    }


def test_a_page_outline_is_its_subheadings_in_order_without_the_title():
    page = Page(
        title="Sourdough guide",
        blocks=[
            {"type": "h1", "text": "Sourdough guide"},
            {"type": "p", "text": "A starter is flour and water."},
            {"type": "h2", "text": "Feeding your starter"},
            {"type": "li", "text": "A clean jar"},
            {"type": "h3", "text": "When is it ready?"},
        ],
    )
    assert page.outline == [
        {"level": 2, "text": "Feeding your starter"},
        {"level": 3, "text": "When is it ready?"},
    ]


def test_build_keeps_each_read_page_headings_as_evidence(monkeypatch):
    made = pages()
    by_url = dict(zip(URLS, made, strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    brief = build_mod.build(
        "how to make sourdough starter", urls=URLS + ["https://www.youtube.com/watch?v=1"]
    )
    comps = brief["competitors"]
    assert [c["headings"] for c in comps[:4]] == [p.outline for p in made]
    assert all(len(c["headings"]) == c["subheadings"] for c in comps[:4])
    # A page that was not read has no outline to show.
    assert "headings" not in comps[-1]


def test_a_page_reads_the_same_however_often_it_is_read():
    html = HTML.replace("</article>", '<figure><img src="/a.jpg" alt="A jar"></figure></article>')
    first = extract(html, "https://site.example/guide")
    assert first.words > 50 and first.subheadings == 2
    # A rebuild in a long-running worker reads the same pages again and again.
    for _ in range(4):
        assert extract(html, "https://site.example/guide") == first


def test_choose_keeps_a_noun_and_ing_name_the_tagger_reads_as_a_verb():
    # The tagger reads "sanding" as a verb in most of these sentences.
    bodies = [
        "Book floor sanding and polishing in spring. Most floor sanding is done with a drum sander.",
        "We did the floor sanding, then the coating. A drum sander is loud.",
        "Most floor sanding is done in a day. Hire a drum sander from the shop.",
        "Book floor sanding early. The drum sander needs fine paper.",
    ]
    chosen = _chosen(bodies, "how to polish floorboards")
    assert "floor sanding" in chosen, chosen
    assert "drum sander" in chosen, chosen


def test_choose_keeps_a_name_that_opens_with_an_ing_or_ed_describing_word():
    bodies = [
        "The liner bonds to the existing pipe wall. Damaged pipes leak into the soil.",
        "Line the existing pipe instead. Roots crack damaged pipes further.",
        "Reline the existing pipe from inside. Damaged pipes let roots in.",
        "Keep the existing pipe in the ground. Damaged pipes cost more each year.",
    ]
    chosen = _chosen(bodies, "pipe relining vs replacement")
    assert "existing pipe" in chosen, chosen
    assert "damaged pipes" in chosen, chosen
    # The describing word is not a term on its own.
    assert "damaged" not in chosen and "existing" not in chosen, chosen


def test_choose_keeps_a_two_word_name_ending_in_ing_from_the_keyword():
    # "pipe relining" is a verb after a capitalized "Pipe" in a heading and in most sentences.
    bodies = [
        "Pipe relining fixes cracks without digging. We recommend pipe relining for old clay pipes.",
        "Ask about pipe relining before you dig. Pipe relining is cheaper than digging up the yard.",
        "We recommend pipe relining for old clay pipes. Ask about pipe relining today.",
        "Pipe relining fixes cracks fast. Ask about pipe relining for your drain.",
    ]
    chosen = _chosen(bodies, "pipe relining vs replacement", headings=["Pipe Relining vs Replacement"] * 4)
    assert "pipe relining" in chosen, chosen


def test_the_keyword_is_always_kept_even_when_one_page_uses_it():
    bodies = [
        "Computer repair takes a day. Computer repair cost depends on the fault.",
        "Book a computer repair today. A technician checks the computer repair first.",
        "Most computer repair is done on site by a technician.",
        "Computer repair is cheaper than a new machine. Ask a technician.",
    ]
    chosen = terms.choose(
        pages_from(bodies), [f"https://site{i}.example/p" for i in range(4)], "computer repair cost"
    )
    assert chosen[0].term == "computer repair cost" and chosen[0].keyword, [c.term for c in chosen]


def test_a_keyword_over_four_words_is_kept_with_its_longest_part_used_on_three_pages():
    bodies = [
        "Hot water system installation is quick. A gas hot water system heats fast. "
        "Hot water system installation needs a plumber.",
        "Book hot water system installation early. Every hot water system has a valve.",
        "Hot water system installation cost depends on the tank. The hot water system sits outside.",
        "Ask about hot water system installation. Your hot water system lasts ten years.",
    ]
    keyword = "hot water system installation cost"
    chosen = terms.choose(pages_from(bodies), [f"https://site{i}.example/p" for i in range(4)], keyword)
    by_term = {c.term: c for c in chosen}
    assert keyword in by_term and by_term[keyword].keyword, list(by_term)
    assert by_term["hot water system installation"].keyword_part, list(by_term)


def test_a_phrase_from_the_keyword_is_not_dropped_as_a_piece_of_a_longer_name():
    bodies = [
        "A hot water system needs a valve. Hot water runs from the tank. The hot water system lasts.",
        "Your hot water system has a tank. Hot water is ready in minutes. The hot water system works.",
        "Replace the hot water system when the tank leaks. Every hot water system needs a valve.",
        "The hot water system sits outside. Service the hot water system each year.",
    ]
    chosen = _chosen(bodies, "hot water installation cost")
    assert "hot water" in chosen, chosen
    assert "water system" not in chosen, chosen


def test_a_phrase_most_pages_use_on_its_own_is_not_a_piece_of_a_longer_name():
    bodies = [
        "Tap water is safe. A tap water filter costs little. "
        "Use a tap water filter. A tap water filter fits.",
        "Tap water tastes fine. Fit a tap water filter. The tap water filter lasts. "
        "A tap water filter helps.",
        "Most tap water is clean. Buy a tap water filter. Change the tap water filter. "
        "Tap water filter cartridges.",
        "Boil tap water first. A tap water filter is cheap.",
    ]
    chosen = _chosen(bodies, "best jug for the fridge")
    assert "tap water" in chosen, chosen


def test_extract_counts_the_visible_words_of_the_whole_page():
    article = " ".join(["Gutter cleaning keeps water away from the walls and stops damp getting in."] * 8)
    widget = " ".join(["Great service, five stars, would book again."] * 200)
    page = extract(
        "<html><head><title>Gutter cleaning | Site</title><style>p { color: red }</style></head>"
        f"<body><article><h1>Gutter cleaning</h1><p>{article}</p></article>"
        f"<footer><script>var hidden = 1;</script><div class='reviews'>{widget}</div></footer></body></html>"
    )
    # The heading, the article and the widget; never the title, the style or the script.
    assert page.visible_words == 2 + 8 * 13 + 200 * 7


def test_a_page_read_thinly_is_flagged_in_the_brief(monkeypatch):
    by_url = dict(zip(URLS, pages(), strict=True))
    by_url[URLS[2]].visible_words = by_url[URLS[2]].words * 20
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    brief = build_mod.build("how to make sourdough starter", urls=URLS)
    assert [bool(c.get("thin")) for c in brief["competitors"]] == [False, False, True, False]
    keyword = next(t for t in brief["terms"] if t["term"] == "how to make sourdough starter")
    assert keyword["tier"] == "essential" and keyword["min"] == 1


def test_a_plural_noun_and_an_ing_verb_is_not_a_name():
    bodies = [
        "Wasps flying near the eaves mean a nest. A wasp nest grows fast.",
        "Watch for wasps flying in and out. The wasp nest is under the roof.",
        "Wasps flying low are looking for food. Spray the wasp nest at night.",
        "More wasps flying means a bigger wasp nest.",
    ]
    chosen = _chosen(bodies, "how to get rid of a wasp nest")
    assert "wasp nest" in chosen, chosen
    assert "wasps flying" not in chosen, chosen


def _choose(bodies, keyword, **kw):
    urls = [f"https://site{i}.example/p" for i in range(len(bodies))]
    return terms.choose(pages_from(bodies), urls, keyword, **kw)


def test_the_keyword_is_not_kept_twice_under_another_spelling():
    bodies = ["Computer repair is expensive. Call us."] * 4
    for keyword, other in [("computer repairs", "computer repair"), ("hot-water system", "hot water system")]:
        chosen = _choose([b.replace("Computer repair", other.capitalize()) for b in bodies], keyword)
        probes = [{"variants": c.variants} for c in chosen]
        found = scorer.count(probes, [[{"type": "p", "text": other}]])[0][0]
        assert sum(1 for n in found if n) == 1, [c.term for c in chosen]
        assert chosen[0].keyword, [c.term for c in chosen]


@pytest.fixture
def mixed_installation_pages(monkeypatch):
    bodies = ["Hot Water System Installation is expensive."] + [
        "Hot Water Systems Installation is expensive."
    ] * 3
    by_url = dict(zip(URLS, pages_from(bodies), strict=True))
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    return bodies


def test_keyword_with_mixed_spellings_earns_credit_once(mixed_installation_pages):
    keyword = "hot water system installation"
    brief = build_mod.build(keyword, urls=URLS)
    draft = [{"type": "p", "text": keyword}]
    counts, _ = scorer.count(brief["terms"], [draft])
    matched = [t["term"] for t, count in zip(brief["terms"], counts[0], strict=True) if count]
    assert matched == [keyword]
    assert brief["terms"][0]["usedBy"] == 4
    assert brief["terms"][0]["signals"]["prevalence"] == 1.0


def test_adding_an_equivalent_long_keyword_keeps_one_essential_term(mixed_installation_pages):
    keyword = "hot water system installation cost"
    plain = build_mod.build(keyword, urls=URLS)
    brief = build_mod.build(keyword, urls=URLS, add=["hot water system installation costs"])
    equivalent = [t for t in brief["terms"] if t["term"] in {keyword, "hot water system installation costs"}]
    assert [t["term"] for t in equivalent] == [keyword]
    assert equivalent[0]["added"] and equivalent[0]["tier"] == "essential"
    draft = [{"type": "p", "text": "hot water system installation"}]
    assert scorer.score_blocks(brief, draft)["score"] == scorer.score_blocks(plain, draft)["score"]


def test_longest_keyword_part_combines_evidence_across_spellings(mixed_installation_pages):
    chosen = _choose(mixed_installation_pages, "hot water system installation cost")
    parts = [c.term for c in chosen if c.keyword_part]
    assert parts == ["hot water system installation"]


def test_the_longest_part_of_a_long_keyword_needs_three_pages():
    bodies = [
        "Hot water system installation is quick. The hot water system sits outside.",
        "Book hot water system installation early. Every hot water system has a valve.",
        "A hot water system heats fast. The hot water system lasts ten years.",
        "Your hot water system needs a valve. Service the hot water system yearly.",
    ]
    chosen = _choose(bodies, "how much does hot water system installation cost")
    parts = [c.term for c in chosen if c.keyword_part]
    assert parts == ["hot water system"], parts


def test_the_longest_part_of_a_long_keyword_is_found_in_its_plural():
    bodies = ["We supply hot water system installations. Call today for a quote."] * 6
    chosen = _choose(bodies, "hot water system installation cost")
    parts = [c for c in chosen if c.keyword_part]
    assert len(parts) == 1 and len(parts[0].key) == 4, [c.term for c in parts]


def test_a_long_keyword_shows_the_evidence_for_it(monkeypatch):
    bodies = ["Hot water system installation cost depends on the tank. Ask a plumber."] * 6
    made = pages_from(bodies)
    urls = [f"https://site{i}.example/p" for i in range(6)]
    by_url = dict(zip(urls, made, strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 5)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    brief = build_mod.build("hot water system installation cost", urls=urls)
    keyword = brief["terms"][0]
    assert keyword["term"] == "hot water system installation cost" and keyword["usedBy"] == 6
    assert keyword["signals"]["prevalence"] == 1.0, keyword["signals"]
    assert keyword["signals"]["relevance"] == 1.0, keyword["signals"]
    assert keyword["signals"]["specificity"] > 0, keyword["signals"]


def test_a_describing_word_before_another_describing_word_still_opens_a_name():
    bodies = [
        "We repair damaged old pipes. Damaged old pipes leak.",
        "Damaged old pipes crack in winter. Call about damaged old pipes.",
        "Most damaged old pipes can be relined. We fix damaged old pipes.",
        "Replace damaged old pipes early. Damaged old pipes cost more.",
    ]
    assert "damaged old pipes" in _chosen(bodies, "pipe relining")


def test_anonymized_parts_of_a_page_are_not_counted_as_visible_words():
    article = " ".join(["Gutter cleaning keeps water away from the walls and stops damp getting in."] * 8)
    hidden = " ".join(["Great service, five stars, would book again."] * 100)
    page = extract(
        f"<html><body><article><h1>Gutter cleaning</h1><p>{article}</p></article>"
        f"<footer><div hidden>{hidden}</div><div style='display: none'>{hidden}</div>"
        f"<div aria-hidden='true'>{hidden}</div></footer></body></html>"
    )
    assert page.visible_words == 2 + 8 * 13


def test_an_asked_for_term_stays_marked_as_added_when_it_is_also_the_keyword_part():
    chosen = terms.choose(pages(), URLS, "how to make sourdough starter", also=["sourdough starter"])
    starter = next(c for c in chosen if c.term == "sourdough starter")
    assert starter.added and starter.keyword_part


def test_scorer_bridge_measures_sentences_like_the_scorer():
    doc = [
        {"type": "h1", "text": "A title is not a sentence"},
        {"type": "p", "text": "Feed it daily. Use 3.5 g of flour, e.g. rye."},
        {"type": "li", "text": "A list item is not read"},
    ]
    measured = scorer.readings([doc, []])
    grades = [m.pop("grade") for m in measured]
    assert grades == [0, 0]
    harder = [{"type": "p", "text": "Refrigeration considerably decelerates fermentation."}]
    assert scorer.readings([harder])[0]["grade"] > 12
    assert measured == [
        {"sentences": 2, "words": 12, "long": 0, "average": 6, "longShare": 0},
        {"sentences": 0, "words": 0, "long": 0, "average": 0, "longShare": 0},
    ]


def test_reading_guide_is_the_middle_half_of_the_pages_with_sentences():
    def m(average, share, sentences=10):
        long = round(share * sentences)
        return {
            "sentences": sentences,
            "average": average,
            "long": long,
            "longShare": share,
            "grade": average / 2,
        }

    guide = build_mod.reading_guide([m(12, 0.0), m(14, 0.1), m(18, 0.2), m(30, 0.5), m(0, 0, sentences=0)])
    # The page with no sentences is left out: quartiles of 12, 14, 18 and 30.
    assert guide == {
        "average": {"min": 14, "max": 21},
        "long": {"min": 8, "max": 28},
        "grade": {"min": 7, "max": 11},
    }
    # Halves round up, as the browser rounds the draft's figures.
    assert build_mod.reading_guide([m(12.5, 0.575, 40)] * 3) == {
        "average": {"min": 13, "max": 13},
        "long": {"min": 58, "max": 58},
        "grade": {"min": 6, "max": 6},
    }
    # The grade's formula was fitted to English.
    assert "grade" not in build_mod.reading_guide([m(12.5, 0.575, 40)] * 3, english=False)
    # A half the quartile arithmetic leaves a hair under still goes up: 1, 17 and 17 of 24.
    assert build_mod.reading_guide([m(10, 1 / 24, 24), m(10, 17 / 24, 24), m(10, 17 / 24, 24)])["long"] == {
        "min": 38,
        "max": 71,
    }
    # Fewer than three pages with sentences give no guide, not a guess.
    assert build_mod.reading_guide([m(12, 0.0), m(14, 0.1), m(0, 0, sentences=0)]) is None


def test_build_stores_the_pages_sentence_lengths_and_their_range(monkeypatch):
    made = pages()
    brief = _build_with(monkeypatch, made)
    measured = scorer.readings([p.blocks for p in made])
    assert brief["reading"] == build_mod.reading_guide(measured)
    assert [c["reading"]["sentences"] for c in brief["competitors"]] == [m["sentences"] for m in measured]
    assert [c["reading"]["average"] for c in brief["competitors"]] == [
        build_mod.half_up(10 * m["average"]) / 10 for m in measured
    ]
    # Evidence only: the same pages score the same with or without the guide.
    without = {k: v for k, v in brief.items() if k != "reading"}
    for page in made:
        assert (
            scorer.score_blocks(brief, page.blocks)["score"]
            == scorer.score_blocks(without, page.blocks)["score"]
        )


def test_also_cover_pages_never_set_the_reading_guide(monkeypatch):
    from engine import serp

    _meta_web(monkeypatch)
    keyword, extra = "how to make sourdough starter", "rye starter"
    main = [_result(i, f"main{i}.example") for i in range(1, 7)]
    other = [_result(i, f"extra{i}.example") for i in range(1, 7)]
    monkeypatch.setattr(
        build_mod.serp,
        "search",
        lambda kw, country, language, device, depth, **_: serp.Serp(
            kw, country, language, device, main if kw == keyword else other, [], [], True
        ),
    )
    brief = build_mod.build(keyword, also=[extra], only=[r.url for r in other[:3]])
    assert "reading" not in brief
    # Each page still keeps its own figures as evidence.
    assert all("reading" in c for c in brief["competitors"] if c["excluded"] is None)
