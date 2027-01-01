"""Bing Webmaster Tools keys, sites and imports: docs/decisions/0180. Every address, query,
number and key here is made up. Bing is a stand-in on httpx's own transport, answering in the
shapes its reference gives."""

import json
import logging
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from django.test import Client
from django.utils import timezone

from accounts.models import Membership, Workspace
from bing import beside, importing
from bing import client as bing_client
from bing.models import (
    BingKey,
    BingLink,
    BingPage,
    BingSite,
    CrawlDay,
    CrawlIssue,
    InboundLink,
    LinkedPage,
    PageQueryStat,
    QueryStat,
    QueryTrafficDay,
    Sitemap,
    Skipped,
    TotalDay,
)
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googledata import importing as google_importing
from publicapi.models import ApiToken
from workspaces import delete

from .helpers import send
from .test_site_pages import make_site

pytestmark = pytest.mark.django_db(transaction=True)

KEY = "bingkeysentinel0123456789abcdef"
HOME = "https://www.example.com/"
PAGE = "https://www.example.com/starter/"
OTHER = "https://other.example.net/post"
D1, D2 = (date.today() - timedelta(days=n) for n in (9, 2))


def stamp(day: date) -> str:
    ms = int(datetime(day.year, day.month, day.day, 8, tzinfo=UTC).timestamp() * 1000)
    return f"/Date({ms}-0800)/"


def figure(name: str, day: date, clicks=3, impressions=40, position=4) -> dict:
    return {
        "Query": name,
        "Date": stamp(day),
        "Clicks": clicks,
        "Impressions": impressions,
        "AvgImpressionPosition": position,
        "AvgClickPosition": position,
    }


class FakeBing:
    def __init__(self) -> None:
        self.keys = {KEY}
        self.sites = [{"Url": HOME, "IsVerified": True}]
        self.asked: list[tuple[str, dict]] = []
        self.on_call = lambda method, params: None
        self.answers: dict = {
            "GetRankAndTrafficStats": [
                {"Date": stamp(D1), "Clicks": 5, "Impressions": 90},
                {"Date": stamp(D2), "Clicks": 6, "Impressions": 100},
            ],
            "GetQueryStats": [figure("sourdough starter", D1), figure("sourdough starter", D2)],
            "GetPageStats": [figure(PAGE, D1), figure(PAGE, D2)],
            "GetPageQueryStats": [figure("sourdough starter", D2)],
            "GetQueryTrafficStats": [{"Date": stamp(D2), "Clicks": 1, "Impressions": 7}],
            "GetCrawlStats": [{"Date": stamp(D2), "CrawledPages": 12, "InIndex": 30, "Code4xx": 2}],
            "GetCrawlIssues": [{"Url": PAGE, "HttpCode": 404, "Issues": 4, "InLinks": 1}],
            "GetFeeds": [{"Url": HOME + "sitemap.xml", "Type": "Sitemap", "UrlCount": 9}],
            "GetFeedDetails": [],
            "GetLinkCounts": {"Links": [{"Url": PAGE, "Count": 1}], "TotalPages": 1},
            "GetUrlLinks": {"Details": [{"Url": OTHER, "AnchorText": "a starter"}], "TotalPages": 1},
        }

    def answer(self, _transport, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert url.startswith(bing_client.BASE), url
        method = request.url.path.rsplit("/", 1)[1]
        params = dict(request.url.params)
        key = params.pop("apikey")
        if key not in self.keys:
            return httpx.Response(400, json={"ErrorCode": 3, "Message": "InvalidApiKey"})
        self.asked.append((method, params))
        refused = self.on_call(method, params)
        if refused is not None:
            return refused
        if method == "GetUserSites":
            return httpx.Response(200, json={"d": self.sites})
        # What Bing does with text in quotes: no search is called that, and no address starts so.
        if any(value.startswith('"') for value in params.values()):
            if "query" in params:
                return httpx.Response(200, json={"d": []})
            return httpx.Response(400, json={"ErrorCode": 7, "Message": "InvalidUrl"})
        return httpx.Response(200, content=json.dumps({"d": self.answers[method]}))


@pytest.fixture
def fake(monkeypatch, settings) -> FakeBing:
    settings.CSRF_TRUSTED_ORIGINS = []
    found = FakeBing()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda t, r: found.answer(t, r))
    return found


def work() -> None:
    while jobs.run_next((importing.IMPORT_JOB,)):
        pass


