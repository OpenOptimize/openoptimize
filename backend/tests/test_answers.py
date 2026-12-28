import concurrent.futures
import inspect
import json
import os
import threading
import time
from pathlib import Path

import httpx
import pytest

from engine import answers, areas, cache, fetch, scorer, serp
from engine import build as build_mod

from .helpers import builds_finished
from .pages import URLS, pages

FIXTURES = Path(__file__).parent / "fixtures" / "dataforseo"
KEYWORD = "how to make sourdough starter"
EACH = range(1, answers.SAMPLES + 1)
ASKED = len(answers.ENGINES) * answers.SAMPLES + 1  # and AI Mode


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
            data = _fixture(f"{engine}_website.json")
            if engine in self.texts:
                data["tasks"][0]["result"][0]["items"] = [
                    {"type": f"{engine}_text", "markdown": self.texts[engine]}
                ]
            if engine in self.failing:
                # DataForSEO charges nothing for a task it refused.
                data["cost"] = 0
                data["tasks"][0].update(
                    status_code=self.code, status_message="Invalid Field: 'keyword'.", cost=0
                )
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))


def _source(url: str) -> str:
    return url.split("/ai_optimization/")[1].split("/")[0] if "ai_optimization" in url else "ai_mode"


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(answers, "RETRY_AFTER", 0)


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


def test_a_fact_keeps_the_sentence_each_answer_said_it_in():
    samples = [
        _sample("chat_gpt-1", "Feed the starter once a day with flour and water. Keep it in a warm spot."),
        _sample("chat_gpt-2", "Use a jar. Give the starter flour and water once a day."),
        _sample("perplexity-1", "Feed your starter flour and water once a day. Use a glass jar always."),
    ]
    [fact] = answers.facts(samples, KEYWORD)
    assert fact["quotes"] == {
        "chat_gpt-1": {"text": "Feed the starter once a day with flour and water.", "exact": True},
        "chat_gpt-2": {"text": "Give the starter flour and water once a day.", "exact": True},
        "perplexity-1": {"text": "Feed your starter flour and water once a day.", "exact": True},
    }
    assert fact["text"] in [q["text"] for q in fact["quotes"].values()]


def test_a_bullet_given_its_heading_is_quoted_as_the_answer_wrote_it():
    text = "## Water-based paint\n- **Touch dry:** 1–2 hours\n## Oil-based paint\n- **Touch dry:** 6–8 hours"
    found = answers.facts([_sample("chat_gpt-1", text), _sample("chat_gpt-2", text)], "paint drying")
    assert [f["text"] for f in found] == [
        "Water-based paint, touch dry: 1–2 hours.",
        "Oil-based paint, touch dry: 6–8 hours.",
    ]
    assert found[1]["quotes"]["chat_gpt-1"] == {
        "text": "Touch dry: 6–8 hours",
        "exact": True,
        "under": ["Oil-based paint"],
    }


def test_a_table_row_read_as_a_sentence_is_not_called_the_answers_words():
    text = "| Paint | Touch dry |\n|---|---|\n| Water-based | 1–2 hours |\n| Oil-based | 6–8 hours |"
    found = answers.facts([_sample("chat_gpt-1", text), _sample("chat_gpt-2", text)], "paint drying")
    quotes = [q for f in found for q in f["quotes"].values()]
    assert quotes and all(q["exact"] is False for q in quotes)


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("2026-12-20 04:11:05 +00:00", {"asked": "2026-12-20T04:11:05Z"}),
        ("2026-12-20 04:11:05 +10:00", {"asked": "2026-12-19T18:11:05Z"}),
        ("soon", {}),
        (17, {}),
        (None, {}),
    ],
)
def test_an_answer_keeps_when_it_was_given(given, kept):
    chat = {"items": [{"type": "chat_gpt_text", "markdown": "Feed it daily."}], "datetime": given}
    mode = {
        "items": [{"type": "ai_overview", "items": [{"type": "x", "text": "Feed it."}]}],
        "datetime": given,
    }
    for sample_id, result in (("chat_gpt-1", chat), ("ai_mode", mode)):
        sample = answers.sample_from_task(sample_id, {"result": [result]})
        assert {k: v for k, v in sample.items() if k == "asked"} == kept


def test_different_quantities_are_different_facts():
    samples = [
        _sample("a-1", "Most homes need their gutters cleaned twice a year."),
        _sample("b-1", "Homes under large trees may need gutters cleaned three or four times a year."),
    ]
    assert answers.facts(samples, "how to clean gutters") == []


def test_each_engine_is_asked_on_its_website_and_not_made_to_search(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "IE")
    bodies = {_source(url): body for url, body in fake.calls}
    assert len(fake.calls) == len(answers.ENGINES) * answers.SAMPLES + 1
    for engine in ("chat_gpt", "gemini"):
        assert bodies[engine] == {"keyword": KEYWORD, "location_code": 2372, "language_code": "en"}
        asked_at = {url for url, _ in fake.calls if engine in url}
        assert asked_at == {
            f"https://api.dataforseo.com/v3/ai_optimization/{engine}/llm_scraper/live/advanced"
        }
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
    assert chat["webSearch"] is True and chat["model"] == "gpt-6" and chat["cost"] == 0.004
    # The second is only in the answer's own "Sources:" line, which is not part of its text.
    assert [(c["title"], c["url"]) for c in chat["citations"]] == [
        ("Starter basics", "https://www.bakery.example/starter?utm_source=chatgpt.com"),
        ("Flour guide", "https://mill.example/flour"),
    ]
    assert "Flour guide" not in chat["text"]
    assert ai["cost"] == pytest.approx(ASKED * 0.004)
    assert ai["facts"] and all(len(f["samples"]) >= answers.MIN_SAMPLES for f in ai["facts"])
    texts = [f["text"] for f in ai["facts"]]
    assert any("seven days" in t or "a week" in t for t in texts)
    json.dumps(brief)

    again = build_mod.build(KEYWORD, urls=URLS)
    assert len(fake.calls) == asked, "a rebuild from the cache must not pay again"
    assert len(_spend_lines()) == asked
    assert again["ai"] == ai


def test_a_source_named_in_a_sentence_is_cited_and_an_ordinary_link_is_not():
    text = (
        "Paint dries in two hours.[www.paint.example](https://www.paint.example/dry_(all))\n"
        "Compare prices on [shop.example](https://shop.example/) or [read more](https://more.example/)."
    )
    cited = {}
    answers._answer_only(text, cited)
    assert list(cited.values()) == [{"title": "", "url": "https://www.paint.example/dry_(all)"}]


def test_a_failed_engine_is_listed_and_asked_again_next_time(keys, from_urls, monkeypatch):
    # A busy moment, not a refusal of what was asked.
    fake = FakeDataForSEO(failing={"gemini"}, code=50000)
    monkeypatch.setattr(httpx, "post", fake)
    brief = build_mod.build(KEYWORD, urls=URLS)
    assert [f["id"] for f in brief["ai"]["failed"]] == [f"gemini-{n}" for n in EACH]
    assert brief["ai"]["failed"][0]["error"] == "DataForSEO refused the request (status 50000)"
    assert not any(s["source"] == "gemini" for s in brief["ai"]["samples"])
    before = len(fake.calls)
    build_mod.build(KEYWORD, urls=URLS)
    assert len(fake.calls) - before == answers.TRIES * answers.SAMPLES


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
    "gemini": "A starter becomes active after about a week. Keep the jar somewhere warm and draught free.",
}


def test_facts_do_not_depend_on_which_answer_came_back_first(keys, from_urls, monkeypatch, tmp_path):
    briefs = []
    for i, delays in enumerate([{"chat_gpt": 0.05}, {"gemini": 0.05}]):
        monkeypatch.setenv("OPENOPTIMIZE_CACHE_DIR", str(tmp_path / f"cache{i}"))
        monkeypatch.setattr(httpx, "post", FakeDataForSEO(delay=delays, texts=ENGINE_TEXTS))
        briefs.append(build_mod.build(KEYWORD, urls=URLS)["ai"])
    assert briefs[0] == briefs[1]
    assert len(briefs[0]["facts"]) >= 3


def test_an_odd_reply_is_listed_and_the_brief_is_still_built(keys, from_urls, monkeypatch):
    def reply(engine):
        if engine == "chat_gpt":
            return []
        task = _fixture("gemini_website.json")
        task["tasks"][0]["result"][0]["items"] = "not a list of items"
        return task

    monkeypatch.setattr(httpx, "post", FakeDataForSEO(reply=reply))
    ai = build_mod.build(KEYWORD, urls=URLS)["ai"]
    errors = {f["id"]: f["error"] for f in ai["failed"]}
    assert errors["chat_gpt-1"] == "DataForSEO sent a reply that could not be read"
    assert errors["gemini-1"] == "Gave no answer"
    assert {s["source"] for s in ai["samples"]} == {"ai_mode"}


def test_a_request_refused_for_what_was_asked_is_not_asked_again_for_a_day(keys, from_urls, monkeypatch):
    fake = FakeDataForSEO(failing={"gemini"}, code=40501)
    monkeypatch.setattr(httpx, "post", fake)
    first = build_mod.build(KEYWORD, urls=URLS)["ai"]
    before = len(fake.calls)
    again = build_mod.build(KEYWORD, urls=URLS)["ai"]
    assert len(fake.calls) == before
    assert again["failed"] == first["failed"] and len(again["failed"]) == answers.SAMPLES


@pytest.mark.parametrize("code", [40501, 50000])
def test_a_website_that_cannot_be_read_is_left_out_and_the_brief_is_built(keys, from_urls, monkeypatch, code):
    fake = FakeDataForSEO(failing={"chat_gpt"}, code=code)
    monkeypatch.setattr(httpx, "post", fake)
    ai = build_mod.build(KEYWORD, urls=URLS)["ai"]
    error = f"DataForSEO refused the request (status {code})"
    assert ai["failed"] == [{"id": f"chat_gpt-{n}", "error": error} for n in range(1, answers.SAMPLES + 1)]
    assert {s["source"] for s in ai["samples"]} == {"ai_mode", "gemini"}
    assert ai["facts"]
    # Never through the engine's API instead.
    assert all("llm_scraper" in url or "ai_mode" in url for url, _ in fake.calls)


def test_only_a_failure_that_cost_nothing_is_tried_again(keys, monkeypatch):
    def tries(**failure) -> int:
        calls = []

        def post(url, json=None, auth=None, timeout=None):
            if "gemini" not in url:
                return FakeDataForSEO()(url, json=json, auth=auth, timeout=timeout)
            calls.append(url)
            if "raises" in failure:
                raise failure["raises"]("no luck")
            data = _fixture("gemini_website.json")
            data["cost"] = failure["cost"]
            data["tasks"][0].update(status_code=failure["code"], cost=failure["cost"])
            return httpx.Response(200, json=data, request=httpx.Request("POST", url))

        monkeypatch.setattr(httpx, "post", post)
        # A keyword of its own each time, so no failure is remembered.
        keyword = f"{KEYWORD} {sorted(map(str, failure.values()))}"
        assert len(answers.ask(keyword, "AU").failed) == answers.SAMPLES
        return len(calls) // answers.SAMPLES

    assert tries(code=50000, cost=0) == 2
    assert tries(raises=httpx.ConnectError) == 2
    # It may have been charged for, it was, or it would only be refused again.
    assert tries(raises=httpx.ReadTimeout) == 1
    assert tries(code=50000, cost=0.004) == 1
    assert tries(code=40501, cost=0) == 1
    assert tries(code=40200, cost=0) == 1


def test_a_second_try_can_give_the_answer_and_stops_with_the_build(keys, monkeypatch):
    monkeypatch.setattr(answers, "SAMPLES", 1)
    calls = []
    fake = FakeDataForSEO()

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        if "gemini" in url and calls.count(url) == 1:
            raise httpx.ConnectError("busy")
        return fake(url, json=json, auth=auth, timeout=timeout)

    monkeypatch.setattr(httpx, "post", post)
    asked = answers.ask(KEYWORD, "AU")
    assert asked.failed == [] and {s["source"] for s in asked.samples} == {"chat_gpt", "gemini", "ai_mode"}

    checks = []

    def stop():
        checks.append(1)
        if len(checks) > 2:  # before paying, twice; then before the second try
            raise RuntimeError("deleted")

    job = answers._Job("gemini-1", "ai-answer", "k", "gemini", {}, "x", stop)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("busy")))
    with pytest.raises(RuntimeError, match="deleted"):
        answers._one(job)
    # The first try cost nothing, so the next build may ask.
    assert cache.get(answers.FAILED, "k") is None


@pytest.mark.parametrize(
    "items", [[], [{"type": "chat_gpt_ad", "title": "Kit", "markdown": "Buy a starter kit today."}]]
)
def test_a_reply_with_no_text_is_listed_and_asked_again_after_a_day(keys, monkeypatch, items):
    fake_calls = []

    def reply(engine):
        fake_calls.append(engine)
        task = _fixture(f"{engine}_website.json")
        if engine == "chat_gpt":
            task["tasks"][0]["result"][0]["items"] = items
        return task

    monkeypatch.setattr(httpx, "post", FakeDataForSEO(reply=reply, empty_ai_mode=True))
    for _ in range(2):  # fresh, then as remembered
        asked = answers.ask(KEYWORD, "AU")
        # AI Mode had no answer either, which is normal for some searches.
        assert asked.failed == [{"id": f"chat_gpt-{n}", "error": "Gave no answer"} for n in EACH]
        assert {s["source"] for s in asked.samples} == {"gemini"}
        assert asked.cost == pytest.approx(ASKED * 0.004)
        assert len(fake_calls) == 2 * answers.SAMPLES
    later = time.time() + answers.FAILURE_KEPT_FOR + 1
    monkeypatch.setattr(answers.time, "time", lambda: later)
    # Files are still dated by the real clock, so another thread would clear a
    # new note away as a day old.
    monkeypatch.setattr(answers, "REQUESTS_AT_ONCE", 1)
    answers.ask(KEYWORD, "AU")
    assert len(fake_calls) == 3 * answers.SAMPLES


def test_the_cost_counts_requests_that_gave_no_answer(keys, from_urls, monkeypatch):
    monkeypatch.setattr(httpx, "post", FakeDataForSEO(empty_ai_mode=True))
    ai = build_mod.build(KEYWORD, urls=URLS)["ai"]
    assert "ai_mode" not in {s["id"] for s in ai["samples"]}
    assert ai["unanswered"] == ["ai_mode"]
    assert ai["cost"] == pytest.approx(ASKED * 0.004)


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


def _sample(sid, text):
    return {"id": sid, "source": sid.split("-")[0], "text": text}


def test_a_group_never_mixes_quantities_through_a_sentence_without_one():
    samples = [
        _sample("x-1", "Clean the gutters in spring and autumn each year."),
        _sample("y-1", "Clean the gutters twice a year, in spring and autumn."),
        _sample("z-1", "Clean the gutters three times a year, in spring and autumn."),
    ]
    for fact in answers.facts(samples, "gutter cleaning"):
        texts = {s["text"] for s in samples if s["id"] in fact["samples"]}
        assert not any("twice" in t for t in texts) or not any("three" in t for t in texts)


def test_numbers_in_words_and_digits_are_the_same_quantity():
    samples = [
        _sample("x-1", "Clean your gutters 2 times a year in spring and autumn."),
        _sample("y-1", "Clean your gutters twice a year in spring and autumn."),
    ]
    assert [f["samples"] for f in answers.facts(samples, "gutter cleaning")] == [["x-1", "y-1"]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Say no to ladders. Then stop and call someone.", 2),
        ("Clear leaves, twigs, moss etc. Then rinse the downpipes well.", 2),
        ("It is on the 1st. Then the next clean is due.", 2),
        ("Ask for No. 5 brackets at the hardware store.", 1),
        ("Use approx. 20 litres of water for the rinse.", 1),
        ("The shop on St. Kilda Road sells gutter guards.", 1),
    ],
)
def test_abbreviations_only_hold_a_sentence_together_where_they_abbreviate(text, expected):
    assert len(answers.claims(text)) == expected


