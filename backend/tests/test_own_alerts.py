# ruff: noqa: F811 - fixtures from other tests
"""Alerts people set up themselves (docs/decisions/0213). Every address, search and number is made up."""

from dataclasses import replace
from datetime import datetime, time
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from alerts import registry, runs
from alerts.models import Alert, OwnAlert, SiteCheck
from googledata import ownalerts, properties
from googledata.ownalerts import Day, Rule, sentence, times
from sites.models import Site

from .helpers import send
from .test_alerts import held, work
from .test_search_alerts import DAY, TODAY, WWW, Made, make, since, steady  # noqa: F401
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

CLICKS = {"metric": "clicks", "test": "fell", "amount": 25, "unit": "percent", "days": 7}


@pytest.fixture
def on_day(monkeypatch):
    """The newest day of figures, and the clock with it."""

    def to(day) -> None:
        source = registry.SOURCES[properties.SOURCE]
        monkeypatch.setitem(registry.SOURCES, source.name, replace(source, newest=lambda *_: day))
        monkeypatch.setattr(ownalerts.upkeep, "newest_day", lambda *_: day)

    to(TODAY)
    return to


def tried(client, made: Made, code: int = 200, **rule) -> dict:
    said = send(client, "post", f"/api/sites/{made.site.id}/alerts/own/try", rule)
    assert said.status_code == code, said.content
    return said.json()


def add(client, made: Made, code: int = 201, name: str = "", severity: str = "look", **rule) -> dict:
    body = {"name": name, "severity": severity, "rule": rule}
    said = send(client, "post", f"/api/sites/{made.site.id}/alerts/own", body)
    assert said.status_code == code, said.content
    return said.json()


def change(client, made: Made, own: dict, code: int = 200, **more) -> dict:
    said = send(client, "put", f"/api/sites/{made.site.id}/alerts/own/{own['id']}", {**own, **more})
    assert said.status_code == code, said.content
    return said.json()


def today(made: Made, back: int = 0, **rule) -> Day:
    look = registry.Look(made.site.workspace, made.site, TODAY - back * DAY, ownalerts.Nothing())
    return ownalerts.judge(look, Rule(**rule)).days[-1]


# --- the rule ------------------------------------------------------------------------------


def test_a_change_is_from_the_days_before(make):
    made = make(120)
    made.page("guide", since(7, (6, 100), (10, 100)))
    day = today(made, **CLICKS)
    assert (day.now, day.before, day.holds) == (42, 70, True)
    assert today(made, **{**CLICKS, "amount": 40}).holds is True
    assert today(made, **{**CLICKS, "amount": 41}).holds is False
    assert today(made, **{**CLICKS, "unit": "number", "amount": 28}).holds is True
    assert today(made, **{**CLICKS, "test": "rose"}).holds is False


def test_one_day_is_compared_with_the_same_weekday(make):
    made = make(120)
    made.page("guide", lambda n: (2 if (TODAY - n * DAY).weekday() >= 5 else 10, 100))
    assert [today(made, back=n, **{**CLICKS, "days": 1}).holds for n in range(7)] == [False] * 7


def test_a_limit_is_on_the_days_added_up(make):
    made = make(120)
    made.page("guide", steady(10))
    assert today(made, metric="clicks", test="under", amount=71).holds is True
    assert today(made, metric="clicks", test="under", amount=70).holds is False
    assert today(made, metric="ctr", test="over", amount=9.9).now == 10


def test_a_worse_position_is_a_higher_number(make):
    made = make(120)
    made.search("gutter", lambda n: (20, 9.0) if n < 7 else (20, 4.0))
    only = [{"on": "query", "operator": "equals", "value": "gutter"}]
    rule = {"metric": "position", "unit": "number", "filters": only, "days": 7}
    assert today(made, **rule, test="fell", amount=5).holds is True
    assert today(made, **rule, test="rose", amount=1).holds is False
    assert today(made, **rule, test="over", amount=8).holds is True


def test_no_impressions_is_no_position_and_meets_no_rule(make):
    made = make(120)
    made.search("gutter", lambda n: None if n < 7 else (20, 4.0))
    made.search("other", lambda n: (20, 4.0))
    only = [{"on": "query", "operator": "equals", "value": "gutter"}]
    day = today(made, metric="position", unit="number", test="over", amount=1, filters=only)
    assert (day.now, day.holds) == (None, False)
    # Nobody saw it, which is known, so there were no impressions.
    assert today(made, metric="impressions", test="under", amount=1, filters=only).holds is True


