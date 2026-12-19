import copy
import json
from pathlib import Path

import httpx
import pytest

from engine import answers, cache, fetch, serp
from engine import build as build_mod

from .pages import URLS, pages

FIXTURES = Path(__file__).parent / "fixtures" / "dataforseo"
KEYWORD = "how to make sourdough starter"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text("utf-8"))


class FakeDataForSEO:
    """Stands in for DataForSEO with the fixtures, and counts what would have been paid for."""

    def __init__(self, failing: set[str] | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.failing = failing or set()

    def __call__(self, url, json=None, auth=None, timeout=None):
        body = json[0]
        self.calls.append((url, body))
        if "ai_mode" in url:
            data = _fixture("ai_mode.json")
        else:
            engine = url.split("/ai_optimization/")[1].split("/")[0]
            data = _fixture("llm_response.json")
            if engine in self.failing:
                data["tasks"][0].update(status_code=40501, status_message="Invalid Field: 'model_name'.")
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))


@pytest.fixture
def keys(monkeypatch):
    # Made-up values: the fake above answers every request.
    monkeypatch.setenv("DATAFORSEO_LOGIN", "login@example.com")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "not-a-real-password")


@pytest.fixture
def from_urls(monkeypatch):
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])


def _spend_lines() -> list[dict]:
    path = cache.cache_dir() / "spend.jsonl"
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []


def test_claims_are_sentences_and_list_items_without_markup_or_filler():
    text = (
        "## Making a starter\n"
        "Here are the steps:\n"
        "1. **Mix flour and water** in a clean jar [1].\n"
        "- Feed it once a day; discard half before each feed.\n"
        "Read more at [the guide](https://bakery.example/guide).\n"
        "**Tips**\n"
        "| Day | What to do |\n"
        "How long does it take? I hope this helps!\n"
        "It takes about a week, e.g. seven days at room temperature."
    )
    assert answers.claims(text) == [
        "Mix flour and water in a clean jar.",
        "Feed it once a day.",
        "Discard half before each feed.",
        "Read more at the guide.",
        "It takes about a week, e.g. seven days at room temperature.",
    ]


def _sample(sample_id: str, text: str) -> dict:
    return {"id": sample_id, "source": sample_id.split("-")[0], "text": text}


def test_a_fact_needs_two_samples_and_lists_them():
    samples = [
        _sample("chat_gpt-1", "Feed the starter once a day with flour and water. Keep it in a warm spot."),
        _sample("chat_gpt-2", "Give the starter flour and water once a day."),
        _sample("perplexity-1", "Feed your starter flour and water once a day. Use a glass jar always."),
    ]
    found = answers.facts(samples, KEYWORD)
    assert [(f["samples"], f["sources"]) for f in found] == [
        (["chat_gpt-1", "chat_gpt-2", "perplexity-1"], ["chat_gpt", "perplexity"])
    ]
    assert found[0]["id"] == "fact-1" and "once a day" in found[0]["text"]


def test_different_quantities_are_different_facts():
    samples = [
        _sample("a-1", "Most homes need their gutters cleaned twice a year."),
        _sample("b-1", "Homes under large trees may need gutters cleaned three or four times a year."),
    ]
    assert answers.facts(samples, "how to clean gutters") == []


def test_facts_are_the_same_for_the_same_answers():
    samples = [
        _sample(f"s-{i}", t)
        for i, t in enumerate(["A starter takes a week to rise.", "It takes a week."] * 3)
    ]
    assert answers.facts(samples, KEYWORD) == answers.facts(copy.deepcopy(samples), KEYWORD)


def test_each_engine_is_asked_with_web_search_and_the_country_where_offered(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "IE")
    bodies = {url.split("/")[-3] if "ai_optimization" in url else "ai_mode": body for url, body in fake.calls}
    assert len(fake.calls) == len(answers.ENGINES) * answers.SAMPLES + 1
    assert bodies["chat_gpt"] == {
        "user_prompt": KEYWORD,
        "model_name": "gpt-4o-mini",
        "web_search": True,
        "force_web_search": True,
        "web_search_country_iso_code": "IE",
    }
    assert bodies["perplexity"]["web_search_country_iso_code"] == "IE"
    # Claude's web search cannot be pointed at Ireland, and Gemini's at no country.
    assert "web_search_country_iso_code" not in bodies["claude"]
    assert "web_search_country_iso_code" not in bodies["gemini"]
    assert bodies["ai_mode"] == {
        "keyword": KEYWORD,
        "location_code": 2372,
        "language_code": "en",
        "device": "desktop",
    }