def test_a_corrupt_cache_entry_is_listed_and_not_bought_again(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    for path in cache.cache_dir().glob("ai-answer/**/*.json"):
        path.write_text("{not json", "utf-8")
        break
    result = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert [f["error"] for f in result.failed] == [answers.UNREADABLE_CACHE]


def test_nothing_is_bought_when_the_cache_cannot_note_it_and_the_brief_still_builds(keys, monkeypatch):
    fake = FakeDataForSEO(failing={"gemini"}, code=40501)
    monkeypatch.setattr(httpx, "post", fake)
    real_put = cache.put

    def put(kind, *args, **kwargs):
        if kind == answers.FAILED:
            raise OSError("disk full")
        return real_put(kind, *args, **kwargs)

    monkeypatch.setattr(cache, "put", put)
    result = answers.ask(KEYWORD, "AU")
    assert fake.calls == []
    assert len(result.failed) == 2 * answers.SAMPLES + 1 and result.samples == []


def test_an_answer_is_kept_when_the_spend_tally_cannot_be_written(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)

    def broken(*_args, **_kwargs):
        raise OSError("read-only")

    monkeypatch.setattr(cache, "record_spend", broken)
    result = answers.ask(KEYWORD, "AU")
    assert not result.failed
    asked = len(fake.calls)
    answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked


def test_an_unsupported_country_stops_the_build_before_any_answer_is_bought(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    with pytest.raises(build_mod.BuildError, match="Unsupported country"):
        build_mod.build(KEYWORD, country="XX")
    assert fake.calls == []


def test_weak_words_are_weak_in_any_form():
    assert answers._content("uses using used ensures needed helps times", frozenset()) == frozenset()


def test_readiness_is_not_sent_the_ai_answers(monkeypatch):
    sent = []
    monkeypatch.setattr(scorer, "call", lambda request: sent.append(request) or {})
    brief = {"keyword": "x", "terms": [], "ai": {"samples": [{"text": "long"}]}}
    scorer.readiness_doc(brief, {"type": "doc", "content": []})
    assert "ai" not in sent[0]["brief"] and "ai" in brief


LIVE = Path(__file__).parent / "fixtures" / "dataforseo" / "live"


def _live(name):
    task = json.loads((LIVE / f"{name}.json").read_text("utf-8"))
    if name == "ai_mode":
        return task
    # Recorded from the engines' APIs: the same words, in the shape their websites' come in.
    result = task["result"][0]
    texts = ["".join(s["text"] for s in i["sections"]) for i in result["items"] if i["type"] == "message"]
    sources = [
        a for i in result["items"] for s in i.get("sections") or [] for a in s.get("annotations") or []
    ]
    items = [{"type": f"{name}_text", "markdown": t} for t in texts]
    return {**task, "result": [{"model": result["model_name"], "sources": sources, "items": items}]}


def test_real_answers_give_samples_with_their_citations():
    found = {
        name: answers.sample_from_task(f"{name}-1" if name != "ai_mode" else "ai_mode", _live(name))
        for name in ("chat_gpt", "gemini", "ai_mode")
    }
    # Gemini decides for itself whether to search, and did not for this keyword.
    assert {name: s["webSearch"] for name, s in found.items()} == {
        "chat_gpt": True,
        "gemini": False,
        "ai_mode": True,
    }
    assert found["chat_gpt"]["citations"] and found["ai_mode"]["citations"]


def test_google_markup_is_left_out_of_claims():
    sample = answers.sample_from_task("ai_mode", _live("ai_mode"))
    text = " ".join(answers.claims(sample["text"]))
    assert "Highlight" not in text and "\u2060" not in text and "+1" not in text and "[](" not in text
    assert "flush the channels with a hose, and clear the downpipes" in text


def test_real_answers_give_facts_from_more_than_one_engine():
    samples = [
        answers.sample_from_task(sid, _live(name))
        for sid, name in [
            ("chat_gpt-1", "chat_gpt"),
            ("gemini-1", "gemini"),
            ("ai_mode", "ai_mode"),
        ]
    ]
    found = answers.facts(samples, "how to clean gutters")
    assert len(found) >= 4
    assert all(len(f["samples"]) >= answers.MIN_SAMPLES for f in found)
    assert found[0]["samples"] == ["chat_gpt-1", "ai_mode"]


def test_two_builds_at_once_buy_each_answer_once(keys, monkeypatch):
    fake = FakeDataForSEO(delay={"chat_gpt": 0.2, "gemini": 0.2})
    monkeypatch.setattr(httpx, "post", fake)
    threads = [threading.Thread(target=answers.ask, args=(KEYWORD, "AU")) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(fake.calls) == 2 * answers.SAMPLES + 1


def test_opposite_advice_is_never_one_fact():
    samples = [
        _sample("x-1", "Replace timber decking boards every 5 years."),
        _sample("y-1", "Never replace timber decking boards every 5 years."),
    ]
    assert answers.facts(samples, "decking") == []


def test_ranges_that_share_a_number_are_different_quantities():
    samples = [
        _sample("x-1", "Flush the gutters every 2 or 3 months."),
        _sample("y-1", "Flush the gutters every 3 or 4 months."),
    ]
    assert answers.facts(samples, "gutter cleaning") == []


@pytest.mark.parametrize("entry", ["{}", "[]", '{"value": 3}', '{"key": "k"}'])
def test_a_cache_entry_of_the_wrong_shape_is_listed_and_not_bought_again(keys, monkeypatch, entry):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    for path in cache.cache_dir().glob("ai-answer/**/*.json"):
        path.write_text(entry, "utf-8")
    result = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert len(result.failed) == 2 * answers.SAMPLES


def test_a_malformed_ai_overview_is_listed_and_the_brief_still_built(keys, from_urls, monkeypatch):
    results = [serp.SerpResult(i + 1, u, u.split("/")[2], f"T{i}", "") for i, u in enumerate(URLS)]

    def search(keyword, country, language, device, depth=10, cache_only=False, ai_overview=False, **_):
        found = {"type": "ai_overview", "items": [None]} if ai_overview else None
        return serp.Serp(keyword, country, language, device, results, [], [], True, found)

    monkeypatch.setattr(build_mod.serp, "search", search)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO())
    ai = build_mod.build(KEYWORD)["ai"]
    assert ai["failed"][0]["id"] == "ai_overview"
    assert ai["samples"][0]["id"] == "ai_mode"


def test_google_is_sent_plus_and_percent_as_written(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask("c++ jobs 100%", "AU")
    assert {body["keyword"] for _, body in fake.calls} == {"c%2B%2B jobs 100%25"}
    assert serp.request_keyword("c++ jobs 100%") == "c%2B%2B jobs 100%25"


def test_a_refusal_of_the_whole_request_is_remembered(keys, monkeypatch):
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        data = {"status_code": 40506, "status_message": "Unknown field.", "cost": 0}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    first = answers.ask(KEYWORD, "AU")
    assert len(first.failed) == 2 * answers.SAMPLES + 1
    answers.ask(KEYWORD, "AU")
    assert len(calls) == 2 * answers.SAMPLES + 1


def test_dataforseos_own_message_is_kept_out_of_the_brief(keys, monkeypatch):
    def post(url, json=None, auth=None, timeout=None):
        data = {"status_code": 40200, "status_message": "Account paused: secret-token-123", "cost": 0}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    result = answers.ask(KEYWORD, "AU")
    assert result.failed and all("secret-token-123" not in f["error"] for f in result.failed)
    assert all(f["error"] == "DataForSEO refused the request (status 40200)" for f in result.failed)


def test_two_builds_at_once_pay_for_one_search(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        time.sleep(0.2)
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_fixture("organic_with_ai_overview.json")]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    found = []
    threads = [
        threading.Thread(target=lambda: found.append(serp.search(KEYWORD, "AU", depth=20, ai_overview=True)))
        for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(sent) == 1 and len(found) == 2 and found[0].ai_overview == found[1].ai_overview


def test_an_answer_cache_that_cannot_be_locked_asks_nothing(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)

    def no_lock(_key):
        raise PermissionError("read-only")

    monkeypatch.setattr(answers, "_lock_path", no_lock)
    result = answers.ask(KEYWORD, "AU")
    assert fake.calls == []
    assert all(f["error"] == "Could not lock the answer cache: PermissionError" for f in result.failed)


def test_a_failed_main_search_stops_the_answers_before_the_others_finish(keys, monkeypatch):
    seen = {}

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        if keyword == "rye starter":
            time.sleep(0.5)
            seen["stopped"] = stopped.is_set()
            return serp.Serp(keyword, country, language, device, [], [], [], True)
        time.sleep(0.1)  # both searches are under way when it fails
        raise serp.SerpError("DataForSEO: refused")

    stopped = threading.Event()
    monkeypatch.setattr(build_mod.serp, "search", search)
    real = build_mod._search_all

    def watched(*args, **kwargs):
        failure = kwargs.get("on_failure") or args[5]

        def on_failure():
            stopped.set()
            failure()

        args = args[:5]
        return real(*args, on_failure=on_failure)

    monkeypatch.setattr(build_mod, "_search_all", watched)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO(delay={"chat_gpt": 1}))
    with pytest.raises(build_mod.BuildError):
        build_mod.build(KEYWORD, also=["rye starter"])
    assert seen["stopped"] is True


def test_decimal_quantities_stay_whole():
    samples = [
        _sample("x-1", "Apply 1.5 litres of sealant to the deck."),
        _sample("y-1", "Apply 5.1 litres of sealant to the deck."),
    ]
    assert answers.facts(samples, "decking") == []


def test_a_reply_without_items_is_listed_as_a_failure(keys, monkeypatch):
    def reply(engine):
        return {
            "status_code": 20000,
            "cost": 0.001,
            "tasks": [{"status_code": 20000, "cost": 0.001, "result": [{}]}],
        }

    monkeypatch.setattr(httpx, "post", FakeDataForSEO(reply=reply))
    result = answers.ask(KEYWORD, "AU")
    assert {f["error"] for f in result.failed if f["id"] != "ai_mode"} == {"Gave no answer"}
    assert result.cost > 0


def test_a_charged_failure_is_not_bought_again_that_day(keys, monkeypatch):
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        data = {
            "status_code": 20000,
            "cost": 0.027,
            "tasks": [{"status_code": 50000, "status_message": "x", "cost": 0.027}],
        }
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    answers.ask(KEYWORD, "AU")
    first = len(calls)
    answers.ask(KEYWORD, "AU")
    assert len(calls) == first


def test_a_paid_answer_that_cannot_be_saved_is_not_bought_again_that_day(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    real_put = cache.put

    def put(kind, *args, **kwargs):
        if kind == "ai-answer":
            raise OSError("disk full")
        return real_put(kind, *args, **kwargs)

    monkeypatch.setattr(cache, "put", put)
    answers.ask(KEYWORD, "AU")
    first = len(fake.calls)
    answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == first


def test_a_saved_null_answer_is_listed_and_not_bought_again(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    for path in cache.cache_dir().glob("ai-answer/**/*.json"):
        path.write_text('{"key": "k", "saved": 0, "value": null}', "utf-8")
    result = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert {f["error"] for f in result.failed} == {answers.UNREADABLE_CACHE}


def test_two_searches_at_once_convert_wrapped_links_once(keys, monkeypatch):
    converted = []
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, json=None, auth=None, timeout=None: httpx.Response(
            200,
            json={"status_code": 20000, "cost": 0.006, "tasks": [_fixture("organic_with_ai_overview.json")]},
            request=httpx.Request("POST", url),
        ),
    )

    def resolve(found, key, cache_only=False, before_paying=lambda: None):
        if cache.get("serp-links", key) is None:
            time.sleep(0.2)
            converted.append(key)
            cache.put("serp-links", key, {})

    monkeypatch.setattr(serp, "_resolve_links", resolve)
    threads = [
        threading.Thread(target=serp.search, args=(KEYWORD, "AU"), kwargs={"depth": 20}) for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(converted) == 1


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (
            "Clean your gutters every 2 weeks in the autumn.",
            "Clean your gutters every 2 months in the autumn.",
        ),
        (
            "Use 5 litres of stain for the deck and 10 litres for the fence.",
            "Use 10 litres of stain for the deck and 5 litres for the fence.",
        ),
    ],
)
def test_quantities_are_compared_with_what_they_count(a, b):
    assert answers.facts([_sample("x-1", a), _sample("y-1", b)], "outdoor jobs") == []


def test_the_same_quantity_in_other_words_still_matches():
    samples = [
        _sample("x-1", "Clean the gutters twice a year, in spring and autumn."),
        _sample("y-1", "Clean the gutters 2 times a year in spring and autumn."),
    ]
    assert [f["samples"] for f in answers.facts(samples, "gutter cleaning")] == [["x-1", "y-1"]]


def test_an_expanded_ai_mode_answer_is_read_from_its_components():
    item = {
        "type": "ai_overview",
        "items": [
            {
                "type": "ai_overview_expanded_element",
                "components": [
                    {
                        "type": "ai_overview_expanded_component",
                        "text": "Clear the downpipes before the first heavy rain of the season.",
                        "references": [{"url": "https://page.example/rain", "title": "Rain"}],
                    }
                ],
            }
        ],
    }
    sample = answers.sample_from_task("ai_mode", {"cost": 0.004, "result": [{"items": [item]}]})
    assert "Clear the downpipes" in sample["text"]
    assert sample["citations"] == [{"title": "Rain", "url": "https://page.example/rain"}]


def test_a_reply_whose_items_are_null_is_listed(keys, monkeypatch):
    def reply(engine):
        return {
            "status_code": 20000,
            "cost": 0.001,
            "tasks": [{"status_code": 20000, "cost": 0.001, "result": [{"items": None}]}],
        }

    monkeypatch.setattr(httpx, "post", FakeDataForSEO(reply=reply))
    result = answers.ask(KEYWORD, "AU")
    assert {f["error"] for f in result.failed if f["id"] != "ai_mode"} == {"Gave no answer"}


def test_any_search_error_stops_the_answers_at_once(keys, monkeypatch):
    seen = {}
    stopped = threading.Event()

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        if keyword == "rye starter":
            time.sleep(0.5)
            seen["stopped"] = stopped.is_set()
            return serp.Serp(keyword, country, language, device, [], [], [], True)
        time.sleep(0.1)  # both searches are under way when it fails
        raise OSError("cache unreadable")

    monkeypatch.setattr(build_mod.serp, "search", search)
    real = build_mod._search_all

    def watched(*args, **kwargs):
        failure = kwargs["on_failure"] if "on_failure" in kwargs else args[5]

        def on_failure():
            stopped.set()
            failure()

        return real(*args[:5], on_failure=on_failure)

    monkeypatch.setattr(build_mod, "_search_all", watched)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO(delay={"chat_gpt": 1}))
    with pytest.raises(OSError):
        build_mod.build(KEYWORD, also=["rye starter"])
    assert seen["stopped"] is True


def test_facts_are_the_same_under_any_hash_seed(tmp_path):
    script = tmp_path / "facts.py"
    script.write_text(
        "from engine import answers\n"
        "t = 'Mix 5 litres for the deck and 5 litres for the fence.'\n"
        "s = [{'id': 'x-1', 'source': 'x', 'text': t},\n"
        "     {'id': 'y-1', 'source': 'y', 'text': 'Mix 5 litres for the deck.'}]\n"
        "print(answers.facts(s, 'outdoor jobs'))\n"
        "b = 'Bleach is safe on sealed timber decks but unsafe on bare timber.'\n"
        "u = [{'id': 'x-1', 'source': 'x', 'text': b},\n"
        "     {'id': 'y-1', 'source': 'y', 'text': 'Bleach is unsafe on sealed timber decks.'}]\n"
        "print(answers.facts(u, 'outdoor jobs'))\n",
        "utf-8",
    )
    import os
    import subprocess
    import sys

    outputs = {
        subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            check=True,
            cwd=Path(__file__).resolve().parents[1],
            env={
                **os.environ,
                "PYTHONHASHSEED": seed,
                "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            },
        ).stdout
        for seed in ("1", "2", "3", "6", "7", "42")
    }
    assert len(outputs) == 1


def test_a_search_is_kept_when_the_spend_tally_cannot_be_written(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_fixture("organic_with_ai_overview.json")]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    def broken(*_args, **_kwargs):
        raise OSError("read-only")

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(cache, "record_spend", broken)
    serp.search(KEYWORD, "AU", depth=20)
    serp.search(KEYWORD, "AU", depth=20)
    assert len(sent) == 1


def test_an_answer_whose_reply_was_lost_is_not_bought_again_that_day(keys, monkeypatch):
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        raise httpx.ReadTimeout("lost", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    answers.ask(KEYWORD, "AU")
    first = len(calls)
    answers.ask(KEYWORD, "AU")
    assert len(calls) == first


def test_an_answer_that_never_reached_dataforseo_is_asked_again(keys, monkeypatch):
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        raise httpx.ConnectError("no route", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    answers.ask(KEYWORD, "AU")
    first = len(calls)
    answers.ask(KEYWORD, "AU")
    assert len(calls) == 2 * first


@pytest.mark.parametrize("where", ["envelope", "task"])
def test_dataforseos_own_message_is_kept_out_of_a_failed_search(keys, monkeypatch, where):
    def post(url, json=None, auth=None, timeout=None):
        if where == "envelope":
            data = {"status_code": 40200, "status_message": "Account paused: secret-token-123"}
        else:
            data = {
                "status_code": 20000,
                "tasks": [{"status_code": 40200, "status_message": "secret-token-123"}],
            }
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(serp.SerpError) as e:
        serp.search(KEYWORD, "AU", depth=20)
    assert "secret-token-123" not in str(e.value) and "40200" in str(e.value)


def test_no_answer_is_bought_once_the_build_fails_during_the_brief_check(keys, monkeypatch):
    checking = threading.Event()
    search_failed = threading.Event()

    def still_wanted():
        if threading.current_thread() is not threading.main_thread():
            checking.set()
            search_failed.wait(2)

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        checking.wait(2)
        time.sleep(0.05)
        try:
            raise serp.SerpError("refused")
        finally:
            threading.Timer(0.1, search_failed.set).start()

    monkeypatch.setattr(build_mod.serp, "search", search)
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    with pytest.raises(build_mod.BuildError):
        build_mod.build(KEYWORD, still_wanted=still_wanted)
    time.sleep(0.5)
    assert fake.calls == []


def test_amounts_in_different_currencies_are_different_quantities():
    samples = [
        _sample("x-1", "The annual fee is $250 for this service."),
        _sample("y-1", "The annual fee is €250 for this service."),
    ]
    assert answers.facts(samples, "gutter cleaning") == []


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Bleach is safe on sealed timber decks.", "Bleach is unsafe on sealed timber decks."),
        ("A permit is required for tree removal here.", "A permit is optional for tree removal here."),
    ],
)
def test_opposite_words_are_never_one_fact(a, b):
    assert answers.facts([_sample("x-1", a), _sample("y-1", b)], "outdoor jobs") == []


def test_an_advert_beside_googles_answer_is_left_out():
    item = {
        "type": "ai_overview",
        "items": [
            {"type": "ai_overview_element", "text": "Clear the downpipes before the first heavy rain."},
            {"type": "ai_overview_paid", "text": "Book Acme Gutters today for half price cleaning."},
        ],
    }
    sample = answers.sample_from_task("ai_mode", {"cost": 0.004, "result": [{"items": [item]}]})
    assert "Acme" not in sample["text"] and "downpipes" in sample["text"]


def test_a_search_cut_off_after_sending_is_not_bought_again_by_a_waiting_build(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        raise httpx.ReadTimeout("lost", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    for _ in range(2):
        with pytest.raises(serp.SerpError):
            serp.search(KEYWORD, "AU", depth=20)
    assert len(sent) == 1


def test_a_charged_failed_search_is_tallied(keys, monkeypatch):
    def post(url, json=None, auth=None, timeout=None):
        data = {"status_code": 20000, "cost": 0.002, "tasks": [{"status_code": 50000}]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(serp.SerpError):
        serp.search(KEYWORD, "AU", depth=20)
    assert [line["usd"] for line in _spend_lines()] == [0.002]


@pytest.mark.parametrize("body", ["null", "[]"])
def test_an_unreadable_reply_is_not_bought_again_that_day(keys, monkeypatch, body):
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        return httpx.Response(200, content=body.encode(), request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    answers.ask(KEYWORD, "AU")
    first = len(calls)
    answers.ask(KEYWORD, "AU")
    assert len(calls) == first


def test_one_word_with_two_opposites_is_checked_against_both():
    samples = [
        _sample("x-1", "Bleach is safe on sealed timber decks."),
        _sample("y-1", "Bleach is dangerous on sealed timber decks."),
    ]
    assert answers.facts(samples, "outdoor jobs") == []


def test_a_fact_never_states_a_number_only_one_answer_gave():
    samples = [
        _sample("x-1", "Clean the roof gutters regularly to prevent water damage."),
        _sample("y-1", "Clean roof gutters twice a year to prevent water damage."),
    ]
    found = answers.facts(samples, "gutter cleaning")
    assert [f["text"] for f in found] == ["Clean the roof gutters regularly to prevent water damage."]


def test_temperatures_either_side_of_zero_are_different():
    samples = [
        _sample("x-1", "Store the sealant at -5 degrees Celsius overnight."),
        _sample("y-1", "Store the sealant at 5 degrees Celsius overnight."),
        _sample("z-1", "Store the sealant at \u22125 degrees Celsius overnight."),
    ]
    assert [f["samples"] for f in answers.facts(samples, "decking")] == [["x-1", "z-1"]]


def test_a_failed_brief_check_while_scheduling_stops_the_answers_at_once(keys, monkeypatch):
    stopped = threading.Event()
    calls = {"n": 0}

    def still_wanted():
        if threading.current_thread() is threading.main_thread():
            calls["n"] += 1
            if calls["n"] == 2:  # the check before the second search
                raise RuntimeError("database gone")

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        return serp.Serp(keyword, country, language, device, [], [], [], True)

    monkeypatch.setattr(build_mod, "SEARCHES_AT_ONCE", 1)
    monkeypatch.setattr(build_mod.serp, "search", search)
    real = build_mod._search_all

    def watched(*args, **kwargs):
        failure = kwargs["on_failure"] if "on_failure" in kwargs else args[5]

        def on_failure():
            stopped.set()
            failure()

        return real(*args[:5], on_failure=on_failure)

    monkeypatch.setattr(build_mod, "_search_all", watched)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO(delay={"chat_gpt": 1}))
    with pytest.raises(RuntimeError):
        build_mod.build(KEYWORD, also=["rye starter"], still_wanted=still_wanted)
    assert stopped.is_set()


@pytest.mark.parametrize("code", [40506, 40507])
@pytest.mark.parametrize("where", ["envelope", "task"])
def test_an_unsupported_parameter_is_remembered_for_a_day(keys, monkeypatch, where, code):
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        if where == "envelope":
            data = {"status_code": code, "cost": 0}
        else:
            data = {"status_code": 20000, "cost": 0, "tasks": [{"status_code": code, "cost": 0}]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    answers.ask(KEYWORD, "AU")
    first = len(calls)
    answers.ask(KEYWORD, "AU")
    assert len(calls) == first


def test_a_paid_search_that_cannot_be_saved_is_not_bought_again_by_a_waiting_build(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_fixture("organic_with_ai_overview.json")]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    real_put = cache.put

    def put(kind, key, value, **kwargs):
        if kind == "serp":
            raise OSError("disk full")
        return real_put(kind, key, value, **kwargs)

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(cache, "put", put)
    assert serp.search(KEYWORD, "AU", depth=20).results
    with pytest.raises(serp.SerpError):
        serp.search(KEYWORD, "AU", depth=20)
    assert len(sent) == 1


def test_no_answer_a_failed_build_is_still_asking_for_reaches_the_next_test(keys, monkeypatch):
    fake = FakeDataForSEO()
    asked, build_failed = threading.Event(), threading.Event()
    arrived = []

    def post(url, **kwargs):
        asked.set()
        build_failed.wait(30)
        reply = fake(url, **kwargs)
        arrived.append(url)
        return reply

    def search(*args, **kwargs):
        asked.wait(30)
        raise serp.SerpError("refused")

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(build_mod.serp, "search", search)
    before = set(threading.enumerate())
    # What conftest puts around every test.
    with builds_finished():
        with pytest.raises(build_mod.BuildError):
            build_mod.build(KEYWORD)
        assert arrived == []
        build_failed.set()
    assert arrived
    assert set(threading.enumerate()) <= before


def test_answers_not_yet_started_are_not_asked_once_the_build_stops(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    monkeypatch.setattr(answers, "REQUESTS_AT_ONCE", 1)
    submitted, told_to_stop = [], {}
    all_told = threading.Event()

    class Pool(concurrent.futures.ThreadPoolExecutor):
        def submit(self, *args, **kwargs):
            future = super().submit(*args, **kwargs)
            cancel = future.cancel

            def noted():
                cancelled = cancel()
                told_to_stop[future] = cancelled
                if told_to_stop.keys() >= set(submitted[1:]):
                    all_told.set()
                return cancelled

            future.cancel = noted
            submitted.append(future)
            return future

    monkeypatch.setattr(answers, "ThreadPoolExecutor", Pool)
    checks = {"n": 0, "wait": 30}

    def before_paying():
        checks["n"] += 1
        # The worker can take up a second answer before the thread that asked hears that the
        # first failed. Real answers take seconds; the fake's take none, so without this wait
        # the worker could buy several more before that thread runs.
        if checks["n"] == 1 or not all_told.wait(checks["wait"]):
            checks["wait"] = 30 if checks["n"] == 1 else 0  # one long wait is enough
            raise RuntimeError("database gone")

    with pytest.raises(RuntimeError):
        answers.ask(KEYWORD, "AU", before_paying=before_paying)
    # Every answer but the one that failed: each engine's samples, and AI Mode's.
    assert len(submitted) == len(answers.ENGINES) * answers.SAMPLES + 1
    others = [told_to_stop[future] for future in submitted[1:]]
    # All cancelled but at most the one the worker took up as the first failed. The pool has shut down by now,
    # so nothing is still to come.
    assert others.count(False) <= 1
    assert len(fake.calls) <= 1


def test_a_failed_check_in_one_answer_stops_the_others(keys, monkeypatch):
    fake = FakeDataForSEO(delay={"chat_gpt": 0.3, "gemini": 0.3})
    monkeypatch.setattr(httpx, "post", fake)
    checks = {"n": 0}
    lock = threading.Lock()

    def still_wanted():
        if threading.current_thread() is threading.main_thread():
            return
        with lock:
            checks["n"] += 1
            n = checks["n"]
        if n == 3:  # one answer's check fails, once
            raise RuntimeError("database gone")

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        time.sleep(2)
        raise serp.SerpError("refused")

    monkeypatch.setattr(build_mod.serp, "search", search)
    with pytest.raises(build_mod.BuildError):
        build_mod.build(KEYWORD, still_wanted=still_wanted)
    time.sleep(0.5)
    # The two asked before the failure, and any that had already passed its check.
    assert len(fake.calls) <= answers.REQUESTS_AT_ONCE


def test_an_answer_saved_by_another_build_while_this_one_looked_is_used(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    first = answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    saved = {
        p: p.read_bytes()
        for kind in ("ai-answer", "ai-mode")
        for p in (cache.cache_dir() / kind).glob("*.json")
    }
    for path in saved:
        path.unlink()
    real = answers._cached
    publishing = threading.Lock()

    def cached(kind, key, max_age=None):
        found = real(kind, key, max_age)
        if kind in ("ai-answer", "ai-mode"):
            # Another build saves the answers just after this one missed them,
            # written whole, as the cache writes.
            with publishing:
                for path, data in saved.items():
                    if not path.exists():
                        tmp = path.with_suffix(".tmp")
                        tmp.write_bytes(data)
                        tmp.replace(path)
        return found

    monkeypatch.setattr(answers, "_cached", cached)
    again = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert again.failed == first.failed and again.samples == first.samples


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Apply at least 5 litres of primer to the deck.", "Apply at most 5 litres of primer to the deck."),
        ("Apply 5 litres of primer to the wooden deck.", "Apply 5 litres of primer to the wooden fence."),
    ],
)
def test_the_same_number_with_a_different_bound_or_target_is_not_one_fact(a, b):
    assert answers.facts([_sample("x-1", a), _sample("y-1", b)], "outdoor jobs") == []


def test_a_not_about_something_else_is_not_the_same_advice():
    samples = [
        _sample("x-1", "Do not use bleach on painted timber surfaces."),
        _sample("y-1", "Use bleach on painted timber surfaces, not bare timber."),
    ]
    assert answers.facts(samples, "outdoor jobs") == []


def test_the_same_not_in_other_words_is_still_one_fact():
    samples = [
        _sample("x-1", "Do not use bleach on painted timber surfaces."),
        _sample("y-1", "Never use bleach on painted timber surfaces."),
    ]
    assert len(answers.facts(samples, "outdoor jobs")) == 1


def test_googles_whole_answer_text_is_not_used_when_it_has_an_advert():
    item = {
        "type": "ai_overview",
        "markdown": "Clear the downpipes before the first heavy rain.\n\nBook Acme Gutters today.",
        "items": [
            {"type": "ai_overview_element", "text": "Clear the downpipes before the first heavy rain."},
            {"type": "ai_overview_paid", "text": "Book Acme Gutters today for half price."},
        ],
    }
    sample = answers.sample_from_task("ai_mode", {"cost": 0.004, "result": [{"items": [item]}]})
    assert "Acme" not in sample["text"] and "downpipes" in sample["text"]


def test_an_answer_lost_behind_a_gateway_error_is_not_bought_again_that_day(keys, monkeypatch):
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        return httpx.Response(502, json={"error": "bad gateway"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    answers.ask(KEYWORD, "AU")
    first = len(calls)
    answers.ask(KEYWORD, "AU")
    assert len(calls) == first


@pytest.mark.parametrize(
    "data",
    [
        {"status_code": 50000, "cost": 0.002},
        {"status_code": 20000, "cost": 0.002, "tasks": [None]},
    ],
)
def test_an_odd_charged_search_is_tallied_and_not_bought_again_at_once(keys, monkeypatch, data):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    for _ in range(2):
        with pytest.raises(serp.SerpError):
            serp.search(KEYWORD, "AU", depth=20)
    assert len(sent) == 1
    assert [line["usd"] for line in _spend_lines()] == [0.002]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (
            "Apply 5 litres to the wooden deck and 10 litres to the wooden fence.",
            "Apply 10 litres to the wooden deck and 5 litres to the wooden fence.",
        ),
        ("Add ½ cup of vinegar to the bucket of water.", "Add ¼ cup of vinegar to the bucket of water."),
        ("Add 1½ cups of vinegar to the bucket of water.", "Add 1¼ cups of vinegar to the bucket of water."),
    ],
)
def test_amounts_swapped_between_things_or_given_as_fractions_are_compared(a, b):
    assert answers.facts([_sample("x-1", a), _sample("y-1", b)], "outdoor jobs") == []


def test_a_not_about_the_same_action_with_a_different_object_is_not_one_fact():
    samples = [
        _sample("x-1", "Do not mix bleach with vinegar when cleaning tiles."),
        _sample("y-1", "Do not mix bleach with ammonia when cleaning tiles."),
    ]
    assert answers.facts(samples, "bathroom cleaning") == []


def _wrapped_search():
    task = _fixture("organic_with_ai_overview.json")
    item = next(i for i in task["result"][0]["items"] if i.get("type") == "organic")
    item["url"] = "https://www.google.com/goto?url=CAESabc"
    return task


def test_wrapped_links_are_sent_to_the_converter_as_goto_urls(keys, monkeypatch):
    bodies = []

    def post(url, json=None, auth=None, timeout=None):
        if url == serp.CONVERTER:
            bodies.append(json)
            result = [{"goto": "https://www.google.com/goto?url=CAESabc", "url": "https://real.example/page"}]
            data = {"status_code": 20000, "cost": 0.001, "tasks": [{"status_code": 20000, "result": result}]}
        else:
            data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    found = serp.search(KEYWORD, "AU", depth=20)
    assert bodies == [[{"goto_urls": ["https://www.google.com/goto?url=CAESabc"]}]]
    assert "https://real.example/page" in [r.url for r in found.results]


def test_a_refused_link_conversion_is_tried_again_next_time(keys, monkeypatch):
    converter = []

    def post(url, json=None, auth=None, timeout=None):
        if url == serp.CONVERTER:
            converter.append(url)
            data = {"status_code": 40501, "cost": 0}
        else:
            data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    serp.search(KEYWORD, "AU", depth=20)
    serp.search(KEYWORD, "AU", depth=20)
    assert len(converter) == 2


def test_a_fact_is_credited_only_to_answers_that_say_most_of_it():
    samples = [
        _sample("x-1", "Clean and dry outdoor tiles before sealing."),
        _sample("y-1", "Clean outdoor tiles before applying grout."),
        _sample("z-1", "Dry outdoor tiles before sealing."),
    ]
    found = answers.facts(samples, "home care")
    assert [f["samples"] for f in found] == [["x-1", "z-1"]]


@pytest.mark.parametrize("failure", ["timeout", "unsaved"])
def test_a_link_conversion_that_may_have_been_charged_is_not_bought_again_at_once(keys, monkeypatch, failure):
    converter = []

    def post(url, json=None, auth=None, timeout=None):
        if url == serp.CONVERTER:
            converter.append(url)
            if failure == "timeout":
                raise httpx.ReadTimeout("lost", request=httpx.Request("POST", url))
            result = [{"goto": "https://www.google.com/goto?url=CAESabc", "url": "https://real.example/page"}]
            data = {"status_code": 20000, "cost": 0.001, "tasks": [{"status_code": 20000, "result": result}]}
        else:
            data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    real_put = cache.put

    def put(kind, key, value, **kwargs):
        if failure == "unsaved" and kind == serp.LINKS:
            raise OSError("disk full")
        return real_put(kind, key, value, **kwargs)

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(cache, "put", put)
    serp.search(KEYWORD, "AU", depth=20)
    serp.search(KEYWORD, "AU", depth=20)
    assert len(converter) == 1


def test_an_empty_link_conversion_saved_before_the_fix_is_asked_again(keys, monkeypatch):
    converter = []

    def post(url, json=None, auth=None, timeout=None):
        if url == serp.CONVERTER:
            converter.append(url)
            result = [{"goto": "https://www.google.com/goto?url=CAESabc", "url": "https://real.example/page"}]
            data = {"status_code": 20000, "cost": 0.001, "tasks": [{"status_code": 20000, "result": result}]}
        else:
            data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    key = f"{KEYWORD}|AU|en|desktop|20"
    cache.put(serp.OLD_LINKS, key, {})
    found = serp.search(KEYWORD, "AU", depth=20)
    assert len(converter) == 1 and "https://real.example/page" in [r.url for r in found.results]


def test_a_cached_answer_of_just_null_is_listed_and_not_bought_again(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    for path in (cache.cache_dir() / "ai-answer").glob("*.json"):
        path.write_text("null", "utf-8")
    again = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert answers.UNREADABLE_CACHE in [f["error"] for f in again.failed]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (
            "The deck requires 5 litres of sealant for an even coat.",
            "The fence requires 5 litres of sealant for an even coat.",
        ),
        ("Apply at least 5 litres of primer to the deck.", "Apply more than 5 litres of primer to the deck."),
    ],
)
def test_the_same_amount_for_another_subject_or_bound_is_not_one_fact(a, b):
    assert answers.facts([_sample("x-1", a), _sample("y-1", b)], "outdoor jobs") == []


def test_a_search_that_fails_beside_one_that_succeeds_stops_the_build_before_another_starts(
    keys, monkeypatch
):
    started = []
    lock = threading.Lock()
    both = threading.Barrier(2)

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        with lock:
            started.append(keyword)
        both.wait(2)
        if keyword == "rye starter":
            raise serp.SerpError("refused")
        return serp.Serp(keyword, country, language, device, [], [], [], True)

    def together(futures, return_when=None):
        # Both finish before the build looks: one batch, the success maybe first.
        return concurrent.futures.wait(futures, return_when=concurrent.futures.ALL_COMPLETED)

    monkeypatch.setattr(build_mod, "wait", together)
    monkeypatch.setattr(build_mod, "SEARCHES_AT_ONCE", 2)
    monkeypatch.setattr(build_mod.serp, "search", search)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO())
    with pytest.raises(build_mod.BuildError):
        build_mod.build(KEYWORD, also=["rye starter", "wholemeal starter"])
    assert "wholemeal starter" not in started


def test_an_overview_inside_the_knowledge_panel_is_used_when_there_is_no_other():
    task = {
        "result": [
            {
                "items": [
                    {
                        "type": "knowledge_graph",
                        "items": [
                            {
                                "type": "knowledge_graph_ai_overview_item",
                                "markdown": "Clear the downpipes before the first heavy rain.",
                                "references": [{"url": "https://a.example/gutters", "title": "Gutters"}],
                            }
                        ],
                    }
                ]
            }
        ]
    }
    found = serp._parse(task, KEYWORD, "AU", "en", "desktop", True)
    sample = answers.overview_sample(found.ai_overview)
    assert sample is not None and "downpipes" in sample["text"]


def test_a_build_reports_the_failed_search_not_one_it_stopped(keys, monkeypatch):
    told = threading.Event()

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        if keyword == "rye starter":
            time.sleep(0.05)
            raise serp.SerpError("DataForSEO refused the search (status 40501)")
        told.wait(2)
        before_paying()  # the other search stopped this one: it finishes first
        return serp.Serp(keyword, country, language, device, [], [], [], True)

    real = build_mod._search_all

    def watched(*args, **kwargs):
        failure = kwargs["on_failure"] if "on_failure" in kwargs else args[5]

        def on_failure():
            if not told.is_set():
                told.set()
                time.sleep(0.3)  # the failed search finishes after the one it stopped
            failure()

        return real(*args[:5], on_failure=on_failure)

    monkeypatch.setattr(build_mod, "_search_all", watched)
    monkeypatch.setattr(build_mod.serp, "search", search)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO())
    with pytest.raises(build_mod.BuildError) as e:
        build_mod.build(KEYWORD, also=["rye starter"])
    assert "40501" in str(e.value) and "rye starter" in str(e.value)


def test_a_search_with_partial_results_is_used_and_kept(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        task = _fixture("organic_with_ai_overview.json")
        task["status_code"] = serp.PARTIAL
        data = {"status_code": 20000, "cost": 0.006, "tasks": [task]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    assert serp.search(KEYWORD, "AU", depth=20).results
    assert serp.search(KEYWORD, "AU", depth=20).results
    assert len(sent) == 1


def test_a_search_is_not_bought_when_the_cache_cannot_note_it(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_fixture("organic_with_ai_overview.json")]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    def put(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(cache, "put", put)
    with pytest.raises(serp.SerpError):
        serp.search(KEYWORD, "AU", depth=20)
    assert sent == []


def test_an_answer_whose_save_fails_entirely_is_not_bought_again(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    real_put = cache.put

    def put(kind, key, value, **kwargs):
        # The note made before paying is written; everything after it fails.
        if kind == answers.FAILED and value.get("error") == getattr(answers, "PENDING", None):
            return real_put(kind, key, value, **kwargs)
        raise OSError("disk full")

    monkeypatch.setattr(cache, "put", put)
    answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    answers.ask(KEYWORD, "AU")
    assert asked == 2 * answers.SAMPLES + 1 and len(fake.calls) == asked


def test_an_answer_without_the_amount_is_not_credited_with_it():
    samples = [
        _sample("x-1", "Clean the outdoor pool filter every 2 weeks in summer."),
        _sample("y-1", "Clean the outdoor pool filter every 2 weeks in summer."),
        _sample("z-1", "Clean the outdoor pool filter regularly in summer."),
    ]
    found = answers.facts(samples, "home care")
    assert found
    assert all("z-1" not in f["samples"] for f in found if "2 weeks" in f["text"])


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("The calibration offset should be −½ degrees.", "The calibration offset should be ½ degrees."),
        ("The calibration offset should be -½ degrees.", "The calibration offset should be 0.5 degrees."),
    ],
)
def test_a_negative_fraction_keeps_its_sign(a, b):
    assert answers.facts([_sample("x-1", a), _sample("y-1", b)], "home care") == []


def test_a_negative_fraction_matches_the_same_decimal():
    samples = [
        _sample("x-1", "The calibration offset should be −½ degrees."),
        _sample("y-1", "The calibration offset should be -0.5 degrees."),
    ]
    assert len(answers.facts(samples, "home care")) == 1


def test_a_keyword_with_a_plus_is_searched_again_rather_than_read_from_before_the_escaping(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(json[0]["keyword"])
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_fixture("organic_with_ai_overview.json")]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    cache.put("serp", "c++ jobs|AU|en|desktop|20", _fixture("organic_with_ai_overview.json"))
    serp.search("c++ jobs", "AU", depth=20)
    assert sent == ["c%2B%2B jobs"]


def test_a_cached_answer_with_bad_bytes_is_listed_and_the_brief_keeps_the_rest(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    first = answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    path = sorted((cache.cache_dir() / "ai-answer").glob("*.json"))[0]
    path.write_bytes(b'{"key": "\xff\xfe"}')
    again = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert [f["error"] for f in again.failed] == [answers.UNREADABLE_CACHE]
    assert len(again.samples) == len(first.samples) - 1


def test_a_link_conversion_is_not_bought_when_the_cache_cannot_note_it(keys, monkeypatch):
    converter = []

    def post(url, json=None, auth=None, timeout=None):
        if url == serp.CONVERTER:
            converter.append(url)
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    real_put = cache.put

    def put(kind, key, value, **kwargs):
        if kind == serp.CUT_OFF and key.startswith(serp.LINKS):
            raise OSError("disk full")
        return real_put(kind, key, value, **kwargs)

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(cache, "put", put)
    found = serp.search(KEYWORD, "AU", depth=20)
    assert converter == [] and any(r.unresolved for r in found.results)


def test_a_search_held_in_the_brief_check_does_not_pay_once_another_fails(keys, monkeypatch):
    paid = []
    failed = threading.Event()

    def still_wanted():
        if threading.current_thread().name.startswith("ThreadPoolExecutor") and not failed.is_set():
            failed.wait(1)  # held here while the other search fails

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        if keyword == "rye starter":
            raise serp.SerpError("refused")
        before_paying()
        paid.append(keyword)
        return serp.Serp(keyword, country, language, device, [], [], [], True)

    real = build_mod._search_all

    def watched(*args, **kwargs):
        failure = kwargs["on_failure"] if "on_failure" in kwargs else args[5]

        def on_failure():
            failure()
            failed.set()

        return real(*args[:4], still_wanted=args[4], on_failure=on_failure)

    monkeypatch.setattr(build_mod, "_search_all", watched)
    monkeypatch.setattr(build_mod.serp, "search", search)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO())
    with pytest.raises(build_mod.BuildError):
        build_mod.build(KEYWORD, also=["rye starter"], still_wanted=still_wanted)
    assert paid == []


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Apply between 2 and 4 coats of primer to the deck.", "Apply 2 or 4 coats of primer to the deck."),
        ("Apply 2 to 4 coats of primer to the deck.", "Apply 2 or 4 coats of primer to the deck."),
    ],
)
def test_a_range_is_not_a_choice_of_two(a, b):
    assert answers.facts([_sample("x-1", a), _sample("y-1", b)], "outdoor jobs") == []


def test_the_same_range_in_other_words_is_one_fact():
    samples = [
        _sample("x-1", "Apply between 2 and 4 coats of primer to the deck."),
        _sample("y-1", "Apply 2 to 4 coats of primer to the deck."),
    ]
    assert len(answers.facts(samples, "outdoor jobs")) == 1


def test_googles_answer_parts_come_before_its_whole_answer_text():
    item = {
        "type": "ai_overview",
        "markdown": "An older summary that says something else entirely.",
        "items": [
            {"type": "ai_overview_element", "text": "Clear the downpipes before the first heavy rain."}
        ],
    }
    sample = answers.sample_from_task("ai_mode", {"cost": 0.004, "result": [{"items": [item]}]})
    assert "downpipes" in sample["text"] and "older summary" not in sample["text"]


class _Stopped(Exception):
    pass


def test_an_answer_is_not_bought_when_the_build_stops_while_it_is_noted(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    real_put = cache.put
    stopped = threading.Event()

    def put(kind, key, value, **kwargs):
        real_put(kind, key, value, **kwargs)
        if kind == answers.FAILED:
            stopped.set()  # the brief is deleted while the note is written

    def still_wanted():
        if stopped.is_set():
            raise _Stopped

    monkeypatch.setattr(cache, "put", put)
    with pytest.raises(_Stopped):
        answers.ask(KEYWORD, "AU", before_paying=still_wanted)
    assert fake.calls == []
    assert not list((cache.cache_dir() / answers.FAILED).glob("*.json"))


def test_a_search_is_not_bought_when_the_build_stops_while_it_is_noted(keys, monkeypatch):
    sent = []
    real_put = cache.put
    stopped = threading.Event()

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    def put(kind, key, value, **kwargs):
        real_put(kind, key, value, **kwargs)
        if kind == serp.CUT_OFF:
            stopped.set()

    def still_wanted():
        if stopped.is_set():
            raise _Stopped

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(cache, "put", put)
    with pytest.raises(_Stopped):
        serp.search(KEYWORD, "AU", depth=20, before_paying=still_wanted)
    assert sent == []
    assert cache.get(serp.CUT_OFF, f"{KEYWORD}|AU|en|desktop|20") is None


def test_links_are_not_converted_when_the_build_stops_while_they_are_noted(keys, monkeypatch):
    sent = []
    real_put = cache.put
    stopped = threading.Event()

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    def put(kind, key, value, **kwargs):
        real_put(kind, key, value, **kwargs)
        if kind == serp.CUT_OFF and key.startswith(serp.LINKS):
            stopped.set()

    def still_wanted():
        if stopped.is_set():
            raise _Stopped

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(cache, "put", put)
    with pytest.raises(_Stopped):
        serp.search(KEYWORD, "AU", depth=20, before_paying=still_wanted)
    assert serp.CONVERTER not in sent


def test_an_unreadable_note_of_a_paid_answer_is_not_bought_again(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    real_put = cache.put

    def put(kind, key, value, **kwargs):
        # Every answer is paid for but none can be saved; only the notes are.
        if kind == answers.FAILED:
            return real_put(kind, key, value, **kwargs)
        raise OSError("disk full")

    monkeypatch.setattr(cache, "put", put)
    answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    for path in (cache.cache_dir() / answers.FAILED).glob("*.json"):
        path.write_text("{not json")
    again = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert {f["error"] for f in again.failed} == {answers.UNREADABLE_CACHE}


def test_an_unreadable_note_from_long_ago_is_asked_again(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    first = answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    path = sorted((cache.cache_dir() / "ai-answer").glob("*.json"))[0]
    key = json.loads(path.read_text())["key"]
    path.unlink()
    note = cache.path_for(answers.FAILED, key)
    note.parent.mkdir(exist_ok=True)
    note.write_text("{not json")
    old = time.time() - answers.FAILURE_KEPT_FOR - 60
    os.utime(note, (old, old))
    again = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked + 1 and len(again.samples) == len(first.samples)


def test_a_search_stopped_by_the_scheduler_does_not_hide_the_failed_one(keys, monkeypatch):
    failed = threading.Event()
    held = threading.Event()
    checks = []

    def still_wanted():
        if any(f.function == "start_next" for f in inspect.stack()):
            checks.append(1)
            if len(checks) == 2:
                held.set()
                failed.wait(2)  # the scheduler is held while the first search fails
                time.sleep(0.1)

    def search(keyword, country, language, device, depth=10, before_paying=lambda: None, **_):
        if keyword == KEYWORD:
            held.wait(2)
            try:
                raise serp.SerpError("DataForSEO refused the search (status 40501)")
            finally:
                failed.set()
        before_paying()
        return serp.Serp(keyword, country, language, device, [], [], [], True)

    monkeypatch.setattr(build_mod.serp, "search", search)
    monkeypatch.setattr(httpx, "post", FakeDataForSEO())
    with pytest.raises(build_mod.BuildError) as e:
        build_mod.build(KEYWORD, also=["rye starter"], still_wanted=still_wanted)
    assert "40501" in str(e.value)


def test_reversed_objects_of_a_negated_instruction_are_not_one_fact():
    samples = [
        _sample("x-1", "Do not replace copper with aluminium in outdoor wiring."),
        _sample("y-1", "Do not replace aluminium with copper in outdoor wiring."),
    ]
    assert answers.facts(samples, "home care") == []


def test_an_advert_is_not_brought_back_by_the_whole_answer_text():
    item = {
        "type": "ai_overview",
        "markdown": "Buy GutterPro guards today for $49.",
        "items": [{"type": "ai_overview_paid", "text": "Buy GutterPro guards today for $49."}],
    }
    sample = answers.sample_from_task("ai_mode", {"cost": 0.004, "result": [{"items": [item]}]})
    assert sample is None or "GutterPro" not in sample["text"]


@pytest.mark.parametrize("dash", ["-", "\u2013", " \u2013 "])
def test_a_range_written_with_a_dash_matches_one_in_words(dash):
    samples = [
        _sample("x-1", f"Apply 2{dash}4 coats of primer to the deck."),
        _sample("y-1", "Apply 2 to 4 coats of primer to the deck."),
    ]
    assert len(answers.facts(samples, "outdoor jobs")) == 1


def test_a_negative_amount_after_a_space_is_not_a_range():
    samples = [
        _sample("x-1", "Set the freezer between 2 and -4 degrees."),
        _sample("y-1", "Set the freezer between 2 and 4 degrees."),
    ]
    assert answers.facts(samples, "home care") == []


@pytest.mark.parametrize(
    "envelope",
    [{"status_code": 20000}, {"status_code": 20000, "tasks": []}, {"status_code": 20000, "tasks": [{}]}],
)
def test_an_accepted_reply_without_its_task_is_not_bought_again(keys, monkeypatch, envelope):
    fake = FakeDataForSEO()
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        if "chat_gpt" in url:
            return httpx.Response(200, json=envelope, request=httpx.Request("POST", url))
        return fake(url, json=json, auth=auth, timeout=timeout)

    monkeypatch.setattr(httpx, "post", post)
    answers.ask(KEYWORD, "AU")
    asked = len(sent)
    answers.ask(KEYWORD, "AU")
    assert len(sent) == asked


def test_an_amount_tied_to_swapped_things_is_not_one_fact():
    samples = [
        _sample("x-1", "Sand the deck, then apply 5 litres of paint to the fence."),
        _sample("y-1", "Sand the fence, then apply 5 litres of paint to the deck."),
    ]
    assert answers.facts(samples, "outdoor jobs") == []


def test_an_amount_tied_to_the_same_thing_either_side_is_one_fact():
    samples = [
        _sample("x-1", "The timber deck needs 5 litres of oil."),
        _sample("y-1", "Use 5 litres of oil for the timber deck."),
    ]
    assert len(answers.facts(samples, "outdoor jobs")) == 1


def test_a_note_that_is_not_one_this_code_wrote_is_not_bought_past(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    path = sorted((cache.cache_dir() / "ai-answer").glob("*.json"))[0]
    key = json.loads(path.read_text())["key"]
    path.unlink()
    cache.put(answers.FAILED, key, {}, max_age=answers.FAILURE_KEPT_FOR)
    again = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert [f["error"] for f in again.failed] == [answers.UNREADABLE_CACHE]


def test_a_facts_text_is_the_one_most_like_the_others_among_the_best_backed(monkeypatch):
    # Word lists, not sentences: whether they read on their own is not the point here.
    monkeypatch.setattr(answers, "_stands", lambda claim: True)
    samples = [
        _sample("x-1", "Outdoor rinse gently soapy water month."),
        _sample("y-1", "Every clean water gently outdoor brush."),
        _sample("z-1", "Water gently warm outdoor rinse tiles clean."),
    ]
    found = answers.facts(samples, "home care")
    assert found[0]["text"] == "Every clean water gently outdoor brush."


def test_a_build_waits_for_an_answer_another_build_is_buying(keys, monkeypatch):
    fake = FakeDataForSEO()
    release = threading.Event()

    def post(url, json=None, auth=None, timeout=None):
        release.wait(5)  # DataForSEO is slow to answer the first build
        return fake(url, json=json, auth=auth, timeout=timeout)

    monkeypatch.setattr(httpx, "post", post)
    results = {}
    first = threading.Thread(target=lambda: results.setdefault("a", answers.ask(KEYWORD, "AU")))
    first.start()
    noted = cache.cache_dir() / answers.FAILED
    for _ in range(200):
        if len(list(noted.glob("*.json"))) >= 4:
            break
        time.sleep(0.01)
    second = threading.Thread(target=lambda: results.setdefault("b", answers.ask(KEYWORD, "AU")))
    second.start()
    time.sleep(0.2)
    release.set()
    first.join(10)
    second.join(10)
    a, b = results["a"], results["b"]
    assert [s["id"] for s in b.samples] == [s["id"] for s in a.samples]
    assert b.failed == a.failed == [] and b.cost == a.cost
    assert len(fake.calls) == 2 * answers.SAMPLES + 1


@pytest.mark.parametrize(("low", "high"), [("≥", "≤"), (">=", "<="), (">", "<")])
def test_a_bound_written_as_a_symbol_is_kept(low, high):
    samples = [
        _sample("x-1", f"Keep the room temperature {low} 20 degrees during curing."),
        _sample("y-1", f"Keep the room temperature {high} 20 degrees during curing."),
    ]
    assert answers.facts(samples, "home care") == []


def test_a_bound_written_as_a_symbol_matches_one_in_words():
    samples = [
        _sample("x-1", "Keep the room temperature ≥ 20 degrees during curing."),
        _sample("y-1", "Keep the room temperature at least 20 degrees during curing."),
    ]
    assert len(answers.facts(samples, "home care")) == 1


def test_a_search_that_cannot_be_read_is_not_kept_or_bought_again(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        task = {"status_code": 20000, "cost": 0.006, "result": [{"items": [None]}]}
        data = {"status_code": 20000, "cost": 0.006, "tasks": [task]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(serp.SerpError) as first:
        serp.search(KEYWORD, "AU", depth=20)
    with pytest.raises(serp.SerpError) as again:
        serp.search(KEYWORD, "AU", depth=20)
    assert "could not be read" in str(first.value) and "charged" in str(again.value)
    assert len(sent) == 1 and cache.get("serp", f"{KEYWORD}|AU|en|desktop|20") is None


def test_an_ai_mode_parts_titles_are_kept():
    item = {
        "type": "ai_overview",
        "items": [
            {
                "type": "ai_overview_expanded_element",
                "components": [{"title": "Timber decking", "text": "Apply two coats before sealing."}],
            }
        ],
    }
    sample = answers.sample_from_task("ai_mode", {"cost": 0.004, "result": [{"items": [item]}]})
    assert "Timber decking" in sample["text"]


def test_two_close_claims_the_same_answers_make_are_both_facts():
    samples = [
        _sample("x-1", "Clean the tiles with a soft brush.\nClean the tiles with warm water."),
        _sample("y-1", "Clean the tiles with a soft brush.\nClean the tiles with warm water."),
    ]
    texts = {f["text"] for f in answers.facts(samples, "home care")}
    assert texts == {"Clean the tiles with a soft brush.", "Clean the tiles with warm water."}


def test_square_and_cubic_metres_are_different_units():
    samples = [
        _sample("x-1", "Apply this product at 5 m² per litre."),
        _sample("y-1", "Apply this product at 5 m³ per litre."),
    ]
    assert answers.facts(samples, "home care") == []


def test_a_search_with_no_result_is_not_kept_as_finding_nothing(keys, monkeypatch):
    sent = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append(url)
        task = {"status_code": 20000, "cost": 0.006, "result": None}
        data = {"status_code": 20000, "cost": 0.006, "tasks": [task]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(serp.SerpError):
        serp.search(KEYWORD, "AU", depth=20)
    assert cache.get("serp", f"{KEYWORD}|AU|en|desktop|20") is None
    with pytest.raises(serp.SerpError) as again:
        serp.search(KEYWORD, "AU", depth=20)
    assert "charged" in str(again.value) and len(sent) == 1


def test_a_link_conversion_with_no_result_is_not_kept(keys, monkeypatch):
    def post(url, json=None, auth=None, timeout=None):
        if url == serp.CONVERTER:
            data = {"status_code": 20000, "cost": 0.001, "tasks": [{"status_code": 20000, "result": None}]}
        else:
            data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    serp.search(KEYWORD, "AU", depth=20)
    assert cache.get(serp.LINKS, f"{KEYWORD}|AU|en|desktop|20") is None


def test_engines_are_asked_the_keyword_as_typed(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    answers.ask("US tax rules", "AU")
    assert {body["keyword"] for _, body in fake.calls} == {"US tax rules"}


def test_a_bound_at_the_start_of_a_line_is_not_a_quote():
    samples = [
        _sample("x-1", "> 5 litres of water are required for the tank."),
        _sample("y-1", "More than 5 litres of water are required for the tank."),
    ]
    assert len(answers.facts(samples, "home care")) == 1


def test_no_more_than_is_a_bound_not_a_negation():
    samples = [
        _sample("x-1", "Use no more than 5 litres of water in the tank."),
        _sample("y-1", "Use at most 5 litres of water in the tank."),
    ]
    assert len(answers.facts(samples, "home care")) == 1


@pytest.mark.parametrize("prefix", ["", "- ", "1. "])
def test_a_minus_at_the_start_of_a_sentence_is_kept(prefix):
    samples = [
        _sample("x-1", f"{prefix}-5 degrees Celsius freezes standing water."),
        _sample("y-1", f"{prefix}5 degrees Celsius freezes standing water."),
    ]
    assert answers.facts(samples, "home care") == []


def test_a_search_result_without_items_is_not_kept(keys, monkeypatch):
    def post(url, json=None, auth=None, timeout=None):
        task = {"status_code": 20000, "cost": 0.006, "result": [{}]}
        data = {"status_code": 20000, "cost": 0.006, "tasks": [task]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(serp.SerpError):
        serp.search(KEYWORD, "AU", depth=20)
    assert cache.get("serp", f"{KEYWORD}|AU|en|desktop|20") is None


def test_a_search_that_found_nothing_is_kept(keys, monkeypatch):
    def post(url, json=None, auth=None, timeout=None):
        task = {"status_code": 20000, "cost": 0.006, "result": [{"items": []}]}
        data = {"status_code": 20000, "cost": 0.006, "tasks": [task]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    serp.search(KEYWORD, "AU", depth=20)
    assert cache.get("serp", f"{KEYWORD}|AU|en|desktop|20") is not None


@pytest.mark.parametrize("envelope", [{"status_code": 20000}, {"status_code": 20000, "tasks": []}])
def test_a_conversion_without_its_task_is_not_bought_again_at_once(keys, monkeypatch, envelope):
    converter = []

    def post(url, json=None, auth=None, timeout=None):
        if url == serp.CONVERTER:
            converter.append(url)
            data = envelope
        else:
            data = {"status_code": 20000, "cost": 0.006, "tasks": [_wrapped_search()]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    serp.search(KEYWORD, "AU", depth=20)
    serp.search(KEYWORD, "AU", depth=20)
    assert len(converter) == 1
    assert cache.get(serp.LINKS, f"{KEYWORD}|AU|en|desktop|20") is None


# ---- Facts that can be ticked and checked (decision 0067) ----------------------
# The lines below are the ones behind the bad facts in
# packages/ai-match-spike/real, laid out as the engines write them.


def _facts(keyword: str, *texts: str, **extra) -> list[str]:
    samples = [_sample(f"s{i}-1", text) | extra for i, text in enumerate(texts)]
    return [f["text"] for f in answers.facts(samples, keyword)]


@pytest.mark.parametrize(
    "line",
    [
        "[How to unblock a drain | Admiral UK](https://example.com/a)",
        "- [Water and Humidity | Indoor Plants And Balcony Gardens](https://example.com/b)",
        "![How to Clean a Cast Iron Skillet to Maintain Seasoning...](https://example.com/c.jpg)",
        "[![How to remove mould in your home](https://example.com/d.jpg)](https://example.com/d)",
    ],
)
def test_a_link_or_picture_on_its_own_line_is_not_a_claim(line):
    assert answers.claims(f"Flush it with hot water first.\n\n{line}") == ["Flush it with hot water first."]


def test_the_title_of_a_cited_page_is_not_a_fact():
    title = "How to remove mould in your home"
    text = f"Scrub the tiles with white vinegar.\nWatch: {title}\n{title}."
    cited = [{"title": title, "url": "https://example.com/d"}]
    assert _facts("bathroom mould", text, text, citations=cited) == ["Scrub the tiles with white vinegar."]


def test_a_linked_name_google_writes_twice_is_read_once():
    line = "See the drying guide[the drying guide](https://example.com/x) for exact times."
    assert answers.claims(line) == ["See the drying guide for exact times."]


PAINT = (
    "1. **Water-Based Paints (Acrylic or Latex)**:\n   - Touch dry: 1-2 hours\n   - Recoat: 4 hours\n\n"
    "2. **Oil-Based Paints**:\n   - Touch Dry: 6-8 hours\n   - Recoat: 24 hours\n"
)


def test_a_label_used_under_two_headings_is_given_its_heading():
    assert answers.claims(PAINT) == [
        "Water-Based Paints (Acrylic or Latex), touch dry: 1-2 hours.",
        "Water-Based Paints (Acrylic or Latex), recoat: 4 hours.",
        "Oil-Based Paints, touch dry: 6-8 hours.",
        "Oil-Based Paints, recoat: 24 hours.",
    ]


@pytest.mark.parametrize(
    "layout",
    [
        "### 1. {a}\n* **Touch dry:** 1–2 hours\n### 2. {b}\n* **Touch dry:** 6–8 hours",
        "**{a}**\n- Touch dry: 1–2 hours\n\n**{b}**\n- Touch dry: 6–8 hours",
        "1. **{a}:**\n- Touch dry: 1–2 hours\n2. **{b}:**\n- Touch dry: 6–8 hours",
        "- {a}:\n    - Touch dry: 1–2 hours\n- {b}:\n    - Touch dry: 6–8 hours",
    ],
)
def test_a_heading_is_found_however_the_answer_is_laid_out(layout):
    text = layout.format(a="Water-based – most common for walls", b="Oil-based / alkyd")
    assert answers.claims(text) == [
        "Water-based, touch dry: 1–2 hours.",
        "Oil-based / alkyd, touch dry: 6–8 hours.",
    ]


def test_the_same_hours_for_different_paints_are_never_one_fact():
    swapped = (
        PAINT.replace("Water", "X")
        .replace("Oil", "Water")
        .replace("X", "Oil")
        .replace(" (Acrylic or Latex)", "")
    )
    assert _facts("how long does paint take to dry", PAINT, swapped) == []


def test_a_claim_with_its_heading_matches_the_same_claim_in_a_sentence():
    found = _facts(
        "how long does paint take to dry",
        PAINT,
        "Oil-based paint is touch dry in 6–8 hours. It then needs a day.",
    )
    assert found == ["Oil-based paint is touch dry in 6–8 hours."] or found == [
        "Oil-Based Paints, touch dry: 6-8 hours."
    ]


def test_a_label_used_once_is_left_as_it_was_written():
    assert answers.claims("## Tips\n- Humidity: high humidity slows the drying") == [
        "Humidity: high humidity slows the drying."
    ]


def test_an_amount_after_a_semicolon_keeps_the_lines_label():
    assert answers.claims("- **Equifax:** 661–734 is good; 735–852 is very good; check yours for free.") == [
        "Equifax: 661–734 is good.",
        "Equifax: 735–852 is very good.",
        "Check yours for free.",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "This allows the juices to redistribute through the meat.",
        "These ranges indicate that a score within these brackets is viewed as good by lenders.",
        "They cure through a chemical reaction with the air.",
        "It must reach an internal temperature of 165°F (74°C).",
        "If these methods don't resolve the issue, the blockage may be deeper in the plumbing system.",
        "If it feels dry at this depth, it's time to water.",
        "Keep them in a safe place.",
        "Store it in a dry place.",
        "(Skip this if you have alloy wheels).",
        "If you have a spare wheel, follow these steps.",
        "It takes about a week.",
        "If it feels dry: It’s time to water.",
        "Scrub brush or sponge.",
        "Weight of the chicken.",
        "Cooking method (oven, air fryer, slow cooker, or boiled).",
        "Lug Wrench: To remove the lug nuts.",
        "Best for: Sinks, tubs, and toilets.",
        "Owner’s Manual: For specific instructions related to your vehicle.",
        "How to unblock a drain | Admiral UK.",
    ],
)
def test_a_line_that_cannot_be_read_on_its_own_is_never_a_fact(text):
    assert not answers._stands(answers._Claim(text))
    assert _facts("home care", text, text) == []


@pytest.mark.parametrize(
    "text",
    [
        "It's important to listen to your body and adjust your sleep habits accordingly.",
        "Hand-Tighten Lug Nuts: Screw them on by hand to secure the tyre.",
        "Chock the diagonally opposite wheel if possible.",
        "Flush with hot water.",
        "Place wheel chocks behind the wheels.",
        "Fully unscrew the lug nuts.",
        "Tenants should notify their landlord promptly.",
        "Let it rest: Tent the chicken loosely with foil and let it rest for 15 minutes.",
        "Exercise regularly (but not close to bedtime).",
        "Getting rid of mould requires two steps: killing it and stopping it from coming back.",
        "Recoat time: 2 to 4 hours.",
        "Small pots dry out much faster than large pots.",
        "Oil-based paints dry more slowly as they rely on solvent evaporation and chemical hardening.",
        "Paint thickness (thicker coats take longer).",
        "For a whole chicken, roast at 180°C for about 50 minutes per kilogram.",
        "Rinse and dry immediately with a towel.",
        "Avoid using soap, as it can strip away the seasoning.",
    ],
)
def test_a_line_that_reads_on_its_own_can_be_a_fact(text):
    assert answers._stands(answers._Claim(text))
    assert _facts("home care", text, text) == [text]


def test_a_line_that_leans_on_another_still_backs_the_fact_it_repeats():
    samples = [
        _sample("a-1", "Resting lets the juices redistribute through the meat."),
        _sample("b-1", "This lets the juices redistribute through the meat."),
    ]
    found = answers.facts(samples, "roast chicken")
    assert [(f["text"], f["samples"]) for f in found] == [
        ("Resting lets the juices redistribute through the meat.", ["a-1", "b-1"])
    ]


def test_remarks_lose_the_label_that_only_says_they_are_remarks():
    assert answers.claims(
        "- *Note:* Water-based paints dry through evaporation.\nFor example, a 1.5 kg bird needs an hour."
    ) == [
        "Water-based paints dry through evaporation.",
        "A 1.5 kg bird needs an hour.",
    ]


# Contradicting pairs.
HOUR, TEN = "Let the solution sit for 2 hours.", "Let the solution sit for 10 minutes."


def test_when_answers_disagree_the_better_backed_claim_stays():
    assert _facts("descale a kettle", HOUR, HOUR, HOUR, TEN, TEN) == [HOUR]
    assert _facts("descale a kettle", TEN, TEN, HOUR, HOUR, HOUR) == [HOUR]


def test_when_answers_disagree_evenly_neither_claim_stays():
    assert _facts("descale a kettle", HOUR, HOUR, TEN, TEN) == []


def test_two_amounts_from_the_same_answer_with_no_case_named_are_both_dropped():
    both = f"{HOUR} {TEN}"
    assert _facts("descale a kettle", both, both, HOUR) == []


def test_opposite_advice_from_different_answers_keeps_the_better_backed():
    use, avoid = "Use a little dish soap on the pan.", "Avoid dish soap on the pan."
    assert _facts("clean cast iron", use, use, avoid, avoid, avoid) == [avoid]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        # Different conditions, so both can be true.
        ("Water the ferns every 7 days in summer.", "Water the ferns every 21 days in winter."),
        ("Roast for 20 minutes per pound at 350°F.", "Roast for 13 minutes per pound at 425°F."),
        # The same time in other units, and ranges that meet.
        ("Let the solution sit for 4 hours.", "Let the solution sit for 1–6 hours."),
        # Two bands of one scale.
        ("Equifax: 661–734 is good.", "Equifax: 735–852 is very good."),
        ("Good: 625–699 on the scale.", "Very good: 700–799 on the scale."),
        # An order of doing things.
        ("Remove the lug nuts from the wheel.", "Do not remove the lug nuts from the wheel yet."),
    ],
)
def test_claims_that_can_both_be_true_both_stay(a, b):
    assert set(_facts("home care", a, a, b, b)) == {a, b}


# From review of decision 0067.
def test_a_line_of_many_links_and_then_words_is_read_quickly():
    line = "[↑](#)" * 400 + " Continue with cool running water."
    started = time.perf_counter()
    assert answers.claims(line) == ["↑" * 400 + " Continue with cool running water."]
    assert time.perf_counter() - started < 1


def test_a_citation_title_that_is_not_text_does_not_stop_the_brief():
    sample = _sample("a-1", "Keep the paint in a cool place.")
    sample["citations"] = [{"url": "https://example.com", "title": 42}]
    assert answers.summary([sample], [], "paint", 0)["facts"] == []


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Wait 10 minutes before applying primer.", "Wait 20 minutes after applying primer."),
        # Different currencies, powers and mixtures are different kinds of amount.
        ("The annual subscription costs $120 per user.", "The annual subscription costs €110 per user."),
        ("One tin of sealer covers 5 m² of wall.", "One tin of sealer covers 10 m³ of wall."),
        ("Mix in 1 cup and 2 tablespoons of vinegar.", "Mix in 3 tablespoons of vinegar."),
        ("Let the solution sit for under 10 minutes.", "Let the solution sit for 10 minutes."),
        ("Cooked rice is safe for 2 hours outside.", "Cooked rice is unsafe for 6 hours outside."),
        ("Set aside $500–$1,500 for emergencies.", "Set aside $550 for emergencies."),
        ("Keep indoor humidity less than 40%.", "Keep indoor humidity at 40%."),
        ("Keep indoor humidity at or below 40%.", "Keep indoor humidity at least 40%."),
        ("The basic subscription costs $12 per month.", "The basic subscription costs $120 per year."),
        ("Plastic lids are not safe in the oven.", "Plastic lids are unsafe in the oven."),
    ],
)
def test_claims_that_only_look_like_a_disagreement_both_stay(a, b):
    assert set(_facts("home care", a, a, b, b)) == {a, b}


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("The course lasts 2 or 4 weeks.", "The course lasts 3 weeks."),
        ("Keep indoor humidity less than 40%.", "Keep indoor humidity at least 40%."),
        ("Keep the storage room ≥ 20 °C.", "Keep the storage room ≤ 18 °C."),
        ("The annual subscription costs $120 per user.", "The annual subscription costs $90 per user."),
        ("Use 20 g of coffee and 300 g of water.", "Use 25 g of coffee and 300 g of water."),
        (
            "Apply 2 coats to the trim and 3 coats to the walls.",
            "Apply 3 coats to the trim and 2 coats to the walls.",
        ),
        ("Add 1 litre of water to the tank.", "Add 2 litres of water to the tank."),
        ("Keep the freezer below 0°F.", "Keep the freezer at least 0°F."),
        (
            "Fully charge the battery for long-term storage.",
            "Do not fully charge the battery for long-term storage.",
        ),
        ("Set the heater to exactly 18°C.", "Set the heater to exactly 19°C."),
        (
            "Apply wheel cleaner before rinsing the wheels.",
            "Do not apply wheel cleaner before rinsing the wheels.",
        ),
        ("Plastic containers are safe in the oven.", "Plastic containers are unsafe in the oven."),
    ],
)
def test_claims_that_cannot_both_be_true_never_both_stay(a, b):
    assert _facts("home care", a, a, b, b) == []
    assert _facts("home care", a, a, a, b, b) == [a]


def test_one_answer_giving_both_amounts_does_not_outvote_the_rest():
    assert _facts("descale a kettle", HOUR, HOUR, HOUR, HOUR, HOUR, f"{HOUR} {TEN}", TEN) == [HOUR]


def test_a_label_repeated_under_a_repeated_parent_gets_the_heading_above_that():
    text = """### Water-Based Paint
- Drying times:
  - Touch dry: 1–2 hours
### Oil-Based Paint
- Drying times:
  - Touch dry: 6–8 hours"""
    assert _facts("how long does paint take to dry", text, text) == [
        "Water-Based Paint, drying times, touch dry: 1–2 hours.",
        "Oil-Based Paint, drying times, touch dry: 6–8 hours.",
    ]


def test_a_heading_level_above_is_used_when_the_nearest_heading_repeats():
    text = """## Water-Based Paint
### Drying Times
- Touch dry: 1–2 hours
## Oil-Based Paint
### Drying Times
- Touch dry: 6–8 hours"""
    assert answers.claims(text) == [
        "Water-Based Paint, drying times, touch dry: 1–2 hours.",
        "Oil-Based Paint, drying times, touch dry: 6–8 hours.",
    ]


def test_brackets_stay_in_a_heading():
    text = """### Drying Times (Water-Based Paint)
- Touch dry: 1–2 hours
### Drying Times (Oil-Based Paint)
- Touch dry: 6–8 hours"""
    assert _facts("how long does paint take to dry", text, text) == [
        "Drying Times (Water-Based Paint), touch dry: 1–2 hours.",
        "Drying Times (Oil-Based Paint), touch dry: 6–8 hours.",
    ]


def test_every_label_on_a_line_gets_its_heading():
    text = """## Water-based paint
- Touch dry: 2 hours. Recoat time: 4 hours.
## Oil-based paint
- Touch dry: 6 hours. Recoat time: 24 hours."""
    assert _facts("how long does paint take to dry", text, text) == [
        "Water-based paint, touch dry: 2 hours.",
        "Water-based paint, recoat time: 4 hours.",
        "Oil-based paint, touch dry: 6 hours.",
        "Oil-based paint, recoat time: 24 hours.",
    ]


def test_an_amount_in_words_gets_its_heading():
    text = """### Water-based paint
- Two to four hours
### Oil-based paint
- Six to eight hours"""
    assert _facts("how long does paint take to dry", text, text) == [
        "Water-based paint: Two to four hours.",
        "Oil-based paint: Six to eight hours.",
    ]


def test_an_opening_phrase_does_not_say_what_it_is():
    assert not answers._stands(answers._Claim("For best results, apply it in thin coats."))
    assert answers._stands(answers._Claim("For a whole chicken, roast it at 180°C for an hour."))


def test_a_plain_numbered_item_names_the_items_under_it():
    text = """1. Water-based paint
   - Touch dry: 1–2 hours
2. Oil-based paint
   - Touch dry: 6–8 hours"""
    assert _facts("how long does paint take to dry", text, text) == [
        "Water-based paint, touch dry: 1–2 hours.",
        "Oil-based paint, touch dry: 6–8 hours.",
    ]


def test_the_latest_label_carries_past_a_semicolon():
    assert answers.claims("- Wash cycle: 30 minutes; Dry cycle: 45 minutes; 60 minutes for bulky items.") == [
        "Wash cycle: 30 minutes.",
        "Dry cycle: 45 minutes.",
        "Dry cycle: 60 minutes for bulky items.",
    ]


@pytest.mark.parametrize("amount", ["½ hour in warm weather", "At most 2 hours", "At most -18°C"])
def test_any_way_of_starting_with_an_amount_gets_the_heading(amount):
    assert answers.claims(f"## Recoat time\n- {amount}") == [f"Recoat time: {amount}."]


def test_a_list_item_all_in_bold_with_a_label_is_a_claim():
    text = "## Water-based paint\n- **Touch dry: 1–2 hours**\n## Oil-based paint\n- **Touch dry: 6–8 hours**"
    assert _facts("how long does paint take to dry", text, text) == [
        "Water-based paint, touch dry: 1–2 hours.",
        "Oil-based paint, touch dry: 6–8 hours.",
    ]


def test_a_short_part_after_a_dash_stays_in_a_heading():
    text = "### Slow cooker – high\n- Cooking time: 4 hours\n### Slow cooker – low\n- Cooking time: 8 hours"
    assert _facts("home care", text, text) == [
        "Slow cooker – high, cooking time: 4 hours.",
        "Slow cooker – low, cooking time: 8 hours.",
    ]


def test_amounts_given_in_another_order_do_not_disagree():
    assert not answers._amounts_disagree(
        "Use 5 g of salt and 20 g of sugar.", "Use 20 g of sugar and 5 g of salt."
    )


def test_a_verb_in_brackets_does_not_stop_an_amount_getting_its_heading():
    text = """## Spray Paint
- Time between coats: Within 1 hour (otherwise it can wrinkle)
## Latex
- Time between coats: 4 hours"""
    assert answers.claims(text)[0] == (
        "Spray Paint, time between coats: Within 1 hour (otherwise it can wrinkle)."
    )


@pytest.mark.parametrize("bad", ["This is a " + "x" * 1_000_001, "![" * 200_000, "\ud800"])
def test_an_unreadable_line_is_left_out_and_the_rest_is_read(bad):
    text = f"{bad}\nOpen the window for an hour."
    assert _facts("home care", text, text) == ["Open the window for an hour."]


def test_a_tick_is_a_list_mark():
    assert answers.claims("✓ Use pots with drainage holes\n✔️ Water in the morning") == [
        "Use pots with drainage holes.",
        "Water in the morning.",
    ]


def test_a_long_run_of_digits_is_read_in_one_pass():
    started = time.monotonic()
    answers._measures("Paint needs about " + "1" * 9_900 + " coats.")
    assert time.monotonic() - started < 0.5


# ChatGPT's website (decision 0043). Every answer here is made up.


def _website(*markdown: str, **result) -> dict:
    items = [{"type": "chat_gpt_text", "markdown": m} for m in markdown]
    sample = answers.sample_from_task("chat_gpt-1", {"cost": 0.004, "result": [{"items": items, **result}]})
    assert sample is not None
    return sample


def _website_claims(markdown: str) -> list[str]:
    return answers.claims(_website(markdown)["text"])


def test_a_website_answer_is_its_text_and_not_what_is_beside_it():
    task = _fixture("chat_gpt_website.json")["tasks"][0]
    sample = answers.sample_from_task("chat_gpt-2", task)
    assert sample is not None
    assert "Buy" not in sample["text"] and "kit" not in sample["text"] and "images" not in sample["text"]
    assert answers.claims(sample["text"]) == [
        "A sourdough starter takes about seven days to become active.",
        "Feeding: Feed the starter once a day with equal weights of flour and water.",
        "Discard half of the starter before each feed.",
        "The starter is ready when it doubles in size within six hours of feeding.",
    ]


@pytest.mark.parametrize(
    ("result", "searched"),
    [
        ({"model": "gpt-6"}, False),
        ({"sources": None, "search_results": None, "fan_out_queries": None}, False),
        ({"fan_out_queries": ["starter steps"]}, True),
        ({"search_results": [{"url": "https://a.example"}]}, True),
        ({"sources": [{"title": "A", "url": "https://a.example"}]}, True),
    ],
)
def test_a_website_answer_searched_when_it_left_a_trace_of_it(result, searched):
    sample = _website("Feed it once a day.", **result)
    assert sample["webSearch"] is searched and sample["model"] == result.get("model")


SITE = "[www.paint.example](https://www.paint.example/a_(b)?utm_source=chatgpt.com)"


@pytest.mark.parametrize(
    ("markdown", "claims"),
    [
        # Stuck to a sentence, alone or in a row, in the middle or at the end.
        (
            f"Undercoat takes four hours to dry.{SITE}{SITE} Topcoat takes a full day to dry.{SITE}",
            ["Undercoat takes four hours to dry.", "Topcoat takes a full day to dry."],
        ),
        (f"Undercoat takes four hours to dry. {SITE}{SITE}", ["Undercoat takes four hours to dry."]),
        (f"Undercoat takes four hours to dry ({SITE}, {SITE}).", ["Undercoat takes four hours to dry."]),
        (f"- **Undercoat\\:** four hours to dry{SITE}", ["Undercoat: four hours to dry."]),
        # Part of the sentence, so it stays.
        (
            f"Compare every colour at {SITE} before you buy.",
            ["Compare every colour at www.paint.example before you buy."],
        ),
        (
            "Follow [the paint guide](https://paint.example) for each coat.",
            ["Follow the paint guide for each coat."],
        ),
        # Lines that only list sources.
        (f"Sources: {SITE}{SITE}", []),
        ("Source: [Paint advice for beginners at home](https://paint.example)\\.", []),
        (
            "**Sources:** [Paint advice for all](https://a.example) and [Wood care for all](https://b.example)",
            [],
        ),
        ("Source: old paint is what hides the rust.", ["Source: old paint is what hides the rust."]),
        # Markdown's backslashes.
        (
            "Expect to pay \\$4,000\\-\\$6,000 for two coats\\!",
            ["Expect to pay $4,000-$6,000 for two coats!"],
        ),
        ("Multiply 5 \\* 3 to get the area.", ["Multiply 5 * 3 to get the area."]),
        ("1\\. Sand the old paint until smooth.", ["Sand the old paint until smooth."]),
        ("1\\. **Sand the old paint**\n\nUse fine paper on bare wood.", ["Use fine paper on bare wood."]),
        ("Save it in C\\Paint for the next coat.", ["Save it in C\\Paint for the next coat."]),
    ],
)
def test_sources_and_backslashes_are_left_out_of_claims(markdown, claims):
    # An answer of nothing but sources is no answer, so another line stands beside it.
    first = "Stir the tin before you start."
    assert _website_claims(f"{first}\n\n{markdown}") == [first, *claims]


def test_a_form_about_the_reader_is_not_part_of_the_answer():
    form = (
        "Sand the boards before the first coat.\n\n"
        "**1\\. What are you painting?**\n\n"
        "- [ ] A deck built from old hardwood\n- [x] A fence that is already painted\n\n---\n\n"
        "**2\\. What condition is it in?**\n\n"
        "Good \u2013 just needs a fresh coat\n\nPoor \u2013 lots of repairs and sanding\n\n"
        "**Get my painting plan**\n\nTwo thin coats last longer than one."
    )
    assert _website_claims(form) == [
        "Sand the boards before the first coat.",
        "Two thin coats last longer than one.",
    ]


def test_a_question_with_an_answer_and_a_checklist_are_kept():
    text = (
        "**Does it need a primer?**\n\nBare wood always needs a primer.\n\n"
        "## What will you need?\n\n- A brush with soft bristles\n- A tin of exterior paint\n\n"
        "**Before you start**\n\n"
        "- [ ] Cover the plants near the fence.\n- [ ] Wash the fence with sugar soap."
    )
    assert _website_claims(text) == [
        "Bare wood always needs a primer.",
        "A brush with soft bristles.",
        "A tin of exterior paint.",
        "Cover the plants near the fence.",
        "Wash the fence with sugar soap.",
    ]


def _from(source: str, n: int, text: str) -> dict:
    return {**_sample(f"{source}-{n}", text), "source": source}


def _facts_for(*samples: dict, keyword: str = "how to clean gutters", country: str = "AU") -> list[str]:
    return [f["text"] for f in answers.facts(list(samples), keyword, country)]


def test_a_place_only_chatgpt_brought_up_is_not_a_fact():
    guess = "In Melbourne, book a professional before the spring storms arrive."
    samples = [_from("chat_gpt", n, f"{guess} Wear thick gloves on the ladder.") for n in (1, 2, 3)]
    assert _facts_for(*samples) == ["Wear thick gloves on the ladder."]
    # It backs no other claim either: advice for one city is not advice for everyone.
    general = _from("ai_mode", 1, "Book a professional before the spring storms arrive.")
    assert _facts_for(samples[0], general) == []
    # Under a heading that names the place, too.
    under = [
        _from("chat_gpt", n, "## Gutters in Perth\n\n- Wear thick gloves on the ladder.") for n in (1, 2)
    ]
    assert _facts_for(*under) == []


def test_a_place_in_an_answers_title_does_not_cover_its_sections():
    text = (
        "## Gutter guards in Sydney\n\nMost homes pay for a single storey of mesh.\n\n"
        "### Fitting them\n\n- Mesh guards stop leaves but let the rain through.\n\n"
        "### NSW rebates\n\n**Who can apply**\n\n- Pensioners get half of the price back."
    )
    samples = [_from("chat_gpt", n, text) for n in (1, 2)]
    # Kept from its own section. Left out: right under the title, and under a section on a state.
    assert _facts_for(*samples) == ["Mesh guards stop leaves but let the rain through."]


def test_a_place_the_keyword_or_another_engine_names_is_kept():
    claim = "In Melbourne, book a professional before the spring storms arrive."
    chat = [_from("chat_gpt", n, claim) for n in (1, 2)]
    # The keyword's own city, its state, and a city of its state.
    for keyword in ("gutter cleaning melbourne", "gutter cleaning victoria", "gutter cleaning Geelong"):
        assert _facts_for(*chat, keyword=keyword) == [claim]
    assert _facts_for(*chat, keyword="gutter cleaning brisbane") == []
    # Another engine says it of the same place, not only names the place.
    assert _facts_for(*chat, _from("ai_mode", 1, claim)) == [claim]
    assert _facts_for(*chat, _from("ai_mode", 1, "Melbourne has four seasons in one day.")) == []
    # Google's answers do not guess, so what they agree on stays.
    assert _facts_for(_from("ai_overview", 1, claim), _from("ai_mode", 1, claim)) == [claim]
    # Gemini's website can make the same guess as ChatGPT's.
    assert _facts_for(*chat, _from("gemini", 1, claim)) == []
    # A place outside the brief's country is not a guess at where the reader is.
    assert _facts_for(*chat, country="US") == [claim]


def test_a_claim_that_compares_places_is_not_a_guess():
    def twice(claim, **kw):
        return _facts_for(*(_from("gemini", n, claim) for n in (1, 2)), **kw)

    survey = "Victoria, NSW and the ACT run their own rebates on top of it."
    assert twice(survey) == [survey]
    assert twice("Victoria and NSW run their own rebates on top of it.") == []
    # The keyword's own city beside another.
    both = "In Sydney and Melbourne, most homes need it done twice."
    assert twice(both, keyword="gutter cleaning sydney") == [both] and twice(both) == []


def test_only_the_guessed_place_is_left_out_of_an_answer():
    line = "- Wear thick gloves on the ladder."
    text = f"## Costs in Sydney\n\n{line}\n\n## Anywhere\n\n{line}"
    assert _facts_for(*(_from("chat_gpt", n, text) for n in (1, 2))) == [line[2:]]
    # A lone heading is a section, not the answer's title.
    lone = "## Costs in Sydney\n\n**Two storeys**\n\n- Wear thick gloves on the ladder."
    assert _facts_for(*(_from("chat_gpt", n, lone) for n in (1, 2))) == []


@pytest.mark.parametrize(
    ("keyword", "country", "place"),
    [
        ("gutter cleaning sa", "AU", "Adelaide"),
        ("gutter cleaning nt", "AU", "Darwin"),
        ("gutter cleaning tx", "US", "Texas"),
        ("gutter cleaning st louis", "US", "St. Louis"),
        ("gutter cleaning saint louis", "US", "St Louis"),
        ("gutter cleaning dc", "US", "Washington, D.C."),
        ("gutter cleaning hawkes bay", "NZ", "Hawke\u2019s Bay"),
    ],
)
def test_a_keyword_can_name_its_place_in_short(keyword, country, place):
    claim = f"In {place}, book a professional before the spring storms arrive."
    samples = [_from("chat_gpt", n, claim) for n in (1, 2)]
    assert len(_facts_for(*samples, keyword=keyword, country=country)) == 1
    assert _facts_for(*samples, country=country) == []


@pytest.mark.parametrize(
    ("text", "country", "found"),
    [
        ("Victoria offers homes a rebate.", "AU", True),
        ("Victoria's scheme gives more.", "AU", True),
        ("WA homes get less.", "AU", True),
        ("SA homes get less.", "AU", True),
        ("Act quickly.", "AU", False),
        ("Washington offers a rebate.", "US", True),
        ("Wellington offers a rebate.", "NZ", True),
        ("Sydney-based firms charge more.", "AU", True),
        ("Queenslanders pay less.", "AU", True),
        ("Mix Portland cement with sand.", "US", False),
        ("Clean them twice a year in Sydney.", "AU", True),
        ("Victorian households may get a rebate.", "AU", True),
        ("NSW rules differ.", "AU", True),
        ("Clean them twice a year in Australia.", "AU", False),
        ("Fold a Victoria sponge gently.", "AU", False),
        ("Rebates are offered in Victoria.", "AU", True),
        ("Reading the label helps.", "GB", False),
        ("Homes in Reading have hard water.", "GB", True),
        ("Clean the bath, then the sink.", "GB", False),
        ("Costs are higher in West Virginia.", "US", True),
        ("Costs are higher in Singapore.", "SG", False),
        ("Nothing is known of this country in Sydney.", "FR", False),
    ],
)
def test_places_are_found_by_name(text, country, found):
    assert bool(areas.named(text, country)) is found


def test_places_cover_every_country_a_brief_can_be_for():
    data = json.loads((Path(areas.__file__).parent / "data" / "areas.json").read_text("utf-8"))
    assert data["areas"].keys() == serp.LOCATIONS.keys()
    names = {name for listed in data["areas"].values() for area in listed for name in area}
    assert set(data["words"]) <= names
    for country, short in data["typed"].items():
        assert set(short.values()) <= {n for area in data["areas"][country] for n in area}
    for country, always in data["always"].items():
        assert set(always) <= {n for area in data["areas"][country] for n in area} & set(data["words"])


def test_a_website_too_slow_to_answer_is_named_and_the_rest_is_kept(keys, monkeypatch):
    limits = set()
    fake = FakeDataForSEO()

    def post(url, json=None, auth=None, timeout=None):
        limits.add(timeout)
        if "chat_gpt" in url:
            raise httpx.ReadTimeout("too slow")
        return fake(url, json=json, auth=auth, timeout=timeout)

    monkeypatch.setattr(httpx, "post", post)
    asked = answers.ask(KEYWORD, "AU")
    # Past DataForSEO's own 120 seconds, so its reply that it gave up arrives.
    assert limits == {150}
    assert [f["id"] for f in asked.failed] == [f"chat_gpt-{n}" for n in EACH]
    assert {s["source"] for s in asked.samples} == {"gemini", "ai_mode"}


def test_answers_saved_from_the_old_requests_are_not_used(keys, monkeypatch):
    for engine, model in (("chat_gpt", "gpt-6-luna"), ("gemini", "gemini-3.5-flash-lite")):
        old = {"user_prompt": KEYWORD, "model_name": model, "web_search": True}
        for n in EACH:
            cache.put("ai-answer", answers._key(engine, n, old), {"cost": 0.02, "result": []})
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    asked = answers.ask(KEYWORD, "AU")
    assert sum("llm_scraper" in url for url, _ in fake.calls) == 2 * answers.SAMPLES
    assert asked.failed == [] and asked.cost == pytest.approx(ASKED * 0.004)


def test_a_gemini_answer_is_read_without_its_sources_pictures_or_maths_marks():
    sample = answers.sample_from_task("gemini-1", _fixture("gemini_website.json")["tasks"][0])
    assert sample is not None
    assert sample["label"] == "Gemini" and sample["model"] == "3.5 Flash-Lite"
    assert sample["webSearch"] is True and [c["title"] for c in sample["citations"]] == ["Oven notes"]
    assert answers.claims(sample["text"]) == [
        "A sourdough starter takes about a week to become active.",
        "Because wild yeast is slow, it cannot be hurried.",
        "Feeding: Give the starter flour and water once a day.",
        "Keep the jar on a shelf of at least 25 cm².",
    ]


LINK = "(https://a.example/x#:~:text=The%20shed's%20size,is%20small.)"


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        # A site named by the sentence stays, wherever it stands.
        (
            f"**[Rooms.example]{LINK}** has the widest choice.",
            "**[Rooms.example]{L}** has the widest choice.",
        ),
        (f"Try [Rooms.example]{LINK}, [Beds.example]{LINK} and Inns.", None),
        (f"Compare plans at **[a.example]{LINK}** before you buy.", None),
        (f"See your state's portal: [a.example]{LINK} for the rebate.", None),
        (f"- **[Rooms.example]{LINK}:** the widest choice.", None),
        (f"Rooms are cheap. [Rooms.example]{LINK} has the most.", None),
        (f"Compare the plans at [a.example]{LINK}.", None),
        # A source goes, wherever the website put it.
        (f"Paint dries within a day [a.example]{LINK}", "Paint dries within a day"),
        (f"Paint dries.[a.example]{LINK}[b.example]{LINK} Sand it.", "Paint dries. Sand it."),
        (f"Paint dries.[a.example]{LINK}Sand it.", "Paint dries. Sand it."),
        (f"**August to September[a.example]{LINK}**", "**August to September**"),
        (f"**Low: 0 to 459**[a.example]{LINK}", "**Low: 0 to 459**"),
        (f"It has these parts:[a.example]{LINK}", "It has these parts:"),
        (f"Doors, and[a.example]{LINK} trims", "Doors, and trims"),
        # A measure in LaTeX, and prices that only look like one.
        ("Up to $25\\text{ m}^2$ or $3 \\times 4$ m.", "Up to 25 m² or 3 × 4 m."),
        (f"$20 to $50+ per [a.example]{LINK}$m^2$ of floor", "$20 to $50+ per m² of floor"),
        ("Pay \\$100 to \\$200, or $5 to $9.", "Pay \\$100 to \\$200, or $5 to $9."),
    ],
)
def test_a_source_goes_and_a_site_the_sentence_names_stays(line, shown):
    assert answers._answer_only(line) == (line if shown is None else shown.replace("{L}", LINK))


def test_cited_answers_to_a_question_are_not_a_form():
    for end in (f".[a.example]{LINK}", f"[a.example]{LINK}", '."', ".)"):
        text = f"## The cost?\n\nMost homes pay $9,000 for one{end}\n\nBig ones pay $18,000 for two{end}"
        assert len(_website_claims(text)) == 2, end


def test_one_part_that_cannot_be_read_does_not_lose_the_answer():
    items = [
        None,
        "x",
        {"type": "gemini_text", "markdown": 3},
        {"type": "gemini_text", "markdown": "Dry it."},
    ]
    result = {"items": items, "sources": [None, "x", {"url": "https://a.example"}]}
    sample = answers.sample_from_task("gemini-1", {"cost": 0.004, "result": [result]})
    assert sample is not None and sample["text"] == "Dry it." and len(sample["citations"]) == 1


@pytest.mark.parametrize(
    "line", ["# " + "?" * 400_000 + "a", "# q?" + " " * 400_000 + "a", "[a.co](" * 60_000]
)
def test_a_very_long_line_does_not_slow_the_reader(line):
    started = time.monotonic()
    assert answers._answer_only(f"{line}\nSand it.") == "Sand it."
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("piece", ["?", "[a.co](", "$1^", "$", "^2", "\\frac{", "**a", "(", "[a.co](b) "])
def test_a_long_line_that_is_read_is_quick(piece):
    line = "# " + (piece * 10_000)[: answers.MAX_LINE - 3]
    started = time.monotonic()
    answers._answer_only(line)
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("mark", ["1. ", "2\\. ", "- ", "3) "])
def test_a_site_that_opens_a_list_item_keeps_its_name(mark):
    for link in (f"[Booking.com]{LINK}", f"**[Booking.com]{LINK}**"):
        text = f"{mark}{link}: compares prices for hotels in most big cities."
        assert _website_claims(text) == ["Booking.com: compares prices for hotels in most big cities."]


def test_a_site_in_a_numbered_heading_keeps_its_name():
    assert "Booking.com" in answers._answer_only(f"### 1. [Booking.com]{LINK}\n\nIt is large.")


@pytest.mark.parametrize("before", ["Popular sites to compare rooms include", "Compare the room rates using"])
def test_a_site_that_ends_its_sentence_stays(before):
    assert _website_claims(f"{before} [Booking.com]{LINK}.") == [f"{before} Booking.com."]


def test_a_source_after_an_amount_goes_before_a_comma():
    text = f"Rooms cost $200 [Booking.com]{LINK}, but beds cost less."
    assert _website_claims(text) == ["Rooms cost $200, but beds cost less."]


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        ("Expect to pay $50/m^2–$80/m^2 for new tiles.", "Expect to pay $50/m²–$80/m² for new tiles."),
        (r"Tiles cost $\$50\text{ per m}^2$ to lay.", "Tiles cost $50 per m² to lay."),
        (r"Then add $\frac{1}{2}$ cup of sugar.", "Then add 1/2 cup of sugar."),
        (r"Then add $1\frac{1}{2}$ cups of sugar.", "Then add 1 1/2 cups of sugar."),
        (r"Roast it at $180^\circ$C for an hour.", "Roast it at 180°C for an hour."),
        ("Leave a gap of $5$cm at each end.", "Leave a gap of 5cm at each end."),
        ("Tiles cost $50/m^2 (in AU$) to lay.", "Tiles cost $50/m² (in AU$) to lay."),
        ("It takes $5 + 5$ minutes in all.", "It takes 5 + 5 minutes in all."),
        ("The bucket holds $5$ litres of water.", "The bucket holds 5 litres of water."),
        (r"The tank holds $$1{,}000\text{ L}$$ of water.", "The tank holds 1,000 L of water."),
        ("Pay $50 for one, or about $90 for two.", "Pay $50 for one, or about $90 for two."),
    ],
)
def test_measures_written_as_latex_are_read_as_shown(written, shown):
    assert _website_claims(written) == [shown]


def test_a_formula_that_cannot_be_read_is_not_a_claim():
    assert _website_claims(r"The flow rate is $\sqrt{\frac{a}{b}}$ litres a minute.") == []


def test_a_form_of_tick_boxes_is_left_out_with_the_parts_after_it():
    text = (
        "Rinse the panels twice a year.\n\nHow many panels do you have?\n\n**Number of panels**\n\n"
        "- [ ] 10\n- [x] 20\n- [ ] 30\n\n---\n\n**Panel condition**\n\nHeavy bird droppings or grime"
        "\n\nNot sure\n\n**Work out my cost**"
    )
    assert _website_claims(text) == ["Rinse the panels twice a year."]


def test_a_checklist_of_tick_boxes_is_not_a_form():
    text = "**Before you start**\n\n- [ ] Turn off the inverter first\n- [ ] Put on some rubber gloves"
    assert len(_website_claims(text)) == 2


def test_a_form_with_an_offer_after_it_is_left_out():
    text = (
        "Rinse them twice a year.\n\n**How big is your home?**\n\nTwo or three small bedrooms\n\n"
        "Four or more large bedrooms\n\n"
        "Tell me your answers and I will tailor the plan."
    )
    assert _website_claims(text) == ["Rinse them twice a year."]


def test_a_line_of_sources_with_a_count_is_left_out():
    assert _website_claims(f"Rinse them twice a year.\n\nSources: [One page]{LINK}, [Two]{LINK} +3") == [
        "Rinse them twice a year."
    ]


@pytest.mark.parametrize("result", [None, [], [{"items": None}]])
def test_a_reply_with_no_list_of_items_is_asked_again_after_a_day(keys, monkeypatch, result):
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        task = {"status_code": 20000, "cost": 0.004, "result": result}
        body = {"status_code": 20000, "cost": 0.004, "tasks": [task]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    job = answers._Job("gemini-1", "ai-answer", "k", "gemini", {}, "x", lambda: None)
    assert [answers._one(job).error for _ in range(2)] == [answers.NO_ANSWER] * 2
    assert len(calls) == 1
    later = time.time() + answers.FAILURE_KEPT_FOR + 1
    monkeypatch.setattr(answers.time, "time", lambda: later)
    answers._one(job)
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("top", "inside", "calls_made"),
    [(0, 0, 2), (None, 0.004, 1), (None, 0, 1), (0, 0.004, 1), (0.004, 0.004, 1)],
)
def test_only_a_failure_that_says_it_was_free_is_tried_again(keys, monkeypatch, top, inside, calls_made):
    monkeypatch.setattr(answers, "RETRY_AFTER", 0)
    calls = []

    def post(url, json=None, auth=None, timeout=None):
        calls.append(url)
        body = {"status_code": 20000, "cost": top, "tasks": [{"status_code": 50000, "cost": inside}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    job = answers._Job("gemini-1", "ai-answer", "k", "gemini", {}, "x", lambda: None)
    assert answers._one(job).cost == pytest.approx(inside)
    assert len(calls) == calls_made


def test_la_is_a_place_in_capitals_or_in_a_keyword():
    from engine import areas

    california = areas.named("In Los Angeles", "US")
    assert areas.named("In LA, most homes pay more.", "US") == california
    assert areas.named("gutter cleaning la", "US", typed=True) == california
    assert not areas.named("Try a La Niña forecast.", "US")


def test_a_thing_named_after_a_place_is_not_the_keywords_place():
    from engine import areas

    assert not areas.named("victoria sponge recipe", "AU", typed=True)
    assert not areas.named("la nina effects", "US", typed=True)


def test_prices_after_a_form_are_not_part_of_it():
    text = (
        "**How big is it?**\n\nSmall\n\nLarge\n\n**Typical costs**\n\nA small roof costs about $400\n\n"
        "A large roof costs about $900"
    )
    assert len(_website_claims(text)) == 2


@pytest.mark.parametrize("offer", ["I can help you work out", "I’ll put together", "I can then suggest"])
def test_an_offer_to_the_reader_is_not_a_claim(offer):
    assert _website_claims(f"Rinse them twice a year.\n\n{offer} a cleaning plan for your home.") == [
        "Rinse them twice a year."
    ]


# Close amounts, tables and amount headings (decision 0073).
@pytest.mark.parametrize(
    ("a", "b", "shown"),
    [
        ("Roast the potatoes for 40 to 50 minutes.", "Roast the potatoes for 45 to 50 minutes.", 0),
        ("Repairing a timber fence costs $300 to $900.", "Repairing a timber fence costs $350 to $900.", 0),
        # One number fits a range, and a range does not say one number, so the range is shown.
        ("Let the solution sit for 1 hour.", "Let the solution sit for 30–60 minutes.", 1),
        ("Set aside $550 for emergencies.", "Set aside $500–$700 for emergencies.", 1),
        ("Bake the loaf at 177°C until golden.", "Bake the loaf at 350°F until golden.", None),
        ("Rest the loaf on a rack for 5 minutes.", "Rest the loaf on a rack for at least 5 minutes.", 1),
    ],
)
def test_close_amounts_are_one_fact(a, b, shown):
    found = _facts("home care", a, b)
    assert len(found) == 1
    assert found[0] in ((a, b) if shown is None else ((a, b)[shown],))


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Cooked rice is safe for 2 hours outside.", "Cooked rice is safe for 6 hours outside."),
        # Ranges that only touch, and one number in a very wide range.
        ("Boil the pasta for 4 to 5 minutes.", "Boil the pasta for 5 to 6 minutes."),
        ("Let the solution sit for 4 hours.", "Let the solution sit for 1 to 6 hours."),
        # Ranges whose ends are far apart.
        ("Painting a house costs $4,000 to $25,000.", "Painting a house costs $12,000 to $25,000."),
        # Two things that share only the unit.
        ("Runny yolk, soft white: 6 minutes.", "Jammy yolk: 6 to 7 minutes."),
        # A place on a scale, with no unit.
        ("A good score is 661 to 734 points here.", "A good score is 625 to 699 points there today."),
        ("The course lasts 2 or 4 weeks.", "The course lasts 2 or 3 weeks."),
        ("Keep the humidity over 40% indoors.", "Keep the humidity over 45% indoors."),
        # Two cases, each with its own amount.
        (
            "Painting inside a house costs $8,000 to $20,000.",
            "Painting outside a house costs $8,000 to $25,000.",
        ),
        (
            "Full exterior repaint: $8,000 to $25,000.",
            "Full interior and exterior repaint: $15,000 to $25,000.",
        ),
        (
            "Roast small potatoes in the oven for 30 to 40 minutes.",
            "Roast large potatoes in the oven for 35 to 45 minutes.",
        ),
        ("A single-storey house costs $5,000 to $10,000.", "A double-storey house costs $6,000 to $10,000."),
    ],
)
def test_amounts_that_are_not_close_do_not_back_each_other(a, b):
    assert _facts("home care", a, b) == []


def test_one_answers_two_close_amounts_do_not_become_one_fact():
    both = "Bake the thin loaf for 30 to 40 minutes. Bake the thick loaf for 35 to 40 minutes."
    assert len(_facts("home care", both, both)) == 2


def test_a_fact_never_shows_a_range_no_answer_gave():
    texts = [f"Roast the potatoes for {r} minutes." for r in ("40 to 50", "45 to 55", "42 to 52")]
    assert set(_facts("dinner", *texts)) <= set(texts)


TABLE = "| Size | Time |\n|---|---|\n| Small potatoes | 35 minutes |\n| Large potatoes | 60 minutes |"


def test_a_tables_amounts_are_read():
    assert answers.claims(TABLE) == ["Small potatoes: 35 minutes.", "Large potatoes: 60 minutes."]
    assert set(_facts("roast dinner", TABLE, TABLE)) == set(answers.claims(TABLE))
    assert _facts("roast dinner", TABLE, "- **Small potatoes:** 35 minutes") == [
        "Small potatoes: 35 minutes."
    ]


def test_a_wide_tables_amounts_name_their_column():
    text = (
        "| Job | Labour | Paint | Notes |\n|:--|--:|---|---|\n"
        "| **One room** | \\$300–\\$600 | $80 | Two coats is best |"
    )
    assert answers.claims(text) == ["One room, labour: $300–$600.", "One room, paint: $80."]


def test_a_table_with_the_amount_first_is_turned_round():
    text = "| Time | Result |\n|---|---|\n| 4–5 minutes | Runny yolk |"
    assert answers.claims(text) == ["Runny yolk: 4–5 minutes."]


@pytest.mark.parametrize(
    "text",
    [
        "Here is an example:\n\n| Item | Amount |\n|---|---|\n| Rental income | $30,000 |",
        "## Worked example\n\n| Item | Amount |\n|---|---|\n| Rental income | $30,000 |",
        "| Type | Approval |\n|---|---|\n| Small deck | Not needed in most areas |",
        "| Rental income | $30,000 |",  # no header, so not a table
        "| A | B | C |\n|---|---|---|\n| One room | $300 |",  # a broken row
    ],
)
def test_table_rows_that_are_not_claims(text):
    assert answers.claims(text) == []


@pytest.mark.parametrize(
    ("heading", "claim"),
    [
        ("**35 minutes – Small potatoes**", "Small potatoes: 35 minutes."),
        ("### Small potatoes – 35 to 40 minutes", "Small potatoes: 35 to 40 minutes."),
        ("**2\\. Interior walls: $400–$900**", "Interior walls: $400–$900."),
    ],
)
def test_an_amount_in_a_heading_is_read(heading, claim):
    assert answers.claims(f"{heading}\n\nCrisp edges and a soft middle.")[0] == claim
    assert _facts("roast dinner", *[f"{heading}\n\nCrisp edges and a soft middle."] * 2) == [claim]


@pytest.mark.parametrize(
    "heading",
    [
        "### 1. Equifax (Scale: 0 to 1,200)",
        "**2 – Remove leaves**",
        "**Step 1: 5 minutes**",
        "## Best for 2 people",
    ],
)
def test_other_headings_with_numbers_are_not_claims(heading):
    assert answers.claims(heading) == []


def test_a_fact_said_again_with_a_close_amount_is_shown_once():
    a, b = "Hard-boiled (firm yolk): 10 to 12 minutes.", "Fully hard-boiled: 10 to 12 minutes."
    assert len(_facts("cook an egg", a, a, a, b, b)) == 1


# From review of decision 0073.
@pytest.mark.parametrize("number", ["$60 per hour", "$40 per hour", "$50 per hour"])
def test_a_range_never_backs_one_number(number):
    texts = [
        f"A painter usually charges {a}." for a in (number, "$40 to $60 per hour", "$38 to $60 per hour")
    ]
    found = _facts("home care", *texts)
    assert found and f"A painter usually charges {number}." not in found


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (
            "Tiling usually costs $50 to $80 per square metre in most homes.",
            "Tiling usually costs $50 to $80 per room in most homes.",
        ),
        (
            "Sealer costs $50 to $80 per litre in most shops.",
            "Sealer costs $55 to $80 per tin in most shops.",
        ),
        (
            "One litre of paint covers 10 to 12 square metres of wall.",
            "One litre of paint covers 10 to 14 square feet of wall.",
        ),
        (
            "Staining a timber deck costs $10,000 to $15,000.",
            "Staining a timber fence costs $11,000 to $15,000.",
        ),
        ("Add 5 to 8 litres of water to the pool.", "Add 6 to 8 litres of water to the spa."),
        ("Timber deck: $10,000 to $15,000.", "Timber fence: $11,000 to $15,000."),
        ("Kitchen cabinets: $400 to $900.", "Kitchen: $450 to $900."),
        ("A new roof costs US$300 to $900.", "A new roof costs AU$350 to $900."),
        ("A new roof costs $5k to $8k.", "A new roof costs $5m to $8m."),
        ("Stir the pot 3 to 4 times.", "Stir the pot for 3 to 4 minutes."),
    ],
)
def test_close_amounts_of_different_things_do_not_match(a, b):
    assert _facts("home care", a, b) == []


def test_thousands_written_short_are_the_same_amount():
    a, b = "A new roof costs $4k to $6k.", "A new roof costs $4,500 to $6,000."
    assert _facts("home care", a, b) in ([a], [b])


def test_a_close_claim_about_something_else_does_not_cost_a_fact():
    floor = "Paint the floor for 45 to 55 minutes with a soft brush."
    others = (
        "Paint the floor for 30 to 40 minutes with a soft brush.",
        "Paint the ceiling for 35 to 40 minutes with a soft brush.",
    )
    assert _facts("home care", others[0], "", floor, f"{floor} {others[1]}") == [floor]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Small potatoes (boiled): 20 minutes.", "Small potatoes (steamed): 20 minutes."),
        ("Interior walls and ceilings: $450 to $900.", "Interior walls: $400 to $900."),
    ],
)
def test_two_things_one_answer_gives_are_two_facts(a, b):
    both = f"- {a}\n- {b}"
    assert set(_facts("home care", both, both)) == {a, b}


