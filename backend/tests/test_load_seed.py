"""Loading a saved set of briefs (decision 0056): ready at once, scored here, nothing spent."""

import copy
import json
import threading
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction

from accounts.models import BriefAssignment, Membership, User, Workspace, hold_workspace
from briefs import seed
from briefs.models import Brief, BriefTag, Draft, Folder, Job, ShareLink, Tag, Upload
from engine import scorer
from engine.targets import set_targets, targets_of
from usage.models import CostRecord

from .helpers import send, without_workspace_keys
from .test_publicapi import make_workspace

pytestmark = pytest.mark.django_db(transaction=True)


def _term(i: int, term: str, tier: str = "essential") -> dict:
    return {
        "id": f"t{i}",
        "term": term,
        "variants": [term],
        "tier": tier,
        "weight": 2.0,
        "min": 1,
        "max": 3,
        "uses": [2, 1, 1],
        "usedBy": 3,
        "inHeadings": 1,
        "signals": {"prevalence": 1, "headings": 0.3, "specificity": 0.5, "relevance": 0.5},
    }


# An invented brief, as small as the scorer reads: no search or site is behind it.
DATA = {
    "schema": 1,
    "builder": "0.9.0",
    "keyword": "how to water a fern",
    "keywordTokens": ["water", "fern"],
    "locale": {"country": "AU", "language": "en", "device": "desktop"},
    "fetchedAt": "2026-12-20T00:00:00Z",
    "weights": {"coverage": 0.5, "usage": 0.3, "structure": 0.2},
    "terms": [_term(0, "fern"), _term(1, "watering can", "important"), _term(2, "humidity", "nice")],
    "checks": [{"id": "c0", "kind": "keyword_in_title"}, {"id": "c1", "kind": "min_subheadings", "min": 1}],
    "words": {"min": 100, "max": 400, "median": 200},
    "competitors": [],
    "questions": ["How often should you water a fern?"],
    "ai": {
        "facts": [
            {"id": "f0", "text": "Water when the top of the soil feels dry.", "samples": [], "sources": []},
            {"id": "f1", "text": "Ferns like humidity.", "samples": [], "sources": []},
        ]
    },
}


