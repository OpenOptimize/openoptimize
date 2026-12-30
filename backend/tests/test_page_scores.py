"""Content scores of a site's live pages: docs/decisions/0112. Everything here is made up, and
nothing is searched for or paid for."""

from decimal import Decimal

import httpx
import pytest

from accounts.models import Workspace, WorkspaceAccess
from briefs import jobs, sample
from briefs.models import Brief, Draft, Job
from engine import build as engine_build
from engine import cache, draftdoc, meter, scorer
from sites.models import KeywordBrief, Page, PageScore
from usage import budget
from usage.models import Budget, CostRecord

from .helpers import send
from .test_site_index import CARS, HTML, by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import pages, paths
from .test_target_keywords import choose
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

BUILD = budget.estimate_build("build_brief", None)
READ = budget.estimate_import()
ABOUT_IT = sample._html(*sample._PAGES[0][1:])


@pytest.fixture
def builds(monkeypatch):
    """The keywords built for, in order. Each build costs one search, and gives the sample brief."""
    real, made = engine_build.build, []
    for address, title, opening, sections in sample._PAGES:
        html = sample._html(title, opening, sections)
        cache.put("page", address, {"html": html, "via": "sample", "error": None})

    def build(keyword, *_args, weights=None, progress=lambda _: None, still_wanted=lambda: None, **_kwargs):
        still_wanted()
        made.append(keyword)
        if keyword.startswith("bad"):
            raise engine_build.BuildError("The search found nothing.")
        meter.charge(meter.SEARCH, "dataforseo", 0.02, f"search: {keyword}")
        progress("Searched")
        answers = sample.sample_answers.asked()
        data = real(
            sample.KEYWORD, urls=sample.URLS, weights=weights, given_answers=answers, use_google=False
        )
        return {**data, "keyword": keyword}

    monkeypatch.setattr(engine_build, "build", build)
    return made


@pytest.fixture
def site(fixture_site, builds):  # noqa: F811
    """Two of its three pages have a target keyword. The flights page is about what the brief is."""
    owner, site, _, replies = fixture_site
    replies["/au/flights"] = httpx.Response(200, headers=HTML, text=ABOUT_IT)
    choose(owner, site, by_path("/au/flights"), "cheap flights")
    choose(owner, site, by_path("/au/hotels"), "beach hotels")
    return site


def cost(client, site: dict, status: int = 200, only=None) -> dict:
    body = {} if only is None else {"pages": [str(p.id) for p in only]}
    said = send(client, "post", f"/api/sites/{site['id']}/scores/cost", body)
    assert said.status_code == status, said.content
    return said.json()


def start(client, site: dict, status: int = 202, only=None, agreed=100, query: str = "") -> dict:
    body = {"agreed": agreed, **({} if only is None else {"pages": [str(p.id) for p in only]})}
    said = send(client, "post", f"/api/sites/{site['id']}/scores{query}", body)
    assert said.status_code == status, said.content
    return said.json()


def run() -> None:
    while jobs.run_next(jobs.SCORE_KINDS):
        pass


def scored(client, site: dict) -> dict[str, dict]:
    return {
        row["address"].removeprefix("https://example.com/au/"): row for row in pages(client, site)["rows"]
    }


def test_pages_not_scored_yet_are_scored_once_the_cost_is_agreed(place, site, builds):  # noqa: F811
    owner = place["owner"]
    had = Brief.objects.count(), Draft.objects.count()
    said = cost(owner, site)
    assert (said["pages"], said["without_keyword"]) == (2, 1)
    assert Decimal(str(said["cost"])) == 2 * (BUILD + READ)
    assert not builds and not Job.objects.filter(kind="score_pages").exists()

    begun = start(owner, site, agreed=said["cost"])
    assert (begun["state"], begun["total"], begun["done"]) == ("queued", 2, 0)
    assert start(owner, site, 409)["detail"] == "Pages in this site are already being scored."
    run()
    said = pages(owner, site)
    assert said["scoring"] == {"state": "done", "total": 2, "done": 2, "failed": 0, "error": ""}
    assert owner.get(f"/api/sites/{site['id']}/opportunities").json()["scoring"] == said["scoring"]
    rows = scored(owner, site)
    assert rows["flights"]["score"] > 0 and rows["flights"]["score_at"] and not rows["flights"]["score_old"]
    assert rows["cars"]["score"] is None and rows["cars"]["score_at"] is None
    assert sorted(builds) == ["beach hotels", "cheap flights"]
    # Nothing is made in Briefs, and what it cost is on the Usage screen.
    assert (Brief.objects.count(), Draft.objects.count()) == had
    assert sum(CostRecord.objects.values_list("usd", flat=True)) == Decimal("0.04")
    # All that is left has no keyword.
    assert cost(owner, site) == {"pages": 0, "without_keyword": 1, "cost": 0}
    assert "target keyword" in start(owner, site, 400)["detail"]


