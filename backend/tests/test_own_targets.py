"""Targets a person sets in place of the ranking pages' own (decision 0097)."""

from __future__ import annotations

import copy

import pytest
from django.core.management import call_command
from django.test import Client

from accounts.models import User
from briefs.models import Brief, Draft
from engine import build as build_mod
from engine import scorer
from engine.targets import problem_with, set_targets, targets_of, targets_out
from publicapi.models import ApiToken

from .pages import URLS
from .pages import pages as all_pages
from .test_api import DOC, make_ready_brief, offline_builder, send  # noqa: F401  (a fixture)

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.usefixtures("offline_builder")]


def _brief(*checks, **words) -> dict:
    return {"words": {"min": 900, "max": 3000, "median": 1500, **words}, "checks": list(checks)}


TITLE = {"id": "title", "kind": "keyword_in_title", "weight": 5}
INTRO = {"id": "intro", "kind": "keyword_in_intro", "weight": 1.25}
HEADS = {"id": "subheadings", "kind": "subheading_range", "min": 4, "max": 9, "weight": 1.25}
IN_HEADS = {"id": "heading-terms", "kind": "terms_in_subheadings", "min": 3, "weight": 1.25}
PARAS = {"id": "paragraphs", "kind": "paragraph_range", "min": 18, "max": 41, "weight": 1.25}
SEO = {"id": "seo-title", "kind": "keyword_in_seo_title", "weight": 6}


def test_the_original_survives_any_number_of_changes_and_comes_back_exactly():
    built = _brief(TITLE, INTRO, HEADS, IN_HEADS, PARAS, SEO)
    brief = copy.deepcopy(built)
    for low in (1, 7, 2):
        set_targets(brief, {"words": 500 + low, "subheadings": {"min": low, "max": 12}})
        assert brief["checks"][2] == {**HEADS, "min": low, "max": 12, "original": {"min": 4, "max": 9}}
        assert brief["words"] == {**built["words"], "goal": 500 + low}
        assert brief["checks"][4] == PARAS
    assert targets_of(brief) == {"words": 502, "subheadings": {"min": 2, "max": 12}}
    assert set_targets(brief, {}) == built
    assert targets_of(brief) == {}


def test_a_check_the_pages_gave_nothing_for_is_added_in_its_place_and_taken_out_again():
    built = _brief(TITLE, INTRO, HEADS, IN_HEADS, PARAS, SEO)
    brief = set_targets(copy.deepcopy(built), {"images": {"min": 1, "max": 3}})
    assert [c["id"] for c in brief["checks"]] == [
        "title", "intro", "subheadings", "heading-terms", "paragraphs", "images", "seo-title",
    ]  # fmt: skip
    # As much as each other check on the body, whose own weights are untouched.
    assert brief["checks"][5] == {
        "id": "images",
        "kind": "image_range",
        "min": 1,
        "max": 3,
        "original": None,
        "weight": 1.25,
    }
    set_targets(brief, {"images": {"min": 2, "max": 2}})
    assert brief["checks"][5]["original"] is None and len(brief["checks"]) == 7
    assert set_targets(brief, {}) == built


def test_no_targets_leaves_a_brief_alone_whatever_it_holds():
    assert set_targets({"terms": []}, {}) == {"terms": []}
    assert set_targets({"terms": []}, {"words": None, "images": None}) == {"terms": []}


def test_a_brief_from_before_ranges_keeps_its_least_number():
    old = {"id": "subheadings", "kind": "min_subheadings", "min": 5}
    built = _brief({"id": "title", "kind": "keyword_in_title", "weight": 3}, {**INTRO}, old)
    del built["checks"][1]["weight"]
    brief = set_targets(
        copy.deepcopy(built), {"subheadings": {"min": 1, "max": 4}, "paragraphs": {"min": 0, "max": 9}}
    )
    assert brief["checks"][2] == {
        "id": "subheadings",
        "kind": "subheading_range",
        "min": 1,
        "max": 4,
        "original": {"min": 5},
    }
    # Its checks have no weight, which counts as 1, and so does the one added.
    assert "weight" not in brief["checks"][3]
    set_targets(brief, {"subheadings": {"min": 2, "max": 4}})
    assert set_targets(brief, {}) == built


@pytest.mark.parametrize(
    "bad",
    [
        {"words": 0},
        {"words": -5},
        {"words": 10_000_000},
        {"images": {"min": -1, "max": 3}},
        {"images": {"min": 4, "max": 3}},
        {"images": {"min": 1, "max": 10_000_000}},
    ],
)
def test_a_target_that_makes_no_sense_is_refused(owner, bad):
    assert problem_with(bad)
    brief_id = make_ready_brief(owner)
    before = Brief.objects.get(id=brief_id).data
    out = send(owner, "patch", f"/api/briefs/{brief_id}/targets", bad)
    assert out.status_code == 400 and out.json()["detail"] == problem_with(bad)
    assert Brief.objects.get(id=brief_id).data == before


def test_true_and_false_are_not_counts(owner):
    brief_id = make_ready_brief(owner)
    before = Brief.objects.get(id=brief_id).data
    for bad in ({"images": {"min": False, "max": True}}, {"words": True}):
        assert send(owner, "patch", f"/api/briefs/{brief_id}/targets", bad).status_code == 422
    assert Brief.objects.get(id=brief_id).data == before


def _ready(owner) -> tuple[str, dict]:
    brief_id = make_ready_brief(owner)
    send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    return brief_id, owner.get(f"/api/briefs/{brief_id}").json()


