"""The AI search score's check (decisions 0074 and 0077): a small model labels the facts when
asked, the labels and the writer's own choices are kept on the draft, and the scorer does the rest."""

import json
import re
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from accounts.models import BriefAssignment, Membership, User, Workspace, WorkspaceAccess
from briefs import aicheck, jobs
from briefs.models import Brief, Draft, Job, ShareLink
from engine import ai_check, answers, cache, meter, scorer
from engine.fetch import Fetched
from publicapi.models import ApiToken
from usage import budget
from usage.models import CostRecord

from .helpers import DOC, remove, send
from .pages import URLS, pages
from .test_api import make_ready_brief, offline_builder  # noqa: F401
from .test_people import member
from .test_score_split import _signed_in_user

pytestmark = pytest.mark.django_db(transaction=True)

SAMPLES = [f"s{i}" for i in range(12)]
TEXTS = [
    "Feed the starter with flour and water.",
    "Discard half before each feeding.",
    "Bubbles show the yeast is active.",
    "Store it in the fridge between bakes.",
    "Rye speeds up fermentation.",
    "Hooch on top means it is hungry.",
    "Glass jars make rising easy to see.",
    "Pink streaks mean throw it away.",
]
FACTS = [
    {"id": f"fact-{i}", "text": t, "samples": SAMPLES[: 6 if i < 3 else 2], "sources": ["chat_gpt", "gemini"]}
    for i, t in enumerate(TEXTS)
]
FED = "Feed the sourdough starter with flour."


class Model:
    """Stands in for DataForSEO's model: `says` gives a fact's reply, any other is missing."""

    def __init__(self, says=None):
        self.says = says if says is not None else {TEXTS[0]: "C 1"}
        self.bodies: list[dict] = []
        self.fail = lambda body: None

    def __call__(self, source, body, what, timeout=None):
        assert source == "check"
        self.bodies.append(body)
        if error := self.fail(body):
            raise error
        sent = "\n".join([*(m["message"] for m in body["message_chain"]), body["user_prompt"]])
        lines = [
            f"{letter} {self.says.get(fact, 'M')}"
            for letter, fact in re.findall(r"^([A-Z]): (.+)$", sent, re.M)
        ]
        text = "\n".join(line for line in lines if not line.endswith("SILENT"))
        return {"result": [{"items": [{"type": "message", "sections": [{"text": text}]}]}]}


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setenv("DATAFORSEO_LOGIN", "login@example.com")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "not-a-real-password")
    monkeypatch.setattr(answers, "RETRY_AFTER", 0)
    fake = Model()
    monkeypatch.setattr(answers, "_post", fake)
    return fake


@pytest.fixture
def web(monkeypatch):
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(aicheck, "MIN_WORDS", 5)
    monkeypatch.setattr(aicheck, "extract", lambda html, url=None: by_url[html])
    monkeypatch.setattr(aicheck, "fetch", lambda url, **_: Fetched(url, url, "direct", None))


@pytest.fixture
def brief(owner, offline_builder, model, web) -> Brief:  # noqa: F811
    brief_id = make_ready_brief(owner)
    made = Brief.objects.get(id=brief_id)
    made.data = {**made.data, "ai": {"facts": FACTS, "samples": SAMPLES, "cost": 0}}
    made.save(update_fields=["data"])
    saved = send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0})
    assert saved.status_code == 200, saved.content
    return Brief.objects.get(id=brief_id)


def _start(client, brief, revision=1, query=""):
    return send(client, "post", f"/api/briefs/{brief.id}/draft/check{query}", {"revision": revision})


def _check(client, brief, revision=1) -> dict:
    started = _start(client, brief, revision)
    assert started.status_code == 202, started.content
    jobs.run_next()
    return client.get(f"/api/briefs/{brief.id}/draft/check/{started.json()['id']}").json()


def _draft(client, brief) -> dict:
    return client.get(f"/api/briefs/{brief.id}").json()["draft"]