def test_a_build_keeps_facts_answers_and_cost_and_a_rebuild_pays_nothing(keys, from_urls, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    brief = build_mod.build(KEYWORD, urls=URLS)
    asked = len(answers.ENGINES) * answers.SAMPLES + 1
    assert len(fake.calls) == asked
    assert len(_spend_lines()) == asked
    ai = brief["ai"]
    assert [s["id"] for s in ai["samples"]][:2] == ["ai_mode", "chat_gpt-1"]
    chat = ai["samples"][1]
    assert chat["webSearch"] is True and chat["model"] == "gpt-4o-mini-2024-07-18"
    assert chat["citations"] == [{"title": "Starter basics", "url": "https://bakery.example/starter"}]
    assert ai["cost"] == pytest.approx(0.004 + 12 * 0.00121)
    assert ai["facts"] and all(len(f["samples"]) >= answers.MIN_SAMPLES for f in ai["facts"])
    texts = [f["text"] for f in ai["facts"]]
    assert any("seven days" in t or "a week" in t for t in texts)
    json.dumps(brief)

    again = build_mod.build(KEYWORD, urls=URLS)
    assert len(fake.calls) == asked, "a rebuild from the cache must not pay again"
    assert len(_spend_lines()) == asked
    assert again["ai"] == ai


def test_a_failed_engine_is_listed_and_asked_again_next_time(keys, from_urls, monkeypatch):
    fake = FakeDataForSEO(failing={"claude"})
    monkeypatch.setattr(httpx, "post", fake)
    brief = build_mod.build(KEYWORD, urls=URLS)
    assert [f["id"] for f in brief["ai"]["failed"]] == ["claude-1", "claude-2", "claude-3"]
    assert brief["ai"]["failed"][0]["error"] == "DataForSEO: Invalid Field: 'model_name'."
    assert not any(s["source"] == "claude" for s in brief["ai"]["samples"])
    before = len(fake.calls)
    build_mod.build(KEYWORD, urls=URLS)
    assert len(fake.calls) - before == answers.SAMPLES


def test_without_keys_only_cached_answers_are_used(from_urls, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("no request without keys")

    monkeypatch.setattr(httpx, "post", refuse)
    brief = build_mod.build(KEYWORD, urls=URLS)
    assert brief["ai"] == {"facts": [], "samples": [], "cost": 0}


def test_cache_only_never_asks_even_with_keys(keys, from_urls, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("cache only")

    monkeypatch.setattr(httpx, "post", refuse)
    cache.put(
        "ai-answer",
        answers.answer_key("chat_gpt", KEYWORD, "AU", 1),
        _fixture("llm_response.json")["tasks"][0],
    )
    brief = build_mod.build(KEYWORD, urls=URLS, answers_cache_only=True)
    assert [s["id"] for s in brief["ai"]["samples"]] == ["chat_gpt-1"]


def test_the_search_keeps_the_ai_overview_and_asks_for_it_on_the_main_keyword(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(json[0])
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_fixture("organic_with_ai_overview.json")]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    found = serp.search(KEYWORD, "AU", depth=20, ai_overview=True)
    assert sent[0]["load_async_ai_overview"] is True
    sample = answers.overview_sample(found.ai_overview)
    assert sample["id"] == "ai_overview" and sample["cost"] == 0
    assert answers.claims(sample["text"]) == [
        "Mix equal weights of flour and water and feed the mix once a day.",
        "A starter takes about seven days to become active.",
    ]
    assert sample["citations"] == [{"title": "Starter basics", "url": "https://bakery.example/starter"}]
    # Served from the cache, with the overview, and without asking again.
    assert serp.search(KEYWORD, "AU", depth=20).ai_overview == found.ai_overview and len(sent) == 1


def test_also_cover_searches_do_not_pay_for_an_ai_overview(monkeypatch):
    asked = {}

    def search(keyword, country, language, device, depth=10, cache_only=False, ai_overview=False, **_):
        asked[keyword] = ai_overview
        return serp.Serp(keyword, country, language, device, [], [], [], True)

    monkeypatch.setattr(build_mod.serp, "search", search)
    build_mod._search_all(["main keyword", "other keyword"], "AU", "en", "desktop")
    assert asked == {"main keyword": True, "other keyword": False}


class Gone(Exception):
    pass


def test_a_brief_deleted_part_way_pays_for_no_more_answers(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    cache.put(
        "ai-answer",
        answers.answer_key("chat_gpt", KEYWORD, "AU", 1),
        _fixture("llm_response.json")["tasks"][0],
    )

    def still_wanted():
        raise Gone

    with pytest.raises(Gone):
        answers.ask(KEYWORD, "AU", before_paying=still_wanted)
    assert fake.calls == [] and _spend_lines() == []


def test_a_build_passes_its_check_to_the_answers(from_urls, monkeypatch):
    seen = {}

    def ask(*args, **kwargs):
        seen["check"] = args[5] if len(args) > 5 else kwargs.get("before_paying")
        return answers.Asked([], [])

    monkeypatch.setattr(build_mod.answers, "ask", ask)

    def still_wanted():
        return None

    build_mod.build(KEYWORD, urls=URLS, still_wanted=still_wanted)
    assert seen["check"] is still_wanted
