"""Asking Google about a site's pages in its index: docs/decisions/0195. Every address and number
is made up. Google is a stand-in on httpx's own transport, answering in the shape its reference gives."""

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote
from uuid import UUID

import httpx
import pytest
from django.db import transaction
from django.utils import timezone

from accounts.models import Membership, Workspace
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googledata import console, properties
from googledata.models import SiteProperty
from googledata.properties import google_today
from googleindex import allowance, checking, inspection
from googleindex.models import Allowance, IndexChange, IndexDay, PageIndex, SiteShare
from sites.models import Page, Site, SitePage

from .helpers import send
from .test_google_connection import connect, disconnect
from .test_search_console import DOMAIN, WWW, FakeConsole, site_for, use

pytestmark = pytest.mark.django_db(transaction=True)

HOME = "https://www.example.com/"
LONG_AGO = datetime(2025, 1, 1, tzinfo=UTC)


def answer(verdict="PASS", coverage="Submitted and indexed", **more) -> dict:
    status = {
        "sitemap": ["https://www.example.com/sitemap.xml"],
        "verdict": verdict,
        "coverageState": coverage,
        "robotsTxtState": "ALLOWED",
        "indexingState": "INDEXING_ALLOWED",
        "lastCrawlTime": "2026-12-01T04:05:06Z",
        "pageFetchState": "SUCCESSFUL",
        "googleCanonical": "https://www.example.com/a",
        "userCanonical": "https://www.example.com/a",
        "crawledAs": "MOBILE",
        **more,
    }
    return {
        "inspectionResultLink": "https://search.google.com/search-console/inspect?id=1",
        "indexStatusResult": status,
        "mobileUsabilityResult": {"verdict": "VERDICT_UNSPECIFIED"},
        "richResultsResult": {"verdict": "PASS", "detectedItems": [{"richResultType": "FAQ"}]},
    }


NOT_INDEXED = answer("NEUTRAL", "Crawled - currently not indexed", googleCanonical=None)


class FakeIndex(FakeConsole):
    def __init__(self) -> None:
        super().__init__()
        self.answers: dict[str, dict] = {}
        self.inspected: list[tuple[str, str]] = []
        self.on_inspect = lambda address: None
        # What each property's sitemaps are, and each index's, as Google lists them.
        self.sitemaps: dict[str, list[dict]] = {}
        self.lists: list[str] = []
        self.on_list = lambda site_url: None

    def answer(self, transport, request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/sitemaps"):
            return self.list_sitemaps(request)
        if str(request.url) != inspection.URL:
            return super().answer(transport, request)
        if request.headers["authorization"] != "Bearer ya29.sentinel" or not self.live:
            return httpx.Response(401, json={"error": {"code": 401}})
        body = json.loads(request.content)
        assert body["languageCode"] == "en-US"
        self.inspected.append((body["siteUrl"], body["inspectionUrl"]))
        refused = self.on_inspect(body["inspectionUrl"])
        if refused is not None:
            return refused
        found = self.answers.get(body["inspectionUrl"], answer())
        return httpx.Response(200, json={"inspectionResult": found})

    def list_sitemaps(self, request: httpx.Request) -> httpx.Response:
        if request.headers["authorization"] != "Bearer ya29.sentinel" or not self.live:
            return httpx.Response(401, json={"error": {"code": 401}})
        site_url = unquote(str(request.url).removeprefix(console.BASE + "/").split("/sitemaps")[0])
        asked = request.url.params.get("sitemapIndex") or site_url
        self.lists.append(asked)
        refused = self.on_list(asked)
        if refused is not None:
            return refused
        # Google leaves the list out when there is none.
        found = self.sitemaps.get(asked)
        return httpx.Response(200, json={"sitemap": found} if found else {})

    @property
    def order(self) -> list[str]:
        return [address.removeprefix(HOME) for _, address in self.inspected]


def refusal(code: int, status: str = "", reason: str = "") -> httpx.Response:
    details = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}] if reason else []
    return httpx.Response(code, json={"error": {"code": code, "status": status, "details": details}})


@pytest.fixture
def fake(monkeypatch, settings) -> FakeIndex:
    settings.GOOGLE_CLIENT_ID = "client-id.apps.googleusercontent.com"
    settings.GOOGLE_CLIENT_SECRET = "client-secret-sentinel-0123456789"
    settings.CSRF_TRUSTED_ORIGINS = []
    found = FakeIndex()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda t, r: found.answer(t, r))
    monkeypatch.setattr(console.time, "sleep", lambda s: None)
    return found