def test_a_check_keeps_the_labels_and_never_touches_the_content_score(owner, brief):
    before = Draft.objects.get(brief=brief)
    assert _draft(owner, brief)["ai_check"] is None
    done = _check(owner, brief)
    assert (done["status"], done["checked"], done["error"]) == ("done", True, "")
    kept = _draft(owner, brief)["ai_check"]
    assert kept["ticks"][TEXTS[0]]["label"] == "covered"
    assert kept["ticks"][TEXTS[1]] == {"label": "missing", "quotes": []}
    assert (kept["model"], kept["revision"]) == (ai_check.MODEL, 1)
    after = Draft.objects.get(brief=brief)
    assert (after.score, after.revision, after.doc, after.updated) == (
        before.score,
        before.revision,
        before.doc,
        before.updated,
    )


def test_the_scorer_is_told_which_product_a_fact_is_about(brief):
    brief.data["ai"]["facts"][0]["about"] = "Acme A1"
    sent = aicheck._input(brief, None, {})["facts"]
    assert sent[0]["about"] == "Acme A1" and "about" not in sent[1]


def test_a_failed_request_is_never_read_as_missing_and_keeps_the_old_labels(owner, brief, model):
    _check(owner, brief)
    old = _draft(owner, brief)["ai_check"]
    changed = json.loads(json.dumps(DOC).replace("with flour", "with rye flour"))
    send(owner, "put", f"/api/briefs/{brief.id}/draft", {"doc": changed, "revision": 1})
    model.fail = lambda body: answers.AnswerError(
        "DataForSEO request failed: ReadTimeout", maybe_charged=True
    )
    failed = _check(owner, brief, revision=2)
    assert (failed["status"], failed["error"]) == ("failed", jobs.CHECK_FAILED)
    assert _draft(owner, brief)["ai_check"] == old


def test_one_request_of_many_failing_fails_the_check(owner, brief, model):
    model.fail = lambda body: (
        answers.AnswerError("refused", maybe_charged=True) if TEXTS[5] in json.dumps(body) else None
    )
    with pytest.raises(ai_check.CheckError):
        aicheck.check(brief, {"doc": DOC}, lambda: None)


def test_a_fact_the_model_leaves_out_is_asked_alone_then_is_missing(brief, model):
    model.says = {TEXTS[1]: "SILENT"}
    rounds = []
    found = aicheck.check(brief, {"doc": DOC}, lambda: rounds.append(1))
    assert found[TEXTS[1]] == {"label": "missing", "quotes": []}
    assert len(rounds) == ai_check.ROUNDS


def test_the_same_text_is_paid_for_once_and_never_kept_in_the_cache(brief, model):
    aicheck.check(brief, {"doc": DOC}, lambda: None)
    paid = len(model.bodies)
    aicheck.check(brief, {"doc": DOC}, lambda: None)
    assert len(model.bodies) == paid
    for path in cache.cache_dir().rglob("*"):
        if path.is_file() and ai_check.KIND in str(path):
            assert FED not in path.read_bytes().decode("utf-8", "ignore")


def test_an_empty_reply_is_a_failure_and_is_not_kept(brief, model, monkeypatch):
    monkeypatch.setattr(answers, "_post", lambda *a, **k: {"result": [{"items": []}]})
    with pytest.raises(ai_check.CheckError):
        aicheck.check(brief, {"doc": DOC}, lambda: None)
    monkeypatch.setattr(answers, "_post", model)
    assert aicheck.check(brief, {"doc": DOC}, lambda: None)[TEXTS[0]]["label"] == "covered"


def test_a_comment_in_a_reply_is_never_kept(brief, model):
    model.says = {TEXTS[0]: f"C 1, 2 because the draft says {FED} on 0412345678"}
    found = aicheck.check(brief, {"doc": DOC}, lambda: None)
    assert found[TEXTS[0]]["label"] == "covered" and found[TEXTS[0]]["quotes"]
    kept = [p.read_text() for p in cache.cache_dir().rglob("*") if p.is_file() and ai_check.KIND in str(p)]
    assert kept and not any("sourdough" in k or "0412345678" in k for k in kept)


def test_a_reply_keeps_only_lines_that_were_shown():
    reply = "A C 1, 3-5 and 7\nSure, here you go: 12\nB: X 2, 12-34-56 (about the 7 dogs)\nC M\n0412 345 678"
    assert ai_check._marks(reply, 8) == "A C 1, 3-5, 7\nB X 2\nC M"
    assert ai_check._marks("A C 6-99", 8) == "A C 6-8"