def test_an_instruction_under_an_amount_heading_is_still_a_fact():
    text = "**Small potatoes: 35 minutes**\n\nShake the tray halfway through.\n\nCover the tray with foil."
    assert len(_facts("roast dinner", text, text)) == 3


@pytest.mark.parametrize(
    ("name", "amount"),
    [
        ("3 bedroom house", "$8,000 to $12,000"),
        ("1 kg chicken", "50 minutes"),
        ("Ceilings", "$400–$900"),
        ("Freezer", "-18°C"),
        ("Roof", "AU$500"),
        ("Small tin", "½ hour"),
        ("Large tin", "1½ hours"),
        ("Rest time", "one hour"),
        ("Few trees", "Twice a year"),
    ],
)
def test_a_tables_common_amounts_are_read(name, amount):
    assert answers.claims(f"| Item | Amount |\n|---|---|\n| {name} | {amount} |") == [f"{name}: {amount}."]


@pytest.mark.parametrize("rule", ["|-|-|", "|:-:|:-:|", "---|---"])
def test_a_tables_rule_can_be_short(rule):
    assert answers.claims(f"Size | Time\n{rule}\nSmall potatoes | 35 minutes") == [
        "Small potatoes: 35 minutes."
    ]


PRICES = "| Job | Price |\n|---|---|\n| One room | $300–$600 |"