def test_filters_all_have_to_hold(make):
    made = make(120)
    made.page("guides/a", steady(1))
    made.page("guides/b", steady(2))
    made.page("about", steady(4))
    guides = {"on": "page", "operator": "contains", "value": "/guides/"}
    not_b = {"on": "page", "operator": "not_contains", "value": "/b"}
    rule = {"metric": "clicks", "test": "over", "amount": 1, "days": 1}
    assert today(made, **rule).now == 7
    assert today(made, **rule, filters=[guides]).now == 3
    assert today(made, **rule, filters=[guides, not_b]).now == 1


def test_days_that_never_came_in_are_not_a_fall(make):
    made = make(120)
    made.page("guide", steady(10))
    made.lose(2, 3)
    assert today(made, **CLICKS).holds is None
    assert today(made, back=30, **CLICKS).holds is False


def test_too_few_impressions_say_nothing(make):
    made = make(120)
    made.page("guide", since(7, (0, 10), (1, 10)))
    assert today(made, **CLICKS).holds is True
    assert today(made, **CLICKS, least=71).holds is False


def test_a_year_before(make):
    made = make(480)
    made.page("guide", since(7, (5, 100), (10, 100)))
    day = today(made, **CLICKS, against="last_year")
    assert (day.now, day.before) == (35, 70)


@pytest.mark.parametrize(
    "rule",
    [
        {"metric": "position", "unit": "percent"},
        {"amount": 101},
        {"amount": 0},
        {"days": 5},
        {"filters": [{"on": "country", "operator": "equals", "value": "zzz"}]},
        {"filters": [{"on": "device", "operator": "contains", "value": "mobile"}]},
        {"filters": [{"on": "page", "operator": "contains", "value": "  "}]},
    ],
)
def test_a_rule_that_makes_no_sense_is_refused(rule):
    with pytest.raises(ValidationError):
        Rule(**rule)


def test_a_rule_in_words():
    guides = [{"on": "page", "operator": "contains", "value": "/guides/"}]
    assert sentence(Rule(**CLICKS)) == "Clicks fell by at least 25% in 7 days"
    assert sentence(Rule(metric="ctr", test="under", amount=1.5, days=28, filters=guides)) == (
        "CTR under 1.5% in 28 days; page contains /guides/"
    )
    worse = Rule(metric="position", test="fell", unit="number", amount=3, against="last_year")
    assert (
        sentence(worse)
        == "Average position got worse by at least 3 places in 7 days, compared to a year earlier"
    )
    assert sentence(Rule(metric="position", test="over", amount=10)) == (
        "Average position worse than 10 in 7 days"
    )


def test_times_join_those_close_together():
    def on(*states):
        return [Day(TODAY + n * DAY, 1, 1, held) for n, held in enumerate(states)]

    yes, no, unknown = True, False, None
    assert len(times(on(no, yes, yes, no, yes))) == 1
    assert len(times(on(yes, *[no] * 6, yes))) == 1
    assert len(times(on(yes, *[no] * 7, yes))) == 2
    assert len(times(on(yes, *[unknown] * 20, yes))) == 1
    assert times(on(no, no)) == []


# --- through the app ------------------------------------------------------------------------


def test_what_is_shown_before_saving_is_what_happens(make, owner, on_day, monkeypatch):
    made = make(150)
    # Two dips three weeks apart, and one that comes and goes.
    made.page("guide", lambda n: (3 if n in (*range(36, 40), *range(8, 12), 5, 2) else 10, 100))
    rule = {**CLICKS, "days": 1}
    said = tried(owner, made, **rule)
    assert said["sentence"] == "Clicks fell by at least 25% in 1 day"
    assert (len(said["days"]), said["unknown"], said["empty"]) == (90, 0, False)
    clock = SimpleNamespace(now=None)
    monkeypatch.setattr(runs, "timezone", clock)
    for back in reversed(range(45)):
        day = TODAY - back * DAY
        on_day(day)
        at = datetime.combine(day + 2 * DAY, time(6), ZoneInfo("UTC"))
        clock.now = lambda at=at: at
        if back == 44:
            add(owner, made, **rule)
        with held(made.site):
            runs.queue(made.site.workspace, [made.site.id], properties.SOURCE)
        work()
    alerts = Alert.objects.filter(check_name=ownalerts.NAME).order_by("since")
    since_then = [t for t in said["times"] if t["last"] >= str(TODAY - 44 * DAY)]
    assert [str(a.since) for a in alerts] == [t["first"] for t in since_then]
    assert len(since_then) >= 2