def test_a_fact_that_once_could_not_be_asked_about_is_never_missing_without_a_label(brief, model):
    model.says = {TEXTS[5]: "SILENT"}
    failed = []

    def once(body):
        if not failed and TEXTS[5] in json.dumps(body):
            failed.append(1)
            return answers.AnswerError("lost", maybe_charged=True)

    model.fail = once
    with pytest.raises(ai_check.CheckError):
        aicheck.check(brief, {"doc": DOC}, lambda: None)


def test_a_long_check_asks_whether_to_go_on_before_each_handful(brief, model, monkeypatch):
    monkeypatch.setattr(ai_check, "REQUESTS_AT_ONCE", 1)
    asked = []

    def stop():
        asked.append(len(model.bodies))
        if len(asked) == 2:
            raise jobs.Gone

    with pytest.raises(jobs.Gone):
        aicheck.check(brief, {"doc": DOC}, stop)
    assert asked == [0, 1] and len(model.bodies) == 1


def test_a_draft_saved_again_before_the_check_starts_is_not_sent(owner, brief, model):
    started = _start(owner, brief).json()
    changed = json.loads(json.dumps(DOC).replace("with flour", "with rye flour"))
    send(owner, "put", f"/api/briefs/{brief.id}/draft", {"doc": changed, "revision": 1})
    jobs.run_next()
    job = Job.objects.get(id=started["id"])
    assert job.status == Job.Status.FAILED and model.bodies == []
    assert owner.get(f"/api/briefs/{brief.id}/draft/check/{job.id}").json()["error"] == jobs.CHECK_MOVED

    # A second press while one waits moves it to the draft as it is now.
    first = _start(owner, brief, revision=2).json()
    send(owner, "put", f"/api/briefs/{brief.id}/draft", {"doc": DOC, "revision": 2})
    assert _start(owner, brief, revision=3).json()["id"] == first["id"]
    jobs.run_next()
    assert _draft(owner, brief)["ai_check"]["revision"] == 3


def test_no_more_pages_are_paid_for_than_the_budget_was_asked_about(owner, brief, model):
    model.fail = lambda body: answers.AnswerError("refused", maybe_charged=True)
    sent = []
    aicheck.check_pages(brief, lambda: sent.append(1), most=2)
    # Once before each page is read, and once before its facts are sent.
    assert len(sent) == 4
    model.fail = lambda body: None

    _start(owner, brief)
    Job.objects.filter(kind="check_draft").update(
        payload={**Job.objects.get(kind="check_draft").payload, "pages": 0}
    )
    jobs.run_next()
    brief.refresh_from_db()
    assert brief.draft.ai_check is not None and brief.ai_pages is None


def test_a_fact_new_since_the_check_is_nobodys_word_and_makes_it_out_of_date(owner, brief):
    _check(owner, brief)
    brief.refresh_from_db()
    assert not aicheck.out_of_date(brief, brief.draft, aicheck.check_of(brief, brief.draft))
    brief.data["ai"]["facts"] = [*FACTS, {**FACTS[0], "text": "Weigh the flour in grams."}]
    assert aicheck.out_of_date(brief, brief.draft, aicheck.check_of(brief, brief.draft))
    new = [p for p in aicheck.score_of(brief, brief.draft)["points"] if "Weigh the flour" in p["lead"]]
    assert [(p["state"], p["by"]) for p in new] == [("missing", None)]


def test_the_average_is_worked_out_again_when_a_facts_backing_changes(owner, brief):
    _check(owner, brief)
    brief.refresh_from_db()
    assert aicheck.pages_of(brief) is not None
    brief.data["ai"]["facts"] = [{**FACTS[0], "samples": SAMPLES[:3]}, *FACTS[1:]]
    assert aicheck.pages_of(brief) is None


def test_the_ranking_pages_are_checked_once_and_again_when_the_facts_change(owner, brief, model):
    assert aicheck.pages_to_check(brief) == 4
    _check(owner, brief)
    brief.refresh_from_db()
    rows = owner.get(f"/api/briefs/{brief.id}").json()["ai_pages"]
    assert [r["url"] for r in rows] == URLS[: len(rows)] and len(rows) == 4
    assert scorer.ai_average(rows)["pages"] == 4
    assert aicheck.pages_to_check(brief) == 0
    paid = len(model.bodies)
    _check(owner, brief)
    assert len(model.bodies) == paid

    brief.data["ai"]["facts"] = FACTS[1:]
    brief.save(update_fields=["data"])
    assert owner.get(f"/api/briefs/{brief.id}").json()["ai_pages"] is None


