"""Google's related searches, offered as keywords to also cover while the pages are chosen (decision 0101)."""

from decimal import Decimal

import pytest
from django.core.management import call_command
from django.test import Client

from accounts.models import User, Workspace
from briefs.models import Brief, Job
from engine import build as build_mod
from engine import serp
from publicapi.models import ApiToken
from usage import budget
from usage.models import Budget

from .helpers import send

pytestmark = pytest.mark.django_db(transaction=True)

KEYWORD = "sourdough starter"
RELATED = ["Sourdough Starter", "Rye Starter", "sourdough recipe", "rye  starter", "x" * 121]

SEARCH = serp.search  # the real one, before a test replaces it


@pytest.fixture
def searches(monkeypatch):
    """Each keyword's search finds five sites of its own. Set `fail` to have one keyword's search fail."""
    asked: list[str] = []
    state = {"asked": asked, "fail": None}

    def search(keyword, country, language, device, depth, **_):
        asked.append(keyword)
        if state["fail"] == keyword:
            raise serp.SerpError("DataForSEO: no results")
        name = keyword.replace(" ", "-")
        results = [
            serp.SerpResult(r, f"https://{name}{r}.example/", f"{name}{r}.example", f"T{r}", "")
            for r in range(1, 6)
        ]
        related = RELATED if keyword == KEYWORD else ["not offered"]
        return serp.Serp(keyword, country, language, device, results, [], related, True)

    monkeypatch.setattr(build_mod.serp, "search", search)
    return state


def url(keyword: str, rank: int) -> str:
    return f"https://{keyword.replace(' ', '-')}{rank}.example/"


@pytest.fixture
def choosing(owner, searches) -> str:
    made = send(owner, "post", "/api/briefs", {"keyword": KEYWORD, "choose_pages": True})
    call_command("runworker", "--once")
    return made.json()["id"]


def ticked(brief: dict) -> set[str]:
    return {f["url"] for f in brief["found"] if f["ticked"]}


def test_the_related_searches_are_offered_without_what_is_covered(owner, choosing):
    brief = owner.get(f"/api/briefs/{choosing}").json()
    assert brief["status"] == "choosing"
    # Not the keyword itself, a repeat, or one longer than a keyword can be.
    assert brief["related"] == ["rye starter", "sourdough recipe"]


def test_a_picked_search_adds_its_results_and_keeps_the_ticks(owner, choosing, searches):
    # Two unticked, and fewer than a build needs: more pages are on their way.
    mine = [url(KEYWORD, 2), url(KEYWORD, 4)]
    asked = send(owner, "post", f"/api/briefs/{choosing}/also", {"also": ["rye starter"], "urls": mine})
    assert asked.status_code == 200, asked.content
    assert asked.json()["status"] == "queued" and asked.json()["also"] == ["rye starter"]
    call_command("runworker", "--once")
    brief = owner.get(f"/api/briefs/{choosing}").json()
    assert brief["status"] == "choosing" and brief["error"] == ""
    assert brief["related"] == ["sourdough recipe"]
    # The new keyword's pages start as a build would read them.
    assert ticked(brief) == {*mine, *(url("rye starter", r) for r in range(1, 6))}
    # A second round keeps the choice made in the first.
    mine = [url(KEYWORD, 2), url("rye starter", 1)]
    send(owner, "post", f"/api/briefs/{choosing}/also", {"also": ["sourdough recipe"], "urls": mine})
    call_command("runworker", "--once")
    brief = owner.get(f"/api/briefs/{choosing}").json()
    assert ticked(brief) == {*mine, *(url("sourdough recipe", r) for r in range(1, 6))}
    assert brief["also"] == ["rye starter", "sourdough recipe"] and brief["related"] == []


def test_a_failed_search_goes_back_to_choosing_with_what_was_there(owner, choosing, searches):
    before = owner.get(f"/api/briefs/{choosing}").json()
    mine = [url(KEYWORD, 1), url(KEYWORD, 3), url(KEYWORD, 5)]
    searches["fail"] = "rye starter"
    send(owner, "post", f"/api/briefs/{choosing}/also", {"also": ["rye starter"], "urls": mine})
    call_command("runworker", "--once")
    after = owner.get(f"/api/briefs/{choosing}").json()
    assert after["status"] == "choosing"
    assert 'searching for "rye starter"' in after["error"]
    assert after["also"] == [] and after["related"] == before["related"]
    assert [f["url"] for f in after["found"]] == [f["url"] for f in before["found"]]
    assert ticked(after) == set(mine)
    # Picking pages from there still works, and clears the error.
    picked = send(owner, "post", f"/api/briefs/{choosing}/pages", {"urls": mine}).json()
    assert picked["status"] == "queued" and picked["error"] == "" and picked["related"] == []


