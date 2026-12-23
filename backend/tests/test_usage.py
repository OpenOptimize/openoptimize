"""Cost per call, per brief, per person and per month, and the monthly budget (decision 0050).

Every outside service is a fake that answers with the fixtures' recorded shapes and costs.
No test makes a paid call.
"""

from __future__ import annotations

import json
import time
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from accounts.models import BriefAssignment, Membership, User, Workspace, WorkspaceAccess
from briefs import jobs
from briefs.models import Brief, Draft
from engine import answers, fetch, meter, serp
from engine import build as build_mod
from publicapi.models import ApiToken
from usage import budget
from usage.models import Budget, CostRecord

from .helpers import member_of, send
from .pages import URLS, pages
from .test_answers import FakeDataForSEO

FIXTURES = Path(__file__).parent / "fixtures" / "dataforseo"
PAGE = (Path(__file__).parent / "fixtures" / "import-page.html").read_text("utf-8")
PUBLIC = "93.184.216.34"
KEYWORD = "how to make sourdough starter"
SEARCH_COST = 0.006
ANSWERS_COST = (len(answers.ENGINES) * answers.SAMPLES + 1) * 0.004
PASSWORD = "a long enough passphrase"


@pytest.fixture
def keys(monkeypatch):
    # Made-up values: every request is answered by a fake.
    monkeypatch.setenv("DATAFORSEO_LOGIN", "login@example.com")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "not-a-real-key")


class Services(FakeDataForSEO):
    """DataForSEO's search and AI answers, from the fixtures, with what each costs."""

    def __init__(self):
        super().__init__()
        self.searches = 0

    def __call__(self, url, json=None, auth=None, timeout=None):
        if "/serp/google/organic/" in url:
            self.searches += 1
            task = _fixture("organic_with_ai_overview.json")
            data = {"status_code": 20000, "cost": SEARCH_COST, "tasks": [task]}
            return httpx.Response(200, json=data, request=httpx.Request("POST", url))
        return super().__call__(url, json=json, auth=auth, timeout=timeout)


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text("utf-8"))


@pytest.fixture
def services(keys, monkeypatch):
    fake = Services()
    monkeypatch.setattr(httpx, "post", fake)
    return fake


@pytest.fixture
def pages_offline(monkeypatch):
    """The ranking pages read from memory, as they would be from the plain read."""
    by_url = dict(zip(URLS, pages(), strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])


@pytest.fixture
def firecrawl(keys, monkeypatch):
    """A page the plain read cannot get (503), which the paid fallback reads for one credit."""
    sent = []

    async def respond(request):
        sent.append(request.url.path)
        if request.url.path == "/v2/scrape":
            return httpx.Response(
                200, json={"success": True, "data": {"rawHtml": PAGE, "metadata": {"creditsUsed": 1}}}
            )
        return httpx.Response(503)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        fetch.socket, "getaddrinfo", lambda host, port, **_: [(None, None, None, "", (PUBLIC, port))]
    )
    monkeypatch.setattr(
        fetch.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw)
    )
    return sent


def _charges(run) -> list[meter.Charge]:
    seen: list[meter.Charge] = []
    with meter.metering(seen.append):
        run()
    return seen


# --- the engine reports every call --------------------------------------------


def test_a_search_is_charged_once_and_then_recorded_as_a_cache_hit(services):
    first = _charges(lambda: serp.search(KEYWORD, "AU", depth=20, ai_overview=True))
    assert [(c.kind, c.usd, c.cached) for c in first] == [("search", SEARCH_COST, False)]
    again = _charges(lambda: serp.search(KEYWORD, "AU", depth=20))
    assert [(c.kind, c.usd, c.cached) for c in again] == [("search", 0.0, True)]
    assert services.searches == 1