def test_a_page_that_would_cost_money_to_read_is_left_out(owner, brief, monkeypatch):
    def fetch(url, before_paying, **_):
        if url == URLS[0]:
            before_paying()
        return Fetched(url, url, "direct", None)

    monkeypatch.setattr(aicheck, "fetch", fetch)
    assert _check(owner, brief)["status"] == "done"
    assert URLS[0] not in [r["url"] for r in owner.get(f"/api/briefs/{brief.id}").json()["ai_pages"]]


def test_trouble_with_the_ranking_pages_never_spoils_the_drafts_check(owner, brief, monkeypatch):
    def broken(*_, **__):
        raise RuntimeError("odd page")

    monkeypatch.setattr(aicheck, "check_pages", broken)
    assert _check(owner, brief)["status"] == "done"
    assert _draft(owner, brief)["ai_check"] is not None
    assert owner.get(f"/api/briefs/{brief.id}").json()["ai_pages"] is None


def test_too_few_pages_because_checks_failed_are_tried_again_next_time(brief, model):
    model.fail = lambda body: answers.AnswerError("refused", maybe_charged=True)
    assert aicheck.check_pages(brief, lambda: None) is None
    model.fail = lambda body: None
    assert len(aicheck.check_pages(brief, lambda: None)["pages"]) == 4


def test_a_check_is_refused_when_it_could_say_nothing(owner, brief, monkeypatch):
    assert _start(owner, brief, revision=0).status_code == 409

    def why(**changes) -> str:
        Brief.objects.filter(id=brief.id).update(**changes)
        reply = _start(owner, brief)
        assert reply.status_code == 409, reply.content
        Brief.objects.filter(id=brief.id).update(language="en", data=brief.data, status=Brief.Status.READY)
        return reply.json()["detail"]

    assert why(language="de") == aicheck.ENGLISH_ONLY
    assert why(data={**brief.data, "ai": None}) == aicheck.NO_FACTS
    assert why(data={**brief.data, "ai": {"facts": FACTS[:4], "samples": SAMPLES}}) == aicheck.FEW_FACTS
    assert why(status=Brief.Status.BUILDING) == aicheck.NOT_READY
    Draft.objects.filter(brief=brief).update(words=0)
    assert why() == aicheck.NO_TEXT
    monkeypatch.delenv("DATAFORSEO_LOGIN")
    assert "DataForSEO" in why()
    assert owner.get(f"/api/briefs/{brief.id}").json()["can_check"] is False
    assert not Job.objects.filter(kind="check_draft").exists()


def test_a_second_press_joins_the_check_already_going(owner, brief):
    first, second = _start(owner, brief).json(), _start(owner, brief).json()
    assert first["id"] == second["id"]


def test_a_press_after_a_save_gets_its_own_check_once_the_first_has_started(owner, brief):
    first = _start(owner, brief).json()
    Job.objects.filter(id=first["id"]).update(status=Job.Status.RUNNING)
    send(owner, "put", f"/api/briefs/{brief.id}/draft", {"doc": DOC, "revision": 1})
    second = _start(owner, brief, revision=2).json()
    assert second["id"] != first["id"]
    # Pressed again, it joins the newer one.
    assert _start(owner, brief, revision=2).json()["id"] == second["id"]


def test_a_rebuild_during_a_check_stops_it_before_the_pages_are_paid_for(owner, brief, model, monkeypatch):
    real = aicheck.check

    def rebuilt(*args):
        found = real(*args)
        other = {**brief.data, "ai": {"facts": [{**f, "text": f"New: {f['text']}"} for f in FACTS]}}
        Brief.objects.filter(id=brief.id).update(data=other)
        return found

    monkeypatch.setattr(aicheck, "check", rebuilt)
    monkeypatch.setattr(aicheck, "check_pages", lambda *a: pytest.fail("paid for pages of the old brief"))
    done = _check(owner, brief)
    assert (done["status"], done["checked"], done["error"]) == ("failed", False, jobs.CHECK_REBUILT)
    assert Draft.objects.get(brief=brief).ai_check is None