def _p(text: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def _h(level: int, text: str) -> dict:
    return {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": text}]}


DOC = {
    "type": "doc",
    "content": [
        _h(1, "How to water a fern"),
        _p("A fern wants steady water. Use a watering can and keep the humidity up."),
        _h(2, "When to water"),
        _p("Water the fern when the soil feels dry."),
    ],
}


def _brief(keyword: str = "how to water a fern", **over) -> dict:
    entry = {
        "keyword": keyword,
        "title": "",
        "country": "AU",
        "language": "en",
        "device": "desktop",
        "also": [],
        "target": 75,
        "data": DATA,
        "terms_added": [],
        "writer_brief": {"doc": {"type": "doc", "content": [_p("Keep it short.")]}, "revision": 2},
        "folder": "Garden examples",
        "tags": ["how-to"],
        "draft": {
            "doc": DOC,
            "seo_title": "How to water a fern",
            "description": "When and how to water a fern.",
            "revision": 3,
            # The second is no fact this brief has: a save would drop it, and so does the loader.
            "facts_ticked": ["Ferns like humidity.", "Not a fact here."],
            "facts_ignored": ["Ferns like humidity.", "Not a fact here."],
            "score": 1,  # whatever the seed says, the score is made here
            "done": None,
        },
    }
    entry.update(over)
    return entry


def _seed(*briefs) -> dict:
    return {"source": "test", "app": "1.3.0", "briefs": list(briefs)}


def _write(tmp_path, content) -> str:
    path = tmp_path / "seed.json"
    path.write_text(json.dumps(content))
    return str(path)


def test_loads_a_ready_scored_brief_and_spends_nothing(owner, tmp_path):
    workspace = Workspace.objects.get()
    done = {"at": "2026-12-20T12:00:00Z", "by": "Demo Owner", "edited_since": False}
    second = _brief("fern care", title="Fern care: a plain guide", tags=["how-to", "Care"])
    second["draft"] = {**second["draft"], "done": done}
    out = StringIO()

    call_command("load_seed", _write(tmp_path, _seed(_brief(), second)), "--workspace", "default", stdout=out)

    assert Brief.objects.in_workspace(workspace).count() == 2
    brief = Brief.objects.get(keyword="how to water a fern")
    assert brief.workspace_id == workspace.id
    assert brief.status == Brief.Status.READY and brief.data == DATA and brief.builder == "0.9.0"
    assert brief.target == 75 and brief.writer_brief_revision == 2
    draft = Draft.objects.get(brief=brief)
    assert draft.workspace_id == workspace.id and draft.revision == 3
    # Scored by the scorer the API uses, not copied from the file.
    expected = scorer.score_doc(DATA, DOC, "How to water a fern", "When and how to water a fern.")
    assert [draft.score, draft.words, draft.scorer] == [expected[k] for k in ("score", "words", "scorer")]
    assert draft.score != 1
    assert draft.facts_ticked == ["Ferns like humidity."]
    assert draft.facts_ignored == ["Ferns like humidity."]
    assert draft.done_at is None
    # One folder and the tags, made once and shared, all in this workspace.
    assert Folder.objects.in_workspace(workspace).get().name == "Garden examples"
    assert {t.name for t in Tag.objects.in_workspace(workspace)} == {"how-to", "Care"}
    assert brief.folder.workspace_id == workspace.id
    assert BriefTag.objects.filter(workspace=workspace).count() == 3
    assert Brief.objects.get(keyword="fern care").title == "Fern care: a plain guide"
    marked = Draft.objects.get(brief__keyword="fern care")
    assert marked.done_at.isoformat().startswith("2026-12-20T12:00")
    assert marked.done_revision == marked.revision and marked.done_by_name == "Demo Owner"
    # Nothing queued, nothing recorded as spent.
    assert not Job.objects.exists() and not CostRecord.objects.exists()
    assert "Nothing was spent" in out.getvalue()


def test_loading_twice_adds_nothing_the_second_time(owner, tmp_path):
    path = _write(tmp_path, _seed(_brief()))
    call_command("load_seed", path, "--workspace", "default", stdout=StringIO())
    out = StringIO()
    call_command("load_seed", path, "--workspace", "default", stdout=out)
    assert Brief.objects.count() == 1 and "Skipped" in out.getvalue()


def test_a_seed_with_titles_loads_over_an_older_load_without_them(owner):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief()))
    loaded = seed.load(workspace, _seed(_brief(title="How to water a fern: the basics")))
    assert (
        loaded.skipped == [("how to water a fern", "the workspace already has it")]
        and Brief.objects.count() == 1
    )


def test_a_brief_with_another_title_is_not_taken_for_the_seeds(owner):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief(title="Sample: how to water a fern")))
    seed.load(workspace, _seed(_brief(title="How to water a fern: the basics")))
    assert Brief.objects.count() == 2


def test_an_existing_folder_or_tag_is_reused_whatever_its_case(owner, tmp_path):
    workspace = Workspace.objects.get()
    Folder.objects.create(workspace=workspace, name="GARDEN EXAMPLES")
    call_command("load_seed", _write(tmp_path, _seed(_brief())), "--workspace", "default", stdout=StringIO())
    assert Folder.objects.in_workspace(workspace).count() == 1
    assert Brief.objects.get().folder.name == "GARDEN EXAMPLES"