@pytest.mark.parametrize(
    ("before", "read"),
    [
        ("Prices vary with access, for example steep blocks cost more.", True),
        ("Example:\n\n| Item | Price |\n|---|---|\n| One loan | $900 |\n\nReal prices:", True),
        (
            "## Example budget\n\nThis is a budget for a small house near the coast in summer.\n\n## Prices",
            True,
        ),
        ("## Example budget\n\nThis is a budget for a small house near the coast in summer.", False),
        ("Suppose you paint one room.", False),
    ],
)
def test_only_a_table_introduced_as_an_example_is_left_out(before, read):
    assert ("One room: $300–$600." in answers.claims(f"{before}\n\n{PRICES}")) is read


def test_a_table_with_an_example_column_is_left_out():
    assert answers.claims(PRICES.replace("Price", "Example price")) == []


@pytest.mark.parametrize(
    "text",
    [
        "## 2024 update: what changed",
        "## Best overall: 3M tape",
        "**Tax time: 1 July**",
        "**Top tips: 5 ways to save**",
        "**Rest the meat: Once cooked**",
        *(
            f"| Item | Detail |\n|---|---|\n| {row} |"
            for row in (
                "Public holiday | 1st July",
                "Year built | 1990s",
                "Phone network | 5G network",
                "Frame size | 2x4 timber",
            )
        ),
    ],
)
def test_a_number_without_a_unit_is_not_an_amount(text):
    assert answers.claims(text) == []