def test_a_rebuild_while_the_pages_are_checked_stops_paying_for_them(owner, brief, model, monkeypatch):
    monkeypatch.setattr(ai_check, "REQUESTS_AT_ONCE", 1)

    def rebuilt(body):
        # The draft's own labels are saved by the time a ranking page is asked about.
        if Draft.objects.get(brief=brief).ai_check and not sent:
            sent.append(len(model.bodies))
            other = {**brief.data, "ai": {"facts": FACTS[1:], "samples": SAMPLES}}
            Brief.objects.filter(id=brief.id).update(data=other)

    sent = []
    model.fail = rebuilt
    done = _check(owner, brief)
    assert (done["status"], done["checked"]) == ("done", True)
    assert sent and len(model.bodies) == sent[0]
    assert Brief.objects.get(id=brief.id).ai_pages is None


def test_a_requeued_check_moved_to_a_newer_draft_does_not_pass_for_checked(owner, brief):
    first = _start(owner, brief).json()
    Job.objects.filter(id=first["id"]).update(result={"checked": True})
    assert _start(owner, brief).json()["checked"] is True
    send(owner, "put", f"/api/briefs/{brief.id}/draft", {"doc": DOC, "revision": 1})
    _start(owner, brief, revision=2)
    status = owner.get(f"/api/briefs/{brief.id}/draft/check/{first['id']}").json()
    assert (status["status"], status["checked"]) == ("queued", False)


def test_an_attempt_cut_short_after_the_labels_goes_on_with_the_pages(owner, brief, model, monkeypatch):
    real = aicheck.check_pages
    started = _start(owner, brief).json()

    def lost(*args):
        raise jobs.LeaseLost

    monkeypatch.setattr(aicheck, "check_pages", lost)
    jobs.run_next()
    send(owner, "put", f"/api/briefs/{brief.id}/draft", {"doc": DOC, "revision": 1})
    Job.objects.filter(id=started["id"]).update(status=Job.Status.QUEUED)
    monkeypatch.setattr(aicheck, "check_pages", real)
    monkeypatch.setattr(aicheck, "check", _never_the_draft(aicheck.check))
    jobs.run_next()
    status = owner.get(f"/api/briefs/{brief.id}/draft/check/{started['id']}").json()
    assert (status["status"], status["checked"], status["error"]) == ("done", True, "")
    assert Brief.objects.get(id=brief.id).ai_pages["pages"]
    assert _draft(owner, brief)["ai_check"]["revision"] == 1


def _never_the_draft(check):
    def pages_only(brief, text, before_send):
        assert "doc" not in text, "the draft was checked again"
        return check(brief, text, before_send)

    return pages_only


def test_a_check_that_fails_after_the_labels_still_says_they_are_saved(owner, brief, monkeypatch):
    def refused(*args):
        raise jobs.JobFailed(jobs.NO_ACCESS)

    monkeypatch.setattr(aicheck, "check_pages", refused)
    done = _check(owner, brief)
    assert (done["status"], done["checked"], done["error"]) == ("failed", True, jobs.NO_ACCESS)


def test_a_press_after_a_rebuild_does_not_join_a_check_of_the_old_facts(owner, brief):
    first = _start(owner, brief).json()
    Job.objects.filter(id=first["id"]).update(status=Job.Status.RUNNING, result={"checked": True})
    other = {
        **brief.data,
        "ai": {"facts": FACTS[1:] + [{**FACTS[0], "text": "Use filtered water."}], "samples": SAMPLES},
    }
    Brief.objects.filter(id=brief.id).update(data=other)
    second = _start(owner, brief).json()
    assert second["id"] != first["id"] and second["checked"] is False


def test_pages_that_could_not_be_read_are_left_for_a_day(owner, brief, monkeypatch):
    monkeypatch.setattr(aicheck, "fetch", lambda url, **_: Fetched(url, None, "none", "timed out"))
    assert _check(owner, brief)["status"] == "done"
    brief.refresh_from_db()
    assert aicheck.pages_of(brief) == [] and aicheck.pages_to_check(brief) == 0
    later = timezone.now() + aicheck.READ_AGAIN_AFTER
    monkeypatch.setattr(aicheck.timezone, "now", lambda: later)
    assert aicheck.pages_of(brief) is None and aicheck.pages_to_check(brief) == 4