def add_key(client, key: str = KEY):
    return send(client, "post", "/api/bing/keys", {"name": "Main", "key": key})


def connected(client) -> str:
    assert add_key(client).status_code == 200
    site = make_site(client, home=HOME)["id"]
    response = send(client, "put", f"/api/sites/{site}/bing", {"url": HOME})
    assert response.status_code == 200, response.content
    assert send(client, "post", f"/api/sites/{site}/bing/import", {}).status_code == 200
    return site


def state(client, site: str) -> dict:
    return client.get(f"/api/sites/{site}/bing").json()["bing"]


def again(client, site: str) -> None:
    assert send(client, "post", f"/api/sites/{site}/bing/import", {}).status_code == 200
    work()


def test_dates_keep_their_own_day():
    assert bing_client.day("/Date(1700031600000-0800)/") == date(2023, 11, 14)
    assert bing_client.day("/Date(-62135568000000-0800)/") is None
    assert bing_client.day(None) is None


def test_a_key_is_checked_sealed_and_never_sent_back(owner, fake):
    assert add_key(owner, "nope-nope-nope").status_code == 400
    assert not BingKey.objects.exists()
    response = add_key(owner)
    assert response.status_code == 200
    assert KEY not in response.content.decode()
    assert KEY not in BingKey.objects.get().key_sealed
    assert KEY not in owner.get("/api/bing/keys").content.decode()
    assert add_key(owner).status_code == 409


def test_an_import_stores_every_list_and_says_nothing_about_the_key(owner, fake, caplog):
    # The key travels in the address, which httpx logs at INFO unless it is held back.
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="bing")
    caplog.set_level(logging.DEBUG, logger="briefs")
    site = connected(owner)
    work()

    found = state(owner, site)
    assert (found["status"], found["error"], found["skipped"]) == ("done", "", 0)
    assert found["totals"]["days"] == 2 and found["totals"]["missing"] == 6
    assert found["searches"]["grain"] == "week"
    assert found["automatic"]
    for model, count in (
        (TotalDay, 2),
        (QueryStat, 2),
        (PageQueryStat, 1),
        (QueryTrafficDay, 1),
        (CrawlDay, 1),
        (CrawlIssue, 1),
        (Sitemap, 1),
        (LinkedPage, 1),
        (InboundLink, 1),
    ):
        assert model.objects.count() == count, model.__name__
    assert BingPage.objects.get().path == "/starter/"
    assert KEY not in caplog.text
    assert KEY not in json.dumps([job.payload for job in Job.objects.all()])


def test_importing_again_keeps_what_bing_no_longer_gives(owner, fake):
    site = connected(owner)
    work()
    fake.answers["GetRankAndTrafficStats"] = [{"Date": stamp(D2), "Clicks": 8, "Impressions": 120}]
    fake.answers["GetCrawlIssues"] = []
    again(owner, site)
    assert dict(TotalDay.objects.values_list("day", "clicks")) == {D1: 5, D2: 8}
    assert CrawlIssue.objects.get().open is False


def test_a_refused_request_is_counted_and_the_rest_comes_in(owner, fake):
    def refuse(method, params):
        if method == "GetPageQueryStats":
            return httpx.Response(400, json={"ErrorCode": 7, "Message": "InvalidUrl"})

    fake.on_call = refuse
    site = connected(owner)
    work()
    assert state(owner, site)["status"] == "done"
    assert state(owner, site)["skipped"] == 1
    assert Skipped.objects.get().method == "GetPageQueryStats"


def test_a_key_that_stops_working_is_shown(owner, fake):
    site = connected(owner)
    work()
    fake.keys.clear()
    again(owner, site)
    assert state(owner, site)["status"] == "failed"
    assert owner.get("/api/bing/keys").json()[0]["problem"] == "refused"
    warnings = owner.get("/api/bing/warnings").json()
    assert [w["site_id"] for w in warnings] == [site]
    assert TotalDay.objects.count() == 2


def test_what_was_refused_is_forgotten_once_bing_no_longer_lists_it(owner, fake):
    refuse = httpx.Response(400, json={"ErrorCode": 7})
    fake.on_call = lambda method, params: refuse if method == "GetPageQueryStats" else None
    site = connected(owner)
    work()
    assert state(owner, site)["skipped"] == 1
    fake.answers["GetPageStats"] = []
    assert send(owner, "post", f"/api/sites/{site}/bing/import", {}).status_code == 200
    work()
    assert state(owner, site)["skipped"] == 0