def add_pages(site: str, *tails: str, seen: datetime = LONG_AGO, home: str = HOME) -> list[Page]:
    row = Site.objects.get(id=site)
    made = []
    for tail in tails:
        page = Page.objects.create(
            workspace_id=row.workspace_id, address=home + tail, first_seen=seen, last_seen=seen
        )
        SitePage.objects.create(workspace_id=row.workspace_id, site=row, page=page, listed=seen)
        made.append(page)
    return made


@pytest.fixture
def site(owner, fake) -> str:
    connect(owner, fake)
    fake.add(WWW, {})
    found = site_for(owner)
    use(owner, found, WWW)
    return found


def url(site: str, tail: str = "") -> str:
    return f"/api/sites/{site}/google-index{tail}"


def switch(client, site: str, on: bool = True, status: int = 200) -> dict:
    response = send(client, "put", url(site, "/automatic"), {"on": on})
    assert response.status_code == status, response.content
    return response.json()


def work() -> None:
    while jobs.run_next(jobs.INSPECT_KINDS):
        pass


def until_one_is_asked(fake) -> None:
    """The day's sitemaps are read before the first page."""
    while not fake.order:
        assert jobs.run_next(jobs.INSPECT_KINDS)


def again(client, site: str) -> dict:
    """The site's next turn, on another day as Google counts them."""
    ago = timezone.now() - timedelta(days=1)
    PageIndex.objects.update(tried=ago)
    Allowance.objects.update(day=google_today() - timedelta(days=1))
    SiteShare.objects.update(day=google_today() - timedelta(days=1))
    turn(site)
    return client.get(url(site)).json()


def turn(site: str) -> None:
    Schedule.objects.filter(kind=checking.JOB, subject=site).update(due=timezone.now())
    schedules.tick()
    work()


def clicks(monkeypatch, found: dict[str, int]) -> None:
    ids = dict(Page.objects.values_list("address", "id"))
    monkeypatch.setattr(checking, "clicks_of", lambda w, s: {ids[HOME + a]: n for a, n in found.items()})


# --- one page -----------------------------------------------------------------------------


def test_a_page_is_checked_and_the_whole_answer_kept(owner, fake, site):
    [page] = add_pages(site, "a")
    fake.answers[HOME + "a"] = answer(coverage="Submitted and\x00 indexed")
    switch(owner, site)
    work()
    assert fake.inspected == [(WWW, HOME + "a")]
    row = PageIndex.objects.get(page=page)
    assert (row.verdict, row.coverage, row.indexed) == ("PASS", "Submitted and indexed", True)
    assert (row.robots, row.fetch, row.crawled_as, row.rich) == ("ALLOWED", "SUCCESSFUL", "MOBILE", "PASS")
    assert row.crawled == datetime(2026, 12, 1, 4, 5, 6, tzinfo=UTC)
    assert row.answer["richResultsResult"]["detectedItems"] == [{"richResultType": "FAQ"}]
    assert row.checked == row.first_checked == row.changed
    [change] = IndexChange.objects.filter(page=page)
    assert change.was_indexed is None and change.indexed
    day = IndexDay.objects.get(site=site)
    assert (day.day, day.pages, day.checked, day.indexed) == (google_today(), 1, 1, 1)
    assert day.reasons == {"Submitted and indexed": 1}
    said = owner.get(url(site)).json()
    assert (said["state"], said["pages"], said["checked"], said["indexed"]) == ("on", 1, 1, 1)
    assert said["properties"][0]["used"] == said["properties"][0]["checked_today"] == 1


def test_a_page_that_moves_starts_again(owner, fake, site):
    [page] = add_pages(site, "a")
    switch(owner, site)
    work()
    Page.objects.filter(id=page.id).update(address=HOME + "moved")
    turn(site)
    assert list(IndexChange.objects.order_by("seen").values_list("address", "was_indexed")) == [
        (HOME + "a", None),
        (HOME + "moved", None),
    ]


def test_only_a_change_of_state_makes_a_row(owner, fake, site):
    [page] = add_pages(site, "a")
    switch(owner, site)
    work()
    # A later crawl alone is no change.
    fake.answers[HOME + "a"] = answer(lastCrawlTime="2026-12-20T00:00:00Z")
    again(owner, site)
    assert IndexChange.objects.count() == 1
    first = PageIndex.objects.get(page=page)
    assert first.crawled == datetime(2026, 12, 20, tzinfo=UTC) and first.checked > first.first_checked
    fake.answers[HOME + "a"] = NOT_INDEXED
    said = again(owner, site)
    assert (said["checked"], said["indexed"]) == (1, 0)
    last = IndexChange.objects.order_by("seen").last()
    assert (last.was_indexed, last.indexed, last.coverage) == (True, False, "Crawled - currently not indexed")
    assert last.google_canonical == ""