def test_a_page_has_the_score_it_would_have_in_the_editor(place, site, builds):  # noqa: F811
    owner, page = place["owner"], by_path("/au/flights")
    start(owner, site, only=[page])
    run()
    mine = scored(owner, site)["flights"]
    assert mine["paid"] is True and pages(owner, site)["cost_paid"] == float(READ)

    made = send(
        owner, "post", "/api/briefs", {"keyword": "Cheap  flights", "site": site["id"], "page": str(page.id)}
    )
    assert made.status_code == 201, made.content
    jobs.run_next()
    brief = Brief.objects.get(id=made.json()["id"])
    # Not built, or paid for, again.
    assert brief.status == Brief.Status.READY and builds == ["cheap flights"]

    path = f"/api/briefs/{brief.id}/draft"
    begun = send(owner, "post", f"{path}/import", {"url": page.address})
    jobs.run_next()
    html = owner.get(f"{path}/import/{begun.json()['id']}").json()["html"]
    draft = owner.get(f"/api/briefs/{brief.id}").json()["draft"]
    body = {
        "doc": draftdoc.from_html(html),
        "seo_title": draft["seo_title"],
        "description": draft["description"],
        "revision": draft["revision"],
    }
    assert send(owner, "put", path, body).status_code == 200
    assert Draft.objects.get(brief=brief).score == mine["score"]


def test_a_brief_people_have_changed_is_what_its_page_is_scored_against(place, site, builds):  # noqa: F811
    owner, page = place["owner"], by_path("/au/flights")
    data = engine_build.build("cheap flights", weights=page.workspace.score_weights())
    data["terms"] = data["terms"][:1]
    Brief.objects.create(
        workspace=page.workspace, keyword="Cheap flights", country="AU", page=page, status="ready", data=data
    )
    builds.clear()
    assert Decimal(str(cost(owner, site, only=[page])["cost"])) == READ
    start(owner, site, only=[page])
    run()
    html = jobs.extract_draft_html(ABOUT_IT, page.address)
    assert (
        scored(owner, site)["flights"]["score"] == scorer.score_doc(data, draftdoc.from_html(html))["score"]
    )
    assert not builds


def test_two_pages_with_one_keyword_share_what_was_built(place, site, builds):  # noqa: F811
    owner = place["owner"]
    choose(owner, site, by_path("/au/cars"), "Cheap Flights")
    assert Decimal(str(cost(owner, site)["cost"])) == 2 * BUILD + 3 * READ
    start(owner, site)
    run()
    assert len(builds) == 2 and KeywordBrief.objects.count() == 2 and PageScore.objects.count() == 3


@pytest.mark.parametrize(("status", "paid"), [(401, False), (403, False), (429, False), (403, True)])
def test_a_page_the_site_turns_away_says_so(place, site, builds, fixture_site, monkeypatch, status, paid):  # noqa: F811
    if paid:
        # The paid read is tried and fails as well, which must not hide why it was needed.
        async def down(*args, **kwargs):
            tried.append(1)
            raise httpx.HTTPError("Firecrawl HTTP 500")

        monkeypatch.setattr("engine.fetch._firecrawl", down)
    tried: list = []
    owner, (_, _, _, replies) = place["owner"], fixture_site
    replies["/au/cars"] = httpx.Response(status, headers=HTML, text="")
    choose(owner, site, by_path("/au/cars"), "car hire")
    start(owner, site, only=[by_path("/au/cars")])
    run()
    row = scored(owner, site)["cars"]
    assert row["score_refused"] and "turned OpenOptimize away" in row["score_error"] and not builds
    assert bool(tried) == paid


def test_a_page_that_cannot_be_scored_stops_no_other_and_costs_no_brief(place, site, builds, fixture_site):  # noqa: F811
    owner, (_, _, _, replies) = place["owner"], fixture_site
    replies["/au/cars"] = httpx.Response(404, headers=HTML, text="")
    choose(owner, site, by_path("/au/cars"), "car hire")
    choose(owner, site, by_path("/au/flights"), "bad keyword")
    start(owner, site)
    run()
    rows = scored(owner, site)
    assert "couldn’t read" in rows["cars"]["score_error"] and not rows["cars"]["score_refused"]
    assert "car hire" not in builds
    assert rows["flights"]["score_error"] == "The search found nothing."
    assert rows["hotels"]["score"] is not None and rows["hotels"]["score_error"] == ""
    assert pages(owner, site)["scoring"]["failed"] == 2
    # Still not scored, so the next run tries it again. Once it works, the reason goes.
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=CARS)
    start(owner, site, only=[by_path("/au/cars")])
    run()
    assert (
        scored(owner, site)["cars"]["score"] is not None and scored(owner, site)["cars"]["score_error"] == ""
    )


def test_a_failed_try_keeps_the_score_a_page_had(place, site):  # noqa: F811
    owner, page = place["owner"], by_path("/au/flights")
    start(owner, site, only=[page])
    run()
    had = scored(owner, site)["flights"]
    choose(owner, site, page, "bad keyword")
    start(owner, site, only=[page])
    run()
    now = scored(owner, site)["flights"]
    assert (now["score"], now["score_at"]) == (had["score"], had["score_at"]) and now["score_error"]