def test_clear_deletes_the_workspaces_briefs_and_only_its_own(owner, tmp_path):
    workspace = Workspace.objects.get()
    other, _ = make_workspace("other@example.com")
    path = _write(tmp_path, _seed(_brief()))
    seed.load(workspace, _seed(_brief("old brief")))
    seed.load(other, _seed(_brief("theirs")))

    call_command("load_seed", path, "--workspace", str(workspace.id), "--clear", stdout=StringIO())

    assert [b.keyword for b in Brief.objects.in_workspace(workspace)] == ["how to water a fern"]
    assert [b.keyword for b in Brief.objects.in_workspace(other)] == ["theirs"]
    assert Draft.objects.in_workspace(other).count() == 1


def test_without_clear_existing_briefs_stay(owner, tmp_path):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief("old brief")))
    call_command("load_seed", _write(tmp_path, _seed(_brief())), "--workspace", "default", stdout=StringIO())
    assert Brief.objects.count() == 2


def test_an_unwritten_draft_stays_unscored_and_keeps_its_done(owner):
    workspace = Workspace.objects.get()
    blank = _brief()
    blank["draft"] = {"revision": 0, "done": {"at": "2026-12-20T12:00:00Z", "by": "Kim"}}
    seed.load(workspace, _seed(blank))
    draft = Draft.objects.get()
    assert draft.score is None and draft.scorer == ""
    assert draft.done_revision == 0 and draft.done_by_name == "Kim" and draft.done_at is not None


def _bad_done(entry: dict) -> None:
    entry["draft"] = {**entry["draft"], "done": {"at": "2026-02-30T12:00:00Z", "by": "x"}}


def _bad_terms_added(entry: dict) -> None:
    entry["terms_added"] = [{}]


def _bad_terms(entry: dict) -> None:
    entry["data"] = {**DATA, "terms": [None]}


def _bad_checks(entry: dict) -> None:
    # Readable terms, but the scorer cannot score it: the load stops instead of saving it ready.
    entry["data"] = {**DATA, "checks": None}


def _term_without_weight(entry: dict) -> None:
    # The scorer reads this as a null score, not an error: the loader refuses it all the same.
    terms = [dict(t) for t in DATA["terms"]]
    del terms[0]["weight"]
    entry["data"] = {**DATA, "terms": terms}


def _term_without_signals(entry: dict) -> None:
    terms = [dict(t) for t in DATA["terms"]]
    del terms[0]["signals"]
    entry["data"] = {**DATA, "terms": terms}


def _question_not_text(entry: dict) -> None:
    entry["data"] = {**DATA, "questions": [None]}


def _set_aside_out_of_place(entry: dict) -> None:
    terms = [dict(t) for t in DATA["terms"]]
    entry["data"] = {**DATA, "terms": terms[:2], "off": [{**terms[2], "at": 99}]}


def _uploaded_image(entry: dict) -> None:
    image = {"type": "image", "attrs": {"src": "/api/uploads/0b8f3f8e-5a3e-4b8e-9b1e-3c1d2e3f4a5b"}}
    entry["draft"] = {**entry["draft"], "doc": {"type": "doc", "content": [*DOC["content"], image]}}


def _heading_without_text(entry: dict) -> None:
    page = {
        "rank": 1, "url": "https://a.example/", "domain": "a.example", "title": "A", "words": 300,
        "subheadings": 1, "excluded": None, "score": 50, "headings": [{"level": 2, "text": None}],
    }  # fmt: skip
    entry["data"] = {**DATA, "competitors": [page]}


def _no_locale(entry: dict) -> None:
    entry["data"] = {**DATA, "locale": {}}


def _unknown_mark(entry: dict) -> None:
    text = {"type": "text", "text": "Hi", "marks": [{"type": "superscript"}]}
    doc = {"type": "doc", "content": [{"type": "paragraph", "content": [text]}]}
    entry["draft"] = {**entry["draft"], "doc": doc}


def _unknown_block_in_writer_brief(entry: dict) -> None:
    entry["writer_brief"] = {"doc": {"type": "doc", "content": [{"type": "callout"}]}, "revision": 1}