def test_a_range_scores_at_once_and_puts_back_exactly(owner):
    brief_id, before = _ready(owner)
    address = f"/api/briefs/{brief_id}/targets"
    # A range the draft cannot meet, then one it does.
    far = send(owner, "patch", address, {"paragraphs": {"min": 500, "max": 600}})
    assert far.status_code == 200, far.content
    near = send(owner, "patch", address, {"paragraphs": {"min": 0, "max": 600}}).json()
    assert near["status"] == "ready"
    assert near["draft"]["score"] > far.json()["draft"]["score"]
    # The stored score is the scorer's own for the changed brief.
    kept = Brief.objects.get(id=brief_id)
    assert near["draft"]["score"] == scorer.score_doc(kept.data, DOC, "", "")["score"]
    assert Draft.objects.get(brief=kept).score == near["draft"]["score"]
    # The pages keep the scores they have against their own ranges.
    assert near["data"]["competitors"] == before["data"]["competitors"]

    back = send(owner, "patch", address, {"paragraphs": None}).json()
    assert back["data"] == before["data"]
    assert back["draft"]["score"] == before["draft"]["score"]


def test_a_word_goal_never_moves_the_score_and_each_target_changes_alone(owner):
    brief_id, before = _ready(owner)
    address = f"/api/briefs/{brief_id}/targets"
    out = send(owner, "patch", address, {"words": 12345}).json()
    assert out["draft"]["score"] == before["draft"]["score"]
    assert out["data"]["words"] == {**before["data"]["words"], "goal": 12345}
    both = send(owner, "patch", address, {"images": {"min": 0, "max": 2}}).json()
    assert targets_of(both["data"]) == {"words": 12345, "images": {"min": 0, "max": 2}}
    one = send(owner, "patch", address, {"words": None}).json()
    assert targets_of(one["data"]) == {"images": {"min": 0, "max": 2}}


def test_targets_survive_a_rebuild_with_the_new_originals(owner, monkeypatch):
    brief_id, before = _ready(owner)
    mine = {"words": 800, "subheadings": {"min": 0, "max": 77}, "images": {"min": 1, "max": 3}}
    send(owner, "patch", f"/api/briefs/{brief_id}/targets", mine)
    pages = before["pages"] or [c["url"] for c in before["data"]["competitors"] if not c["excluded"]]

    def rebuild() -> dict:
        assert send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": pages}).status_code == 200
        busy = send(owner, "patch", f"/api/briefs/{brief_id}/targets", {"words": 5})
        assert busy.status_code == 409
        call_command("runworker", "--once")
        return owner.get(f"/api/briefs/{brief_id}").json()

    # The pages have grown since, so what they give now is not what they gave before.
    longer = dict(zip(URLS, all_pages(), strict=True))
    for page in longer.values():
        page.blocks += 3 * [{"type": "h2", "text": "Keep it going"}, {"type": "p", "text": "Feed it again."}]
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: longer[html])
    fresh = build_mod.build("sourdough starter", "AU", "en", "desktop", lambda *_: None)
    for old, new in zip(before["data"]["checks"], fresh["checks"], strict=True):
        assert (old == new) == (old["id"] not in ("subheadings", "paragraphs")), old["id"]
    assert fresh["words"] != before["data"]["words"]

    after = rebuild()
    assert after["status"] == "ready" and not after["error"]
    assert targets_of(after["data"]) == mine
    assert after["data"]["competitors"] == fresh["competitors"]
    assert after["draft"]["score"] == scorer.score_doc(after["data"], DOC, "", "")["score"]
    plain = set_targets(copy.deepcopy(after["data"]), {})
    assert plain["checks"] == fresh["checks"] and plain["words"] == fresh["words"]

    def broken(*args, **kwargs):
        raise build_mod.BuildError("The pages could not be read.")

    monkeypatch.setattr(build_mod, "build", broken)
    kept = rebuild()
    assert kept["error"].startswith("The pages") and kept["data"] == after["data"]


def test_a_copy_has_the_same_targets_and_its_own_from_then_on(owner):
    brief_id, _ = _ready(owner)
    send(owner, "patch", f"/api/briefs/{brief_id}/targets", {"words": 800, "images": {"min": 1, "max": 3}})
    copied = send(owner, "post", f"/api/briefs/{brief_id}/duplicate").json()
    assert targets_of(copied["data"]) == {"words": 800, "images": {"min": 1, "max": 3}}
    send(owner, "patch", f"/api/briefs/{copied['id']}/targets", {"words": None, "images": None})
    assert targets_of(Brief.objects.get(id=copied["id"]).data) == {}
    assert targets_of(Brief.objects.get(id=brief_id).data) == {"words": 800, "images": {"min": 1, "max": 3}}


def test_the_public_api_reads_and_changes_targets(owner):
    brief_id, before = _ready(owner)
    brief = Brief.objects.get(id=brief_id)
    _, secret = ApiToken.issue(brief.workspace, "targets", User.objects.get())
    headers = {"Authorization": f"Bearer {secret}"}
    read = Client().get(f"/api/v1/briefs/{brief_id}", headers=headers).json()
    assert read["targets"] == {"words": None, "subheadings": None, "paragraphs": None, "images": None}
    out = Client().patch(
        f"/api/v1/briefs/{brief_id}/targets",
        {"words": 800, "paragraphs": {"min": 2, "max": 5}},
        content_type="application/json",
        headers=headers,
    )
    assert out.status_code == 200, out.content
    check = next(c for c in before["data"]["checks"] if c["id"] == "paragraphs")
    words = before["data"]["words"]
    assert out.json()["targets"] == {
        "words": {"goal": 800, "original": {"min": words["min"], "max": words["max"]}},
        "subheadings": None,
        "paragraphs": {"min": 2, "max": 5, "original": {"min": check["min"], "max": check["max"]}},
        "images": None,
    }
    assert targets_out(None)["words"] is None