def test_a_throttled_import_waits_and_carries_on(owner, fake):
    def throttle(method, params):
        if method == "GetPageStats":
            return httpx.Response(400, json={"ErrorCode": 4, "Message": "ThrottleUser"})

    fake.on_call = throttle
    site = connected(owner)
    work()
    assert state(owner, site)["status"] == "waiting"
    fake.on_call = lambda method, params: None
    Job.objects.filter(status=Job.Status.QUEUED).update(run_after=timezone.now())
    fake.asked.clear()
    work()
    assert state(owner, site)["status"] == "done"
    # What the first turn finished isn't asked for again.
    assert "GetRankAndTrafficStats" not in [method for method, _ in fake.asked]


def test_the_daily_turn_queues_one_import(owner, fake):
    site = connected(owner)
    work()
    row = BingSite.objects.get()
    Schedule.objects.filter(kind=importing.IMPORT_JOB).update(due=timezone.now())
    assert schedules.tick()
    fake.asked.clear()
    work()
    assert "GetRankAndTrafficStats" in [method for method, _ in fake.asked]
    assert send(owner, "post", f"/api/sites/{site}/bing/automatic", {"on": False}).status_code == 200
    assert not schedules.is_on(row.workspace_id, importing.IMPORT_JOB, row.id)


def test_a_daily_import_is_nobody_waiting_and_one_asked_for_is(owner, fake):
    connected(owner)
    work()
    assert not google_importing.someone_waits()
    Schedule.objects.filter(kind=importing.IMPORT_JOB).update(due=timezone.now())
    assert schedules.tick()
    job = Job.objects.get(kind=importing.IMPORT_JOB, status=Job.Status.QUEUED)
    # Google's automatic imports stand aside for as long as someone waits.
    assert not google_importing.someone_waits()
    job.payload["requested_by"] = "1"
    job.save()
    assert google_importing.someone_waits()


def test_a_note_keeps_what_it_says_and_loses_what_is_for_the_api():
    said = "Google leaves some out, so it adds up to less. `whole` is the total."
    assert beside.API_ONLY.sub("", said) == "Google leaves some out, so it adds up to less."
    assert beside.API_ONLY.sub("", "Never add `a` up.") == ""
    assert beside.API_ONLY.sub("", "Counted by page.") == "Counted by page."


def test_figures_stay_when_a_site_lets_go_until_deleted_by_name(owner, fake):
    site = connected(owner)
    work()
    assert send(owner, "put", f"/api/sites/{site}/bing", {"url": ""}).status_code == 200
    assert not BingLink.objects.exists() and TotalDay.objects.count() == 2
    kept = owner.get("/api/bing/kept").json()
    assert [row["url"] for row in kept] == [HOME]
    erase = f"/api/bing/kept/{kept[0]['id']}/delete"
    assert send(owner, "post", erase, {"name": "no"}).status_code == 400
    assert send(owner, "post", erase, {"name": HOME}).json() == []
    assert not TotalDay.objects.exists() and not InboundLink.objects.exists()


def test_the_list_marks_the_bing_site_that_matches(owner, fake):
    fake.sites = [{"Url": "http://other.example.net/", "IsVerified": True}, {"Url": HOME, "IsVerified": True}]
    assert add_key(owner).status_code == 200
    site = make_site(owner, home=HOME)["id"]
    found = owner.get(f"/api/sites/{site}/bing/available").json()["sites"]
    assert [(s["url"], s["matches"]) for s in found] == [(HOME, True), ("http://other.example.net/", False)]


def test_an_address_no_key_can_read_is_refused(owner, fake):
    assert add_key(owner).status_code == 200
    site = make_site(owner, home=HOME)["id"]
    body = {"url": "https://elsewhere.example.org/"}
    assert send(owner, "put", f"/api/sites/{site}/bing", body).status_code == 400
    assert not BingSite.objects.exists()


def test_a_workspace_with_figures_can_be_deleted(owner, fake):
    connected(owner)
    work()
    workspace = BingSite.objects.get().workspace
    for model in delete.ORDER:
        if model._meta.app_label == "bing":
            model.objects.in_workspace(workspace).delete()
    assert not BingSite.objects.exists() and not BingKey.objects.exists()


def test_a_site_with_a_bing_site_can_be_deleted_and_the_figures_stay(owner, fake):
    site = connected(owner)
    work()
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert not BingLink.objects.exists()
    assert TotalDay.objects.count() == 2