def _uploaded_image_by_full_address(entry: dict) -> None:
    src = "https://demo.example/api/uploads/0b8f3f8e-5a3e-4b8e-9b1e-3c1d2e3f4a5b"
    image = {"type": "image", "attrs": {"src": src}}
    entry["draft"] = {**entry["draft"], "doc": {"type": "doc", "content": [*DOC["content"], image]}}


def _unknown_market(entry: dict) -> None:
    entry["country"] = "XX"


def _no_data(entry: dict) -> None:
    entry["data"] = None


@pytest.mark.parametrize(
    "spoil",
    [
        _no_data,
        _bad_done,
        _bad_terms_added,
        _bad_terms,
        _bad_checks,
        _term_without_weight,
        _term_without_signals,
        _question_not_text,
        _set_aside_out_of_place,
        _uploaded_image,
        _heading_without_text,
        _no_locale,
        _unknown_mark,
        _unknown_block_in_writer_brief,
        _uploaded_image_by_full_address,
        _unknown_market,
    ],
)
def test_a_bad_seed_writes_nothing_not_even_the_clear(owner, tmp_path, spoil):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief("keep me")))
    bad = _brief("second")
    spoil(bad)
    path = _write(tmp_path, _seed(_brief(), bad))
    with pytest.raises(CommandError, match="Nothing was loaded.*second"):
        call_command("load_seed", path, "--workspace", "default", "--clear")
    assert [b.keyword for b in Brief.objects.all()] == ["keep me"]


def test_a_load_that_fails_after_the_clear_deletes_nothing(owner, tmp_path, monkeypatch):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief("one"), _brief("two")))
    kept = set(Brief.objects.values_list("id", flat=True))
    real = seed._add
    calls = []

    def second_fails(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("the second insert failed")
        return real(*args, **kwargs)

    monkeypatch.setattr(seed, "_add", second_fails)
    with pytest.raises(RuntimeError):
        seed.load(workspace, _seed(_brief("three"), _brief("four")), clear_first=True)
    # The clear had run and the first brief had gone in: all of it was undone.
    assert len(calls) == 2
    assert set(Brief.objects.values_list("id", flat=True)) == kept
    assert Draft.objects.count() == 2


@pytest.mark.no_lock_order_check
def test_a_second_load_waits_for_the_first_and_adds_nothing_twice(owner):
    workspace = Workspace.objects.get()
    inside, release = threading.Event(), threading.Event()
    real = seed._add
    finished: list[seed.Loaded] = []

    def slow(*args, **kwargs):
        brief = real(*args, **kwargs)
        inside.set()
        release.wait(10)
        return brief

    def first() -> None:
        try:
            finished.append(seed.load(workspace, _seed(_brief())))
        finally:
            connection.close()

    def second() -> None:
        try:
            finished.append(seed.load(workspace, _seed(_brief())))
        finally:
            connection.close()

    seed._add = slow
    try:
        one = threading.Thread(target=first)
        one.start()
        assert inside.wait(10)
        seed._add = real
        two = threading.Thread(target=second)
        two.start()
        two.join(1)
        # The second load is held at the workspace's load lock while the first is open.
        assert two.is_alive() and len(finished) == 0
        release.set()
        one.join(10)
        two.join(10)
    finally:
        seed._add = real
        release.set()
    assert [len(f.added) for f in finished] == [1, 0]
    assert Brief.objects.count() == 1


def test_a_reload_that_adds_nothing_changes_nothing(owner):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief()))
    Folder.objects.in_workspace(workspace).update(name="Renamed")
    loaded = seed.load(workspace, _seed(_brief()))
    assert loaded.skipped == [("how to water a fern", "the workspace already has it")] and not loaded.added
    assert [f.name for f in Folder.objects.in_workspace(workspace)] == ["Renamed"]


def test_terms_set_aside_stay_aside_on_a_rebuild(owner):
    workspace = Workspace.objects.get()
    terms = [dict(t) for t in DATA["terms"]]
    aside = {**terms.pop(2), "at": 2}
    seed.load(workspace, _seed(_brief(data={**DATA, "terms": terms, "off": [aside]})))
    assert Brief.objects.get().terms_off == ["humidity"]