def test_many_close_amounts_are_compared_quickly():
    text = "\n".join(
        f"- Timber job {chr(97 + i % 26)}{chr(97 + i // 26)} usually costs ${900 + i} to ${1400 + i} here."
        for i in range(60)
    )
    started = time.perf_counter()
    _facts("home care", *[text] * 6)
    assert time.perf_counter() - started < 10


# From the second review of decision 0073.
@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Small potatoes (boiled): 20 minutes.", "Small potatoes (steamed): 20 minutes."),
        ("Bathroom tiling (labour): $1,000 to $1,500.", "Bathroom tiling (materials): $1,100 to $1,500."),
        ("Bathroom tiling: $1,000 to $1,500 (labour).", "Bathroom tiling: $1,100 to $1,500 (materials)."),
        ("House painting (professional): $1,000 to $1,500.", "House painting (DIY): $1,100 to $1,500."),
        ("Passport renewal (Australia): $300 to $400.", "Passport renewal (New Zealand): $300 to $390."),
        ("House painting (average): $1,000 to $1,500.", "House painting (full): $1,100 to $1,500."),
        (
            "Professional cleaning costs $200 to $300 for a house.",
            "DIY cleaning costs $200 to $250 for a house.",
        ),
        (
            "Australian students pay $20,000 to $30,000 a year in fees.",
            "Overseas students pay $22,000 to $30,000 a year in fees.",
        ),
        ("Professional carpet cleaning: $200 to $300.", "Carpet cleaning: $200 to $250."),
    ],
)
def test_words_for_different_things_keep_close_amounts_apart(a, b):
    found = answers.facts(
        [
            {"id": f"a-{i}", "source": "chat_gpt", "text": text, "citations": []}
            for i, text in enumerate([a, a, b, b])
        ],
        "home care",
        "AU",
    )
    assert {f["text"]: len(f["sources"]) for f in found}.keys() == {a, b}


