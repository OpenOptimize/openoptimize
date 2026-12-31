"""Core Web Vitals from Chrome's public figures: docs/decisions/0199. Every number is made up, and
the answers have the shape of Google's reference."""

import json
import logging
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from django.utils import timezone

from accounts.models import Membership
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googleindex import checking
from sites.models import Page, Site
from webvitals import crux, listing, reading
from webvitals.models import Pace, PageVitals, SiteVitals, VitalsCheck

from .helpers import send
from .test_google_index import HOME, add_pages
from .test_search_console import site_for

pytestmark = pytest.mark.django_db(transaction=True)
KEY = "crux-sentinel-key"
ORIGIN = HOME.rstrip("/")
GOOD = {"lcp": 1800, "inp": 120, "cls": "0.05"}
SLOW = {"lcp": 4600, "inp": 120, "cls": "0.05"}


def day(when: date) -> dict:
    return {"year": when.year, "month": when.month, "day": when.day}


def answer(*weeks: dict, last: date = date(2026, 12, 26), about: dict | None = None) -> dict:
    """As `queryHistoryRecord` answers: one entry a week in each series, the newest last."""
    metrics = {}
    for name, said in crux.METRICS.items():
        if all(week.get(name) is None for week in weeks):
            continue
        metrics[said] = {
            "histogramTimeseries": [
                {"start": 0, "end": 1, "densities": [part if name in w else "NaN" for w in weeks]}
                for part in (0.8, 0.15, 0.05)
            ],
            "percentilesTimeseries": {"p75s": [week.get(name) for week in weeks]},
        }
    ends = [last - timedelta(weeks=n) for n in reversed(range(len(weeks)))]
    return {
        "record": {
            "key": about or {},
            "metrics": metrics,
            "collectionPeriods": [
                {"firstDate": day(end - timedelta(days=27)), "lastDate": day(end)} for end in ends
            ],
        }
    }


def refusal(code: int, reason: str = "") -> httpx.Response:
    details = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}] if reason else []
    return httpx.Response(code, json={"error": {"code": code, "details": details}})


class FakeCrux:
    """Stands in for `httpx.post`. What it holds is by address and kind of device, or by address."""

    def __init__(self) -> None:
        self.held: dict = {}
        self.asked: list[tuple[str, str]] = []
        self.bodies: list[dict] = []

    def __call__(self, url: str, json: dict, headers: dict, timeout: int) -> httpx.Response:
        assert url == crux.URL and headers == {"X-Goog-Api-Key": KEY}
        address, form = json.get("url") or json["origin"], json["formFactor"].lower()
        self.bodies.append(json)
        self.asked.append((address, form))
        found = self.held.get((address, form), self.held.get(address))
        found = found() if callable(found) else found
        if isinstance(found, Exception):
            raise found
        if found is None:
            return refusal(404)
        return found if isinstance(found, httpx.Response) else httpx.Response(200, json=found)

    @property
    def order(self) -> list[str]:
        """The pages asked about on a phone, in turn."""
        return [a.removeprefix(HOME) for a, form in self.asked if form == "phone" and a != ORIGIN]


@pytest.fixture
def fake(monkeypatch) -> FakeCrux:
    monkeypatch.setenv("GOOGLE_CRUX_API_KEY", KEY)
    monkeypatch.setattr(crux, "RETRIES", ())
    made = FakeCrux()
    monkeypatch.setattr(crux.httpx, "post", made)
    return made


@pytest.fixture
def site(owner) -> str:
    return site_for(owner, HOME)


def url(site: str, rest: str = "") -> str:
    return f"/api/sites/{site}/web-vitals{rest}"


def switch(client, site: str, on: bool = True, status: int = 200) -> dict:
    response = send(client, "put", url(site, "/automatic"), {"on": on})
    assert response.status_code == status, response.content
    return response.json()


def work() -> None:
    while jobs.run_next(jobs.VITALS_KINDS):
        pass


def turn(site: str) -> None:
    Schedule.objects.filter(kind=reading.JOB, subject=site).update(due=timezone.now())
    schedules.tick()
    work()


def shown(client, address: str) -> dict:
    response = client.get(address)
    assert response.status_code == 200, response.content
    return response.json()


def clicks(monkeypatch, found: dict[str, int]) -> None:
    ids = dict(Page.objects.values_list("address", "id"))
    monkeypatch.setattr(checking, "clicks_of", lambda w, s: {ids[HOME + a]: n for a, n in found.items()})
    monkeypatch.setattr(listing.search_pages, "_last_day", lambda w, s: date(2026, 12, 28))


# --- reading an answer --------------------------------------------------------------------