def test_turning_automatic_off_during_its_run_stops_it(owner, fake):
    site = connected(owner)
    work()
    Schedule.objects.filter(kind=importing.IMPORT_JOB).update(due=timezone.now())
    assert schedules.tick()
    assert jobs.run_next((importing.IMPORT_JOB,))
    assert state(owner, site)["status"] == "queued"
    assert send(owner, "post", f"/api/sites/{site}/bing/automatic", {"on": False}).status_code == 200
    work()
    assert state(owner, site)["status"] == "stopped"


def test_a_day_named_twice_and_a_broken_character_are_both_taken(owner, fake):
    row = {"Date": stamp(D2), "Clicks": 1, "Impressions": 2}
    fake.answers["GetRankAndTrafficStats"] = [row, row]
    fake.answers["GetQueryStats"] = [figure("bad \ud800 search", D2)]
    site = connected(owner)
    work()
    assert state(owner, site)["status"] == "done"
    assert TotalDay.objects.count() == 1


def test_a_key_removed_during_a_request_does_not_fail_the_import(owner, fake):
    def remove(method, params):
        if method == "GetFeeds":
            BingKey.objects.filter(name="Main").delete()

    assert add_key(owner, KEY).status_code == 200
    fake.keys.add("second-made-up-key")
    body = {"name": "Spare", "key": "second-made-up-key"}
    assert send(owner, "post", "/api/bing/keys", body).status_code == 200
    fake.on_call = remove
    site = make_site(owner, home=HOME)["id"]
    assert send(owner, "put", f"/api/sites/{site}/bing", {"url": HOME}).status_code == 200
    assert send(owner, "post", f"/api/sites/{site}/bing/import", {}).status_code == 200
    work()
    assert state(owner, site)["status"] == "done"


def resume_waiting() -> None:
    Job.objects.filter(status=Job.Status.QUEUED).update(run_after=timezone.now())


def test_one_page_bing_never_answers_is_left_out_and_the_rest_comes_in(owner, fake):
    def broken(method, params):
        if method == "GetPageQueryStats":
            return httpx.Response(500, text="no")

    fake.on_call = broken
    site = connected(owner)
    for _turn in range(6):
        work()
        resume_waiting()
    assert state(owner, site)["status"] == "done"
    assert state(owner, site)["skipped"] == 1
    assert InboundLink.objects.count() == 1


def test_when_bing_answers_nothing_the_import_fails(owner, fake):
    fake.on_call = lambda method, params: None if method == "GetUserSites" else httpx.Response(500)
    site = connected(owner)
    for _turn in range(10):
        work()
        resume_waiting()
    assert state(owner, site)["status"] == "failed"


def test_throttling_part_way_through_the_links_still_finishes(owner, fake):
    pages = []

    def throttle(method, params):
        if method != "GetLinkCounts":
            return None
        pages.append(int(params["page"]))
        if len(pages) % 3 == 0:
            return httpx.Response(400, json={"ErrorCode": 4, "Message": "ThrottleUser"})
        linked = {"Url": f"{HOME}p{params['page']}/", "Count": 1}
        return httpx.Response(200, json={"d": {"Links": [linked], "TotalPages": 5}})

    fake.on_call = throttle
    site = connected(owner)
    for _turn in range(8):
        work()
        resume_waiting()
    assert state(owner, site)["status"] == "done"
    assert LinkedPage.objects.count() == 5
    # Only a throttled page is asked for twice.
    assert len(pages) <= 7


def test_stopping_and_importing_again_carries_on(owner, fake):
    def stop(method, params):
        if method == "GetCrawlStats":
            BingSite.objects.update(status="stopped", run=None)

    fake.on_call = stop
    site = connected(owner)
    work()
    fake.on_call = lambda method, params: None
    fake.asked.clear()
    again(owner, site)
    assert state(owner, site)["status"] == "done"
    assert "GetQueryStats" not in [method for method, _ in fake.asked]


def test_a_later_answer_never_erases_a_crawl_figure(owner, fake):
    old = date.today() - timedelta(days=60)
    fake.answers["GetCrawlStats"] = [{"Date": stamp(old), "CrawledPages": 12, "InIndex": 30}]
    site = connected(owner)
    work()
    fake.answers["GetCrawlStats"] = [{"Date": stamp(old), "CrawledPages": 5}]
    again(owner, site)
    held = CrawlDay.objects.get()
    assert (held.crawled, held.in_index) == (12, 30)