@pytest.mark.parametrize(
    "line",
    [
        "Season the skin with salt.",
        "Coat the potatoes in oil.",
        "Do not cover the tray.",
        "Don't overcrowd the tray.",
        "Always preheat the oven first.",
        "Gently shake the tray halfway through.",
        "Then drain the potatoes well.",
        "Smaller potatoes cook much faster.",
        "Season well with salt.",
        "Coat potatoes in oil.",
        "Cool completely before slicing.",
        "Flip once halfway through cooking.",
        "Baste often with pan juices.",
        "Steam until just tender.",
        "Prime bare plaster before painting.",
    ],
)
def test_short_instructions_under_an_amount_heading_stand(line):
    text = f"**Small potatoes: 35 minutes**\n\n{line}"
    assert line in _facts("roast dinner", text, text)


@pytest.mark.parametrize("line", ["Slightly runny, creamy yolk.", "Firm whites, fully set."])
def test_short_descriptions_under_an_amount_heading_do_not(line):
    text = f"**Small eggs: 6 minutes**\n\n{line}"
    assert _facts("roast dinner", text, text) == ["Small eggs: 6 minutes."]


@pytest.mark.parametrize("column", ["Example brands", "Examples", "Brands"])
def test_a_column_of_examples_does_not_hide_the_prices(column):
    table = (
        f"| Paint type | Cost per litre | {column} |\n|---|---|---|\n| Low sheen paint | $20 to $40 | Dulux |"
    )
    assert answers.claims(table) == ["Low sheen paint, cost per litre: $20 to $40."]