def test_an_answer_is_read_week_by_week():
    found = crux.read(answer({"lcp": 2600}, {}, GOOD, about={"url": HOME}))
    assert found.latest == {"lcp": 1800, "inp": 120, "cls": 0.05}
    assert (found.first_day, found.last_day) == (date(2026, 11, 29), date(2026, 12, 26))
    # The week with nothing isn't there, and what a week lacks is empty and not 0.
    assert [(w["day"], w["lcp"], w["cls"]) for w in found.history] == [
        ("2026-12-12", 2600, None),
        ("2026-12-26", 1800, 0.05),
    ]
    assert found.spread["lcp"] == [0.8, 0.15, 0.05]


def test_an_old_figure_is_not_given_as_the_latest():
    found = crux.read(answer(GOOD, {"lcp": 1900}))
    assert found.latest == {"lcp": 1900, "inp": None, "cls": None}
    assert found.spread.keys() == {"lcp"}


@pytest.mark.parametrize("odd", [None, [], {}, {"record": {}}, {"record": {"collectionPeriods": [{}]}}])
def test_an_answer_in_another_shape_is_none_at_all(odd):
    with pytest.raises(crux.Unreachable):
        crux.read(odd)


def test_odd_numbers_are_left_out():
    odd = answer({"lcp": "NaN", "inp": -4, "cls": "x"})
    assert crux.read(odd).latest == {"lcp": None, "inp": None, "cls": None}
    short = answer(GOOD, GOOD)
    short["record"]["metrics"][crux.METRICS["lcp"]]["percentilesTimeseries"]["p75s"] = [1]
    assert crux.read(short).latest["lcp"] is None


@pytest.mark.parametrize(
    ("lcp", "inp", "cls", "state"),
    [
        (2500, 200, 0.1, "passes"),
        (2501, 200, 0.1, "fails"),
        (2500, 201, 0.1, "fails"),
        (2500, 200, 0.11, "fails"),
        (2500, None, 0.1, "passes"),
        (None, 100, 0.1, "unsure"),
        (9000, 100, None, "unsure"),
        (None, None, None, "none"),
    ],
)
def test_passing_is_googles_rule(lcp, inp, cls, state):
    assert crux.state(lcp, inp, cls) == state


def test_a_figure_on_the_line_gets_the_better_mark():
    assert [crux.rating("lcp", v) for v in (2500, 2501, 4000, 4001)] == ["good", "improve", "improve", "poor"]
    assert crux.rating("cls", 0.25) == "improve" and crux.rating("inp", None) == ""


@pytest.mark.parametrize(
    ("now", "out"),
    [
        ("2026-12-29T04:00", "2026-12-29T04:00"),
        ("2026-12-29T03:59", "2026-12-22T04:00"),
        ("2026-12-28T12:00", "2026-12-22T04:00"),
        ("2026-12-31T00:00", "2026-12-29T04:00"),
    ],
)
def test_a_week_counts_as_out_from_the_tuesday(now, out):
    moment = datetime.fromisoformat(now).replace(tzinfo=UTC)
    assert reading.released(moment) == datetime.fromisoformat(out).replace(tzinfo=UTC)


# --- the round ----------------------------------------------------------------------------


def test_the_site_and_its_pages_are_read_on_both(owner, fake, site):
    [fast, slow, none] = add_pages(site, "fast", "slow", "none")
    fake.held = {ORIGIN: answer(GOOD), HOME + "fast": answer(GOOD), HOME + "slow": answer(GOOD, SLOW)}
    fake.held[HOME + "slow", "desktop"] = answer({"lcp": 1000})
    assert switch(owner, site)["reading"]
    work()
    found = shown(owner, url(site))
    assert (found["on"], found["reading"], found["problem"], found["pages"]) == (True, False, "", 3)
    assert found["origin"] == ORIGIN and found["site"]["phone"]["state"] == "passes"
    assert found["shares"]["phone"]["pages"] == {
        "passes": 1,
        "fails": 1,
        "unsure": 0,
        "none": 1,
        "unknown": 0,
    }
    assert found["shares"]["desktop"]["pages"]["unsure"] == 1
    # Without Search Console nobody knows how many clicks a page has.
    assert found["shares"]["phone"]["clicks"] is None
    page = shown(owner, url(site, f"/pages/{slow.id}"))
    assert (page["phone"]["lcp"], page["phone"]["ratings"]["lcp"], page["desktop"]["cls"]) == (
        4600,
        "poor",
        None,
    )
    assert [w["lcp"] for w in page["phone"]["history"]] == [1800, 4600]
    assert shown(owner, url(site, f"/pages/{none.id}"))["phone"]["state"] == "none"
    assert fake.bodies[0] == {
        "origin": ORIGIN,
        "formFactor": "PHONE",
        "metrics": list(crux.METRICS.values()),
        "collectionPeriodCount": 40,
    }


