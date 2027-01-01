"""Importing Google Analytics (docs/decisions/0141), against made-up answers in the shape Google's
reference gives."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from django.utils import timezone

from accounts.models import Workspace
from analytics import importing, kinds, properties, reports
from analytics.models import (
    FIGURES,
    AnalyticsGap,
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    HostDay,
    KeyEventDay,
    Kind,
    LandingChannelDay,
    LandingCountryDay,
    LandingDay,
    LandingSourceDay,
    PageViewDay,
    SiteAnalytics,
    TotalDay,
)
from briefs import jobs
from briefs.models import Job
from googledata import console, google

from .helpers import send
from .test_google_connection import FakeGoogle, accounts, disconnect, id_token, start
from .test_site_pages import make_site

pytestmark = pytest.mark.django_db(transaction=True)

SCOPE = f"openid {google.EMAIL_SCOPE} {google.SCOPES[google.ANALYTICS]}"
TODAY = datetime.now(UTC).date()
NUMBER = "123456789"
METRICS = {*kinds.WHOLE, *kinds.PAGE, "eventCount"}
DIMENSIONS = {"date", *(d for spec in kinds.SPECS.values() for d in spec.dimensions)}


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


def visit(path: str = "/", host: str = "www.example.com", **more) -> dict:
    """Some visits that began on this page, all alike."""
    return {
        "hostName": host,
        "landingPage": path,
        "pagePath": path,
        "sessionDefaultChannelGroup": "Organic Search",
        "sessionSource": "google",
        "sessionMedium": "organic",
        "countryId": "AU",
        "deviceCategory": "mobile",
        "eventName": "sign_up",
        "pageTitle": "A page",
        "pageReferrer": "",
        "sessions": 1,
        "keyEvents": 0,
        "totalRevenue": 0,
        **more,
    }


def error(status: int, said: str, reason: str = "") -> httpx.Response:
    details = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}] if reason else []
    body = {"code": status, "message": "x", "status": said, "details": details}
    return httpx.Response(status, json={"error": body})


class FakeAnalytics(FakeGoogle):
    """Google Analytics as well: properties, and visits for each day of each."""

    def __init__(self) -> None:
        super().__init__()
        self.scope = SCOPE
        self.properties: dict[str, dict] = {}
        self.days: dict[str, dict[date, list[dict]]] = {}
        self.asked: list[dict] = []
        self.on_report = lambda body: None
        self.metadata: dict = {}
        self.quota: dict = {}
        # Which access tokens aren't shown revenue, and which can't read a property.
        self.blind: set[str] = set()
        self.barred: set[str] = set()
        # Whose each refresh token is.
        self.whose: dict[str, str] = {}

    def add(self, number: str = NUMBER, days: dict | None = None, **about) -> None:
        self.properties[number] = {
            "name": f"properties/{number}",
            "displayName": f"Site {number}",
            "timeZone": "Etc/UTC",
            "currencyCode": "AUD",
            "createTime": "2026-01-01T02:03:04.123456789Z",
            "serviceLevel": "GOOGLE_ANALYTICS_STANDARD",
            **about,
        }
        self.days[number] = days or {}

    def answer(self, transport, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == google.REVOKE_URL:
            who = self.whose[httpx.QueryParams(request.content.decode())["token"]]
            self.live = {t: scope for t, scope in self.live.items() if self.whose[t] != who}
            return httpx.Response(200, json={})
        if not url.startswith((reports.ADMIN, reports.DATA)):
            found = super().answer(transport, request)
            data = dict(x.split("=", 1) for x in request.content.decode().split("&") if "=" in x)
            if data.get("grant_type") == "refresh_token" and found.status_code == 200:
                # A token of its own for each account.
                refresh = httpx.QueryParams(request.content.decode())["refresh_token"]
                token = f"ya29.{refresh}"
                return httpx.Response(200, json={**found.json(), "access_token": token})
            return found
        token = request.headers["authorization"].removeprefix("Bearer ").removeprefix("ya29.")
        if token not in self.live:
            return error(401, "UNAUTHENTICATED")
        if url.startswith(f"{reports.ADMIN}/accountSummaries"):
            page = int(request.url.params.get("pageToken", "0"))
            every = [] if token in self.barred else list(self.properties.values())
            shown = [{"property": p["name"], "displayName": p["displayName"]} for p in every[page : page + 1]]
            said = {"accountSummaries": [{"displayName": "Agency", "propertySummaries": shown}]}
            more = {"nextPageToken": str(page + 1)} if page + 1 < len(every) else {}
            return httpx.Response(200, json={**said, **more})
        number = url.split("/properties/")[1].split(":")[0]
        if token in self.barred or number not in self.properties:
            return error(403, "PERMISSION_DENIED")
        if request.method == "GET":
            return httpx.Response(200, json=self.properties[number])
        body = json.loads(request.content)
        self.asked.append(body)
        refused = self.on_report(body)
        return refused if refused is not None else self.report(number, body, token)

    def report(self, number: str, body: dict, token: str) -> httpx.Response:
        [span] = body["dateRanges"]
        dims = [d["name"] for d in body["dimensions"]]
        names = [m["name"] for m in body["metrics"]]
        if not set(dims) <= DIMENSIONS or not set(names) <= METRICS or len(dims) > 9 or len(names) > 10:
            return error(400, "INVALID_ARGUMENT")
        assert dims == ["date"] or span["startDate"] == span["endDate"]
        assert body["returnPropertyQuota"] is True
        titled = body.get("dimensionFilter")
        words = (
            [e["filter"]["stringFilter"]["value"] for e in titled["orGroup"]["expressions"]] if titled else []
        )
        totals: dict[tuple, dict] = {}
        for day, visits in self.days[number].items():
            if not span["startDate"] <= day.isoformat() <= span["endDate"]:
                continue
            for v in visits:
                if titled and not any(w.casefold() in v["pageTitle"].casefold() for w in words):
                    continue
                key = tuple(day.strftime("%Y%m%d") if d == "date" else v[d] for d in dims)
                row = totals.setdefault(key, dict.fromkeys(names, 0))
                for name in names:
                    fallback = {"eventCount": 1, "totalRevenue": 0}.get(name, v["sessions"])
                    row[name] += v.get(name, fallback)
        blind = token in self.blind and "totalRevenue" in names
        only = body.get("metricFilter", {}).get("filter")
        rows = [
            {
                "dimensionValues": [{"value": k} for k in key],
                "metricValues": [
                    {"value": "0" if blind and n == "totalRevenue" else str(row[n])} for n in names
                ],
            }
            for key, row in sorted(totals.items())
            if not only or row[only["fieldName"]] > only["numericFilter"]["value"]["doubleValue"]
        ]
        offset, limit = int(body["offset"]), int(body["limit"])
        said: dict = {"metadata": {"currencyCode": "AUD", **self.metadata}, "kind": "analyticsData#runReport"}
        if rows:
            said |= {"rows": rows[offset : offset + limit], "rowCount": len(rows)}
        if blind:
            hidden = {"metricName": "totalRevenue", "restrictedMetricTypes": ["REVENUE_DATA"]}
            said["metadata"]["schemaRestrictionResponse"] = {"activeMetricRestrictions": [hidden]}
        if self.quota:
            said["propertyQuota"] = self.quota
        return httpx.Response(200, json=said)

    def kinds_asked(self, day: date) -> list[tuple[str, ...]]:
        """The splits asked for of one day."""
        return [
            tuple(d["name"] for d in b["dimensions"])
            for b in self.asked
            if b["dateRanges"][0] == {"startDate": day.isoformat(), "endDate": day.isoformat()}
            and b["dimensions"] != [{"name": "date"}]
        ]


@pytest.fixture
def fake(monkeypatch, settings) -> FakeAnalytics:
    settings.GOOGLE_CLIENT_ID = "client-id.apps.googleusercontent.com"
    settings.GOOGLE_CLIENT_SECRET = "client-secret-sentinel-0123456789"
    settings.CSRF_TRUSTED_ORIGINS = []
    found = FakeAnalytics()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda t, r: found.answer(t, r))
    monkeypatch.setattr(console.time, "sleep", lambda s: None)
    return found


def connect(client, fake, who: str = "1001", email: str = "sam@agency.example") -> str:
    """Connect an account, and give back its refresh token."""
    fake.id_token = id_token(sub=who, email=email)
    before = set(fake.live)
    client.get(fake.allow(start(client, product="analytics")))
    [token] = set(fake.live) - before
    fake.whose[token] = who
    return token


def path(site: str, tail: str = "") -> str:
    return f"/api/sites/{site}/analytics{tail}"


def use(client, site: str, *numbers: str, status: int = 200) -> dict:
    seen = [p["id"] for p in client.get(path(site)).json()["properties"]]
    response = send(client, "put", path(site), {"properties": list(numbers), "seen": seen})
    assert response.status_code == status, response.content
    return response.json()


def work() -> None:
    while jobs.run_next((properties.IMPORT_JOB,)):
        pass


def again(client, site: str) -> dict:
    assert send(client, "post", path(site, "/import"), {}).status_code == 200
    work()
    return client.get(path(site)).json()


@pytest.fixture
def site(owner, fake) -> str:
    connect(owner, fake)
    return make_site(owner, home="https://www.example.com/")["id"]


def the_property() -> AnalyticsProperty:
    return AnalyticsProperty.objects.get()


# --- what comes in -----------------------------------------------------------------------


def test_choosing_a_property_imports_every_kind_of_every_day(owner, fake, site):
    sale = visit("/shop", sessions=3, keyEvents=1.5, totalRevenue=20.5, countryId="(not set)")
    fake.add(days={ago(1): [visit("/", sessions=2), sale], ago(40): [visit("/")]})
    use(owner, site, NUMBER)
    work()
    [said] = owner.get(path(site)).json()["properties"]
    assert (said["status"], said["error"]) == ("done", "")
    assert (said["name"], said["zone"], said["currency"]) == (f"Site {NUMBER}", "Etc/UTC", "AUD")
    assert said["since"] == ago(40).isoformat()
    assert {p["kind"]: p["why"] for p in said["parts"]} == {str(k): "" for k in kinds.SPECS}
    total = TotalDay.objects.get(day=ago(1))
    assert (total.sessions, total.key_events, total.revenue) == (5, 1.5, 20.5)
    assert LandingDay.objects.filter(day=ago(1)).count() == 2
    shop = LandingSourceDay.objects.get(day=ago(1), place__path="/shop")
    assert (shop.source.source, shop.source.medium, shop.sessions) == ("google", "organic", 3)
    assert shop.place.key == "www.example.com/shop"
    # What Google calls no country is none, and never cut to fit.
    assert LandingCountryDay.objects.get(day=ago(1), place__path="/shop").country == ""
    [event] = KeyEventDay.objects.all()
    assert (event.event, event.key_events) == ("sign_up", 1.5)
    assert PageViewDay.objects.filter(day=ago(1)).count() == 2


def test_a_day_with_nothing_is_nothing_and_not_unknown(owner, fake, site):
    fake.add(days={ago(1): [visit()], ago(20): [visit()]})
    use(owner, site, NUMBER)
    work()
    # Known without asking for it, by leaving it out of the list of days.
    assert fake.kinds_asked(ago(10)) == []
    assert AnalyticsPart.objects.filter(day=ago(10)).count() == len(kinds.SPECS)
    # Counted by now, so the newest days the screen adds up are all known.
    assert AnalyticsPart.objects.filter(day=ago(3)).count() == len(kinds.SPECS)
    # The newest may only not be counted yet, so that stays unknown.
    assert not AnalyticsPart.objects.filter(day=ago(2)).exists()


def test_the_newest_day_comes_first_and_today_never(owner, fake, site):
    fake.add(days={ago(n): [visit()] for n in range(30)})
    use(owner, site, NUMBER)
    work()
    days = [b["dateRanges"][0]["startDate"] for b in fake.asked if b["dimensions"] != [{"name": "date"}]]
    assert days == sorted(days, reverse=True)
    assert days[0] == ago(1).isoformat()
    assert not TotalDay.objects.filter(day=TODAY).exists()


def test_a_long_answer_is_read_to_its_end(owner, fake, site, monkeypatch):
    monkeypatch.setattr(reports, "PAGE_ROWS", 2)
    fake.add(days={ago(1): [visit(f"/{n}") for n in range(5)]})
    use(owner, site, NUMBER)
    work()
    assert LandingDay.objects.count() == 5


def test_addresses_that_name_no_page_are_kept_and_counted(owner, fake, site):
    lost = [visit("(not set)", sessions=2), visit("(other)", host="(other)", sessions=4)]
    fake.add(days={ago(1): [visit("/", sessions=3), *lost]})
    use(owner, site, NUMBER)
    work()
    assert set(AnalyticsPlace.objects.values_list("said_path", "key", "host", "path")) == {
        ("/", "www.example.com/", "www.example.com", "/"),
        ("(not set)", "", "www.example.com", ""),
        ("(other)", "", "", ""),
    }
    said = owner.get(path(site, "/summary")).json()
    assert (said["sessions"], said["nowhere"]) == (3, 2)


def test_words_longer_than_their_column_never_keep_a_day_out(owner, fake, site):
    long = "x" * 5000
    odd = visit(f"/{long}", sessionDefaultChannelGroup=long, eventName=long, deviceCategory=long, keyEvents=1)
    fake.add(days={ago(1): [odd, visit("/\x00a b", host=long)]})
    use(owner, site, NUMBER)
    work()
    assert owner.get("/api/analytics/sites").json() == [site]
    assert the_property().status == "done"
    assert LandingChannelDay.objects.filter(channel="x" * 100).count() == 1
    assert HostDay.objects.count() == 2


def test_what_google_says_of_its_figures_is_kept(owner, fake, site):
    fake.metadata = {
        "samplingMetadatas": [{"samplesReadCount": "1", "samplingSpaceSize": "2"}],
        "subjectToThresholding": True,
        "dataLossFromOtherRow": True,
    }
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    [said] = owner.get(path(site)).json()["properties"]
    for part in said["parts"]:
        assert (part["sampled"], part["held_back"], part["rolled_up"]) == (1, 1, 1)


# --- asking again ------------------------------------------------------------------------


def test_a_day_is_asked_for_until_it_has_stopped_changing(owner, fake, site):
    fake.add(days={ago(n): [visit()] for n in range(1, 31)})
    use(owner, site, NUMBER)
    work()
    fake.asked.clear()
    fake.days[NUMBER][ago(5)] = [visit(sessions=7)]
    fake.days[NUMBER][ago(20)] = [visit(sessions=7)]
    again(owner, site)
    assert fake.kinds_asked(ago(5)) and fake.kinds_asked(ago(11))
    assert not fake.kinds_asked(ago(12)) and not fake.kinds_asked(ago(20))
    assert TotalDay.objects.get(day=ago(5)).sessions == 7
    assert LandingDay.objects.get(day=ago(20)).sessions == 1


def test_a_time_zone_this_install_does_not_know_is_no_obstacle():
    assert importing.zone_of(AnalyticsProperty(zone="Mars/Olympus")) is UTC


def test_an_odd_host_never_outgrows_its_column():
    assert len(importing._host("\u0130" * 300)) <= 253


def test_what_an_import_asks_for():
    now = timezone.now()
    day = (now - timedelta(days=6)).date()

    def ask(day: date, asked: datetime | None, **more) -> bool:
        said = {"daily": True, "sees": True, **more}
        held = (
            None if asked is None else importing.Held(asked, said.pop("hidden", False), said.pop("fewer", 0))
        )
        return importing.wanted(day, held, now.date(), now, UTC, **said)

    assert ask(day, None)
    # Asked for by this very import.
    assert not ask(day, now)
    # Unless Google was still counting the day then, and isn't now.
    long, over = now - timedelta(days=4), (now - timedelta(days=3)).date()
    half = importing.Held(now - timedelta(days=2))
    assert importing.wanted(over, half, now.date(), long, UTC, daily=True, sees=True)
    assert not importing.wanted(over, importing.Held(now), now.date(), long, UTC, daily=True, sees=True)
    # An automatic one reads the newest days each time, and the rest once a day.
    assert ask((now - timedelta(days=2)).date(), now - timedelta(hours=6))
    assert not ask(day, now - timedelta(hours=6))
    assert ask(day, now - timedelta(hours=21))
    assert ask(day, now - timedelta(hours=6), daily=False)
    # Missed while no import ran, so it is read a last time, and then never again.
    old = (now - timedelta(days=60)).date()
    assert ask(old, now - timedelta(days=55))
    assert not ask(old, now - timedelta(days=40))
    # Unless its revenue isn't known and may be now.
    assert ask(old, now - timedelta(days=40), hidden=True)
    assert not ask(old, now - timedelta(days=40), hidden=True, sees=False)
    assert not ask(old, now - timedelta(days=40), hidden=True, fewer=3)


def test_less_is_only_believed_the_third_time(owner, fake, site):
    fake.add(days={ago(1): [visit(sessions=9)], ago(30): [visit()]})
    use(owner, site, NUMBER)
    work()
    fake.days[NUMBER][ago(1)] = [visit(sessions=4)]
    for expected in (9, 9, 4):
        again(owner, site)
        assert LandingDay.objects.get(day=ago(1)).sessions == expected


def test_a_little_less_is_taken_at_once(owner, fake, site):
    # Google moves key events between visits for days, so a small drop is only a correction.
    fake.add(days={ago(1): [visit(sessions=9)], ago(30): [visit()]})
    use(owner, site, NUMBER)
    work()
    fake.days[NUMBER][ago(1)] = [visit(sessions=8)]
    again(owner, site)
    assert LandingDay.objects.get(day=ago(1)).sessions == 8


def test_a_last_answer_with_far_less_is_asked_for_again(owner, fake, site):
    fake.add(days={ago(12): [visit(sessions=9)], ago(30): [visit()]})
    use(owner, site, NUMBER)
    work()
    # It was read while it could still change, and never since.
    early = timezone.now() - timedelta(days=9)
    AnalyticsPart.objects.filter(day=ago(12)).update(asked=early, imported=early)
    fake.days[NUMBER][ago(12)] = [visit(sessions=2)]
    for expected in (9, 9, 2):
        again(owner, site)
        assert LandingDay.objects.get(day=ago(12)).sessions == expected
    fake.asked.clear()
    again(owner, site)
    assert not fake.kinds_asked(ago(12))


def test_an_answer_as_full_as_before_ends_the_doubt(owner, fake, site):
    fake.add(days={ago(1): [visit()], ago(30): [visit(sessions=9)]})
    use(owner, site, NUMBER)
    work()
    AnalyticsPart.objects.filter(day=ago(30)).update(fewer=1, revenue_hidden=True)
    fake.blind = set(fake.live)
    for _ in range(2):
        fake.asked.clear()
        again(owner, site)
    assert not fake.kinds_asked(ago(30))


def test_nothing_at_all_never_wipes_a_settled_day(owner, fake, site):
    fake.add(days={ago(1): [visit()], ago(30): [visit(sessions=9)]})
    use(owner, site, NUMBER)
    work()
    fake.days[NUMBER] = {ago(1): [visit()]}
    for _ in range(4):
        again(owner, site)
    assert LandingDay.objects.get(day=ago(30)).sessions == 9


# --- when Google won't -------------------------------------------------------------------


def dims(body: dict) -> set[str]:
    return {d["name"] for d in body["dimensions"]}


def test_a_kind_google_refuses_never_holds_up_the_others(owner, fake, site):
    fake.on_report = lambda body: error(400, "INVALID_ARGUMENT") if "sessionSource" in dims(body) else None
    fake.add(days={ago(n): [visit()] for n in range(1, 4)})
    use(owner, site, NUMBER)
    work()
    [said] = owner.get(path(site)).json()["properties"]
    assert said["status"] == "done"
    why = {p["kind"]: (p["why"], p["days"]) for p in said["parts"]}
    assert why["landing-source"] == ("refused", 0)
    assert why["landing-channel"] == ("", 3)
    # Asked for once, and left alone after that until somebody asks.
    assert sum("sessionSource" in dims(b) for b in fake.asked) == 1
    fake.on_report = lambda body: None
    again(owner, site)
    assert LandingSourceDay.objects.count() == 3
    assert not AnalyticsGap.objects.exists()


def test_everything_refused_says_so(owner, fake, site):
    fake.on_report = lambda body: None if dims(body) == {"date"} else error(400, "INVALID_ARGUMENT")
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    assert (the_property().status, the_property().error) == ("failed", importing.REFUSED)


def test_a_kind_too_much_for_google_never_holds_up_the_others(owner, fake, site):
    fake.on_report = lambda body: error(500, "INTERNAL") if "deviceCategory" in dims(body) else None
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    assert the_property().status == "done"
    assert AnalyticsGap.objects.get().why == "no-answer"
    assert PageViewDay.objects.count() == 1


def test_several_kinds_too_much_for_google_hold_up_nothing(owner, fake, site):
    heavy = {"sessionSource", "countryId"}
    fake.on_report = lambda body: error(503, "UNAVAILABLE") if dims(body) & heavy else None
    fake.add(days={ago(n): [visit()] for n in (1, 2)})
    use(owner, site, NUMBER)
    work()
    assert the_property().status == "done"
    assert set(AnalyticsGap.objects.values_list("kind", "why")) == {
        (Kind.SOURCE, "no-answer"),
        (Kind.COUNTRY, "no-answer"),
    }
    assert LandingDay.objects.count() == 2


def test_a_kind_with_no_answer_is_said_when_nothing_follows_it(owner, fake, site):
    fake.on_report = lambda body: error(503, "UNAVAILABLE") if "eventName" in dims(body) else None
    fake.add(days={ago(1): [visit(keyEvents=1)]})
    use(owner, site, NUMBER)
    work()
    assert the_property().status == "done"
    assert AnalyticsGap.objects.get().kind == Kind.EVENT


def test_refused_daily_totals_stop_the_import(owner, fake, site):
    fake.on_report = lambda body: None if dims(body) else error(400, "INVALID_ARGUMENT")
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    assert (the_property().status, the_property().error) == ("failed", importing.REFUSED)


def test_days_google_may_have_held_back_are_asked_for(owner, fake, site):
    fake.add(days={ago(1): [visit()], ago(30): [visit()]})
    fake.metadata = {"subjectToThresholding": True}
    use(owner, site, NUMBER)
    work()
    assert fake.kinds_asked(ago(20))
    # The newest may only not be counted yet, so they stay unknown.
    assert not fake.kinds_asked(ago(2))


def test_no_answer_at_all_waits_and_then_gives_up(owner, fake, site):
    fake.on_report = lambda body: error(503, "UNAVAILABLE")
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    for _ in range(importing.UNREACHABLE_MAX - 1):
        work()
        assert the_property().status == "waiting"
        Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    assert (the_property().status, the_property().error) == ("failed", importing.UNREACHABLE)


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (error(403, "PERMISSION_DENIED", "SERVICE_DISABLED"), importing.API_OFF),
        (error(403, "PERMISSION_DENIED"), importing.NO_ACCESS),
    ],
)
def test_what_stops_an_import_is_said(owner, fake, site, answer, said):
    fake.on_report = lambda body: answer
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    assert (the_property().status, the_property().error) == ("failed", said)


def test_the_past_leaves_half_of_the_allowance(owner, fake, site):
    fake.add(days={ago(n): [visit()] for n in (1, 30, 31)})
    # Google leaves out a figure that is 0, so nothing is left of the last.
    fake.quota = {
        "tokensPerDay": {"consumed": 9, "remaining": 150_000},
        "tokensPerHour": {"consumed": 30_000},
    }
    use(owner, site, NUMBER)
    work()
    found = the_property()
    assert found.status == "waiting"
    assert timedelta(minutes=55) < found.waiting_until - timezone.now() <= timedelta(hours=1)
    # What is new comes in all the same, and one request of the past before it was noticed.
    assert AnalyticsPart.objects.filter(day=ago(1)).count() == len(kinds.SPECS)
    assert AnalyticsPart.objects.filter(day=ago(30)).count() == 1
    fake.quota["tokensPerHour"] = {"consumed": 1, "remaining": 39_999}
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    assert the_property().status == "done"
    assert LandingDay.objects.count() == 3


def test_filling_in_revenue_of_the_past_leaves_half_too(owner, fake, site):
    fake.blind = set(fake.live)
    fake.add(days={ago(n): [visit(totalRevenue=5)] for n in (1, 30, 31)})
    use(owner, site, NUMBER)
    work()
    connect(owner, fake, "2002", "kim@client.example")
    fake.quota = {"tokensPerHour": {"consumed": 30_000}}
    again(owner, site)
    assert the_property().status == "waiting"
    assert TotalDay.objects.get(day=ago(31)).revenue is None


def test_a_used_up_allowance_waits(owner, fake, site):
    fake.on_report = lambda body: error(429, "RESOURCE_EXHAUSTED")
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    assert the_property().status == "waiting"


# --- accounts ----------------------------------------------------------------------------


def test_anonymized_revenue_is_unknown_and_filled_in_by_an_account_that_sees_it(owner, fake, site):
    [token] = fake.live
    fake.blind = {token}
    sold = {ago(1): [visit(totalRevenue=5, keyEvents=1)], ago(30): [visit(totalRevenue=7)]}
    fake.add(days=sold)
    use(owner, site, NUMBER)
    work()
    assert set(TotalDay.objects.values_list("revenue", flat=True)) == {None}
    assert TotalDay.objects.get(day=ago(1)).key_events == 1
    [said] = owner.get(path(site)).json()["properties"]
    assert {
        p["revenue_hidden"] for p in said["parts"] if p["kind"] not in ("page", "event", "not-found")
    } == {2}
    # Asking again with the same account would only be told the same.
    fake.asked.clear()
    again(owner, site)
    assert not fake.kinds_asked(ago(30))
    connect(owner, fake, "2002", "kim@client.example")
    again(owner, site)
    assert dict(TotalDay.objects.values_list("day", "revenue")) == {ago(1): 5, ago(30): 7}
    assert dict(LandingDay.objects.values_list("day", "revenue")) == {ago(1): 5, ago(30): 7}
    account = next(a for a in accounts(owner) if a["email"] == "kim@client.example")
    assert str(the_property().account) == account["id"]


def test_a_figure_read_before_the_account_changed_is_read_again(owner, fake, site):
    fake.blind = set(fake.live)
    connect(owner, fake, "2002", "kim@client.example")
    fake.add(days={ago(1): [visit(totalRevenue=5)], ago(30): [visit(totalRevenue=7)]})
    use(owner, site, NUMBER)
    work()
    assert set(TotalDay.objects.values_list("revenue", flat=True)) == {5, 7}


def test_known_revenue_is_kept_when_the_next_account_is_not_shown_it(owner, fake, site):
    [first] = fake.live
    fake.add(days={ago(n): [visit(totalRevenue=5, sessions=2)] for n in range(1, 8)})
    use(owner, site, NUMBER)
    work()
    # The two newest were still being counted. The rest had been.
    fake.blind = {connect(owner, fake, "2002", "kim@client.example")}
    fake.barred = {first}
    for n in range(1, 8):
        fake.days[NUMBER][ago(n)] = [visit(totalRevenue=5, sessions=3)]
    again(owner, site)
    for model in (TotalDay, LandingDay):
        held = {
            day: (sessions, paid)
            for day, sessions, paid in model.objects.values_list("day", "sessions", "revenue")
        }
        assert held == {ago(n): (3, None) if n <= 2 else (2, 5) for n in range(1, 8)}


def test_an_account_that_lost_the_property_says_more_than_a_dead_one_after_it(owner, fake, site):
    [first] = fake.live
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    second = connect(owner, fake, "2002", "kim@client.example")
    fake.barred = {first}
    del fake.live[second]
    [said] = again(owner, site)["properties"]
    assert (said["status"], said["error"]) == ("failed", importing.NO_ACCESS)


def test_the_summary_says_how_many_days_are_not_in(owner, fake, site):
    fake.add(days={ago(n): [visit(sessions=2)] for n in range(1, 41)})
    use(owner, site, NUMBER)
    work()
    said = owner.get(path(site, "/summary")).json()
    assert (said["sessions"], said["missing"], said["first"]) == (56, 0, str(ago(28)))
    AnalyticsPart.objects.filter(kind=Kind.LANDING, day__lt=ago(1)).delete()
    LandingDay.objects.filter(day__lt=ago(1)).delete()
    said = owner.get(path(site, "/summary")).json()
    assert (said["sessions"], said["missing"]) == (2, 27)


def test_a_host_spelled_two_ways_is_counted_whole(owner, fake, site):
    fake.add(days={ago(1): [visit(sessions=9), visit(host="www.example.com.", sessions=1)]})
    fake.add("2", days={ago(1): [visit(sessions=5)]})
    use(owner, site, NUMBER, "2")
    work()
    assert owner.get(path(site, "/summary")).json()["sessions"] == 10


def test_one_that_sees_revenue_but_not_the_property_changes_nothing(owner, fake, site):
    [token] = fake.live
    fake.blind = {token}
    fake.add(days={ago(1): [visit(totalRevenue=5)]})
    use(owner, site, NUMBER)
    work()
    fake.barred = {connect(owner, fake, "2002", "kim@client.example")}
    [said] = again(owner, site)["properties"]
    assert (said["status"], said["error"]) == ("done", "")
    assert TotalDay.objects.get().revenue is None


def test_another_account_takes_over(owner, fake, site):
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    first = accounts(owner)[0]
    connect(owner, fake, "2002", "kim@client.example")
    after = owner.get(f"/api/google/accounts/{first['id']}/after").json()
    assert after["properties"] == [{"name": f"Site {NUMBER}", "taken_by": "kim@client.example", "sure": True}]
    assert disconnect(owner, account=first).status_code == 200
    [said] = again(owner, site)["properties"]
    assert said["status"] == "done"


def test_with_no_account_left_it_says_so(owner, fake, site):
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    disconnect(owner, account=accounts(owner)[0])
    work()
    assert (the_property().status, the_property().error) == ("failed", importing.NOT_CONNECTED)


# --- choosing ----------------------------------------------------------------------------


def test_one_property_feeds_several_sites_and_is_imported_once(owner, fake, site):
    blog = make_site(owner, home="https://www.example.com/blog/", name="Blog")["id"]
    fake.add(days={ago(1): [visit("/a", sessions=2), visit("/blog/b", sessions=5)]})
    use(owner, site, NUMBER)
    use(owner, blog, NUMBER)
    assert Job.objects.filter(kind=properties.IMPORT_JOB).count() == 1
    work()
    assert owner.get(path(blog, "/summary")).json()["sessions"] == 5
    assert owner.get(path(site, "/summary")).json()["sessions"] == 7
    listed = owner.get("/api/analytics/properties").json()["properties"]
    assert [len(p["sites"]) for p in listed] == [2]


@pytest.mark.parametrize("figures", [False, True, None])
def test_an_api_that_is_off_is_named_with_where_to_turn_it_on(
    owner, fake, site, settings, monkeypatch, figures
):
    settings.GOOGLE_CLIENT_ID = "123456-abc.apps.googleusercontent.com"
    answer = fake.answer

    def off(transport, request):
        url = str(request.url)
        disabled = error(403, "PERMISSION_DENIED", "SERVICE_DISABLED")
        if url.startswith(f"{reports.ADMIN}/accountSummaries"):
            return disabled
        if url == f"{reports.DATA}/properties/0/metadata":
            return {False: disabled, True: httpx.Response(200, json={}), None: error(403, "X")}[figures]
        return answer(transport, request)

    monkeypatch.setattr(fake, "answer", off)
    for path in ("/api/analytics/properties", f"/api/sites/{site}/analytics/available"):
        [problem] = owner.get(path).json()["problems"]
        assert problem["problem"] == "api-off"
        assert [(a["name"], a["on"]) for a in problem["apis"]] == [
            ("Google Analytics Admin API", False),
            ("Google Analytics Data API", figures),
        ]
        library = "https://console.cloud.google.com/apis/library"
        assert [a["link"] for a in problem["apis"]] == [
            f"{library}/analyticsadmin.googleapis.com?project=123456",
            f"{library}/analyticsdata.googleapis.com?project=123456",
        ]


def test_the_api_for_figures_is_named_when_only_it_is_off(owner, fake, site, settings, monkeypatch):
    """Properties are still listed then, but none could be imported."""
    settings.GOOGLE_CLIENT_ID = "client-id.apps.googleusercontent.com"
    answer = fake.answer

    def off(transport, request):
        if str(request.url) == f"{reports.DATA}/properties/0/metadata":
            return error(403, "PERMISSION_DENIED", "SERVICE_DISABLED")
        return answer(transport, request)

    fake.add("1", {ago(1): [visit(sessions=9)]})
    for path in ("/api/analytics/properties", f"/api/sites/{site}/analytics/available"):
        assert owner.get(path).json()["problems"] == []
    monkeypatch.setattr(fake, "answer", off)
    for path in ("/api/analytics/properties", f"/api/sites/{site}/analytics/available"):
        said = owner.get(path).json()
        assert [p["number"] for p in said["properties"]] == ["1"]
        [problem] = said["problems"]
        assert [a["on"] for a in problem["apis"]] == [True, False]
        # No project number to be had from this client ID.
        assert problem["apis"][1]["link"].endswith("/library/analyticsdata.googleapis.com")


def test_two_properties_that_count_one_website_count_once(owner, fake, site):
    fake.add("1", {ago(1): [visit(sessions=9)], ago(2): [visit(sessions=9)]})
    fake.add("2", {ago(1): [visit(sessions=10)], ago(3): [visit(sessions=4)]})
    use(owner, site, "1", "2")
    work()
    assert owner.get(path(site, "/summary")).json()["sessions"] == 10 + 9 + 4


def test_two_properties_count_once_without_figures_by_host(owner, fake, site):
    fake.on_report = lambda body: error(400, "INVALID_ARGUMENT") if dims(body) == {"hostName"} else None
    fake.add("1", {ago(1): [visit(sessions=9)], ago(2): [visit(sessions=9)]})
    fake.add("2", {ago(1): [visit(sessions=9)], ago(3): [visit(sessions=4)]})
    use(owner, site, "1", "2")
    work()
    assert not HostDay.objects.exists()
    assert owner.get(path(site, "/summary")).json()["sessions"] == 9 + 9 + 4


def test_a_site_one_property_left_is_not_hidden_without_figures_by_host(owner, fake, site):
    fake.on_report = lambda body: error(400, "INVALID_ARGUMENT") if dims(body) == {"hostName"} else None
    shop = visit("/", host="shop.example.com", sessions=50)
    fake.add("1", {ago(1): [shop], ago(2): [shop, visit(sessions=3)]})
    fake.add("2", {ago(1): [visit(sessions=9)]})
    use(owner, site, "1")
    use(owner, site, "1", "2")
    work()
    assert owner.get(path(site, "/summary")).json()["sessions"] == 9 + 3


def test_one_with_more_visits_but_no_pages_yet_hides_nothing(owner, fake, site):
    fake.add("1", {ago(1): [visit(sessions=9)]})
    fake.add("2", {ago(1): [visit(sessions=10)]})
    use(owner, site, "1", "2")
    work()
    AnalyticsPart.objects.filter(property__number="2", kind=Kind.LANDING).delete()
    LandingDay.objects.filter(property__number="2").delete()
    assert owner.get(path(site, "/summary")).json()["sessions"] == 9


def test_leaving_a_property_keeps_what_was_imported(owner, fake, site):
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    assert use(owner, site)["properties"] == []
    assert LandingDay.objects.count() == 1
    # And another can take it up without any account.
    disconnect(owner, account=accounts(owner)[0])
    use(owner, site, NUMBER)


def test_leaving_one_that_brought_nothing_leaves_nothing(owner, fake, site):
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    use(owner, site)
    work()
    assert not AnalyticsProperty.objects.exists()


def test_deleting_a_site_keeps_the_history(owner, fake, site):
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    assert send(owner, "delete", f"/api/sites/{site}", {}).status_code == 204
    assert not SiteAnalytics.objects.exists()
    assert LandingDay.objects.count() == 1


def test_one_nobody_can_read_is_refused(owner, fake, site):
    fake.add()
    use(owner, site, "999", status=400)


def test_a_list_changed_since_is_never_overwritten(owner, fake, site):
    fake.add()
    use(owner, site, NUMBER)
    assert send(owner, "put", path(site), {"properties": [], "seen": []}).status_code == 409


def test_stopping_keeps_what_is_in(owner, fake, site):
    fake.add(days={ago(n): [visit()] for n in (1, 2)})
    use(owner, site, NUMBER)

    def stop(body):
        if body["dateRanges"][0]["startDate"] == ago(2).isoformat() and dims(body) != {"date"}:
            fake.on_report = lambda b: None
            send(owner, "post", path(site, "/stop"), {})

    fake.on_report = stop
    work()
    assert the_property().status == "stopped"
    assert set(LandingDay.objects.values_list("day", flat=True)) == {ago(1)}


def test_every_property_is_listed_whatever_page_it_is_on(owner, fake, site):
    for number in ("1", "2", "3"):
        fake.add(number)
    said = owner.get(path(site, "/available")).json()
    assert [(p["number"], p["in_account"]) for p in said["properties"]] == [
        ("1", "Agency"),
        ("2", "Agency"),
        ("3", "Agency"),
    ]


def test_another_workspace_sees_none_of_it(owner, fake, site):
    fake.add(days={ago(1): [visit()]})
    use(owner, site, NUMBER)
    work()
    mine = Workspace.objects.get()
    for model in FIGURES:
        assert model.objects.count() == model.objects.in_workspace(mine).count()
    other = Workspace.objects.create(name="Other", organisation=mine.organisation)
    assert properties.of_site(other, site) == []


def test_a_page_or_a_source_can_be_deleted_without_reading_every_figure():
    """Postgres looks for figures that name it first, in every table that could."""
    for model in FIGURES:
        firsts = {index.fields[0] for index in model._meta.indexes}
        pointing = {f.name for f in model._meta.fields if f.is_relation and f.name != "workspace"}
        assert pointing <= firsts, model
