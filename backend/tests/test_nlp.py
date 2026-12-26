"""Google's language data in a brief (decision 0078). Every reply here is made up: Google is never called."""

import json
import logging
import re

import httpx
import pytest
from django.core.management import call_command

from briefs import jobs
from briefs.models import Brief
from engine import build as build_mod
from engine import cache, fetch, meter, nlp, providers, scorer, terms
from engine.extract import Page
from usage.models import CostRecord

from .helpers import send
from .pages import URLS, pages_from

KEY = "google-sentinel-5e2a90c7d1"
KEYWORD = "rye bread starter"
# Yeast is nearly always "wild yeast", so on our own rules it is only a piece of that phrase.
BODIES = [
    "A rye bread starter needs wild yeast. The wild yeast wakes in warm water. Wild yeast is slow. "
    "Yeast likes warmth. Keep your PC away. The crust is dark. Bakers in Sydney love it. "
    "Zorblatt sells jars.",
    "Feed the rye bread starter. Wild yeast grows. Wild yeast bubbles. Wild yeast feeds. Fresh yeast works. "
    "A PC can time it. A good crust cracks. Sydney is humid. Ask Zorblatt for help.",
    "The rye bread starter smells sour. Wild yeast is alive. Wild yeast rests. Wild yeast rises. "
    "Dried yeast is faster. Use a PC to plan. Bake until the crust sings. Sydney winters are mild. "
    "Try Zorblatt.",
    "Keep the rye bread starter in a jar. Wild yeast is free. Wild yeast is everywhere. The crust is best.",
]
SITES = ["https://zorblatt.example/p", *(f"https://site{i}.example/p" for i in range(3))]
# What the made-up Google knows: how it names each word, its type, and whether it reads it as a name.
KNOWN = {
    "wild yeast": ("OTHER", False),
    "yeast": ("OTHER", False),
    "pc": ("CONSUMER_GOOD", True),
    "crust": ("OTHER", False),
    "people": ("PERSON", False),
    "sydney": ("LOCATION", True),
    "zorblatt": ("ORGANIZATION", True),
    "jar": ("CONSUMER_GOOD", False),
    "nobody": ("PERSON", False),
}


def _entity(name, kind="OTHER", salience=0.1, mentions=None, proper=False, **metadata):
    said = mentions or [name]
    how = "PROPER" if proper else "COMMON"
    return {
        "name": name,
        "type": kind,
        "salience": salience,
        "metadata": metadata,
        "mentions": [{"text": {"content": m, "beginOffset": -1}, "type": how} for m in said],
    }


def reply_for(text: str) -> dict:
    found = []
    for name, (kind, proper) in KNOWN.items():
        said = re.findall(rf"\b{name}s?\b", text, re.IGNORECASE)
        if said:
            extra = {"wikipedia_url": "https://en.wikipedia.org/wiki/Yeast", "mid": "/m/made-up"}
            found.append(_entity(said[0], kind, 0.25, said, proper, **(extra if name == "yeast" else {})))
    found.append(_entity("2026", "NUMBER"))
    return {"entities": found, "language": "en"}


class FakeGoogle:
    """Answers httpx.post as the service would, and keeps what it was sent."""

    def __init__(self, answer=None):
        self.sent: list[dict] = []
        self.answer = answer or (lambda text, n: httpx.Response(200, json=reply_for(text)))

    def __call__(self, url, json=None, headers=None, timeout=None, **kw):
        self.sent.append({"url": url, "json": json, "headers": headers})
        got = self.answer(json["document"]["content"], len(self.sent))
        if isinstance(got, Exception):
            raise got
        got.request = httpx.Request("POST", url, headers=headers)
        return got


