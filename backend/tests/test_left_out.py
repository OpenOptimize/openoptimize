"""The words a brief left out, and why (decision 0102)."""

import json
import os
from pathlib import Path

import pytest

from engine import nlp, scorer, terms
from engine.build import leave_out

from . import test_nlp
from .left_out_sets import SETS, SOLAR, SOLAR_BODIES, SOLAR_URLS, built
from .pages import pages_from

SAVED = Path(__file__).parent / "fixtures" / "chosen-terms.json"
ASKED = "solar, few terms, some asked for and left out"


def _held(brief: dict) -> dict:
    """What keeping the dropped words must never change."""
    return {
        key: brief.get(key)
        for key in ("keywordTokens", "terms", "off", "checks", "words", "google", "reading")
    } | {"scores": [c["score"] for c in brief["competitors"]]}


def _why(brief: dict) -> dict[str, str]:
    return {d["term"]: d["out"] for d in brief["dropped"]}


@pytest.mark.parametrize("name", SETS)
def test_the_chosen_terms_are_what_they_were_before_the_dropped_words_were_kept(name, monkeypatch):
    """Saved with builder 0.20.0, before it kept them. When a later change means to choose or weigh
    terms differently, save them again with SAVE_CHOSEN_TERMS=1 and look over what moved."""
    now = json.loads(json.dumps(_held(built(name, monkeypatch))))
    if os.environ.get("SAVE_CHOSEN_TERMS"):
        saved = json.loads(SAVED.read_text("utf-8")) if SAVED.exists() else {}
        SAVED.write_text(json.dumps({**saved, name: now}, indent=1, ensure_ascii=False) + "\n", "utf-8")
    assert now == json.loads(SAVED.read_text("utf-8"))[name]


def test_keeping_a_record_does_not_change_what_is_chosen():
    read = pages_from(SOLAR_BODIES)
    looked = terms.Looked()
    assert terms.choose(read, SOLAR_URLS, SOLAR, limit=6, looked=looked) == terms.choose(
        read, SOLAR_URLS, SOLAR, limit=6
    )
    assert looked.why


def test_each_word_says_why_it_was_left_out(monkeypatch):
    why = _why(built(ASKED, monkeypatch))
    assert {
        "deionised water": "limit",
        "panel cleaning": "piece",
        "solar": "keyword",
        "sunbright": "brand",
        "brisbane": "place",
        "glass": "common",
        "deionised": "shape",
        "keeps": "few",
    }.items() <= why.items()
    assert _why(built("sourdough", monkeypatch))["wheat flour"] == "repeat"


def test_a_joined_phrase_most_pages_do_not_write_is_left_out_as_one():
    said = "Use a bucket of deionised water. "
    read = pages_from([(said if i < 3 else "") + body for i, body in enumerate(SOLAR_BODIES)])
    looked = terms.Looked()
    chosen = terms.choose(read, SOLAR_URLS, SOLAR, looked=looked)
    why = {d["term"]: d["out"] for d in terms.left_out(looked, chosen, read)}
    assert why["bucket of water"] == "joined"


@pytest.mark.parametrize("name", [ASKED, "rye with Google"])
def test_the_pages_are_the_ones_the_scorer_would_count(name, monkeypatch):
    """Adding every word gives each the pages it was listed with, and leaves none behind: so no word
    was in the brief already under another spelling."""
    brief = built(name, monkeypatch)
    dropped = brief["dropped"]
    assert dropped and all(d["pages"] >= 3 for d in dropped)
    assert len({d["term"] for d in dropped}) == len(dropped)
    asked = SETS[name].get("add", [])
    again = built(name, monkeypatch, add=[*asked, *(d["term"] for d in dropped)])
    used = {t["term"]: t["usedBy"] for t in again["terms"]}
    assert {d["term"]: d["pages"] for d in dropped} == {d["term"]: used.get(d["term"]) for d in dropped}
    assert again["dropped"] == []


def test_a_word_in_the_brief_is_never_listed_under_any_spelling(monkeypatch):
    brief = built(ASKED, monkeypatch)
    # Someone added "price" and "bucket of water", and left out "soft brush".
    listed = [d["term"] for d in brief["dropped"]]
    in_brief = [v for t in [*brief["terms"], *brief["off"]] for v in t["variants"]]
    assert {"price", "bucket of water", "soft brush"} <= set(in_brief)
    keys = scorer.keys([*in_brief, *listed])
    assert not set(keys[: len(in_brief)]) & set(keys[len(in_brief) :])


def test_near_misses_come_first_and_everyday_words_last(monkeypatch):
    out = [d["out"] for d in built(ASKED, monkeypatch)["dropped"]]
    groups = [0 if why == "limit" else 2 if why in ("common", "shape") else 1 for why in out]
    assert groups == sorted(groups) and set(groups) == {0, 1, 2}


def test_google_words_left_out_are_listed_once_with_their_reason(monkeypatch):
    brief = built("solar with Google", monkeypatch)
    assert _why(brief)["brisbane"] == "place" and _why(brief)["output"] == "common"
    assert len(_why(brief)) == len(brief["dropped"])


def test_leaving_a_term_out_keeps_the_list_and_the_scorer_is_not_sent_it(monkeypatch):
    brief = built("solar", monkeypatch)
    before = list(brief["dropped"])
    leave_out(brief, ["soft brush"])
    assert brief["dropped"] == before and "soft brush" not in _why(brief)
    assert "dropped" not in scorer._for_scoring(brief)
    page = pages_from(test_nlp.BODIES)[0].blocks
    without = {k: v for k, v in brief.items() if k != "dropped"}
    assert scorer.score_blocks(brief, page) == scorer.score_blocks(without, page)


def test_a_phrase_google_joined_that_no_term_can_be_says_so(monkeypatch):
    """It repeats nothing and the pages do not use it inside a longer phrase: its shape is why."""
    heading = "keep moss off north facing rooftops"
    read = pages_from(SOLAR_BODIES, [heading] * len(SOLAR_BODIES))
    google = [nlp.Word(heading, set(scorer.keys([heading])))]
    google[0].types["OTHER"] = 1
    google[0].forms[heading] = google[0].mentions = len(read)
    google[0].pages = {i: [0.1, 1] for i in range(len(read))}
    looked = terms.Looked()
    chosen = terms.choose(read, SOLAR_URLS, SOLAR, google=google, looked=looked)
    why = {d["term"]: d["out"] for d in terms.left_out(looked, chosen, read, google)}
    assert google[0].out == "repeat" and why[heading] == "phrase"