def test_kept_history_can_be_chosen_again_with_no_key(owner, fake):
    site = connected(owner)
    work()
    assert send(owner, "put", f"/api/sites/{site}/bing", {"url": ""}).status_code == 200
    key_id = owner.get("/api/bing/keys").json()[0]["id"]
    assert send(owner, "delete", f"/api/bing/keys/{key_id}").status_code == 200
    found = owner.get(f"/api/sites/{site}/bing/available").json()["sites"]
    assert [(row["url"], row["kept"]) for row in found] == [(HOME, True)]
    assert send(owner, "put", f"/api/sites/{site}/bing", {"url": HOME}).status_code == 200


def test_importing_after_an_outage_asks_for_what_was_given_up(owner, fake):
    fake.on_call = lambda method, params: None if method == "GetUserSites" else httpx.Response(500)
    site = connected(owner)
    for _turn in range(10):
        work()
        resume_waiting()
    fake.on_call = lambda method, params: None
    again(owner, site)
    assert state(owner, site)["status"] == "done"
    assert TotalDay.objects.count() == 2 and QueryStat.objects.count() == 2


def test_an_answer_in_an_unknown_shape_is_an_error_and_the_rest_comes_in(owner, fake):
    fake.answers["GetFeeds"] = {"odd": 1}
    site = connected(owner)
    work()
    found = state(owner, site)
    assert found["status"] == "done"
    assert next(row for row in found["lists"] if row["method"] == "GetFeeds")["error"]
    assert InboundLink.objects.count() == 1


def screen(client, site: str, path: str = "", **params):
    return client.get(f"/api/sites/{site}/bing/performance{path}", params)


def test_the_screen_compares_only_like_with_like(owner, fake):
    today = date.today()
    days = [today - timedelta(days=n) for n in range(2, 58)]
    fake.answers["GetRankAndTrafficStats"] = [
        {"Date": stamp(d), "Clicks": 2 if d > today - timedelta(days=30) else 1, "Impressions": 20}
        for d in days
    ]
    old, new = today - timedelta(days=40), today - timedelta(days=5)
    fake.answers["GetQueryStats"] = [
        figure("rising", old, clicks=1, impressions=10, position=8),
        figure("rising", new, clicks=4, impressions=30, position=4),
        figure("new one", new, clicks=1, impressions=10, position=-1),
    ]
    site = connected(owner)
    work()
    found = screen(owner, site).json()
    assert found["chart"]["now"] == {"clicks": 56, "impressions": 560, "ctr": 0.1, "position": None}
    assert found["chart"]["before"]["clicks"] == 28
    rows = {r["name"]: r for r in screen(owner, site, "/table").json()["rows"]}
    assert rows["rising"]["now"]["position"] == 4
    assert rows["rising"]["before"]["clicks"] == 1
    # Not listed on the dates compared: unknown, not nought. And no position is not a position.
    assert rows["new one"]["before"] is None
    assert rows["new one"]["now"]["position"] is None
    rising = screen(owner, site, "/table", show="growing").json()["rows"]
    assert [r["name"] for r in rising] == ["rising"]
    csv = screen(owner, site, ".csv").content.decode()
    assert "Query,Clicks,Impressions,CTR,Position,Clicks before" in csv


def test_totals_by_week_are_drawn_a_week_at_a_time(owner, fake):
    today = date.today()
    weeks = [today - timedelta(days=3 + 7 * n) for n in range(10)]
    fake.answers["GetRankAndTrafficStats"] = [
        {"Date": stamp(d), "Clicks": 7, "Impressions": 70} for d in weeks
    ]
    site = connected(owner)
    work()
    chart = screen(owner, site).json()["chart"]
    assert chart["grain"] == "week"
    assert len(chart["points"]) == 4
    assert all(p["now"]["clicks"] == 7 and p["before"]["clicks"] == 7 for p in chart["points"])
    assert screen(owner, site).json()["search"]["missing"] is None


def test_a_search_and_a_page_lead_to_each_other(owner, fake):
    site = connected(owner)
    work()
    one = screen(owner, site, "/one", by="queries", name="sourdough starter").json()
    assert [r["name"] for r in one["rows"]] == [PAGE]
    assert one["points"][0]["now"]["clicks"] == 1
    page = screen(owner, site, "/one", by="pages", name=PAGE).json()
    assert [r["name"] for r in page["rows"]] == ["sourdough starter"]
    assert screen(owner, site, "/one", by="pages", name=OTHER).status_code == 404