@pytest.mark.parametrize(
    "title",
    [
        "# Painting costs: prices and examples",
        "## Typical costs, with examples",
        "## Say goodbye to old paint",
    ],
)
def test_a_title_that_mentions_examples_does_not_hide_the_prices(title):
    assert "One room: $300–$600." in answers.claims(f"{title}\n\n{PRICES}")


@pytest.mark.parametrize(
    "amount",
    [
        "AUD 500",
        "$500 (prices can vary)",
        "$1,200, may be higher",
        "A$500",
        "A$500 to A$600",
        "AU$500 to AU$600",
        "½ hour",
        "2–3 coats needed",
        "40 minutes, turn halfway",
        "250 calories",
    ],
)
def test_more_table_amounts_become_facts(amount):
    table = f"| Item | Amount |\n|---|---|\n| Small tin | {amount} |"
    assert _facts("home care", table, table) == [f"Small tin: {amount}."]


@pytest.mark.parametrize(
    "table",
    [
        "- | Item | Time |\n  |---|---|\n  | Small tin | 5 minutes |",
        "| Item | Time |\n|---|---|\n| Small tin | 5 minutes ||",
        "| Item | Time |\n|---|---|\n| [Small tin](https://example.com/a|b) | 5 minutes |",
    ],
)
def test_untidy_tables_are_read(table):
    assert answers.claims(table) == ["Small tin: 5 minutes."]