def test_ai_answers_asked_on_threads_are_each_charged_and_cached_ones_cost_nothing(services, pages_offline):
    # The answers are asked on a thread of their own, each on a pool thread: the meter goes with them.
    first = _charges(lambda: build_mod.build(KEYWORD, urls=URLS))
    asked = len(answers.ENGINES) * answers.SAMPLES + 1
    assert len(first) == asked and all(c.kind == "answers" and not c.cached for c in first)
    assert sum(c.usd for c in first) == pytest.approx(ANSWERS_COST)
    again = _charges(lambda: build_mod.build(KEYWORD, urls=URLS))
    assert len(again) == asked and all(c.cached and c.usd == 0 for c in again)


def test_a_paid_page_is_charged_and_reading_it_again_costs_nothing(firecrawl):
    first = _charges(lambda: fetch.fetch("https://article.example/guide"))
    assert [(c.kind, c.provider, c.usd, c.cached) for c in first] == [("pages", "firecrawl", 0.001, False)]
    again = _charges(lambda: fetch.fetch("https://article.example/guide"))
    assert [(c.kind, c.usd, c.cached) for c in again] == [("pages", 0.0, True)]
    assert firecrawl.count("/v2/scrape") == 1


# --- jobs record what they spent ----------------------------------------------


@pytest.fixture
def built_through_search(services, pages_offline, monkeypatch):
    """A build that searches (recorded fake) and asks AI engines, then reads the canned pages."""
    real = build_mod.build

    def searched_build(keyword, country, language, device, progress, still_wanted=lambda: None, **kw):
        serp.search(keyword, country, depth=build_mod.FIRST_DEPTH, ai_overview=True)
        progress("Searched")
        return real(
            keyword, urls=URLS, progress=progress, still_wanted=still_wanted, weights=kw.get("weights")
        )

    monkeypatch.setattr(jobs.engine_build, "build", searched_build)


def _workspace(client: Client) -> Workspace:
    return Workspace.objects.get(id=client.get("/api/session").json()["workspace"]["id"])


def _start(client: Client, keyword: str = KEYWORD, **params) -> dict:
    query = "?" + "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
    made = send(client, "post", f"/api/briefs{query}", {"keyword": keyword, "country": "AU"})
    assert made.status_code == 201, made.content
    return made.json()


pytestmark = pytest.mark.django_db(transaction=True)


def test_a_build_records_each_call_against_its_brief_person_and_month(owner, built_through_search):
    brief = _start(owner)
    call_command("runworker", "--once")
    assert Brief.objects.get(id=brief["id"]).status == Brief.Status.READY
    sam = User.objects.get(email="sam@example.com")
    records = CostRecord.objects.filter(brief_id=brief["id"])
    assert {r.user_id for r in records} == {sam.id} and {r.job_kind for r in records} == {"build_brief"}
    assert {r.brief_keyword for r in records} == {KEYWORD}
    assert records.filter(kind="search").count() == 1
    assert records.filter(kind="answers").count() == len(answers.ENGINES) * answers.SAMPLES + 1

    cost = owner.get(f"/api/briefs/{brief['id']}/cost").json()
    assert cost["total"] == pytest.approx(SEARCH_COST + ANSWERS_COST)
    assert cost["kinds"] == {
        "search": pytest.approx(SEARCH_COST),
        "answers": pytest.approx(ANSWERS_COST),
        "pages": 0,
    }
    assert cost["cached"] == 0

    # Built again: everything comes from the cache, is recorded, and costs nothing more.
    Brief.objects.filter(id=brief["id"]).update(status=Brief.Status.FAILED)
    assert send(owner, "post", f"/api/briefs/{brief['id']}/retry").status_code == 200
    call_command("runworker", "--once")
    again = owner.get(f"/api/briefs/{brief['id']}/cost").json()
    assert again["total"] == pytest.approx(cost["total"])
    assert again["cached"] == cost["calls"] and again["calls"] == 2 * cost["calls"]