def test_a_site_without_bing_says_how_it_stands(owner, fake):
    site = make_site(owner, home=HOME)["id"]
    assert screen(owner, site).json()["search"]["state"] == "connect"
    assert screen(owner, site, "/table").status_code == 404


def test_crawling_and_links_are_shown_as_bing_gave_them(owner, fake):
    site = connected(owner)
    work()
    found = owner.get(f"/api/sites/{site}/bing/crawl").json()
    assert found["latest"]["in_index"] == 30
    assert found["totals"]["crawled"] == 12
    # Bing left this one out, which is not nought.
    assert found["totals"]["timeouts"] is None
    assert found["sitemaps"][0]["url_count"] == 9
    issue = owner.get(f"/api/sites/{site}/bing/crawl/issues").json()["rows"][0]
    assert (issue["address"], issue["issues"]) == (PAGE, ["Client error (4xx)"])
    linked = owner.get(f"/api/sites/{site}/bing/links").json()["rows"]
    assert [(r["address"], r["count"]) for r in linked] == [(PAGE, 1)]
    sources = owner.get(f"/api/sites/{site}/bing/links/one", {"address": PAGE}).json()
    assert [(r["source"], r["anchor"]) for r in sources["rows"]] == [(OTHER, "a starter")]
    assert owner.get(f"/api/sites/{site}/bing/links/one", {"address": OTHER}).status_code == 404


def test_beside_google_only_what_both_list_is_compared(owner, fake, monkeypatch):
    fake.answers["GetQueryStats"] = [
        figure("well on bing", D2, position=3),
        figure("well on google", D2, position=30),
        figure("well on both", D2, position=2),
        figure("google hides it", D2, position=2),
    ]
    said = {"clicks": 1, "impressions": 10, "ctr": 0.1}
    rows = [
        {"query": "Well on Bing", "position": 24.0, **said},
        {"query": "well on google", "position": 4.0, **said},
        {"query": "well on both", "position": 5.0, **said},
    ]
    monkeypatch.setattr("googledata.query.ask", lambda *args: {"rows": rows})
    site = connected(owner)
    work()
    found = owner.get(f"/api/sites/{site}/bing/beside").json()
    assert [r["query"] for r in found["bing"]] == ["well on bing"]
    assert [r["query"] for r in found["other"]] == ["well on google"]
    assert (found["compared"], found["bing_only"]) == (3, 1)
    assert found["bing"][0]["google"]["position"] == 24


def test_a_page_outside_the_site_says_nothing_of_bing(owner, fake):
    site = connected(owner)
    work()
    found = owner.get(f"/api/sites/{site}/bing/pages/00000000-0000-0000-0000-000000000000")
    assert found.json() == {"bing": None}


def test_the_public_api_reads_bing_and_says_what_it_leaves_out(owner, fake):
    site = connected(owner)
    work()
    workspace = Workspace.objects.get()
    maker = Membership.objects.get(organisation=workspace.organisation).user
    head = {"Authorization": f"Bearer {ApiToken.issue(workspace, 'agent', maker)[1]}"}

    def read(path):
        return Client().get(path, headers=head)

    found = read(f"/api/v1/sites/{site}/bing?what=queries").json()
    assert found["rows"][0]["name"] == "sourdough starter"
    assert any("don't add up" in note for note in found["notes"])
    assert read(f"/api/v1/sites/{site}/bing?what=links").json()["rows"][0]["links"] == 1
    crawl = read(f"/api/v1/sites/{site}/bing?what=crawl").json()
    assert (crawl["end"], crawl["rows"][-1]["name"]) == (crawl["rows"][-1]["name"], str(D2))
    assert crawl["start"] == str(D2 - timedelta(days=27))


def test_a_searchs_old_days_dont_hide_what_the_dates_shown_hold(owner, fake):
    site = connected(owner)
    work()
    old = date.today() - timedelta(days=200)
    QueryTrafficDay.objects.update(day=old)
    one = screen(owner, site, "/one", by="queries", name="sourdough starter").json()
    assert one["points"], "the list's own figures"
    assert all(p["start"] > old.isoformat() for p in one["points"])


def test_before_an_import_an_empty_list_isnt_said_to_be_nothing(owner, fake):
    site = make_site(owner, home=HOME)["id"]
    add_key(owner)
    assert send(owner, "put", f"/api/sites/{site}/bing", {"url": HOME}).status_code == 200
    for path in ("links", "crawl/issues", "crawl"):
        found = owner.get(f"/api/sites/{site}/bing/{path}").json()
        assert "hasn’t been imported" in found["note"]