@pytest.mark.parametrize(
    ("verdict", "coverage", "indexed"),
    [
        ("PASS", "Submitted and indexed", True),
        ("PASS", "Indexed, not submitted in sitemap", True),
        ("NEUTRAL", "Indexed, though blocked by robots.txt", True),
        ("NEUTRAL", "Page with redirect", False),
        ("NEUTRAL", "URL is unknown to Google", False),
        ("FAIL", "Not found (404)", False),
        ("NEUTRAL", "Indexing something Google words later", False),
        ("", "", None),
    ],
)
def test_what_counts_as_indexed(verdict, coverage, indexed):
    assert inspection.is_indexed(verdict, coverage) is indexed


def test_an_answer_that_says_nothing_is_unknown_and_not_left_out():
    said = inspection.state({"indexStatusResult": {"verdict": "VERDICT_UNSPECIFIED"}})
    assert said["indexed"] is None and said["verdict"] == ""
    assert inspection.crawl({"indexStatusResult": {"lastCrawlTime": "1970-01-01T00:00:00Z"}}) == (None, "")
    assert inspection.crawl({"indexStatusResult": {"lastCrawlTime": "2026-99-01T00:00:00Z"}}) == (None, "")


# --- which pages, in what order -----------------------------------------------------------


def test_pages_with_clicks_and_new_ones_go_first(owner, fake, site, monkeypatch):
    add_pages(site, "old", "few", "many")
    add_pages(site, "new", seen=timezone.now())
    clicks(monkeypatch, {"few": 2, "many": 90})
    switch(owner, site)
    work()
    assert fake.order == ["many", "few", "new", "old"]


def test_the_rest_have_every_other_check_when_a_day_cannot_hold_them_all():
    now = timezone.now()

    def made(n, clicks, tried=None):
        return checking.Candidate(UUID(int=n), f"{HOME}{n}", clicks, LONG_AGO, tried)

    old = now - timedelta(days=9)
    first = [made(1, 5, now - timedelta(days=1)), made(2, 3), made(3, 1, old)]
    rest = [made(4, 0, old), made(5, 0), made(6, 0, now - timedelta(days=2))]
    got = [p.id.int for p in checking.in_turn(first + rest, 4, now)]
    assert got == [2, 5, 3, 4]
    # Few that go first leave their turns to the rest.
    assert [p.id.int for p in checking.in_turn([first[0], *rest], 3, now)] == [1, 5, 4]
    assert checking.in_turn(first + rest, 0, now) == checking.in_turn(first + rest, -3, now) == []