def test_only_a_few_unreadable_pages_are_tried(brief, monkeypatch):
    rows = [{"url": f"https://site{n}.example/", "rank": n, "excluded": None} for n in range(30)]
    brief.data["competitors"] = rows
    monkeypatch.setattr(aicheck, "fetch", lambda url, **_: Fetched(url, None, "none", "timed out"))
    alive = []
    aicheck.check_pages(brief, lambda: alive.append(1))
    assert len(alive) == 2 * aicheck.PAGES


def test_no_page_is_paid_for_when_there_can_be_no_average(owner, brief, model):
    brief.data["competitors"] = brief.data["competitors"][:2]
    brief.save(update_fields=["data"])
    assert aicheck.pages_to_check(brief) == 0
    assert _check(owner, brief)["status"] == "done"
    assert owner.get(f"/api/briefs/{brief.id}").json()["ai_pages"] == []


def test_checks_have_worker_threads_unless_there_are_none(monkeypatch):
    from briefs.management.commands import runworker

    started, main = [], []
    monkeypatch.setattr(runworker, "work_on_imports", lambda kinds=jobs.QUICK_KINDS: started.append(kinds))
    monkeypatch.setattr(runworker, "work", lambda kinds, once, skip=(): main.append(skip))
    monkeypatch.setattr(runworker, "call_command", lambda *_: None)
    call_command("runworker", check_threads=2)
    assert started.count(jobs.CHECK_KINDS) == 2 and "check_draft" in main[0]
    started.clear()
    call_command("runworker", check_threads=0)
    assert jobs.CHECK_KINDS not in started and "check_draft" not in main[1]


def test_what_the_draft_cost_is_recorded_before_the_pages_are_checked(owner, brief, monkeypatch):
    monkeypatch.setattr(answers, "_post", _charging(answers._post))
    seen = []
    monkeypatch.setattr(aicheck, "check_pages", lambda *a: seen.append(CostRecord.objects.count()))
    before = CostRecord.objects.count()
    _check(owner, brief)
    assert seen and seen[0] > before


def _charging(post):
    def paid(*args, **kwargs):
        meter.charge(meter.ANSWERS, "dataforseo", 0.001, "check")
        return post(*args, **kwargs)

    return paid


def test_a_check_goes_through_the_budget(owner, brief, monkeypatch):
    asked = []

    def guard(workspace, user_id, estimate, over):
        asked.append((estimate, over))

    monkeypatch.setattr(budget, "guard", guard)
    _start(owner, brief, query="?over_budget=true")
    assert asked == [(budget.CHECK_FACT_USD * len(FACTS) * 5, True)]


def test_labels_made_on_an_older_draft_never_replace_newer_ones(owner, brief, monkeypatch):
    newer = {"ticks": {}, "model": "m", "revision": 9, "at": timezone.now().isoformat()}
    real = aicheck.check

    def overtaken(*args):
        Draft.objects.filter(brief=brief).update(ai_check=newer)
        return real(*args)

    monkeypatch.setattr(aicheck, "check", overtaken)
    _check(owner, brief)
    assert Draft.objects.get(brief=brief).ai_check == newer


def test_someone_who_lost_access_stops_the_check_before_it_is_paid_for(owner, brief, model):
    alex, alex_id = member(owner)
    started = _start(alex, brief)
    assert started.status_code == 202
    remove(alex_id, Workspace.objects.get().organisation_id)
    jobs.run_next()
    assert Job.objects.get(id=started.json()["id"]).status == Job.Status.FAILED
    assert model.bodies == []


def test_a_guest_can_choose_but_cannot_start_a_paid_check(owner, brief):
    workspace = brief.workspace
    guest = _signed_in_user(workspace, "gus@example.com", "guest")
    membership = Membership.objects.get(user__email="gus@example.com")
    WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role="guest")
    BriefAssignment.objects.create(workspace=workspace, brief=brief, membership=membership)
    assert guest.get(f"/api/briefs/{brief.id}").json()["can_check"] is False
    assert _start(guest, brief).status_code == 403
    path = f"/api/briefs/{brief.id}/draft/facts/choice"
    assert _choose(guest, path, TEXTS[:1], "covered").status_code == 200