def test_own_targets_load_with_what_they_replaced(owner):
    workspace = Workspace.objects.get()
    mine = {"words": 700, "images": {"min": 1, "max": 3}}
    data = set_targets(copy.deepcopy(DATA), mine)
    seed.load(workspace, _seed(_brief(data=data)))
    assert targets_of(Brief.objects.get().data) == mine

    checks = [c for c in data["checks"] if c["id"] == "images"]
    for broken in ({**checks[0], "original": {}}, {**checks[0], "id": "title"}, {**checks[0], "min": 9}):
        with pytest.raises(seed.SeedError):
            seed.read(_seed(_brief(data={**data, "checks": [broken]})))
    with pytest.raises(seed.SeedError):
        seed.read(_seed(_brief(data={**data, "words": {**data["words"], "goal": "many"}})))


def test_a_tag_made_in_the_app_at_the_same_moment_is_used(owner):
    workspace = Workspace.objects.get()
    with transaction.atomic():
        hold_workspace(workspace.id)
        Tag.objects.create(workspace=workspace, name="Care")
    # As if the lookup had missed it: the insert meets the app's row and uses it.
    with transaction.atomic():
        hold_workspace(workspace.id)
        made = seed._make(Tag, workspace, "care")
    assert made.name == "Care" and Tag.objects.count() == 1


def test_an_image_from_another_site_is_kept(owner):
    workspace = Workspace.objects.get()
    image = {"type": "image", "attrs": {"src": "https://images.example/fern.jpg"}}
    entry = _brief()
    entry["draft"] = {**entry["draft"], "doc": {"type": "doc", "content": [*DOC["content"], image]}}
    seed.load(workspace, _seed(entry))
    assert Draft.objects.get().doc["content"][-1] == image


def test_clear_deletes_briefs_with_links_uploads_tags_and_guests(owner, tmp_path):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief("one", tags=["a", "b", "c"]), _brief("two", tags=["a", "b"])))
    guests = []
    with transaction.atomic():
        hold_workspace(workspace.id)
        for n in range(2):
            user = User.objects.create_user(f"guest{n}@example.com", "a long enough passphrase")
            guests.append(
                Membership.objects.create(user=user, organisation=workspace.organisation, role="member")
            )
    for brief in Brief.objects.all():
        assert send(owner, "post", f"/api/briefs/{brief.id}/links", {"label": "x"}).status_code == 201
        with transaction.atomic():
            hold_workspace(workspace.id)
            for _ in range(2):
                Upload.objects.create(workspace=workspace, brief=brief, kind="image/png", size=1, data=b"x")
            for membership in guests:
                BriefAssignment.objects.create(workspace=workspace, brief=brief, membership=membership)

    # The lock-order guard (decision 0040) watches this clear, as it watches every test.
    call_command(
        "load_seed", _write(tmp_path, _seed(_brief())), "--workspace", "default", "--clear", stdout=StringIO()
    )

    assert [b.keyword for b in Brief.objects.all()] == ["how to water a fern"]
    assert not Upload.objects.exists() and not ShareLink.objects.exists()
    assert not BriefAssignment.objects.exists()


def test_a_failed_brief_for_the_same_keyword_does_not_stop_the_seeds(owner):
    workspace = Workspace.objects.get()
    with transaction.atomic():
        hold_workspace(workspace.id)
        Brief.objects.create(
            workspace=workspace, keyword="how to water a fern", country="AU", status="failed"
        )
    loaded = seed.load(workspace, _seed(_brief()))
    assert len(loaded.added) == 1 and Brief.objects.filter(status=Brief.Status.READY).count() == 1