def test_one_that_holds_opens_an_alert_with_its_pages(make, owner, on_day):
    made = make(120)
    fell = made.page("guides/a", since(7, (2, 100), (10, 100)))
    made.page("guides/b", since(7, (11, 100), (10, 100)))
    own = add(owner, made, name="Guides", severity="watch", **CLICKS)
    assert own["alert"] is None
    work()
    (alert,) = Alert.objects.filter(check_name=ownalerts.NAME)
    assert (alert.title, alert.severity) == ("Guides", "watch")
    assert alert.figures == [{"name": "Clicks", "now": 91, "before": 140, "unit": "", "better": "more"}]
    assert [(i["page"], i["figures"][0]["now"]) for i in alert.items] == [(str(fell.id), 14)]
    assert "28 June 2026" in alert.what and "21 June 2026" in alert.what
    assert alert.notes[0] == "The rule: Clicks fell by at least 25% in 7 days."
    assert alert.began is not None and alert.began > TODAY - 7 * DAY
    (row,) = owner.get(f"/api/sites/{made.site.id}/alerts/own").json()
    assert row["alert"] == str(alert.id)


def test_changing_the_rule_starts_afresh_and_a_new_name_does_not(make, owner, on_day):
    made = make(120)
    made.page("guide", steady(10))
    own = add(owner, made, metric="clicks", test="under", amount=100)
    work()
    first = Alert.objects.get(over=None)
    own = change(owner, made, own, name="Low")
    work()
    first.refresh_from_db()
    assert (first.title, first.over) == ("Low", None)
    own = change(owner, made, own, rule={**own["rule"], "amount": 90})
    work()
    first.refresh_from_db()
    assert first.over is not None
    assert Alert.objects.get(over=None).id != first.id
    change(owner, made, own, on=False)
    work()
    assert not Alert.objects.filter(over=None).exists()


def test_removing_one_ends_its_alert(make, owner, on_day):
    made = make(120)
    made.page("guide", steady(10))
    own = add(owner, made, metric="clicks", test="under", amount=100)
    work()
    where = f"/api/sites/{made.site.id}/alerts/own/{own['id']}"
    assert send(owner, "delete", where).status_code == 204
    work()
    assert Alert.objects.get().over is not None
    assert send(owner, "delete", where).status_code == 404


def test_one_that_cannot_say_does_not_stop_the_others(make, owner, on_day):
    made = make(120)
    made.page("guide", steady(10))
    made.lose(3)
    add(owner, made, metric="clicks", test="under", amount=100, days=7)
    add(owner, made, metric="clicks", test="under", amount=100, days=1)
    work()
    assert Alert.objects.get(over=None).title == "Clicks under 100 in 1 day"
    assert SiteCheck.objects.get(check_name=ownalerts.NAME).unsure == runs.SOME_UNSURE


def test_when_none_can_say_the_reason_is_given(make, owner, on_day):
    made = make(120)
    made.page("guide", steady(10))
    made.lose(3)
    add(owner, made, metric="clicks", test="under", amount=100, days=7)
    work()
    assert SiteCheck.objects.get(check_name=ownalerts.NAME).unsure == ownalerts.NOT_IN


def test_filters_that_match_nothing_are_told(make, owner, on_day):
    made = make(120)
    made.page("guide", steady(10))
    nothing = [{"on": "page", "operator": "contains", "value": "/typo/"}]
    assert tried(owner, made, **CLICKS, filters=nothing)["empty"] is True


def test_a_site_without_figures_says_so(site_of, owner):
    said = send(owner, "post", f"/api/sites/{site_of.id}/alerts/own/try", CLICKS)
    assert (said.status_code, said.json()["detail"]) == (
        400,
        "There is no data from Search Console yet.",
    )