def test_usage_sums_the_month_by_brief_and_person_and_lists_earlier_months(owner, built_through_search):
    workspace = _workspace(owner)
    first = _start(owner)
    call_command("runworker", "--once")
    alex = User.objects.create_user("alex@example.com", PASSWORD, name="Alex")
    member_of(alex, workspace.organisation)
    token, _secret = ApiToken.issue(workspace, "Nightly script", alex)
    # Spent earlier: last month, by Alex through a token, on a brief deleted since.
    last_month = budget.month_start() - timedelta(days=3)
    CostRecord.objects.create(
        workspace=workspace,
        at=last_month,
        kind="search",
        provider="dataforseo",
        usd=Decimal("1.5"),
        what="serp: gone (AU)",
        brief_keyword="gone",
        user_id=alex.id,
        token_id=token.id,
    )
    CostRecord.objects.create(
        workspace=workspace,
        kind="pages",
        provider="firecrawl",
        usd=Decimal("0.25"),
        what="scrape: https://example.com/",
        brief_keyword="deleted brief",
        user_id=alex.id,
        token_id=token.id,
    )

    got = owner.get("/api/usage").json()
    assert got["month"] == got["current_month"] == timezone.now().strftime("%Y-%m")
    assert got["total"]["total"] == pytest.approx(SEARCH_COST + ANSWERS_COST + 0.25)
    assert got["total"]["kinds"]["pages"] == pytest.approx(0.25)
    labels = {b["label"]: b for b in got["briefs"]}
    assert labels[KEYWORD]["exists"] and labels[KEYWORD]["brief_id"] == first["id"]
    assert not labels["deleted brief"]["exists"]
    people = {p["label"]: p["total"] for p in got["people"]}
    assert people == {
        "Sam": pytest.approx(SEARCH_COST + ANSWERS_COST),
        "API token “Nightly script” (Alex)": pytest.approx(0.25),
    }
    assert got["months"] == [{"month": last_month.strftime("%Y-%m"), "total": 1.5}]
    assert got["budget"] == {"usd": None, "spent": pytest.approx(got["total"]["total"]), "left": None}

    earlier = owner.get(f"/api/usage?month={last_month.strftime('%Y-%m')}").json()
    assert earlier["total"]["total"] == 1.5 and earlier["briefs"][0]["label"] == "gone"
    assert owner.get("/api/usage?month=2026-13").status_code == 400
    assert owner.get("/api/usage?month=0000-01").status_code == 400
    assert owner.get("/api/usage?month=9999-12").status_code == 400


def _as(workspace: Workspace, role: str) -> Client:
    """Someone with this role in the workspace (decision 0051), signed in."""
    user = User.objects.create_user(f"{role}@example.com", PASSWORD, name=role)
    if role == "admin":
        member_of(user, workspace.organisation, role="admin")
    else:
        membership = Membership.objects.create(user=user, organisation=workspace.organisation)
        WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role=role)
    client = Client(enforce_csrf_checks=True)
    assert client.login(email=f"{role}@example.com", password=PASSWORD)
    return client