def test_a_brief_the_seed_lists_twice_is_added_once(owner):
    workspace = Workspace.objects.get()
    loaded = seed.load(workspace, _seed(_brief(), _brief("other"), _brief()))
    assert [b.keyword for b, _ in loaded.added] == ["how to water a fern", "other"]
    assert loaded.skipped == [("how to water a fern", "the seed lists it more than once")]


def test_an_image_on_another_site_under_an_uploads_path_is_kept(owner):
    workspace = Workspace.objects.get()
    image = {"type": "image", "attrs": {"src": "https://cdn.example.com/api/uploads/photo.jpg"}}
    entry = _brief()
    entry["draft"] = {**entry["draft"], "doc": {"type": "doc", "content": [*DOC["content"], image]}}
    seed.load(workspace, _seed(entry))
    assert Draft.objects.get().doc["content"][-1] == image


def test_the_app_deletes_a_brief_with_several_guests(owner):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief()))
    brief = Brief.objects.get()
    with transaction.atomic():
        hold_workspace(workspace.id)
        for n in range(3):
            user = User.objects.create_user(f"guest{n}@example.com", "a long enough passphrase")
            membership = Membership.objects.create(
                user=user, organisation=workspace.organisation, role="member"
            )
            BriefAssignment.objects.create(workspace=workspace, brief=brief, membership=membership)
    # Under the lock-order guard: the assignments are locked in id order before the cascade.
    assert send(owner, "delete", f"/api/briefs/{brief.id}").status_code == 204
    assert not Brief.objects.exists() and not BriefAssignment.objects.exists()


def test_the_app_will_not_delete_a_brief_whose_draft_another_workspace_holds(owner):
    workspace = Workspace.objects.get()
    other, _ = make_workspace("other@example.com")
    seed.load(workspace, _seed(_brief()))
    brief = Brief.objects.get()
    with without_workspace_keys("briefs_draft"):
        Draft.objects.filter(brief=brief).update(workspace=other)
        response = send(owner, "delete", f"/api/briefs/{brief.id}")
        assert response.status_code == 409
        assert Brief.objects.filter(id=brief.id).exists() and Draft.objects.filter(workspace=other).exists()


def test_tags_that_differ_only_in_case_are_one_tag(owner):
    workspace = Workspace.objects.get()
    seed.load(workspace, _seed(_brief(tags=["Care", "care", "CARE"])))
    assert [t.name for t in Tag.objects.in_workspace(workspace)] == ["Care"]
    assert BriefTag.objects.count() == 1


def test_clear_stops_at_a_brief_another_workspace_holds_rows_on(owner, tmp_path):
    workspace = Workspace.objects.get()
    other, _ = make_workspace("other@example.com")
    seed.load(workspace, _seed(_brief("keep me")))
    with without_workspace_keys("briefs_draft"):
        # Only a bad import makes this: a draft in another workspace on this workspace's brief.
        Draft.objects.filter(brief__keyword="keep me").update(workspace=other)
        path = _write(tmp_path, _seed(_brief()))
        with pytest.raises(CommandError, match="Another workspace still uses"):
            call_command("load_seed", path, "--workspace", str(workspace.id), "--clear")
        assert [b.keyword for b in Brief.objects.all()] == ["keep me"]
        assert Draft.objects.filter(workspace=other).count() == 1


def test_the_workspace_must_be_named_when_there_are_several(owner, tmp_path):
    make_workspace("other@example.com")
    path = _write(tmp_path, _seed(_brief()))
    with pytest.raises(CommandError, match="more than one workspace"):
        call_command("load_seed", path, "--workspace", "default")
    with pytest.raises(CommandError, match="No workspace"):
        call_command("load_seed", path, "--workspace", "not-an-id")
    assert not Brief.objects.exists()


def test_a_file_that_is_not_json_is_refused(owner, tmp_path):
    path = tmp_path / "seed.json"
    path.write_text("not json")
    with pytest.raises(CommandError, match="not JSON"):
        call_command("load_seed", str(path), "--workspace", "default")