def test_the_pages_with_most_clicks_go_first(owner, fake, site, monkeypatch):
    add_pages(site, "a", "few", "many")
    clicks(monkeypatch, {"few": 2, "many": 90})
    switch(owner, site)
    work()
    assert fake.asked[:2] == [(ORIGIN, "phone"), (ORIGIN, "desktop")]
    assert fake.order == ["many", "few", "a"]


def test_the_share_of_clicks_says_what_isnt_known(owner, fake, site, monkeypatch):
    add_pages(site, "fast", "slow", "none", "new")
    clicks(monkeypatch, {"fast": 60, "slow": 30, "none": 10})
    fake.held = {HOME + "fast": answer(GOOD), HOME + "slow": answer(SLOW), HOME + "new": refusal(500)}
    switch(owner, site)
    work()
    share = shown(owner, url(site))["shares"]["phone"]
    assert share["clicks"] == {"passes": 60, "fails": 30, "unsure": 0, "none": 10, "unknown": 0}
    assert share["pages"]["unknown"] == 1


def test_each_is_asked_about_once_a_week_and_a_new_page_the_next_day(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    work()
    assert len(fake.asked) == 4
    add_pages(site, "b")
    turn(site)
    assert fake.asked[4:] == [(HOME + "b", "phone"), (HOME + "b", "desktop")]
    ago = timezone.now() - timedelta(days=8)
    PageVitals.objects.update(tried=ago)
    SiteVitals.objects.update(tried=ago)
    turn(site)
    assert len(fake.asked) == 12


def test_a_page_at_a_new_address_starts_again(owner, fake, site):
    [page] = add_pages(site, "a")
    fake.held = {HOME + "a": answer(GOOD)}
    switch(owner, site)
    work()
    Page.objects.filter(id=page.id).update(address=HOME + "moved")
    assert shown(owner, url(site, f"/pages/{page.id}"))["phone"]["state"] == "unknown"
    turn(site)
    found = shown(owner, url(site, f"/pages/{page.id}"))["phone"]
    assert (found["state"], found["history"]) == ("none", [])


def test_weeks_google_no_longer_gives_stay(owner, fake, site):
    [page] = add_pages(site, "a")
    fake.held = {HOME + "a": answer(SLOW, SLOW, last=date(2026, 12, 19))}
    switch(owner, site)
    work()
    PageVitals.objects.update(tried=timezone.now() - timedelta(days=8))
    fake.held = {HOME + "a": answer(GOOD, GOOD)}
    turn(site)
    found = shown(owner, url(site, f"/pages/{page.id}"))["phone"]
    assert [w["lcp"] for w in found["history"]] == [4600, 1800, 1800]
    # Once it has too few visits its figures go, and not its past.
    PageVitals.objects.update(tried=timezone.now() - timedelta(days=8))
    fake.held = {}
    turn(site)
    found = shown(owner, url(site, f"/pages/{page.id}"))["phone"]
    assert (found["state"], found["lcp"], found["last_day"], len(found["history"])) == ("none", None, None, 3)


def test_figures_for_a_shorter_address_say_so(owner, fake, site):
    [page] = add_pages(site, "a?id=1")
    fake.held = {HOME + "a?id=1": answer(GOOD, about={"url": HOME + "a", "formFactor": "PHONE"})}
    switch(owner, site)
    work()
    assert shown(owner, url(site, f"/pages/{page.id}"))["phone"]["measured"] == HOME + "a"


# --- what can go wrong --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("refused", "problem"),
    [
        (refusal(400, "API_KEY_INVALID"), "key"),
        (refusal(403, "API_KEY_SERVICE_BLOCKED"), "key"),
        (refusal(403, "SERVICE_DISABLED"), "api-off"),
        (refusal(429), "quota"),
    ],
)
def test_a_problem_with_the_key_stops_it_at_once(owner, fake, site, refused, problem):
    add_pages(site, "a")
    fake.held = {ORIGIN: refused}
    switch(owner, site)
    work()
    found = shown(owner, url(site))
    assert (found["problem"], len(fake.asked)) == (problem, 1)
    assert found["site"]["phone"]["state"] == "unknown"
    fake.held = {}
    assert send(owner, "post", url(site, "/again"), {}).status_code == 202
    work()
    assert shown(owner, url(site))["problem"] == "" and len(fake.asked) == 5
    assert not Job.objects.filter(status=Job.Status.QUEUED, kind=reading.JOB).exists()