@pytest.fixture
def corpus(monkeypatch):
    """The ranking pages, read from memory."""
    by_url = dict(zip(URLS, pages_from(BODIES), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    monkeypatch.setattr(nlp, "RETRY_AFTER", 0)


@pytest.fixture
def google(corpus, monkeypatch):
    monkeypatch.setenv("GOOGLE_LANGUAGE_API_KEY", KEY)
    fake = FakeGoogle()
    monkeypatch.setattr(httpx, "post", fake)
    return fake


def _build(**kw) -> dict:
    return build_mod.build(KEYWORD, urls=URLS, **kw)


def _same(brief: dict) -> dict:
    return {k: v for k, v in brief.items() if k != "fetchedAt"}


def _words(*replies: list[dict]) -> list[nlp.Word]:
    return nlp.words([{"entities": r} for r in replies])


def _chosen(bodies=BODIES, sites=SITES, keyword=KEYWORD, google=True, **kw):
    read = pages_from(bodies)
    found = nlp.words([reply_for(nlp.page_text(p)) for p in read]) if google else None
    return terms.choose(read, sites, keyword, google=found, **kw), {w.name.lower(): w for w in found or []}


# --- without a key ------------------------------------------------------------


def test_without_a_key_nothing_is_asked_and_the_brief_says_nothing_of_google(google, monkeypatch):
    with_key = _build()
    assert len(google.sent) == len(URLS) and with_key["google"]["entities"]
    # The replies are in the cache now, and are still not used once the key is gone.
    monkeypatch.delenv("GOOGLE_LANGUAGE_API_KEY")
    without = _build()
    assert len(google.sent) == len(URLS)
    assert "google" not in without and not any("google" in t for t in without["terms"])
    monkeypatch.setattr(nlp, "ready", lambda language="en": False)
    assert _same(without) == _same(_build())
    assert "yeast" not in [t["term"] for t in without["terms"]]


def test_a_blank_key_and_another_language_ask_nothing(google, monkeypatch):
    assert nlp.ready("en") and not nlp.ready("fr")
    monkeypatch.setenv("GOOGLE_LANGUAGE_API_KEY", "  ")
    assert not nlp.ready("en")


# --- with a key ---------------------------------------------------------------


def test_a_rebuild_from_the_cache_gives_the_same_brief_and_asks_nothing_new(google):
    first = _build()
    assert len(google.sent) == len(URLS)
    again = _build()
    assert len(google.sent) == len(URLS)
    assert _same(first) == _same(again)


def test_only_the_pages_text_is_sent_and_the_key_only_in_a_header(google):
    _build()
    texts = {nlp.page_text(p) for p in pages_from(BODIES)}
    for sent in google.sent:
        assert sent["url"] == "https://language.googleapis.com/v1/documents:analyzeEntities"
        assert sent["headers"] == {"X-Goog-Api-Key": KEY}
        assert sent["json"]["document"]["content"] in texts
        assert KEY not in json.dumps(sent["json"])


def test_the_brief_keeps_what_google_said_and_marks_the_terms(google):
    brief = _build()
    by_id = {e["id"]: e for e in brief["google"]["entities"]}
    terms_by_name = {t["term"]: t for t in brief["terms"]}
    yeast = terms_by_name["yeast"]
    # Like any other term: its spellings, an amount, a weight and a tier.
    assert yeast["variants"] and yeast["max"] >= yeast["min"] >= 1 and yeast["weight"] > 0 and yeast["tier"]
    entity = by_id[yeast["google"]]
    assert entity["term"] == yeast["id"] and entity["type"] == "OTHER"
    assert entity["wikipedia"] == "https://en.wikipedia.org/wiki/Yeast" and entity["mid"] == "/m/made-up"
    assert [p["page"] for p in entity["pages"]] == [0, 1, 2, 3]
    assert all(p["salience"] == 0.25 and p["mentions"] >= 1 for p in entity["pages"])
    # A term that was there anyway is marked too, and a word left out says why.
    assert "wild yeast" in terms_by_name and by_id[terms_by_name["wild yeast"]["google"]]
    out = {e["name"].lower(): e["out"] for e in by_id.values() if "out" in e}
    assert out["sydney"] == "place"
    assert not any(e["type"] == "NUMBER" for e in by_id.values())
    assert all(("term" in e) != ("out" in e) for e in by_id.values())


def test_the_added_word_counts_in_the_score(google):
    brief = _build()
    yeast = next(t for t in brief["terms"] if t["term"] == "yeast")
    result = scorer.score_blocks(brief, [{"type": "p", "text": "Yeast. " * yeast["min"]}])
    assert next(t for t in result["terms"] if t["id"] == yeast["id"])["count"] == yeast["min"]


# --- which words become terms -------------------------------------------------


def test_words_are_added_or_left_out_for_the_stated_reason():
    # Six pages: a competitor's name is one on half the pages or fewer.
    more = ["A rye bread starter takes a week. Wild yeast is patient.", "Name the rye bread starter."]
    sites = [*SITES, "https://site8.example/p", "https://site9.example/p"]
    chosen, words = _chosen(BODIES + more, sites)
    added = {c.term.lower() for c in chosen if c.google}
    assert "yeast" in added
    # Two letters is too short for our own candidates, so Google is the only way in.
    assert added & {"pc", "pcs"}
    assert words["sydney"].out == "place"
    assert words["zorblatt"].out == "brand"
    assert words["people"].out == "common"
    assert words["jar"].out == "pages"


def test_our_own_terms_are_never_dropped_moved_or_reweighed():
    before, _ = _chosen(google=False)
    after, _ = _chosen()
    ours = [c for c in after if not c.google]
    assert [(c.term, c.variants, c.tfidf) for c in ours] == [(c.term, c.variants, c.tfidf) for c in before]
    # Nor at the limit, where another term would otherwise have to make room.
    few, _ = _chosen(google=False, limit=2)
    more, _ = _chosen(limit=2)
    assert {c.term for c in few} <= {c.term for c in more}
    assert any(c.google for c in more)


def _named(pages: int, **said) -> list[dict]:
    """A reply for each page, naming each word on as many of them as asked."""
    return [
        [_entity(name.replace("_", " ")) for name, times in said.items() if page < times]
        for page in range(pages)
    ]


# "Ripe levain" and "terracotta tiles" are on two pages. Google joins one over a line break and says three.
TWO_PAGES = [
    "The rye bread starter is a levain. Use ripe levain. Levain is sour. Ripe fruit helps. "
    "Terracotta tiles hold heat.",
    "Mix the rye bread starter. Ripe levain floats. Levain keeps. Ripe grain matters. Buy terracotta tiles.",
    "A rye bread starter needs levain. The fruit is ripe. Levain rises.",
    "Your rye bread starter has levain. Wait until ripe. Levain falls.",
    "One rye bread starter makes levain. It smells ripe. Levain bubbles.",
    "This rye bread starter feeds levain. Look for ripe dough. Levain is alive.",
]


def test_a_phrase_google_counts_on_more_pages_than_we_do_costs_no_term():
    sites = [f"https://site{i}.example/p" for i in range(6)]
    read = pages_from(TWO_PAGES)
    before = terms.choose(read, sites, KEYWORD)
    words = _words(*_named(6, ripe_levain=3, terracotta_tiles=3))
    after = terms.choose(read, sites, KEYWORD, google=words)
    assert {"levain", "terracotta tiles"} <= {c.term for c in before}
    assert [(c.term, c.tfidf, c.long_tail) for c in after] == [(c.term, c.tfidf, c.long_tail) for c in before]
    assert {w.out for w in words} == {"pages"}


def test_a_long_tail_term_google_also_finds_keeps_its_place_and_weight():
    # Our tagger sees a phrase on two pages; the scorer and Google see it on three.
    bodies = [*TWO_PAGES[:2], TWO_PAGES[2] + " TERRACOTTA. Terracotta tiles", *TWO_PAGES[3:]]
    read, sites = pages_from(bodies), [f"https://site{i}.example/p" for i in range(6)]
    before = terms.choose(read, sites, KEYWORD)
    after = terms.choose(read, sites, KEYWORD, google=_words(*_named(6, terracotta_tiles=3)))
    assert [(c.term, c.variants, c.long_tail) for c in after] == [
        (c.term, c.variants, c.long_tail) for c in before
    ]


def test_a_common_plural_is_common_though_its_singular_is_rare():
    words = _words(*_named(4, circumstances=3))
    read = pages_from([b + " In some circumstances wait." for b in BODIES])
    chosen = terms.choose(read, SITES, KEYWORD, google=words)
    assert "circumstances" not in {c.term for c in chosen if c.google} and words[0].out == "common"


def test_a_word_is_not_a_repeat_of_a_phrase_the_brief_leaves_out():
    # Four pages, so a phrase on two is judged, and then dropped for being on too few.
    bodies = [
        "The rye bread starter needs spyware removal. Spyware removal works.",
        "A rye bread starter and spyware removal. Spyware removal is quick.",
        "Your rye bread starter has spyware.",
        "One rye bread starter.",
    ]
    read, sites = pages_from(bodies), [f"https://site{i}.example/p" for i in range(4)]
    words = _words(*_named(4, spyware=3))
    added = {c.term: c for c in terms.choose(read, sites, KEYWORD, google=words)}
    # Its evidence is counted by the scorer, as its uses are.
    assert added["spyware"].counted_later


def test_a_word_only_ever_inside_a_longer_term_is_left_out_as_a_repeat():
    bodies = [b.replace("Yeast likes", "Heat likes").replace("Fresh yeast", "Heat") for b in BODIES]
    bodies = [b.replace("Dried yeast", "Heat") for b in bodies]
    chosen, words = _chosen(bodies)
    assert "yeast" not in {c.term for c in chosen}
    assert words["yeast"].out == "repeat"


def test_numbers_prices_dates_phones_and_addresses_are_ignored():
    page = [_entity("rye", kind) for kind in ("NUMBER", "PRICE", "DATE", "PHONE_NUMBER", "ADDRESS")]
    assert _words(page, page, page) == []
    assert _words([_entity("24/7")]) == []


def test_forms_of_one_word_are_one_word_with_its_mentions_added_up():
    got = _words([_entity("jar", mentions=["jar", "jar", "it"])], [_entity("Jar", mentions=["Jar"])])
    assert len(got) == 1
    assert got[0].name == "jar" and {p: m for p, (_, m) in got[0].pages.items()} == {0: 3, 1: 1}


def test_words_on_one_page_are_counted_but_not_listed():
    words = _words([_entity("levain"), _entity("banneton")], [_entity("levain")], [])
    kept = nlp.summary(words, [], 3)
    assert [e["name"] for e in kept["entities"]] == ["levain"] and kept["unlisted"] == 1
    # Averaged over every page read, not only those with the word.
    assert kept["entities"][0]["salience"] == pytest.approx(0.2 / 3, abs=1e-5)


# --- when Google gives nothing ------------------------------------------------

BAD_KEY = {"error": {"code": 400, "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}


def _timeout():
    return httpx.ReadTimeout(f"timed out with {KEY}")


@pytest.mark.parametrize(
    ("answer", "error", "calls"),
    [
        (lambda: httpx.Response(400, json=BAD_KEY), nlp.REFUSED, 1),
        (lambda: httpx.Response(400, json={"error": {"message": KEY}}), nlp.DECLINED, 1),
        (lambda: httpx.Response(401, json={}), nlp.REFUSED, 1),
        (lambda: httpx.Response(403, text=f"no {KEY}"), nlp.REFUSED, 1),
        (lambda: httpx.Response(429, json={}), nlp.BUSY, 1),
        (lambda: httpx.Response(503, text="down"), nlp.UNREACHABLE, 2),
        (lambda: httpx.ConnectError(f"no route, {KEY}"), nlp.UNREACHABLE, 2),
        # It may have been charged for, so it is not sent again.
        (_timeout, nlp.UNREACHABLE, 1),
        (lambda: httpx.Response(200, text="<html>"), nlp.UNUSABLE, 1),
        (lambda: httpx.Response(200, json={"entities": [{"name": 3}]}), nlp.UNUSABLE, 1),
        (lambda: httpx.Response(200, json=[]), nlp.UNUSABLE, 1),
    ],
)
def test_when_google_fails_the_brief_is_built_without_it_and_says_so(
    google, monkeypatch, answer, error, calls
):
    monkeypatch.setattr(nlp, "REQUESTS_AT_ONCE", 1)
    google.answer = lambda text, n: answer()
    brief = _build()
    assert brief["google"] == {"error": error}
    assert len(google.sent) == calls
    monkeypatch.delenv("GOOGLE_LANGUAGE_API_KEY")
    without = _build()
    assert brief["terms"] == without["terms"]


@pytest.mark.parametrize("key", [f"{KEY}\nX: y", f"{KEY} two", f"{KEY}é"])
def test_a_key_that_cannot_be_sent_is_refused_without_repeating_it(google, monkeypatch, caplog, key):
    monkeypatch.setenv("GOOGLE_LANGUAGE_API_KEY", key)
    with caplog.at_level(logging.DEBUG):
        brief = _build()
    assert brief["google"] == {"error": nlp.REFUSED} and google.sent == []
    assert KEY not in caplog.text


def test_a_failure_part_way_keeps_the_pages_already_paid_for(google, monkeypatch):
    monkeypatch.setattr(nlp, "REQUESTS_AT_ONCE", 1)
    google.answer = lambda text, n: (
        httpx.Response(429, json={}) if n == 3 else httpx.Response(200, json=reply_for(text))
    )
    assert _build()["google"] == {"error": nlp.BUSY}
    assert len(google.sent) == 3
    # The next build pays only for the two pages it does not have.
    google.answer = lambda text, n: httpx.Response(200, json=reply_for(text))
    assert _build()["google"]["entities"]
    assert len(google.sent) == 5


def test_a_spoiled_reply_in_the_cache_is_not_paid_for_again_for_a_day(google, monkeypatch):
    _build()
    text = nlp.page_text(pages_from(BODIES)[0])
    cache.put(nlp.KIND, nlp.cache_key(text), {"entities": "not a list"})
    assert _build()["google"] == {"error": nlp.SPOILED}
    # Nor on the next build. A day later it is asked for again.
    assert _build()["google"] == {"error": nlp.UNUSABLE}
    assert len(google.sent) == len(URLS)
    monkeypatch.setattr(nlp, "FAILURE_KEPT_FOR", 0)
    assert _build()["google"]["entities"]
    assert len(google.sent) == len(URLS) + 1


def test_an_unusable_reply_is_paid_for_once_a_day(google, monkeypatch):
    monkeypatch.setattr(nlp, "REQUESTS_AT_ONCE", 1)
    google.answer = lambda text, n: httpx.Response(200, json=[])
    seen: list[meter.Charge] = []
    with meter.metering(seen.append):
        assert _build()["google"] == _build()["google"] == {"error": nlp.UNUSABLE}
    assert len(google.sent) == 1
    assert len([c for c in seen if c.provider == "google-language" and not c.cached]) == 1


def test_a_lost_reply_is_recorded_as_it_may_be_charged(google, monkeypatch):
    monkeypatch.setattr(nlp, "REQUESTS_AT_ONCE", 1)
    google.answer = lambda text, n: _timeout()
    seen: list[meter.Charge] = []
    with meter.metering(seen.append):
        _build()
    assert [c.units for c in seen if c.provider == "google-language"] == [
        -(-len(nlp.page_text(pages_from(BODIES)[0])) // 1000)
    ]


def test_a_stopped_build_asks_nothing_more(google):
    class Stopped(Exception):
        pass

    def stop():
        raise Stopped

    with pytest.raises(Stopped):
        nlp.ask(pages_from(BODIES), stop)
    assert google.sent == []


def test_a_long_page_is_cut_to_one_size():
    page = Page(title="", blocks=[{"type": "p", "text": "rye " * 50_000}])
    assert len(nlp.page_text(page)) == nlp.MAX_CHARS


# --- what it costs, and the key -----------------------------------------------


def test_the_units_are_recorded_and_no_price_is_made_up(google):
    seen: list[meter.Charge] = []
    with meter.metering(seen.append):
        _build()
    mine = [c for c in seen if c.provider == providers.GoogleLanguage.name]
    sizes = sorted(-(-len(nlp.page_text(p)) // 1000) for p in pages_from(BODIES))
    assert sorted(c.units for c in mine) == sizes
    assert all(c.usd == 0 and not c.cached for c in mine)


@pytest.mark.django_db(transaction=True)
def test_the_key_is_in_no_log_error_answer_record_or_saved_file(google, owner, monkeypatch, caplog, capfd):
    """The whole way through: a build that works, one that is refused, and everywhere either is shown."""
    real = build_mod.build
    monkeypatch.setattr(
        jobs.engine_build,
        "build",
        lambda keyword, *a, progress=None, still_wanted=lambda: None, **kw: real(
            keyword, urls=URLS, still_wanted=still_wanted
        ),
    )
    seen = []
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("httpx").setLevel(logging.DEBUG)
        for answer in (google.answer, lambda text, n: httpx.Response(400, json={**BAD_KEY, "key": KEY})):
            google.answer = answer
            # So the second build asks again.
            for path in (cache.cache_dir() / nlp.KIND).glob("*"):
                path.unlink()
            made = send(owner, "post", "/api/briefs", {"keyword": KEYWORD, "country": "AU"}).json()
            call_command("runworker", "--once")
            brief = Brief.objects.get(id=made["id"])
            assert brief.status == Brief.Status.READY, brief.error
            seen.append(brief.data["google"])
            shown = owner.get(f"/api/briefs/{made['id']}")
            assert shown.json()["data"]["google"] == brief.data["google"]
            assert KEY not in shown.content.decode()
            assert KEY not in json.dumps(list(Brief.objects.filter(id=brief.id).values()), default=str)
        meta = owner.get("/api/meta")
        usage = owner.get("/api/usage")
    assert "entities" in seen[0] and seen[1] == {"error": nlp.REFUSED}
    assert meta.json()["language_ready"] is True and KEY not in meta.content.decode()
    assert usage.json()["google_units"] == sum(
        r.units for r in CostRecord.objects.filter(provider="google-language")
    )
    assert usage.json()["google_units"] >= len(URLS) and KEY not in usage.content.decode()
    assert KEY not in json.dumps(list(CostRecord.objects.values()), default=str)
    assert KEY not in json.dumps(list(jobs.Job.objects.values()), default=str)
    assert KEY not in caplog.text
    said = capfd.readouterr()
    assert KEY not in said.out + said.err
    for path in cache.cache_dir().rglob("*"):
        assert not path.is_file() or KEY not in path.read_text("utf-8", "replace")


@pytest.mark.django_db
def test_meta_says_there_is_no_key(owner):
    assert owner.get("/api/meta").json()["language_ready"] is False