def test_a_crash_goes_back_to_choosing_too(owner, choosing, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    send(owner, "post", f"/api/briefs/{choosing}/also", {"also": ["rye starter"]})
    monkeypatch.setattr(build_mod, "find_more_pages", broken)
    call_command("runworker", "--once")
    brief = Brief.objects.get(id=choosing)
    assert brief.status == "choosing" and brief.also == [] and brief.error and brief.found
    assert Job.objects.order_by("created").last().status == "failed"


def test_only_offered_searches_and_listed_pages_are_taken(owner, choosing):
    path = f"/api/briefs/{choosing}/also"
    assert send(owner, "post", path, {"also": []}).status_code == 400
    assert send(owner, "post", path, {"also": ["banana bread"]}).status_code == 400
    elsewhere = {"also": ["rye starter"], "urls": ["https://elsewhere.example/"]}
    assert send(owner, "post", path, elsewhere).status_code == 400
    assert send(owner, "post", path, {"also": ["rye starter"]}).status_code == 200
    # Already searching.
    assert send(owner, "post", path, {"also": ["sourdough recipe"]}).status_code == 409


def test_the_budget_is_asked_about_the_new_searches_alone(owner, choosing):
    Budget.objects.create(workspace=Workspace.objects.get(), usd=Decimal("0"))
    asked = send(owner, "post", f"/api/briefs/{choosing}/also", {"also": ["rye starter", "sourdough recipe"]})
    assert asked.status_code == 409
    assert asked.json()["budget"]["estimate"] == float(2 * budget.SEARCH_USD)
    assert Brief.objects.get(id=choosing).status == "choosing"
    path = f"/api/briefs/{choosing}/also?over_budget=true"
    assert send(owner, "post", path, {"also": ["rye starter"]}).status_code == 200


def test_only_the_new_keyword_is_searched_whatever_the_cache_holds(owner, choosing, monkeypatch):
    """The accepted job, run with the real search, an empty cache and a stand-in for the paid request."""
    monkeypatch.setattr(serp, "search", SEARCH)
    before = owner.get(f"/api/briefs/{choosing}").json()["found"]
    bought = []
    # One result is new, and one is listed already.
    items = [{"type": "organic", "url": u} for u in ("https://new.example/", url(KEYWORD, 2))]

    def request(keyword, country, language, device, depth, ai_overview):
        bought.append((keyword, ai_overview))
        return {"result": [{"items": items}]}

    monkeypatch.setattr(serp, "_request", request)
    mine = [url(KEYWORD, 1), url(KEYWORD, 3)]
    send(owner, "post", f"/api/briefs/{choosing}/also", {"also": ["rye starter"], "urls": mine})
    call_command("runworker", "--once")
    # The AI Overview is the main keyword's alone.
    assert bought == [("rye starter", False)]
    after = owner.get(f"/api/briefs/{choosing}").json()["found"]
    # Every page that was listed still is, the unticked ones too.
    assert [f["url"] for f in after[: len(before)]] == [f["url"] for f in before]
    assert ticked({"found": after}) == {*mine, "https://new.example/"}
    assert after[-1]["note"] == f'Already listed under "{KEYWORD}"' and not after[-1]["choosable"]


def test_the_public_api_gives_the_list_and_takes_the_choice(owner, choosing):
    _, secret = ApiToken.issue(Workspace.objects.get(), "t", User.objects.get())
    bearer = {"Authorization": f"Bearer {secret}"}
    path = f"/api/v1/briefs/{choosing}"
    assert Client().get(path, headers=bearer).json()["related"] == ["rye starter", "sourdough recipe"]
    body = {"also": ["rye starter"], "urls": [url(KEYWORD, 1)]}
    sent = Client().post(f"{path}/also", body, content_type="application/json", headers=bearer)
    assert sent.status_code == 200, sent.content
    call_command("runworker", "--once")
    brief = Client().get(path, headers=bearer).json()
    assert brief["status"] == "choosing" and brief["related"] == ["sourdough recipe"]
    assert url(KEYWORD, 1) in ticked(brief) and url(KEYWORD, 2) not in ticked(brief)