def test_trying_again_asks_about_what_got_no_answer_and_says_it_works(owner, fake, site):
    add_pages(site, "a", "b")
    down = refusal(503)
    fake.held = dict.fromkeys([ORIGIN, HOME + "a", HOME + "b"], down)
    switch(owner, site)
    work()
    assert (shown(owner, url(site))["problem"], len(fake.asked)) == ("unreachable", 5)
    fake.held = {}
    assert send(owner, "post", url(site, "/again"), {}).json()["problem"] == ""
    work()
    assert len(fake.asked) == 11
    assert shown(owner, url(site))["shares"]["phone"]["pages"]["none"] == 2


def test_a_problem_is_no_longer_said_once_google_answers(owner, fake, site):
    add_pages(site, "a")
    fake.held = {ORIGIN: refusal(403, "API_KEY_INVALID")}
    switch(owner, site)
    work()
    during = []
    fake.held = {HOME + "a": lambda: during.append(shown(owner, url(site))["problem"])}
    turn(site)
    assert during == ["", ""]


def test_an_outage_is_said_when_little_was_due(owner, fake, site):
    fake.held = {ORIGIN: refusal(503)}
    switch(owner, site)
    work()
    assert (shown(owner, url(site))["problem"], len(fake.asked)) == ("unreachable", 2)


def test_one_odd_page_is_no_outage(owner, fake, site):
    add_pages(site, "a")
    fake.held = {HOME + "a": refusal(503)}
    switch(owner, site)
    work()
    PageVitals.objects.update(tried=timezone.now() - timedelta(days=1))
    turn(site)
    assert len(fake.asked) == 6 and shown(owner, url(site))["problem"] == ""


def test_two_odd_pages_are_no_outage_when_the_site_was_answered(owner, fake, site):
    add_pages(site, "a", "b")
    fake.held = {HOME + "a": refusal(503), HOME + "b": refusal(503)}
    switch(owner, site)
    work()
    PageVitals.objects.update(tried=timezone.now() - timedelta(days=1))
    turn(site)
    assert shown(owner, url(site))["problem"] == ""