@pytest.mark.parametrize("role", ["member", "viewer", "guest"])
def test_below_admin_no_one_sees_usage_or_a_briefs_cost_or_sets_the_budget(owner, built_through_search, role):
    workspace = _workspace(owner)
    brief = _start(owner)
    if role == "guest":
        guest = _as(workspace, role)
        BriefAssignment.objects.create(
            workspace=workspace,
            brief_id=brief["id"],
            membership=Membership.objects.get(user__email="guest@example.com"),
        )
        them = guest
    else:
        them = _as(workspace, role)
    assert them.get("/api/usage").status_code == 403
    assert them.get(f"/api/briefs/{brief['id']}/cost").status_code == 403
    put = send(them, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": 5})
    assert put.status_code == 403
    assert not Budget.objects.exists()
    assert Client().get("/api/usage").status_code == 401


def test_an_admin_sees_usage_and_a_briefs_cost_and_sets_the_budget(owner, built_through_search):
    workspace = _workspace(owner)
    brief = _start(owner)
    ada = _as(workspace, "admin")
    seen = ada.get("/api/usage")
    assert seen.status_code == 200 and seen.json()["can_manage_budget"] is True
    assert ada.get(f"/api/briefs/{brief['id']}/cost").status_code == 200
    put = send(ada, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": 5})
    assert put.status_code == 200, put.content
    assert Budget.objects.get(workspace=workspace).usd == 5


def test_an_admin_can_go_over_the_budget_and_a_member_cannot(owner):
    workspace = _workspace(owner)
    send(owner, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": 0})
    mel = _as(workspace, "member")
    asked = send(mel, "post", "/api/briefs", {"keyword": "mine", "country": "AU"})
    assert asked.status_code == 409 and asked.json()["budget"]["can_go_ahead"] is False
    pushed = send(mel, "post", "/api/briefs?over_budget=true", {"keyword": "mine", "country": "AU"})
    assert pushed.status_code == 403
    ada = _as(workspace, "admin")
    asked = send(ada, "post", "/api/briefs", {"keyword": "theirs", "country": "AU"})
    assert asked.status_code == 409 and asked.json()["budget"]["can_go_ahead"] is True
    went = send(ada, "post", "/api/briefs?over_budget=true", {"keyword": "theirs", "country": "AU"})
    assert went.status_code == 201, went.content


def test_an_admin_demoted_while_setting_the_budget_sets_nothing(owner, monkeypatch):
    from accounts import api as people_api
    from usage import api as usage_api

    workspace = _workspace(owner)
    ada = _as(workspace, "admin")
    original = people_api.allowed

    def then_member(*args, **kwargs):
        place = original(*args, **kwargs)
        Membership.objects.filter(user__email="admin@example.com").update(role="member")
        return place

    monkeypatch.setattr(usage_api, "allowed", then_member)
    put = send(ada, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": 5})
    assert put.status_code == 403
    assert not Budget.objects.filter(usd__isnull=False).exists()


def test_the_budget_is_set_raised_and_turned_off_by_an_owner(owner):
    workspace = _workspace(owner)
    set_to = send(owner, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": 12.5})
    assert set_to.status_code == 200 and set_to.json() == {"usd": 12.5, "spent": 0, "left": 12.5}
    raised = send(owner, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": 40})
    assert raised.json()["usd"] == 40 and Budget.objects.get().usd == Decimal("40")
    off = send(owner, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": None})
    assert off.json() == {"usd": None, "spent": 0, "left": None}
    assert owner.get("/api/usage").json()["budget"]["usd"] is None
    # A tab left open on another workspace changes nothing.
    other = send(owner, "put", "/api/usage/budget", {"workspace": str(Brief().id), "usd": 1})
    assert other.status_code == 409
    assert (
        send(owner, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": -1}).status_code
        == 422
    )


# --- the budget asks first ------------------------------------------------------


def _spend(workspace: Workspace, usd: str) -> None:
    CostRecord.objects.create(
        workspace=workspace, kind="search", provider="dataforseo", usd=Decimal(usd), what="x"
    )


def test_with_no_budget_nothing_ever_asks(owner):
    _spend(_workspace(owner), "500")
    assert send(owner, "post", "/api/briefs", {"keyword": "any", "country": "AU"}).status_code == 201


def test_a_build_that_could_go_over_asks_and_only_an_owner_can_go_ahead(owner):
    workspace = _workspace(owner)
    Budget.objects.create(workspace=workspace, usd=Decimal("1.00"))
    _spend(workspace, "0.90")
    asked = send(owner, "post", "/api/briefs", {"keyword": "rebuild me", "country": "AU"})
    assert asked.status_code == 409
    standing = asked.json()["budget"]
    estimate = budget.estimate_build("build_brief", [])
    assert standing == {
        "month": timezone.now().strftime("%Y-%m"),
        "budget": 1.0,
        "spent": 0.9,
        "left": pytest.approx(0.1),
        "estimate": pytest.approx(float(estimate)),
        "can_go_ahead": True,
    }
    assert "over its monthly budget" in asked.json()["detail"]
    assert not Brief.objects.exists() and not jobs.Job.objects.exists()

    member = User.objects.create_user("member@example.com", PASSWORD, name="Mel")
    member_of(member, workspace.organisation)
    mel = Client(enforce_csrf_checks=True)
    assert mel.login(email="member@example.com", password=PASSWORD)
    theirs = send(mel, "post", "/api/briefs", {"keyword": "mine", "country": "AU"})
    assert theirs.status_code == 409 and theirs.json()["budget"]["can_go_ahead"] is False
    pushed = send(mel, "post", "/api/briefs?over_budget=true", {"keyword": "mine", "country": "AU"})
    assert (
        pushed.status_code == 403
        and pushed.json()["detail"] == "Only an owner or admin can go over the monthly budget."
    )
    assert not Brief.objects.exists()

    went = send(owner, "post", "/api/briefs?over_budget=true", {"keyword": "rebuild me", "country": "AU"})
    assert went.status_code == 201


def test_a_build_that_fits_does_not_ask_and_a_rebuild_over_budget_does(owner, built_through_search):
    workspace = _workspace(owner)
    Budget.objects.create(workspace=workspace, usd=Decimal("5.00"))
    brief = _start(owner)
    call_command("runworker", "--once")
    # Set below what the month has spent: the next rebuild asks, even one that would cost nothing.
    send(owner, "put", "/api/usage/budget", {"workspace": str(workspace.id), "usd": 0.01})
    Brief.objects.filter(id=brief["id"]).update(status=Brief.Status.FAILED)
    asked = send(owner, "post", f"/api/briefs/{brief['id']}/retry")
    assert asked.status_code == 409 and asked.json()["budget"]["left"] < 0
    assert Brief.objects.get(id=brief["id"]).status == Brief.Status.FAILED
    assert send(owner, "post", f"/api/briefs/{brief['id']}/retry?over_budget=true").status_code == 200


def test_terms_pages_and_imports_ask_too(owner):
    workspace = _workspace(owner)
    brief = Brief.objects.create(
        workspace=workspace,
        keyword="starter",
        country="AU",
        status=Brief.Status.READY,
        data={"terms": [], "competitors": [{"url": u, "excluded": None} for u in URLS]},
    )
    Draft.objects.create(workspace=workspace, brief=brief)
    Budget.objects.create(workspace=workspace, usd=Decimal("0"))
    terms = send(owner, "put", f"/api/briefs/{brief.id}/terms", {"off": [], "added": ["levain"]})
    assert terms.status_code == 409
    chosen = send(owner, "post", f"/api/briefs/{brief.id}/pages", {"urls": URLS[:3]})
    assert chosen.status_code == 409
    imported = send(
        owner, "post", f"/api/briefs/{brief.id}/draft/import", {"url": "https://article.example/"}
    )
    assert imported.status_code == 409
    assert imported.json()["budget"]["estimate"] == float(budget.estimate_import())
    # Leaving a term out costs nothing: it never asks.
    assert send(owner, "put", f"/api/briefs/{brief.id}/terms", {"off": ["x"], "added": []}).status_code == 200


def test_an_import_records_its_paid_page_against_the_brief(owner, firecrawl, monkeypatch):
    workspace = _workspace(owner)
    brief = Brief.objects.create(
        workspace=workspace, keyword="starter", country="AU", status=Brief.Status.READY
    )
    Draft.objects.create(workspace=workspace, brief=brief)
    started = send(
        owner, "post", f"/api/briefs/{brief.id}/draft/import", {"url": "https://article.example/guide"}
    )
    assert started.status_code == 202, started.content
    jobs.run_next()
    record = CostRecord.objects.get()
    assert (record.kind, record.provider, record.usd, record.job_kind) == (
        "pages",
        "firecrawl",
        Decimal("0.001"),
        "import_page",
    )
    assert record.brief_id == brief.id and record.brief_keyword == "starter"


def test_estimates_count_each_keyword_and_the_paid_pages_it_could_need():
    one = budget.estimate_build("build_brief", [])
    two = budget.estimate_build("build_brief", ["also"])
    assert one == budget.SEARCH_USD + budget.ANSWERS_USD + budget.PAGE_USD * build_mod.MAX_FETCHES
    assert two - one == budget.SEARCH_USD + budget.PAGE_USD * build_mod.EXTRA_PAGES_WANTED
    assert budget.estimate_build("find_pages", ["also"]) == 2 * budget.SEARCH_USD


# --- the public API ---------------------------------------------------------------


def test_the_public_api_returns_a_briefs_cost_and_asks_before_going_over(owner, built_through_search):
    workspace = _workspace(owner)
    sam = User.objects.get(email="sam@example.com")
    token, secret = ApiToken.issue(workspace, "Script", sam)
    auth = {"Authorization": f"Bearer {secret}"}
    made = Client().post(
        "/api/v1/briefs",
        data={"keyword": KEYWORD, "country": "AU"},
        content_type="application/json",
        headers=auth,
    )
    assert made.status_code == 201, made.content
    assert made.json()["cost"] == {
        "total": 0,
        "kinds": {"search": 0, "answers": 0, "pages": 0},
        "calls": 0,
        "cached": 0,
    }
    call_command("runworker", "--once")
    assert {r.token_id for r in CostRecord.objects.all()} == {token.id}
    read = Client().get(f"/api/v1/briefs/{made.json()['id']}", headers=auth).json()
    assert read["cost"]["total"] == pytest.approx(SEARCH_COST + ANSWERS_COST)

    Budget.objects.create(workspace=workspace, usd=Decimal("0.01"))
    asked = Client().post(
        "/api/v1/briefs",
        data={"keyword": "next", "country": "AU"},
        content_type="application/json",
        headers=auth,
    )
    assert asked.status_code == 409 and asked.json()["budget"]["can_go_ahead"] is True
    went = Client().post(
        "/api/v1/briefs?over_budget=true",
        data={"keyword": "next", "country": "AU"},
        content_type="application/json",
        headers=auth,
    )
    assert went.status_code == 201

    # A member's token builds briefs but, like the member, does not see what they cost.
    mel = User.objects.create_user("member@example.com", PASSWORD, name="Mel")
    member_of(mel, workspace.organisation)
    _member_token, member_secret = ApiToken.issue(workspace, "Mel's script", mel)
    seen = Client().get(
        f"/api/v1/briefs/{made.json()['id']}", headers={"Authorization": f"Bearer {member_secret}"}
    )
    assert seen.status_code == 200 and seen.json()["cost"] is None


# The test deletes the workspace with Django's cascade, which a real delete never uses.
@pytest.mark.no_lock_order_check
def test_a_workspace_deleted_mid_build_drops_what_it_had_not_written(owner):
    workspace = _workspace(owner)
    from usage.record import Recorder

    recorder = Recorder(workspace.id, brief_id=None)
    recorder(meter.Charge("search", "dataforseo", 0.01, "serp: x"))
    Workspace.objects.filter(id=workspace.id).delete()
    recorder.flush()
    assert not CostRecord.objects.exists()


def test_a_charge_after_the_job_ended_is_still_written(owner):
    """A failed build stops waiting for its AI answers; answers already asked for still cost."""
    workspace = _workspace(owner)
    from usage.record import Recorder

    recorder = Recorder(workspace.id, brief_id=None, job_kind="build_brief")
    recorder(meter.Charge("search", "dataforseo", 0.01, "serp: x"))
    recorder.close()
    assert CostRecord.objects.count() == 1
    recorder(meter.Charge("answers", "dataforseo", 0.2, "answers: x"))
    for _ in range(100):
        if CostRecord.objects.count() == 2:
            break
        time.sleep(0.05)
    assert sorted(CostRecord.objects.values_list("kind", flat=True)) == ["answers", "search"]