# --- the writer's own say ------------------------------------------------------


def _choose(client, path, facts, choice):
    return send(client, "put", path, {"facts": facts, "choice": choice})


def test_a_choice_is_kept_both_ways_survives_a_check_and_can_be_taken_back(owner, brief):
    path = f"/api/briefs/{brief.id}/draft/facts/choice"
    assert _choose(owner, path, TEXTS[:2], "missing").json() == {
        "facts_ticked": [],
        "facts_missing": TEXTS[:2],
    }
    _check(owner, brief)
    assert _draft(owner, brief)["facts_missing"] == TEXTS[:2]
    assert _choose(owner, path, TEXTS[1:3], "covered").json() == {
        "facts_ticked": TEXTS[1:3],
        "facts_missing": TEXTS[:1],
    }
    assert _choose(owner, path, TEXTS[:3], None).json() == {"facts_ticked": [], "facts_missing": []}
    assert _choose(owner, path, ["Not a fact of this brief."], "covered").status_code >= 400
    assert _choose(owner, path, TEXTS[:1], "contradicted").status_code == 422


def test_a_link_that_can_edit_can_choose_and_one_that_cannot_can_only_look(owner, brief, client):
    _check(owner, brief)
    for can_edit, status in ((True, 200), (False, 403)):
        made = send(owner, "post", f"/api/briefs/{brief.id}/links", {"can_edit": can_edit})
        assert made.status_code in (200, 201), made.content
        token = made.json()["token"]
        seen = client.get(f"/api/shared/{token}").json()
        assert seen["draft"]["ai_check"]["ticks"] and len(seen["ai_pages"]) == 4
        assert seen["ai_weights"] == {"coverage": 70, "opening": 20, "quotable": 10}
        assert (
            _choose(client, f"/api/shared/{token}/draft/facts/choice", TEXTS[:1], "missing").status_code
            == status
        )
    assert ShareLink.objects.count() == 2


def test_a_duplicate_takes_the_choices_and_not_the_labels(owner, brief):
    _check(owner, brief)
    _choose(owner, f"/api/briefs/{brief.id}/draft/facts/choice", TEXTS[:1], "missing")
    copy = send(owner, "post", f"/api/briefs/{brief.id}/duplicate").json()
    assert (copy["draft"]["facts_missing"], copy["draft"]["ai_check"]) == (TEXTS[:1], None)
    # The pages are the brief's, already paid for.
    assert len(copy["ai_pages"]) == 4


def test_labels_for_facts_a_rebuild_dropped_are_left_out(owner, brief):
    _check(owner, brief)
    brief.refresh_from_db()
    brief.data["ai"]["facts"] = FACTS[1:]
    brief.save(update_fields=["data"])
    assert list(_draft(owner, brief)["ai_check"]["ticks"]) == TEXTS[1:]
    brief.data["ai"]["facts"] = [{**FACTS[0], "text": "Something new."}]
    brief.save(update_fields=["data"])
    assert _draft(owner, brief)["ai_check"] is None


# --- the split, and the public API ---------------------------------------------


def test_a_changed_split_applies_to_the_score_at_once_with_no_new_check(owner, brief, model):
    _check(owner, brief)
    before = aicheck.score_of(brief, Draft.objects.get(brief=brief))
    paid = len(model.bodies)
    split = {"coverage": 100, "opening": 0, "quotable": 0}
    saved = send(owner, "put", "/api/settings", {"ai_score_split": split})
    assert saved.status_code == 200, saved.content
    assert saved.json()["ai_score_split"] == split
    assert saved.json()["score_split"] == {"coverage": 65, "usage": 10, "structure": 25}
    fresh = Brief.objects.get(id=brief.id)
    after = aicheck.score_of(fresh, fresh.draft)
    assert after["score"] == round(100 * before["coverage"]) != before["score"]
    assert len(model.bodies) == paid
    bad = {"coverage": 100, "opening": 10, "quotable": 0}
    assert send(owner, "put", "/api/settings", {"ai_score_split": bad}).status_code == 400