def test_a_turn_picks_up_where_the_last_stopped(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b", "c", "d")
    monkeypatch.setattr(allowance, "BY_ITSELF", 3)
    switch(owner, site)
    work()
    assert fake.order == ["a", "b", "c"]
    turn(site)
    assert len(fake.order) == 3
    again(owner, site)
    assert fake.order[3] == "d" and len(fake.order) == 6


def test_a_page_is_asked_about_once_a_day(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    work()
    turn(site)
    assert fake.order == ["a"]


def test_a_page_at_a_new_address_is_asked_about_again(owner, fake, site):
    [page] = add_pages(site, "a")
    switch(owner, site)
    work()
    Page.objects.filter(id=page.id).update(address=HOME + "moved")
    turn(site)
    assert fake.order == ["a", "moved"]
    turn(site)
    assert fake.order == ["a", "moved"]


def test_a_site_whose_pages_another_site_checks_has_its_days_too(owner, fake, site):
    [page] = add_pages(site, "x/a")
    other = site_for(owner, home=HOME + "x/", name="Other")
    use(owner, other, WWW)
    SitePage.objects.create(workspace_id=page.workspace_id, site_id=other, page=page)
    switch(owner, site)
    work()
    switch(owner, other)
    work()
    assert len(fake.inspected) == 1
    assert {str(d.site_id): d.checked for d in IndexDay.objects.all()} == {site: 1, other: 1}


def test_a_long_turn_lets_other_sites_in(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b", "c")
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    switch(owner, site)
    until_one_is_asked(fake)
    assert fake.order == ["a"]
    assert Job.objects.filter(kind=checking.JOB, status="queued").count() == 1
    work()
    assert fake.order == ["a", "b", "c"]


def test_an_outage_is_noticed_though_each_job_is_short(owner, fake, site, monkeypatch):
    add_pages(site, *"abcdefg")
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    fake.on_inspect = lambda address: refusal(503)
    switch(owner, site)
    work()
    assert SiteShare.objects.get().problem == "unreachable"
    assert set(fake.order) == set(list("abcdefg")[: checking.IN_A_ROW])


def test_each_page_goes_through_the_narrowest_property_that_has_it(owner, fake, site):
    fake.add(DOMAIN, {})
    use(owner, site, WWW, DOMAIN)
    add_pages(site, "a")
    add_pages(site, "b", home="https://shop.example.com/")
    add_pages(site, "c", home="https://notexample.com/")
    switch(owner, site)
    work()
    assert set(fake.inspected) == {(DOMAIN, "https://shop.example.com/b"), (WWW, HOME + "a")}
    said = owner.get(url(site)).json()
    assert said["outside"] == 1 and [p["pages"] for p in said["properties"]] == [1, 1]


def test_pages_left_out_of_the_site_are_not_asked_about(owner, fake, site):
    [page] = add_pages(site, "a")
    Page.objects.filter(id=page.id).update(excluded=True)
    switch(owner, site)
    work()
    assert fake.inspected == [] and not IndexDay.objects.exists()


# --- Google's limits ----------------------------------------------------------------------


def test_some_of_the_day_is_kept_for_people(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b")
    monkeypatch.setattr(allowance, "BY_ITSELF", 1)
    switch(owner, site)
    work()
    assert len(fake.order) == 1
    assert allowance.take(WWW, 2) == 0
    with pytest.raises(allowance.UsedUp):
        allowance.take(WWW, 2)


def test_a_full_minute_waits(monkeypatch):
    monkeypatch.setattr(allowance, "A_MINUTE", 2)
    now = timezone.now()
    assert [allowance.take(WWW, 9, now) for _ in range(2)] == [0, 0]
    assert allowance.take(WWW, 9, now + timedelta(seconds=20)) == pytest.approx(40)
    assert allowance.take(DOMAIN, 9, now) == 0
    assert allowance.take(WWW, 9, now + timedelta(seconds=60)) == 0
    assert allowance.used([WWW, DOMAIN, "sc-domain:other.example"]) == {
        WWW: 3,
        DOMAIN: 1,
        "sc-domain:other.example": 0,
    }


def test_a_try_again_after_no_answer_is_counted_too(owner, fake, site):
    add_pages(site, "a")
    said = iter([refusal(503)])
    fake.on_inspect = lambda address: next(said, None)
    switch(owner, site)
    work()
    assert len(fake.inspected) == 2 and Allowance.objects.get().used == 2


@pytest.mark.parametrize(
    ("wanted", "most", "given"),
    [
        ({"a": 10, "b": 5000, "c": 5000}, 1800, {"a": 10, "b": 895, "c": 895}),
        ({"a": 1, "b": 1}, 1800, {"a": 1, "b": 1}),
        ({"a": 5000}, 1800, {"a": 1800}),
        ({}, 1800, {}),
    ],
)
def test_sites_share_a_property_evenly_and_leave_what_they_do_not_need(wanted, most, given):
    assert allowance.split(wanted, most) == given


def test_sites_of_one_property_share_its_day(owner, fake, site, monkeypatch):
    monkeypatch.setattr(allowance, "BY_ITSELF", 4)
    add_pages(site, *"abcdef")
    other = site_for(owner, home=HOME + "x/", name="Other")
    use(owner, other, WWW)
    add_pages(other, *(f"x/{n}" for n in range(6)))
    # What the other wants is known before the first has its turn.
    SiteShare.objects.create(
        workspace=Workspace.objects.get(),
        site_id=other,
        site_url=WWW,
        key=allowance.key_of(WWW),
        pages=6,
        wanted=6,
        day=google_today(),
    )
    switch(owner, site)
    work()
    assert fake.order == ["a", "b"]
    switch(owner, other)
    work()
    assert fake.order[2:] == ["x/0", "x/1"]
    # One no longer checked leaves its part to the other.
    switch(owner, site, on=False)
    assert owner.get(url(other)).json()["properties"][0]["share"] == 4


@pytest.mark.parametrize(
    ("first", "rest", "share", "days"),
    [
        (0, 0, 1800, 0),
        (10, 500, 1800, 1),
        (100, 8500, 1800, 5),
        (3600, 3600, 1800, 4),
        (5000, 10, 1800, 3),
        (1, 1, 0, None),
    ],
)
def test_how_long_a_round_takes(first, rest, share, days):
    assert allowance.round_days(first, rest, share) == days


# --- what can go wrong --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("made", "problem"),
    [
        (lambda: refusal(429, "RESOURCE_EXHAUSTED"), "quota"),
        (lambda: refusal(503), "unreachable"),
        (lambda: httpx.Response(200, json={"inspectionResult": {}}), "unreachable"),
        (lambda: refusal(403, "PERMISSION_DENIED"), "no-access"),
        (lambda: refusal(403, "PERMISSION_DENIED", "SERVICE_DISABLED"), "api-off"),
    ],
)
def test_a_problem_is_said_and_only_a_pause_ends_by_itself(owner, fake, site, made, problem):
    add_pages(site, "a")
    fake.on_inspect = lambda address: made()
    switch(owner, site)
    work()
    [through] = owner.get(url(site)).json()["properties"]
    assert through["problem"] == problem
    pauses = problem in ("quota", "unreachable")
    assert bool(through["paused_until"]) == pauses
    waiting = Job.objects.filter(kind=checking.JOB, status="queued")
    assert waiting.count() == int(pauses)
    assert not PageIndex.objects.filter(checked__isnull=False).exists() and not IndexDay.objects.exists()
    # Put right, the next turn clears it.
    Allowance.objects.update(paused_until=None)
    PageIndex.objects.update(tried=timezone.now() - checking.EVERY)
    fake.on_inspect = lambda address: None
    SiteShare.objects.update(paused_until=None)
    waiting.update(run_after=timezone.now())
    turn(site)
    assert owner.get(url(site)).json()["properties"][0]["problem"] == ""
    assert PageIndex.objects.get().indexed


def test_pauses_get_longer(owner, fake, site):
    add_pages(site, "a")
    fake.on_inspect = lambda address: refusal(429)
    switch(owner, site)
    work()
    waits = []
    for _ in range(3):
        row = SiteShare.objects.get()
        waits.append(round((row.paused_until - timezone.now()).total_seconds() / 60))
        SiteShare.objects.update(paused_until=None)
        Allowance.objects.update(paused_until=None)
        Job.objects.filter(status="queued").update(run_after=timezone.now())
        work()
    assert waits == [2, 4, 8]


def test_a_paused_property_is_left_alone(owner, fake, site):
    add_pages(site, "a")
    fake.on_inspect = lambda address: refusal(429)
    switch(owner, site)
    work()
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    assert len(fake.inspected) == 1
    assert Job.objects.filter(status="queued", run_after__gt=timezone.now()).count() == 1


def test_an_address_google_refuses_holds_up_nothing_else(owner, fake, site):
    add_pages(site, "a", "b", "c")
    said = {HOME + "a": refusal(400, "INVALID_ARGUMENT"), HOME + "b": refusal(403, "PERMISSION_DENIED")}
    fake.on_inspect = said.get
    switch(owner, site)
    work()
    assert fake.order == ["a", "b", "c"]
    kept = {r.address.removeprefix(HOME): (r.checked is not None, r.error) for r in PageIndex.objects.all()}
    assert kept == {
        "a": (False, checking.BAD_ADDRESS),
        "b": (False, checking.NO_ANSWER),
        "c": (True, ""),
    }
    found = owner.get(url(site)).json()
    assert found["checked"] == 1 and found["properties"][0]["problem"] == ""


def test_a_property_that_cannot_be_read_stops_after_a_few(owner, fake, site):
    add_pages(site, *"abcdef")
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED")
    switch(owner, site)
    work()
    assert len(fake.inspected) == checking.IN_A_ROW
    assert owner.get(url(site)).json()["properties"][0]["problem"] == "no-access"
    # The next turn starts with others, so a few pages of another property's can't hold it up.
    fake.on_inspect = {HOME + a: refusal(403, "PERMISSION_DENIED") for a in "abc"}.get
    turn(site)
    assert fake.order[3:] == ["d", "e", "f"]
    assert owner.get(url(site)).json()["properties"][0]["problem"] == ""


@pytest.mark.parametrize("bad", [refusal(500), refusal(403, "PERMISSION_DENIED")])
def test_a_page_that_never_gets_an_answer_holds_up_nothing(owner, fake, site, bad):
    add_pages(site, *"abcd")
    fake.on_inspect = lambda address: bad if address == HOME + "b" else None
    switch(owner, site)
    work()
    assert set(fake.order) == set("abcd")
    assert owner.get(url(site)).json()["checked"] == 3
    again(owner, site)
    assert owner.get(url(site)).json()["properties"][0]["problem"] == ""
    assert PageIndex.objects.get(address=HOME + "b").error == checking.NO_ANSWER


def test_refused_pages_are_told_from_a_refused_property_by_one_it_has(owner, fake, site):
    add_pages(site, *"abcdef")
    refused = {HOME + a: refusal(403, "PERMISSION_DENIED") for a in "bcd"}
    fake.on_inspect = refused.get
    switch(owner, site)
    work()
    assert fake.order == [*"abcd", "a", *"ef"]
    # On its own later, with nothing else due.
    add_pages(site, "g")
    refused[HOME + "g"] = refusal(403, "PERMISSION_DENIED")
    turn(site)
    assert fake.order[7] == "g" and fake.order[8] in "aef" and len(fake.order) == 9
    assert owner.get(url(site)).json()["properties"][0]["problem"] == ""


def test_access_lost_part_way_stops_it(owner, fake, site):
    add_pages(site, *"abcdefgh")
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED") if len(fake.inspected) > 2 else None
    switch(owner, site)
    work()
    assert len(fake.inspected) == 2 + checking.IN_A_ROW + 1
    assert owner.get(url(site)).json()["properties"][0]["problem"] == "no-access"


def test_an_outage_stops_it_after_a_few(owner, fake, site):
    add_pages(site, *"abcdefgh")
    fake.on_inspect = lambda address: httpx.Response(200, json={}) if address != HOME + "a" else None
    switch(owner, site)
    work()
    assert fake.order == list("abcd")
    assert owner.get(url(site)).json()["properties"][0]["problem"] == "unreachable"


def test_a_pause_google_asks_for_is_the_propertys(owner, fake, site):
    add_pages(site, "a")
    other = site_for(owner, WWW + "other/", name="Other")
    use(owner, other, WWW)
    add_pages(other, "b")
    fake.on_inspect = lambda address: refusal(429)
    switch(owner, site)
    work()
    switch(owner, other)
    work()
    assert len(fake.inspected) == 1
    assert owner.get(url(other)).json()["properties"][0]["problem"] == "quota"


def test_a_site_that_cannot_check_leaves_its_share_to_others(owner, fake, site, monkeypatch):
    monkeypatch.setattr(allowance, "BY_ITSELF", 4)
    add_pages(site, *"abcd")
    other = SiteShare(
        workspace=Workspace.objects.get(),
        site=Site.objects.get(id=site_for(owner, WWW + "other/", name="Other")),
        site_url=WWW,
        key=allowance.key_of(WWW),
        day=google_today(),
        pages=9,
        wanted=9,
        problem="no-access",
    )
    other.save()
    assert owner.get(url(site)).json()["properties"][0]["share"] == 4
    switch(owner, site)
    work()
    assert len(fake.inspected) == 4


def a_day_later() -> None:
    PageIndex.objects.update(tried=timezone.now() - timedelta(days=1))
    Allowance.objects.update(day=google_today() - timedelta(days=1))
    SiteShare.objects.update(day=google_today() - timedelta(days=1))


@pytest.mark.parametrize("problem", ["reconnect", "no-access"])
def test_a_site_let_in_again_gets_its_share_back(owner, fake, site, monkeypatch, problem):
    monkeypatch.setattr(allowance, "BY_ITSELF", 4)
    monkeypatch.setattr(allowance, "A_DAY", 6)
    add_pages(site, *"abcdef")
    other = site_for(owner, WWW + "other/", name="Other")
    use(owner, other, WWW)
    add_pages(other, *"uvwxyz")
    for one in (site, other):
        switch(owner, one)
    work()
    SiteShare.objects.filter(site_id=other).update(problem=problem)
    for _ in range(3):
        a_day_later()
        fake.inspected.clear()
        # The site with no problem always comes first, and would take all of it.
        turn(site)
        turn(other)
    assert owner.get(url(other)).json()["properties"][0]["problem"] == ""
    assert sum(a in "abcdef" for a in fake.order) == sum(a in "uvwxyz" for a in fake.order) == 2


def test_a_page_one_property_is_refused_is_asked_about_through_another(owner, fake, site):
    [page] = add_pages(site, "a")
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED")
    switch(owner, site)
    work()
    other = site_for(owner, WWW + "other/", name="Other")
    fake.add(DOMAIN, {})
    use(owner, other, DOMAIN)
    SitePage.objects.create(workspace_id=page.workspace_id, site_id=other, page=page)
    fake.on_inspect = lambda address: None
    switch(owner, other)
    work()
    assert fake.inspected == [(WWW, HOME + "a"), (DOMAIN, HOME + "a")]
    assert owner.get(url(other)).json()["checked"] == 1


def test_a_property_taken_off_the_site_is_asked_no_more(owner, fake, site):
    add_pages(site, *"abcd")
    gone = lambda address: SiteProperty.objects.all().delete() and None  # noqa: E731
    fake.on_inspect = lambda address: gone(address) if len(fake.inspected) == 2 else None
    switch(owner, site)
    work()
    assert fake.order == ["a", "b"]
    # The answer that came after that is not kept.
    assert PageIndex.objects.count() == 1
    assert owner.get(url(site)).json()["state"] == "connect"


def test_a_refused_property_waits_for_the_next_turn_while_another_goes_on(owner, fake, site, monkeypatch):
    fake.add(DOMAIN, {})
    use(owner, site, WWW, DOMAIN)
    add_pages(site, *"abcd")
    add_pages(site, *"vwxyz", home="https://blog.example.com/")

    def ask(address: str):
        if address.startswith(HOME):
            return refusal(403, "PERMISSION_DENIED")
        # From here on each page has a job of its own.
        monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
        return None

    fake.on_inspect = ask
    switch(owner, site)
    work()
    asked = [site_url for site_url, _ in fake.inspected]
    assert (asked.count(WWW), asked.count(DOMAIN)) == (checking.IN_A_ROW, 5)


@pytest.mark.parametrize("again", ["the next turn", "starting again"])
def test_a_refused_property_is_asked_through_again(owner, fake, site, again):
    fake.add(DOMAIN, {})
    use(owner, site, WWW, DOMAIN)
    add_pages(site, "a")
    add_pages(site, "v", home="https://blog.example.com/")
    fake.on_inspect = lambda a: refusal(403, "PERMISSION_DENIED") if a.startswith(HOME) else refusal(429)
    switch(owner, site)
    work()
    waiting = Job.objects.get(kind=checking.JOB, status="queued")
    assert waiting.payload["over"]
    PageIndex.objects.update(tried=timezone.now() - timedelta(hours=9))
    if again == "starting again":
        switch(owner, site, False)
        switch(owner, site)
    else:
        payload = {**waiting.payload, "over_until": timezone.now().isoformat()}
        Job.objects.filter(id=waiting.id).update(payload=payload, run_after=timezone.now())
    fake.inspected.clear()
    fake.on_inspect = lambda a: None
    work()
    assert HOME + "a" in [address for _, address in fake.inspected]


def test_a_turn_that_comes_while_one_works_starts_afresh(owner, fake, site):
    fake.add(DOMAIN, {})
    use(owner, site, WWW, DOMAIN)
    add_pages(site, "a")
    add_pages(site, "v", home="https://blog.example.com/")
    switch(owner, site)
    began = Schedule.objects.get(kind=checking.JOB).due

    def refuse(address: str) -> httpx.Response:
        if address.startswith(HOME):
            return refusal(403, "PERMISSION_DENIED")
        # The next turn comes round, and another worker leaves it to this one.
        Schedule.objects.filter(kind=checking.JOB).update(due=began + checking.EVERY)
        return refusal(429)

    fake.on_inspect = refuse
    work()
    waiting = Job.objects.get(kind=checking.JOB, status="queued")
    assert datetime.fromisoformat(waiting.payload["over_until"]) == began


@pytest.mark.parametrize("moved", [False, True])
def test_a_late_refusal_never_covers_a_newer_answer(owner, site, moved):
    [page] = add_pages(site, "a")
    before = timezone.now()
    own = (page.workspace_id, page.id)
    with transaction.atomic():
        assert jobs.hold_workspace(page.workspace_id)
        at = page.address + "-new" if moved else page.address
        checking.keep_answer(*own, at, before + timedelta(seconds=5), {})
        checking.refused(*own, page.address, before, checking.NO_ANSWER, "")
    row = PageIndex.objects.get()
    assert (row.address, row.error, row.tried) == (at, "", before + timedelta(seconds=5))


def test_not_being_let_in_is_blamed_on_no_page(owner, fake, site):
    add_pages(site, "a")
    fake.live.clear()
    switch(owner, site)
    work()
    assert not PageIndex.objects.exists() and not fake.inspected


def test_many_bad_addresses_in_a_row_are_not_the_pages_fault(owner, fake, site):
    add_pages(site, *"abcdefgh")
    fake.on_inspect = lambda address: refusal(400, "INVALID_ARGUMENT")
    switch(owner, site)
    work()
    assert len(fake.inspected) == checking.IN_A_ROW
    assert owner.get(url(site)).json()["properties"][0]["problem"] == "unreachable"


def test_a_pause_is_never_made_shorter():
    now = timezone.now()
    allowance.take(WWW, 5)
    for hours in (4, 1):
        allowance.pause(WWW, now + timedelta(hours=hours))
    assert Allowance.objects.get().paused_until == now + timedelta(hours=4)


def test_an_old_problem_goes_even_with_nothing_left_to_check(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    work()
    SiteShare.objects.update(problem="connect")
    turn(site)
    assert len(fake.inspected) == 1
    assert owner.get(url(site)).json()["properties"][0]["problem"] == ""


def test_a_turn_stops_when_googles_day_ends(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b")
    today = google_today()
    now = [today]
    for module in (checking, allowance):
        monkeypatch.setattr(module, "google_today", lambda: now[0])
    fake.on_inspect = lambda address: now.__setitem__(0, today + timedelta(days=1))
    switch(owner, site)
    until_one_is_asked(fake)
    assert fake.order == ["a"]
    assert IndexDay.objects.get().day == today


def test_an_answer_for_an_address_the_page_no_longer_has_counts_for_nothing(owner, fake, site):
    [page] = add_pages(site, "a")
    switch(owner, site)
    work()
    Page.objects.filter(id=page.id).update(address=HOME + "moved")
    assert owner.get(url(site)).json()["checked"] == 0
    fake.on_inspect = lambda address: refusal(400, "INVALID_ARGUMENT")
    turn(site)
    row = PageIndex.objects.get()
    assert (row.address, row.indexed, row.answer, row.error) == (
        HOME + "moved",
        None,
        {},
        checking.BAD_ADDRESS,
    )


def test_disconnecting_stops_it_and_says_so(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    disconnect(owner)
    work()
    assert fake.inspected == []
    assert owner.get(url(site)).json()["properties"][0]["problem"] == "connect"


def test_a_withdrawn_grant_asks_to_reconnect(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    fake.live.clear()
    work()
    assert owner.get(url(site)).json()["properties"][0]["problem"] == "reconnect"


# --- the switch ---------------------------------------------------------------------------


def test_nothing_is_asked_until_someone_starts_it(owner, fake, site):
    add_pages(site, "a")
    said = owner.get(url(site)).json()
    assert (said["state"], said["next_due"], said["round_days"]) == ("off", None, 1)
    schedules.tick()
    work()
    assert fake.inspected == []


def test_turning_it_off_part_way_stops_and_keeps_what_is_known(owner, fake, site):
    add_pages(site, "a", "b", "c")
    fake.on_inspect = lambda address: switch(owner, site, on=False) and None if address[-1] == "b" else None
    switch(owner, site)
    work()
    assert fake.order == ["a", "b"]
    assert PageIndex.objects.count() == 1
    # The rest of the day goes to others, but what it used is not forgotten.
    assert SiteShare.objects.values_list("pages", "wanted", "used").get() == (0, 1, 1)
    switch(owner, site)
    assert owner.get(url(site)).json()["properties"][0]["checked_today"] == 1
    switch(owner, site, on=False)
    Job.objects.filter(kind=checking.JOB, status="queued").delete()
    assert not Job.objects.filter(kind=checking.JOB, status__in=["queued", "failed"]).exists()
    said = owner.get(url(site)).json()
    assert (said["state"], said["checked"]) == ("off", 1)


def test_starting_twice_queues_one_job(owner, fake, site):
    switch(owner, site)
    switch(owner, site)
    assert Job.objects.filter(kind=checking.JOB).count() == 1


def test_a_site_with_no_property_has_nothing_to_ask_through(owner, fake):
    alone = site_for(owner)
    add_pages(alone, "a")
    said = owner.get(url(alone)).json()
    assert (said["state"], said["outside"], said["round_days"]) == ("connect", 1, None)
    assert "property" in switch(owner, alone, status=400)["detail"]


@pytest.mark.parametrize("role", ["member", "guest"])
def test_only_owners_and_admins_see_or_change_it(owner, fake, site, role):
    Membership.objects.update(role=role)
    assert owner.get(url(site)).status_code == 403
    switch(owner, site, status=403)


def test_another_workspaces_site_is_not_found(owner, fake, site):
    other = Workspace.objects.create(organisation=Workspace.objects.get().organisation, name="Other")
    Site.objects.filter(id=site).update(workspace=other)
    assert owner.get(url(site)).status_code == 404
    switch(owner, site, status=404)


def test_deleting_the_site_takes_its_days_and_switch_and_leaves_the_pages(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    work()
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert not IndexDay.objects.exists() and not SiteShare.objects.exists()
    assert not Schedule.objects.filter(kind=checking.JOB).exists()
    assert PageIndex.objects.count() == 1


def test_it_has_a_thread_of_its_own():
    assert checking.JOB in jobs.INSPECT_KINDS
    assert not set(jobs.INSPECT_KINDS) & set(jobs.LONG_KINDS + jobs.SCORE_KINDS)


def test_a_google_answer_is_never_logged(owner, fake, site, caplog):
    add_pages(site, "a")
    fake.on_inspect = lambda address: refusal(503)
    switch(owner, site)
    work()
    assert "ya29.sentinel" not in caplog.text and properties.google_today()