def test_an_outage_is_said_though_another_site_waits(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b")
    fake.held = dict.fromkeys([ORIGIN, HOME + "a", HOME + "b"], refusal(503))
    monkeypatch.setattr(reading, "SLICE_SECONDS", -1)
    monkeypatch.setattr(reading, "_another_waits", lambda: True)
    switch(owner, site)
    work()
    assert (shown(owner, url(site))["problem"], len(fake.asked)) == ("unreachable", 1)


def test_an_outage_after_an_answer_is_said_though_another_site_waits(owner, fake, site, monkeypatch):
    pages = add_pages(site, *"abcdefgh")
    fake.held = dict.fromkeys([p.address for p in pages], refusal(503))
    monkeypatch.setattr(reading, "SLICE_SECONDS", -1)
    monkeypatch.setattr(reading, "_another_waits", lambda: True)
    switch(owner, site)
    work()
    # The site itself on both kinds of device, then as many as it takes to be sure.
    assert (shown(owner, url(site))["problem"], len(fake.asked)) == ("unreachable", 2 + reading.IN_A_ROW)


def test_a_pause_goes_on_by_itself(owner, fake, site):
    add_pages(site, "a")
    fake.held = {HOME + "a": refusal(429)}
    switch(owner, site)
    work()
    waiting = Job.objects.get(kind=reading.JOB, status=Job.Status.QUEUED)
    assert waiting.run_after > timezone.now() + timedelta(minutes=14)
    assert not shown(owner, url(site))["reading"]
    fake.held = {}
    Job.objects.filter(id=waiting.id).update(run_after=timezone.now())
    work()
    # What was answered isn't asked about again.
    assert fake.asked[2:] == [(HOME + "a", "phone")] * 2 + [(HOME + "a", "desktop")]


def test_an_outage_stops_it_after_a_few_and_one_bad_page_doesnt(owner, fake, site):
    pages = add_pages(site, *"abcdefgh")
    fake.held = {HOME + "a": refusal(400), HOME + "b": httpx.ConnectError("no")}
    switch(owner, site)
    work()
    assert len(fake.asked) == 18 and shown(owner, url(site))["problem"] == ""
    assert shown(owner, url(site, f"/pages/{pages[0].id}"))["phone"]["error"] == "bad-address"
    assert shown(owner, url(site))["shares"]["phone"]["pages"]["unknown"] == 1
    # Only the one that got no answer is tried again, the next day.
    PageVitals.objects.update(tried=timezone.now() - timedelta(hours=13))
    monday = reading.released(timezone.now())
    if timezone.now() - timedelta(hours=13) >= monday:
        turn(site)
        assert fake.asked[18:] == [(HOME + "b", "phone"), (HOME + "b", "desktop")]
    fake.held = dict.fromkeys([ORIGIN, *(p.address for p in pages)], refusal(503))
    PageVitals.objects.all().delete()
    SiteVitals.objects.all().delete()
    before = len(fake.asked)
    turn(site)
    assert len(fake.asked) == before + 5 and shown(owner, url(site))["problem"] == "unreachable"


def test_the_minutes_limit_is_the_installs(owner, fake, site, monkeypatch):
    slept = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        Pace.objects.update(minute=timezone.now() - timedelta(minutes=2))

    monkeypatch.setattr(reading, "A_MINUTE", 3)
    monkeypatch.setattr(reading.time, "sleep", sleep)
    add_pages(site, "a", "b")
    switch(owner, site)
    work()
    assert len(fake.asked) == 6 and len(slept) == 1


def test_a_long_round_lets_another_site_in(owner, fake, site, monkeypatch):
    monkeypatch.setattr(reading, "SLICE_SECONDS", -1)
    other = site_for(owner, "https://two.example.com/", name="Two")
    switch(owner, site)
    switch(owner, other)
    work()
    assert [a for a, _ in fake.asked] == [ORIGIN, "https://two.example.com"] * 2


def test_turning_it_off_part_way_stops_it(owner, fake, site):
    add_pages(site, "a")
    fake.held = {ORIGIN: lambda: switch(owner, site, False) and None}
    switch(owner, site)
    work()
    assert len(fake.asked) == 1 and not SiteVitals.objects.exists()
    assert not shown(owner, url(site))["on"]


def test_the_key_is_never_told(owner, fake, site, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    fake.held = {ORIGIN: httpx.ConnectError("no")}
    switch(owner, site)
    work()
    monkeypatch.setenv("GOOGLE_CRUX_API_KEY", "crux sentinel\nkey")
    PageVitals.objects.all().delete()
    SiteVitals.objects.all().delete()
    turn(site)
    found = shown(owner, url(site))
    assert found["problem"] == "key"
    assert "sentinel" not in caplog.text + json.dumps(found)


def test_without_a_key_nothing_is_asked(owner, fake, site, monkeypatch):
    switch(owner, site)
    monkeypatch.delenv("GOOGLE_CRUX_API_KEY")
    work()
    assert not fake.asked and not shown(owner, url(site))["ready"]
    assert switch(owner, site, status=400)["detail"].startswith("This install has no Google key")


# --- the list, and who may see it ---------------------------------------------------------


def test_the_list_is_narrowed_and_sorted(owner, fake, site, monkeypatch):
    add_pages(site, "fast", "slow", "none")
    clicks(monkeypatch, {"fast": 5, "none": 9})
    fake.held = {HOME + "fast": answer(GOOD), HOME + "slow": answer(SLOW)}
    fake.held[HOME + "fast", "desktop"] = answer(SLOW)
    switch(owner, site)
    work()

    def tails(query: str) -> list[str]:
        return [r["address"].removeprefix(HOME) for r in shown(owner, url(site, f"/pages{query}"))["rows"]]

    assert tails("") == ["none", "fast", "slow"]
    # The slowest first, and one without a figure last either way.
    assert tails("?sort=lcp") == ["slow", "fast", "none"]
    assert tails("?sort=lcp&direction=asc") == ["fast", "slow", "none"]
    assert tails("?state=fails") == ["slow"] and tails("?state=fails&form=desktop") == ["fast", "slow"]
    assert tails("?q=FAS") == ["fast"] and tails("?page=9") == ["none", "fast", "slow"]


def test_it_is_for_owners_and_admins(owner, fake, site):
    [page] = add_pages(site, "a")
    Membership.objects.update(role=Membership.Role.MEMBER)
    for rest in ("", "/pages", f"/pages/{page.id}"):
        assert owner.get(url(site, rest)).status_code == 403
    switch(owner, site, status=403)


def test_deleting_the_site_takes_its_own_and_leaves_the_pages(owner, fake, site):
    add_pages(site, "a")
    site_for(owner, "https://two.example.com/", name="Two")
    switch(owner, site)
    work()
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert not SiteVitals.objects.exists() and not VitalsCheck.objects.exists()
    assert not Schedule.objects.filter(kind=reading.JOB).exists()
    assert PageVitals.objects.count() == 2 and not Site.objects.filter(id=site).exists()


def test_every_kind_has_the_thread():
    assert jobs.VITALS_KINDS == (reading.JOB,)