def test_the_default_split_is_the_scorers(owner, brief):
    asked = aicheck._input(brief, {}, {})
    without = {k: v for k, v in asked.items() if k != "weights"}
    assert scorer.ai_score(without, {"doc": DOC})["weights"] == brief.workspace.ai_split()


def test_the_public_api_reads_the_score_and_never_starts_a_check(owner, brief, client, model):
    _, secret = ApiToken.issue(brief.workspace, "docs", User.objects.get())
    path = f"/api/v1/briefs/{brief.id}/ai-score"

    def read() -> dict:
        reply = client.get(path, headers={"Authorization": f"Bearer {secret}"})
        assert reply.status_code == 200, reply.content
        return reply.json()

    first = read()
    assert (first["score"], first["why"], first["checked_at"]) == (None, "unchecked", None)
    assert model.bodies == []
    _check(owner, brief)
    paid = len(model.bodies)
    got = read()
    assert isinstance(got["score"], int) and got["ranking_pages"]["pages"] == 4
    assert (got["points"][0]["state"], got["points"][0]["by"], got["out_of_date"]) == (
        "covered",
        "model",
        False,
    )
    # Setting a fact aside marks its point and moves no number.
    assert not any(p["ignored"] for p in got["points"])
    aside = got["points"][0]["text"]
    reply = send(
        owner, "put", f"/api/briefs/{brief.id}/draft/facts/ignored", {"facts": [aside], "ignored": True}
    )
    assert reply.status_code == 200, reply.content
    marked = read()
    assert [p["text"] for p in marked["points"] if p["ignored"]] == [aside]
    for p in marked["points"]:
        p["ignored"] = False
    assert marked == got
    changed = json.loads(json.dumps(DOC).replace("with flour", "with rye flour"))
    send(owner, "put", f"/api/briefs/{brief.id}/draft", {"doc": changed, "revision": 1})
    assert read()["out_of_date"] is True
    assert len(model.bodies) == paid


def test_an_offer_or_a_prompt_in_an_answer_is_never_a_fact():
    said = answers.claims(
        "Brush your dog every week.\n\nIf you tell me about the house, I can give you a closer estimate.\n\n"
        "Build a checklist to help me fall asleep faster.\n\n"
        "If you'd like to share your postcode and the size of the house—I can find local rates.\n\n"
        "Plan the week -> Help me build a feeding plan for the week.\n\n"
        "If you can press the soil, it is ready."
    )
    assert said == ["Brush your dog every week.", "If you can press the soil, it is ready."]


@pytest.mark.parametrize(
    "fact",
    [
        'End the email with "Let me know if you have any questions" so the reader knows what to do.',
        "Ask the interviewer “Can you tell me about the team?” to show interest in the job.",
        'Children learn to say "help me" at around 18 to 24 months of age.',
        'The song "Tell Me" reached number one in 2007.',
        "If you have type 2 diabetes, class I will usually be the safer choice of drug.",
        "If you have a bad burn class I will usually heal within a week.",
        "Tell me about yourself: Give a two-minute summary of your current role.",
        "Tell me about your biggest weakness: Name one that you are working on.",
        "Common questions include: Tell me about yourself and why you want the job.",
        "Help Me Grow is a free programme that links families to services.",
        "Write down one habit that will help me reach the goal.",
    ],
)
def test_a_fact_that_quotes_words_said_to_someone_is_kept(fact):
    assert answers.claims(fact) == [fact]


@pytest.mark.parametrize(
    "offer",
    [
        "If you want I can compare the top three models.",
        "If you share your postcode I can find local rates.",
        "If you provide your measurements I'll calculate how much paint you need.",
        "You can also tell me the size of the room for an exact figure.",
        "For an exact figure please tell me the room size.",
        "Let me know the following details: the size, the soil and the slope.",
        "That will help me recommend the safest treatment.",
    ],
)
def test_an_offer_without_a_comma_is_never_a_fact(offer):
    assert answers.claims(offer) == []


def test_an_old_finished_check_is_cleared_when_a_new_one_starts(owner, brief):
    _check(owner, brief)
    Job.objects.filter(kind="check_draft").update(finished=timezone.now() - timedelta(days=2))
    started = _start(owner, brief).json()
    assert [str(j.id) for j in Job.objects.filter(kind="check_draft")] == [started["id"]]
