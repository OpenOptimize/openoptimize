import json
import threading
import time
from pathlib import Path

import httpx
import pytest

from engine import answers, cache, fetch, scorer, serp
from engine import build as build_mod

from .pages import URLS, pages

FIXTURES = Path(__file__).parent / "fixtures" / "dataforseo"
KEYWORD = "how to make sourdough starter"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text("utf-8"))


class FakeDataForSEO:
    """Stands in for DataForSEO with the fixtures, and counts what would have been paid for."""

    def __init__(self, failing=None, code=40501, empty_ai_mode=False, reply=None, delay=None, texts=None):
        self.calls: list[tuple[str, dict]] = []
        self.failing = failing or set()
        self.code = code
        self.empty_ai_mode = empty_ai_mode
        self.reply = reply
        self.delay = delay or {}
        self.texts = texts or {}

    def __call__(self, url, json=None, auth=None, timeout=None):
        body = json[0]
        self.calls.append((url, body))
        if "ai_mode" in url:
            data = _fixture("ai_mode.json")
            if self.empty_ai_mode:
                data["tasks"][0]["result"][0]["items"] = []
        else:
            engine = url.split("/ai_optimization/")[1].split("/")[0]
            time.sleep(self.delay.get(engine, 0))
            if self.reply is not None:
                return httpx.Response(200, json=self.reply(engine), request=httpx.Request("POST", url))
            data = _fixture("llm_response.json")
            if engine in self.texts:
                data["tasks"][0]["result"][0]["items"][0]["sections"][0]["text"] = self.texts[engine]
            if engine in self.failing:
                data["tasks"][0].update(status_code=self.code, status_message="Invalid Field: 'model_name'.")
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
    # A busy moment, not a refusal of what was asked.
    fake = FakeDataForSEO(failing={"claude"}, code=50000)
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

    def still_wanted():
        raise Gone

    with pytest.raises(Gone):
        answers.ask(KEYWORD, "AU", before_paying=still_wanted)
    assert fake.calls == [] and _spend_lines() == []


def test_a_build_checks_the_brief_is_still_wanted_before_paying_for_answers(from_urls, monkeypatch):
    checks = []

    def ask(keyword, country, language, device, before_paying):
        before_paying()
        return answers.Asked([], [])

    monkeypatch.setattr(build_mod.answers, "ask", ask)
    build_mod.build(KEYWORD, urls=URLS, still_wanted=lambda: checks.append(1))
    assert checks, "the answers must run the brief's own check before paying"


def test_a_failed_build_buys_no_more_answers(monkeypatch):
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, None, "none", "HTTP 403")
    )
    release, outcome = threading.Event(), {}

    def ask(keyword, country, language, device, before_paying):
        release.wait(5)
        try:
            before_paying()
            outcome["paid"] = True
        except Exception as e:
            outcome["stopped"] = type(e).__name__
        return answers.Asked([], [])

    monkeypatch.setattr(build_mod.answers, "ask", ask)
    with pytest.raises(build_mod.BuildError):
        build_mod.build(KEYWORD, urls=URLS)
    release.set()
    for _ in range(200):
        if outcome:
            break
        time.sleep(0.01)
    assert outcome == {"stopped": "_Failed"}


def test_sentences_split_after_words_that_end_like_abbreviations():
    text = (
        "Always check the ladder first. Then scoop the leaves out by hand. "
        "Gloves keep your hands safe from rust. Ask Dr. Smith about the ladder."
    )
    assert answers.claims(text) == [
        "Always check the ladder first.",
        "Then scoop the leaves out by hand.",
        "Gloves keep your hands safe from rust.",
        "Ask Dr. Smith about the ladder.",
    ]


def test_a_bold_sentence_is_a_claim_and_a_summing_up_opener_is_dropped():
    text = (
        "**Always wear gloves when cleaning gutters.**\n"
        "**Safety first**\n"
        "Overall, a starter needs a week to settle."
    )
    assert answers.claims(text) == [
        "Always wear gloves when cleaning gutters.",
        "A starter needs a week to settle.",
    ]


ENGINE_TEXTS = {
    "chat_gpt": "Feed the starter once a day with flour and water. Keep the jar somewhere warm.",
    "perplexity": "Give your starter flour and water once a day. A starter takes a week to become active.",
    "gemini": "A starter becomes active after about a week. Keep the jar somewhere warm and draught free.",
    "claude": "Discard half the starter before each feed. Feed it flour and water once a day.",
}


def test_facts_do_not_depend_on_which_answer_came_back_first(keys, from_urls, monkeypatch, tmp_path):
    briefs = []
    for i, delays in enumerate([{"chat_gpt": 0.05}, {"claude": 0.05, "gemini": 0.03}]):
        monkeypatch.setenv("OPENOPTIMIZE_CACHE_DIR", str(tmp_path / f"cache{i}"))
        monkeypatch.setattr(httpx, "post", FakeDataForSEO(delay=delays, texts=ENGINE_TEXTS))
        briefs.append(build_mod.build(KEYWORD, urls=URLS)["ai"])
    assert briefs[0] == briefs[1]
    assert len(briefs[0]["facts"]) >= 3