def test_a_changed_keyword_keeps_the_score_and_says_it_is_old(place, site):  # noqa: F811
    owner, page = place["owner"], by_path("/au/flights")
    start(owner, site)
    run()
    had = scored(owner, site)["flights"]["score"]
    choose(owner, site, page, "CHEAP flights")
    assert scored(owner, site)["flights"]["score_old"] is False
    choose(owner, site, page, "flight deals")
    row = scored(owner, site)["flights"]
    assert (row["score"], row["score_old"]) == (had, True)
    assert paths(pages(owner, site, filters=[("score_state", "is", "old")])) == ["/au/flights"]
    assert paths(pages(owner, site, filters=[("score_state", "is", "none")])) == ["/au/cars"]
    assert len(paths(pages(owner, site, filters=[("score", "at_most", "100")]))) == 2
    assert paths(pages(owner, site, sort="score"))[-1] == "/au/cars"
    file = owner.get(f"/api/sites/{site['id']}/pages.csv").content.decode("utf-8-sig")
    assert file.startswith("Title,Address,Target keyword,Content score,Scored for,Scored on")
    start(owner, site, only=[page])
    run()
    assert scored(owner, site)["flights"]["score_old"] is False


def test_a_stopped_run_pays_for_nothing_more_and_keeps_what_it_did(place, site, builds, monkeypatch):  # noqa: F811
    owner, real = place["owner"], engine_build.build

    def build(keyword, *args, **kwargs):
        data = real(keyword, *args, **kwargs)
        if len(builds) == 1:
            stopped = send(owner, "post", f"/api/sites/{site['id']}/scores/stop", {})
            assert stopped.status_code == 204
        return data

    first = by_path("/au/flights")
    start(owner, site, only=[first])
    run()
    builds.clear()
    choose(owner, site, first, "flight deals")
    choose(owner, site, by_path("/au/cars"), "car hire")
    monkeypatch.setattr(engine_build, "build", build)
    start(owner, site, only=list(Page.objects.all()))
    run()
    assert len(builds) == 1
    assert pages(owner, site)["scoring"]["state"] == "stopped"
    assert scored(owner, site)["flights"]["score"] is not None
    # What was spent before it stopped is still recorded, and another can start.
    assert CostRecord.objects.filter(job_kind="score_pages").count() == 2
    start(owner, site)


def test_a_run_picked_up_again_does_no_page_twice(place, site, builds, monkeypatch):  # noqa: F811
    owner = place["owner"]
    start(owner, site)
    job = jobs.claim(jobs.SCORE_KINDS)
    real, calls = scorer.score_doc, []

    def dies(*args):
        if calls:
            raise KeyboardInterrupt
        calls.append(1)
        return real(*args)

    monkeypatch.setattr(scorer, "score_doc", dies)
    with pytest.raises(KeyboardInterrupt):
        jobs.run(job)
    monkeypatch.setattr(scorer, "score_doc", real)
    Job.objects.filter(id=job.id).update(status=Job.Status.QUEUED)
    run()
    said = pages(owner, site)["scoring"]
    assert (said["state"], said["done"], said["failed"]) == ("done", 2, 0)
    assert len(builds) == 2


def test_over_budget_or_over_what_was_agreed_it_does_not_start(place, site, builds):  # noqa: F811
    owner = place["owner"]
    assert "cost more" in start(owner, site, 409, agreed=0.01)["detail"]
    Budget.objects.create(workspace=Workspace.objects.get(id=by_path("/au/flights").workspace_id), usd="0.01")
    assert start(owner, site, 409)["budget"]["can_go_ahead"] is True
    choose(_login("mel@example.com"), site, by_path("/au/cars"), "car hire")
    assert start(_login("mel@example.com"), site, 409)["budget"]["can_go_ahead"] is False
    assert not Job.objects.filter(kind="score_pages").exists() and not builds
    start(owner, site, query="?over_budget=true")


def test_only_those_who_can_build_briefs_can_score(place, site):  # noqa: F811
    for who in ("vic@example.com", "gus@example.com"):
        client = _login(who)
        assert cost(client, site, 403) and start(client, site, 403)
        assert send(client, "post", f"/api/sites/{site['id']}/scores/stop", {}).status_code == 403
    start(place["owner"], site)
    assert "score" in pages(_login("vic@example.com"), site)["rows"][0]


def test_someone_who_lost_access_spends_nothing(place, site, builds):  # noqa: F811
    mel = _login("mel@example.com")
    start(mel, site)
    WorkspaceAccess.objects.filter(membership__user__email="mel@example.com").delete()
    run()
    said = pages(place["owner"], site)["scoring"]
    assert said["state"] == "failed" and "no longer" in said["error"] and not builds


def test_a_site_deleted_part_way_ends_the_run(place, site, builds):  # noqa: F811
    owner = place["owner"]
    start(owner, site)
    assert send(owner, "delete", f"/api/sites/{site['id']}").status_code == 204
    run()
    assert not builds and not PageScore.objects.exists()