@pytest.fixture
def site_of(owner) -> Site:
    from .test_search_console import site_for

    return Site.objects.get(id=site_for(owner))


def test_it_is_not_among_the_checks_to_turn_off(site_of, owner):
    where = f"/api/sites/{site_of.id}/alerts/checks"
    assert ownalerts.NAME not in {c["name"] for c in owner.get(where).json()}
    assert send(owner, "put", f"{where}/{ownalerts.NAME}", {"on": False}).status_code == 404


def test_only_owners_and_admins_and_only_their_own_site(place):
    ours = Site.objects.create(workspace=place["a"], name="Ours", home="https://example.com/")
    theirs = Site.objects.create(workspace=place["b"], name="Theirs", home="https://example.org/")
    ada = _login("ada@example.com")
    said = send(ada, "post", f"/api/sites/{ours.id}/alerts/own", {"rule": CLICKS})
    assert said.status_code == 201
    own = said.json()["id"]

    def each(site: Site, id_=own):
        where = f"/api/sites/{site.id}/alerts/own"
        yield "get", where, None
        yield "post", where, {"rule": CLICKS}
        yield "post", f"{where}/try", CLICKS
        yield "put", f"{where}/{id_}", {"rule": CLICKS}
        yield "delete", f"{where}/{id_}", None

    def asked(client, method, path, body) -> int:
        return (client.get(path) if method == "get" else send(client, method, path, body)).status_code

    for role in ("member", "viewer", "guest"):
        client = _login(place["people"][role].email)
        for call in each(ours):
            assert asked(client, *call) == 403, (role, call)
    for call in each(theirs):
        assert asked(ada, *call) == 404, call
    assert OwnAlert.objects.get().version == 1


# --- after the first review --------------------------------------------------------------------
YEARLY = {**CLICKS, "against": "last_year"}


def mine():
    return Alert.objects.filter(check_name=ownalerts.NAME)


def test_an_edited_rules_alert_ends_even_when_the_new_rule_cannot_say(make, owner, on_day):
    made = make(120)
    made.page("guide", since(7, (6, 100), (10, 100)))
    own = add(owner, made, **CLICKS)
    work()
    assert mine().get().over is None
    change(owner, made, own, rule=YEARLY)
    assert mine().get().over is not None
    work()
    assert mine().get().over is not None


def test_a_deleted_or_stopped_rules_alert_ends_when_the_rest_cannot_say(make, owner, on_day):
    made = make(120)
    made.page("guide", since(7, (6, 100), (10, 100)))
    add(owner, made, **YEARLY)
    gone, off = add(owner, made, **CLICKS), add(owner, made, **{**CLICKS, "amount": 30})
    work()
    assert mine().filter(over=None).count() == 2
    change(owner, made, off, on=False)
    assert send(owner, "delete", f"/api/sites/{made.site.id}/alerts/own/{gone['id']}").status_code == 204
    work()
    assert not mine().filter(over=None).exists()


@pytest.mark.parametrize(
    ("before", "now", "amount"), [(250, 89, 64.4), (3000, 2967, 1.1), (1000, 933, 6.7), (100, 75, 25)]
)
def test_an_exact_percentage_counts(before, now, amount):
    rule = Rule(**{**CLICKS, "amount": amount})
    assert ownalerts._holds(rule, now, before) is True
    assert ownalerts._holds(rule, now + 1, before) is False


def test_one_that_cannot_be_read_is_listed_and_can_be_set_again_or_deleted(make, owner, on_day):
    made = make(120)
    made.page("guide", steady(10))
    own, other = add(owner, made, **CLICKS), add(owner, made, **CLICKS)
    OwnAlert.objects.update(rule={"metric": "gone"})
    at = f"/api/sites/{made.site.id}/alerts/own"
    said = owner.get(at).json()
    assert [row["rule"] for row in said] == [None, None] and "Edit it" in said[0]["sentence"]
    assert change(owner, made, own, rule=CLICKS)["rule"]["amount"] == 25
    assert send(owner, "delete", f"{at}/{other['id']}").status_code == 204


def test_text_postgres_cannot_keep_is_refused(make, owner):
    made = make(120)
    add(owner, made, 422, name="a\x00b", **CLICKS)
    add(owner, made, 422, **CLICKS, filters=[{"on": "page", "operator": "contains", "value": "/a\x00"}])