def test_an_odd_reply_is_listed_and_the_brief_is_still_built(keys, from_urls, monkeypatch):
    def reply(engine):
        if engine == "chat_gpt":
            return []
        task = _fixture("llm_response.json")
        if engine == "gemini":
            task["tasks"][0]["result"][0]["items"] = "not a list of items"
        return task

    monkeypatch.setattr(httpx, "post", FakeDataForSEO(reply=reply))
    ai = build_mod.build(KEYWORD, urls=URLS)["ai"]
    errors = {f["id"]: f["error"] for f in ai["failed"]}
    assert errors["chat_gpt-1"] == "DataForSEO sent a reply that could not be read"
    assert errors["gemini-1"] == "Unreadable answer: AttributeError"
    assert {s["source"] for s in ai["samples"]} == {"ai_mode", "perplexity", "claude"}


def test_a_request_refused_for_what_was_asked_is_not_asked_again_for_a_day(keys, from_urls, monkeypatch):
    fake = FakeDataForSEO(failing={"claude"}, code=40501)
    monkeypatch.setattr(httpx, "post", fake)
    first = build_mod.build(KEYWORD, urls=URLS)["ai"]
    before = len(fake.calls)
    again = build_mod.build(KEYWORD, urls=URLS)["ai"]
    assert len(fake.calls) == before
    assert again["failed"] == first["failed"] and len(again["failed"]) == answers.SAMPLES


def test_the_cost_counts_requests_that_gave_no_answer(keys, from_urls, monkeypatch):
    monkeypatch.setattr(httpx, "post", FakeDataForSEO(empty_ai_mode=True))
    ai = build_mod.build(KEYWORD, urls=URLS)["ai"]
    assert "ai_mode" not in {s["id"] for s in ai["samples"]}
    assert ai["cost"] == pytest.approx(0.004 + 12 * 0.00121)


def test_changing_an_engine_setting_asks_again(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "AU")
    first = len(fake.calls)
    changed = tuple(
        answers.Engine(e.id, e.label, e.model, {"web_search": True}, e.countries) if e.id == "chat_gpt" else e
        for e in answers.ENGINES
    )
    monkeypatch.setattr(answers, "ENGINES", changed)
    answers.ask(KEYWORD, "AU")
    assert len(fake.calls) - first == answers.SAMPLES
    assert all("chat_gpt" in url for url, _ in fake.calls[first:])


def test_a_built_brief_takes_the_ai_overview_from_its_search_first(keys, from_urls, monkeypatch):
    overview = _fixture("organic_with_ai_overview.json")["result"][0]["items"][0]
    results = [serp.SerpResult(i + 1, u, u.split("/")[2], f"T{i}", "") for i, u in enumerate(URLS)]

    def search(keyword, country, language, device, depth=10, cache_only=False, ai_overview=False, **_):
        found = overview if ai_overview else None
        return serp.Serp(keyword, country, language, device, results, [], [], True, found)

    monkeypatch.setattr(build_mod.serp, "search", search)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO())
    ai = build_mod.build(KEYWORD)["ai"]
    assert [s["id"] for s in ai["samples"]][:3] == ["ai_overview", "ai_mode", "chat_gpt-1"]
    assert any("ai_overview" in f["samples"] for f in ai["facts"])


def test_the_scorer_is_not_sent_the_ai_answers(monkeypatch):
    sent = []
    monkeypatch.setattr(scorer, "call", lambda request: sent.append(request) or {"score": 0})
    brief = {"keyword": "x", "terms": [], "ai": {"samples": [{"text": "long"}]}}
    scorer.score_doc(brief, {"type": "doc", "content": []})
    scorer.score_blocks(brief, [])
    assert all("ai" not in r["brief"] for r in sent) and "ai" in brief


def test_web_search_can_be_turned_off_and_asks_again_when_it_is(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "AU")
    first = len(fake.calls)
    monkeypatch.setenv("OPENOPTIMIZE_AI_WEB_SEARCH", "false")
    answers.ask(KEYWORD, "AU")
    bodies = {url.split("/")[-3]: body for url, body in fake.calls[first:] if "ai_optimization" in url}
    assert bodies["chat_gpt"] == {"user_prompt": KEYWORD, "model_name": "gpt-4o-mini"}
    assert bodies["gemini"] == {"user_prompt": KEYWORD, "model_name": "gemini-2.5-flash"}
    assert bodies["claude"] == {"user_prompt": KEYWORD, "model_name": "claude-haiku-4-5"}
    # Perplexity always searches, so its request is the same and it is not asked again.
    assert "perplexity" not in bodies
    assert len(fake.calls) - first == 3 * answers.SAMPLES


@pytest.mark.parametrize(
    ("value", "on"), [(None, True), ("true", True), ("1", True), ("false", False), ("0", False)]
)
def test_the_web_search_setting_is_on_unless_turned_off(monkeypatch, value, on):
    if value is None:
        monkeypatch.delenv("OPENOPTIMIZE_AI_WEB_SEARCH", raising=False)
    else:
        monkeypatch.setenv("OPENOPTIMIZE_AI_WEB_SEARCH", value)
    assert answers.web_search() is on