@pytest.mark.parametrize(
    "heading",
    [
        "## 1. Example budget",
        "## Cost breakdown example",
        "## Real-world example",
        "### Monthly budget example (family of four)",
        "**Cost breakdown example**",
        "The table below is an example.",
    ],
)
def test_headings_that_name_an_example_leave_out_its_table(heading):
    assert answers.claims(f"{heading}\n\n| Item | Amount |\n|---|---|\n| Loan amount | $10,000 |") in (
        [],
        [heading],
    )


@pytest.mark.parametrize("title", ["Two weeks in Japan: itinerary", "Two Weeks in Japan: Itinerary"])
def test_a_title_with_a_length_of_time_is_not_an_amount(title):
    assert answers.claims(f"## {title}") == []


def test_a_length_of_time_in_a_place_is_an_amount():
    assert answers.claims("## Cooked rice: 3 days in the Fridge") == ["Cooked rice: 3 days in the Fridge."]


@pytest.mark.parametrize(
    ("a", "b", "shown"),
    [
        ("Keep the fridge at 4°C all year.", "Keep the fridge at 3 to 5°C all year.", 1),
        ("Keep the fridge at 0 to 4°C all year.", "Keep the fridge at 1 to 4°C all year.", None),
        ("Keep the freezer at -20°C all year.", "Keep the freezer at -25 to -15°C all year.", 1),
        ("Painters usually charge $40 to $60/hr.", "Painters usually charge $45 to $60 per hour.", None),
        ("Painters usually charge $40 to $60 an hour.", "Painters usually charge $45 to $60 per hour.", None),
    ],
)
def test_more_close_amounts_match(a, b, shown):
    found = _facts("home care", a, b)
    assert found == [(a, b)[shown]] if shown is not None else found in ([a], [b])


def test_degrees_written_out_match_the_sign():
    a, b = "Bake the loaf at 180 degrees C until golden.", "Bake the loaf at 175 to 185°C until golden."
    assert _facts("home care", a, b) == [b]


def test_degrees_written_out_keep_their_scale():
    a = "Bake the loaf at 180 degrees Celsius until golden."
    b = "Bake the loaf at 170 to 190 degrees Fahrenheit until golden."
    assert _facts("home care", a, b) == []


def test_a_briefs_requests_seldom_wait_for_each_other():
    # Two requests on one paying lock run one after the other, and each can take a minute.
    waiting = 0
    for i in range(300):
        keys = [
            answers._key(e.id, n, answers._website_body(f"keyword {i}", 2036, "en"))
            for e in answers.ENGINES
            for n in range(1, answers.SAMPLES + 1)
        ]
        waiting += len({answers._lock_path(k) for k in keys}) < len(keys)
    assert waiting <= 15


def _product_facts(*texts, keyword="best garden camera"):
    samples = [_sample(f"{'xyz'[i]}-1", text) for i, text in enumerate(texts)]
    return [f["text"] for f in answers.facts(samples, keyword)]


def test_a_remark_names_the_product_in_the_heading_above_it():
    one = "## Cameras\n\n**1. Acme Two**\n\n- Excellent for driveways and backyards.\n- 360° pan and tilt."
    two = "**Acme Two**\n\n- Great for backyards and driveways.\n- 360° pan and tilt."
    assert _product_facts(one, two) == [
        "Acme Two: great for backyards and driveways.",
        "Acme Two: 360° pan and tilt.",
    ]


def test_a_fact_keeps_the_product_it_is_about():
    text = (
        "**1. Acme Two**\n\n- Excellent for driveways and backyards.\n- 8GB local storage.\n\n"
        "Clean the lens twice a year with a soft cloth."
    )
    got = answers.facts([_sample("x-1", text), _sample("y-1", text)], "best garden camera")
    assert {f["text"]: f.get("about") for f in got} == {
        "Acme Two: excellent for driveways and backyards.": "Acme Two",
        "Acme Two: 8GB local storage.": "Acme Two",
        "Clean the lens twice a year with a soft cloth.": None,
    }


def test_a_sentence_that_opens_with_its_products_name_is_about_it():
    text = (
        "**Acme Link A1**\n\n- Acme Link A1 has 360 degree pan and tilt.\n\n"
        "**Acme Link B2**\n\n- Acme Link C3 has 4G mobile connectivity."
    )
    got = answers.facts([_sample("x-1", text), _sample("y-1", text)], "best garden camera")
    assert {f["text"]: f.get("about") for f in got} == {
        "Acme Link A1 has 360 degree pan and tilt.": "Acme Link A1",
        "Acme Link C3 has 4G mobile connectivity.": None,
    }


@pytest.mark.parametrize(
    ("said", "name", "opens"),
    [
        ("Acme Link A1 has pan and tilt.", "Acme Link A1", True),
        ("Acme Link B2 has pan and tilt.", "Acme Link A1", False),
        ("The Acme Link A1 has pan and tilt.", "Acme Link A1", True),
        ("Acme has pan and tilt.", "Acme A1", False),
        ("Acme has a five year warranty.", "Acme Two", False),
        ("Acme A1 and Acme B2 have pan and tilt.", "Acme A1", False),
        ("Humidity slows the drying.", "Humidity", False),
        ("It has pan and tilt.", "Acme A1", False),
    ],
)
def test_a_sentence_opens_with_one_whole_name(said, name, opens):
    assert answers._opens_with(said, name) is opens


def test_a_labelled_line_can_open_with_its_products_name():
    text = "## Acme Link A1\n\n- Drawback: Acme Link A1 has no local storage at all."
    (got,) = answers.facts([_sample("x-1", text), _sample("y-1", text)], "best garden camera")
    assert got["about"] == "Acme Link A1"


def test_products_under_two_sections_are_not_named_for_the_section():
    def under(*sections):
        return "\n\n".join(
            f"## {section}\n\n" + "\n\n".join(f"### {name}\n\n- {said}" for name, said in things)
            for section, things in sections
        )

    oil, water = "Oil-based paint", "Water-based paint"
    text = under(
        ("Drying times", [(oil, "6 to 8 hours"), (water, "1 to 2 hours")]),
        ("Recoat times", [(oil, "24 hours"), (water, "4 hours")]),
    )
    got = answers.facts([_sample("x-1", text), _sample("y-1", text)], "how long does paint take to dry")
    assert len({f["about"] for f in got}) == len(got) == 4

    one, two = "Acme Link A1 Kit", "Acme Link B2 Kit"
    text = under(
        ("Outdoor cameras", [(one, "Excellent colour night vision."), (two, "Good colour night vision.")]),
        ("Battery cameras", [(one, "Great for a long winter."), (two, "Easy to mount on brick.")]),
    )
    got = answers.facts([_sample("x-1", text), _sample("y-1", text)], "best security system")
    assert all(("a1" in f["about"].lower()) != ("b2" in f["about"].lower()) for f in got) and got


def test_a_side_of_the_product_is_not_part_of_its_name():
    text = "\n\n".join(
        f"## {name}\n\n### Battery life\n\n- {said}"
        for name, said in (
            ("Acme Two", "Excellent through a long winter."),
            ("Acme Six", "Good for small gardens."),
        )
    )
    got = answers.facts([_sample("x-1", text), _sample("y-1", text)], "best security camera")
    assert {f["text"]: f.get("about") for f in got} == {
        "Acme Two, battery life: excellent through a long winter.": "Acme Two",
        "Acme Six, battery life: good for small gardens.": "Acme Six",
    }


def test_remarks_on_different_products_do_not_back_each_other():
    said = "- Excellent for driveways and backyards."
    assert _product_facts(f"**Acme Two**\n{said}", f"**Bolt Five**\n{said}") == []
    # A model is not its neighbour in the range.
    assert _product_facts(f"**Acme Cam S340**\n{said}", f"**Acme Cam S350**\n{said}") == []


@pytest.mark.parametrize("heading", ["", "## My top picks\n", "**Best cameras compared**\n"])
def test_a_remark_no_heading_names_a_product_for_is_not_a_fact(heading):
    text = f"{heading}- Excellent for driveways and backyards."
    assert _product_facts(text, text) == []


@pytest.mark.parametrize(
    "heading",
    [
        "### 1. Best Overall: **Acme Two** (or the newer and larger Acme Three Plus model)",
        "### **Acme Two** — Best Overall",
        "**Acme Two**\n\n# \\$519.00\n\nShop + others",
        "**Acme Two**\n\n**Premium price range**",
        "**Acme Two**\n\n**Pros:**",
    ],
)
def test_an_award_or_a_price_is_not_part_of_the_name(heading):
    text = f"{heading}\n\n- Excellent for driveways and backyards."
    assert _product_facts(text, text) == ["Acme Two: excellent for driveways and backyards."]


def test_a_labelled_remark_names_its_product_unless_it_does_already():
    text = (
        "### Acme Books\n\n* **Best for:** Sole traders who bill by the hour.\n"
        "* **Why choose it:** Acme includes unlimited users on every plan."
    )
    assert _product_facts(text, text, keyword="best accounting software") == [
        "Acme Books, best for: Sole traders who bill by the hour.",
        "Why choose it: Acme includes unlimited users on every plan.",
    ]


def test_one_drawback_in_two_wordings_is_one_fact():
    said = "It is not built for {} product inventory, and extra team members cost more."
    one = f"### Acme Books\n\n* **The drawback:** {said.format('heavy')}"
    two = f"### Acme Books\n\n* **The downside:** {said.format('complex')}"
    samples = [_sample(f"{engine}-{n}", t) for t, engine in ((one, "x"), (two, "y")) for n in (1, 2)]
    assert len(answers.facts(samples, "best accounting software")) == 1


def test_details_given_twice_with_no_product_named_are_not_facts():
    text = (
        "- Storage: MicroSD card slot, no plan.\n- Weight: 300 grams.\n- Lens: Dual, with zoom.\n"
        "- Storage: Cloud only, with a plan.\n- Weight: 450 grams."
    )
    assert _product_facts(text, text) == ["Lens: Dual, with zoom."]


@pytest.mark.parametrize(
    ("text", "wanted"),
    [
        (
            "## How much does a fence cost?\n\n- **Price:** $80 to $120 per metre installed.",
            ["Price: $80 to $120 per metre installed."],
        ),
        ("Typical price: $80 to $120 per metre.", ["Typical price: $80 to $120 per metre."]),
        (
            "## Tips\n\n- **Why use primer:** Primer helps paint stick to bare plaster.",
            ["Why use primer: Primer helps paint stick to bare plaster."],
        ),
        (
            "## Steps\n\n- **Baking soda:** Spread a paste over the oven floor.\n"
            "- **Baking soda:** Wipe out all the white residue.",
            [
                "Baking soda: Spread a paste over the oven floor.",
                "Baking soda: Wipe out all the white residue.",
            ],
        ),
        (
            "## Sleep\n\n| Age | Hours |\n|---|---|\n| Adults | 7 to 9 hours |\n| Teens | 8 to 10 hours |\n\n"
            "- **Adults:** 7 to 9 hours\n- **Teens:** 8 to 10 hours",
            ["Adults: 7 to 9 hours.", "Teens: 8 to 10 hours."],
        ),
    ],
)
def test_a_labelled_line_that_stands_alone_needs_no_product(text, wanted):
    assert _product_facts(text, text, keyword="household chores") == wanted


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("- Strong night vision and motion alerts.", "- Poor night vision and motion alerts."),
        ("- **Best for:** large farms and remote sheds.", "- **Weakness:** large farms and remote sheds."),
        ("- **Pros:** Battery life and app design.", "- **Cons:** Battery life and app design."),
    ],
)
def test_praise_never_backs_a_complaint(one, other):
    assert _product_facts(f"**Acme Two**\n{one}", f"**Acme Two**\n{other}") == []


def test_opposite_verdicts_are_not_merged():
    texts = [
        f"**Acme Spray**\n- **Verdict:** It is {x} for daily use on copper pipes." for x in ("safe", "unsafe")
    ]
    samples = [_sample(f"{e}-{n}", t) for t, e in zip(texts, "xy", strict=True) for n in (1, 2)]
    assert answers.facts(samples, "pipe cleaner") == []


@pytest.mark.parametrize(
    ("heading", "other"),
    [
        ("### 1. {} – $399", "### 1. {} – $299"),
        ("**{}**\n\n**$175 AUD**", "**{}**\n\n**$175 AUD**"),
        ("## {}\n\n### Battery life", "## {}\n\n### Battery life"),
        ("### Google Nest {}", "### Google Nest {}"),
    ],
)
def test_the_product_is_kept_through_prices_and_details(heading, other):
    said = "\n\n- Good for Google Home users with speakers."
    assert _product_facts(heading.format("Cam") + said, other.format("Bell") + said) == []
    (fact,) = [f for f in _product_facts(*[heading.format("Cam") + said] * 2) if "speakers" in f]
    assert "Cam" in fact and "$" not in fact


@pytest.mark.parametrize(
    "after",
    [
        "### $200 to $400",
        "### Premium price range",
        "**The verdict**",
        "**Why choose a solar camera**",
        "## Monday",
    ],
)
def test_a_remark_is_not_given_to_the_product_before_it(after):
    level = "**Acme Two**" if after.startswith("**") else "### Acme Two"
    text = f"{level}\n\n- 4K video.\n\n{after}\n\n- Good for renters and small gardens."
    assert _product_facts(text, text) == ["Acme Two: 4K video."]


@pytest.mark.parametrize(
    "line",
    [
        "Hot water works best on greasy drains.",
        "Flush with hot water after each clean.",
        "Clean the pan while it is still warm.",
        "Flat stones don't always mean a dry path.",
    ],
)
def test_a_line_that_stands_alone_is_not_given_its_heading(line):
    text = f"**Baking soda**\n\n- {line}"
    assert _product_facts(text, text, keyword="household chores") == [line]


def test_a_product_under_two_sections_is_still_the_product():
    text = (
        "## Top picks\n\n### Acme Two\n- Excellent for driveways and backyards.\n\n"
        "### Bolt Five\n- Ideal for sheds.\n\n## Price comparison\n\n### Acme Two\n- $399 at most shops.\n\n"
        "### Bolt Five\n- $299 at most shops."
    )
    assert "Acme Two: excellent for driveways and backyards." in _product_facts(text, text)


def test_a_complaint_matches_itself_with_or_without_a_label():
    said = "Not ideal for large farms with sheds."
    assert len(_product_facts(f"### Acme Two\n- **Cons:** {said}", f"### Acme Two\n- {said}")) == 1


def test_a_label_with_nothing_after_it_is_passed_over():
    text = "- **Pros:** …\n- Cameras need sunlight to charge."
    assert _product_facts(text, text) == ["Cameras need sunlight to charge."]


def test_a_price_band_after_prose_is_not_the_price_of_the_product_above():
    text = "### Acme Two\n\nThe Acme Two records 4K video.\n\n### $200 – $400\n\n- Good for renters."
    assert _product_facts(text, text) == ["The Acme Two records 4K video."]


def test_two_lists_that_use_the_same_labels_keep_their_sentences():
    text = (
        "- **Adults:** 7 to 9 hours a night\n- **Teens:** 8 to 10 hours a night\n\nHabits matter as well.\n\n"
        "- **Adults:** Caffeine after lunch delays sleep.\n- **Teens:** Late screens delay sleep."
    )
    assert len([f for f in _product_facts(text, text, keyword="household chores") if f[0] in "AT"]) == 4


def test_as_many_for_as_against_is_neither():
    texts = [f"### Acme Two\n- {x} for outdoor use in heavy rain." for x in ("Suitable", "Not suitable")]
    samples = [_sample(f"{e}-{n}", t) for t, e in zip(texts, "xy", strict=True) for n in (1, 2)]
    assert answers.facts(samples, "best garden camera") == []
