# ruff: noqa: F811 - fixtures from other tests
"""Where alerts go (docs/decisions/0214). Nothing here reaches Slack or a mail server."""

import json
import logging
import smtplib
import threading
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from django.core import mail
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import SignInAttempt, User, Workspace
from alerts import changes, news, tell, wording
from alerts.models import Alert, Destination, Told
from alerts.registry import GOOD, LOOK, WATCH, Found
from briefs import jobs
from briefs.models import Job
from publicapi import webhooks
from publicapi.models import Webhook, WebhookDelivery
from sites.models import Site

from .helpers import send
from .test_alerts import DAY, go, held, made, mark, next_day, save, site  # noqa: F401
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

SLACK = "https://hooks.slack.com/services/T0000/B0000/made-up-secret"


@pytest.fixture(autouse=True)
def mail_on(settings):
    settings.MAIL_CONFIGURED = True
    settings.DEFAULT_FROM_EMAIL = "alerts@example.com"
    settings.CSRF_TRUSTED_ORIGINS = ["https://briefs.example.com"]


@pytest.fixture
def slack(monkeypatch):
    """What was posted, and what Slack says to it."""
    said = SimpleNamespace(posts=[], answers=[])

    def post(url, body, headers, still_active=lambda: True):
        if not still_active():
            raise webhooks.TurnedOff("off")
        said.posts.append((url, json.loads(body)["text"]))
        answer = said.answers.pop(0) if said.answers else 200
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(answer)

    monkeypatch.setattr(webhooks, "_post", post)
    return said


def me() -> User:
    return User.objects.earliest("created")


def add(client, site, code: int = 201, **body) -> dict:
    given = {"kind": "email", "person": str(me().id), "levels": ["look", "watch", "good"]} | body
    if given["kind"] != "email":
        given.pop("person")
    said = send(client, "post", f"/api/sites/{site.id}/alerts/places", given)
    assert said.status_code == code, said.content
    return said.json()


def site_in(workspace) -> Site:
    home = "https://here.example.com/"
    return Site.objects.create(workspace=workspace, name="Here", home=home, is_default=True)


def places(client, site) -> dict:
    return client.get(f"/api/sites/{site.id}/alerts/places").json()


def tell_now(times: int = 1) -> None:
    """The worker, once what waits its turn is due."""
    for _ in range(times):
        Job.objects.filter(kind=news.JOB_KIND, status="queued").update(run_after=timezone.now())
        while jobs.run_next((news.JOB_KIND,)):
            pass
    assert not Job.objects.filter(kind=news.JOB_KIND, status="failed").exists()


def waiting() -> list[tuple[str, str]]:
    return [
        (u.alert.subject, u.news)
        for u in Told.objects.exclude(news="").select_related("alert").order_by("alert__subject")
    ]


# --- what is news ---------------------------------------------------------------------------


def test_several_alerts_are_one_email_that_says_how_to_stop_it(made, site, owner):
    add(owner, site)
    made.found = lambda look: [
        Found("Clicks fell 34%", LOOK, subject="a", what="660 clicks, from 1,000."),
        Found("3 pages rising", GOOD, subject="b"),
        Found("Impressions fell", WATCH, subject="c"),
    ]
    go(site)
    assert not mail.outbox  # it waits a moment for the other checks
    tell_now()
    (email,) = mail.outbox
    assert email.to == [me().email]
    assert email.subject == f"3 new alerts: {site.name}"
    order = [email.body.index(t) for t in ("Clicks fell 34%", "Impressions fell", "3 pages rising")]
    assert order == sorted(order)
    first = Alert.objects.get(subject="a")
    assert f"https://briefs.example.com/sites/{site.id}/alerts?open={first.id}" in email.body
    assert f"https://briefs.example.com/sites/{site.id}/alerts?tab=settings#where" in email.body
    assert waiting() == []
    tell_now()
    assert len(mail.outbox) == 1


def test_the_same_alert_is_told_once_and_again_when_it_is_over(made, site, owner):
    add(owner, site)
    next_day(made, site, "a")
    tell_now()
    next_day(made, site, "a")
    tell_now()
    assert len(mail.outbox) == 1
    next_day(made, site)
    tell_now()
    assert [m.subject for m in mail.outbox][1] == f"Over: Clicks fell: {site.name}"
    assert not Told.objects.exists()


def test_what_came_and_went_before_anyone_heard_is_not_told(made, site, owner):
    add(owner, site, when="daily")
    next_day(made, site, "a")
    assert waiting() == [("a", "new")]
    next_day(made, site)
    assert waiting() == []
    # Told, then over and back again before the next message: nothing changed for them.
    next_day(made, site, "a")
    Told.objects.all().delete()
    next_day(made, site)
    assert waiting() == [("a", "over")]
    next_day(made, site, "a")
    assert waiting() == []


def test_an_alert_dealt_with_meanwhile_is_not_told(made, site, owner):
    add(owner, site)
    next_day(made, site, "a")
    mark(site, "dismissed")
    tell_now()
    assert not mail.outbox and not Told.objects.exists()
    # Nor is the end of one someone put away.
    next_day(made, site)
    assert waiting() == []


def test_only_the_levels_chosen_are_told_and_one_that_gets_worse_is(made, site, owner):
    add(owner, site, levels=["look"])
    made.found = lambda look: [Found("Fell", WATCH, subject="a")]
    go(site)
    assert waiting() == []
    made.day += DAY
    made.found = lambda look: [Found("Fell", LOOK, subject="a")]
    go(site)
    assert waiting() == [("a", "new")]


def test_turning_a_check_off_is_not_news(made, site, owner):
    add(owner, site)
    next_day(made, site, "a")
    tell_now()
    save(site, on=False)
    assert waiting() == []
    made.day = None
    go(site)
    assert waiting() == []


def test_a_snoozed_alert_that_comes_back_is_told(made, site, owner):
    add(owner, site)
    next_day(made, site, "a")
    tell_now()
    mark(site, "snoozed", timezone.now() + timedelta(days=1))
    Alert.objects.update(snoozed_until=timezone.now() - timedelta(minutes=1))
    next_day(made, site, "a")
    assert waiting() == [("a", "new")]


def test_the_end_is_told_of_one_whose_snooze_had_run_out(made, site, owner):
    add(owner, site)
    next_day(made, site, "a")
    tell_now()
    mark(site, "snoozed", timezone.now() + DAY)
    Alert.objects.update(snoozed_until=timezone.now() - DAY)
    next_day(made, site)
    tell_now()
    assert [m.subject.split(":")[0] for m in mail.outbox] == ["Clicks fell", "Over"]
    assert not Told.objects.exists()


def test_one_for_all_sites_hears_of_each_in_one_message(made, site, owner):
    add(owner, site, all_sites=True)
    other = Site.objects.create(workspace=site.workspace, name="Other", home="https://other.example.com/")
    add(owner, other)
    made.finds("a")
    go(site)
    go(other)
    tell_now()
    every, one = sorted(mail.outbox, key=lambda m: "2 sites" not in m.subject)
    assert every.subject == "2 new alerts: 2 sites" and "alerts for all sites" in every.body
    assert one.subject == "Clicks fell: Other"


def test_a_long_list_is_cut_and_counted(made, site, owner, slack):
    add(owner, site, kind="slack", address=SLACK)
    next_day(made, site, *[f"s{n:02}" for n in range(25)])
    tell_now()
    ((_, text),) = slack.posts
    assert text.count("Needs a look: ") == 20 and "And 5 more" in text


# --- when -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("when", "now", "due"),
    [
        # 08:00 in New York is 13:00 UTC in winter, and 12:00 once the clocks change on 14 March 2027.
        ("daily", datetime(2027, 3, 12, 14, tzinfo=UTC), datetime(2027, 3, 13, 13, tzinfo=UTC)),
        ("daily", datetime(2027, 3, 13, 14, tzinfo=UTC), datetime(2027, 3, 14, 12, tzinfo=UTC)),
        ("daily", datetime(2027, 3, 12, 12, tzinfo=UTC), datetime(2027, 3, 12, 13, tzinfo=UTC)),
        # The next Tuesday, and a week on when it is just past.
        ("weekly", datetime(2027, 3, 12, 14, tzinfo=UTC), datetime(2027, 3, 16, 12, tzinfo=UTC)),
        ("weekly", datetime(2027, 3, 16, 12, tzinfo=UTC), datetime(2027, 3, 23, 12, tzinfo=UTC)),
        ("now", datetime(2027, 3, 16, 12, tzinfo=UTC), None),
    ],
)
def test_the_hour_is_on_their_own_clock(when, now, due):
    to = Destination(when=when, hour=8, weekday=1, zone="America/New_York")
    assert tell.next_due(to, now) == due


def test_a_daily_one_waits_for_its_turn_and_sends_nothing_with_no_news(made, site, owner):
    add(owner, site, when="daily", zone="Australia/Sydney")
    next_day(made, site, "a")
    tell.tick()
    tell_now()
    assert not mail.outbox
    past = timezone.now() - timedelta(minutes=1)
    Destination.objects.update(due=past)
    tell.tick()
    tell.tick()
    tell_now()
    assert len(mail.outbox) == 1
    due = Destination.objects.get().due
    assert timezone.now() < due <= timezone.now() + timedelta(days=1, hours=1)
    Destination.objects.update(due=past)
    tell.tick()
    assert not Job.objects.filter(kind=news.JOB_KIND, status="queued").exists()


# --- when it doesn't go ------------------------------------------------------------------------


def test_what_slack_was_too_busy_for_goes_with_the_next_try(made, site, owner, slack):
    add(owner, site, kind="slack", address=SLACK)
    slack.answers = [503, httpx.Response(429, headers={"Retry-After": "900"})]
    next_day(made, site, "a")
    tell_now()
    assert "503" in places(owner, site)["places"][0]["problem"]
    Job.objects.filter(kind=news.JOB_KIND, status="queued").update(run_after=timezone.now())
    jobs.run_next((news.JOB_KIND,))
    (again,) = Job.objects.filter(kind=news.JOB_KIND, status="queued")
    assert again.run_after > timezone.now() + timedelta(seconds=880)
    tell_now()
    assert len(slack.posts) == 3 and waiting() == []
    (now,) = places(owner, site)["places"]
    assert now["problem"] == "" and now["sent"]


def test_a_refused_address_is_not_tried_until_there_is_more_to_say(made, site, owner, slack):
    add(owner, site, kind="slack", address=SLACK)
    slack.answers = [404]
    next_day(made, site, "a")
    tell_now(3)
    assert len(slack.posts) == 1
    assert "404" in places(owner, site)["places"][0]["problem"]
    next_day(made, site, "a", "b")
    tell_now()
    assert "2 new alerts" in slack.posts[1][1]


def test_it_gives_up_in_the_end_and_keeps_the_news(made, site, owner, slack):
    add(owner, site, kind="slack", address=SLACK)
    slack.answers = [TimeoutError()] * 50
    next_day(made, site, "a")
    tell_now(20)
    assert len(slack.posts) == len(tell.WAITS) + 1
    assert waiting() == [("a", "new")]


def test_a_mail_server_that_is_down_is_tried_again(made, site, owner, monkeypatch):
    add(owner, site)
    next_day(made, site, "a")
    monkeypatch.setattr(
        mail.EmailMessage, "send", lambda *a, **k: (_ for _ in ()).throw(smtplib.SMTPServerDisconnected())
    )
    tell_now()
    assert places(owner, site)["places"][0]["problem"] == tell.MAIL_FAILED
    monkeypatch.undo()
    # The settings above went with it.
    assert Job.objects.filter(kind=news.JOB_KIND, status="queued").exists()


def during(slack, monkeypatch, happens) -> None:
    """Have this happen while the next message is on its way."""
    post = webhooks._post
    left = [happens]

    def meanwhile(*given):
        if left:
            left.pop()()
        return post(*given)

    monkeypatch.setattr(webhooks, "_post", meanwhile)


def titles(slack) -> list[str]:
    return [text.split("\n")[0].strip("*").rsplit(":", 1)[0] for _, text in slack.posts]


def test_an_end_that_comes_while_the_alert_is_being_sent_is_told_after_it(
    made, site, owner, slack, monkeypatch
):
    add(owner, site, kind="slack", address=SLACK)
    next_day(made, site, "a")
    during(slack, monkeypatch, lambda: next_day(made, site))
    tell_now(2)
    assert titles(slack) == ["Clicks fell", "Over: Clicks fell"]
    assert not Told.objects.exists()


def test_one_that_comes_back_while_its_end_is_being_sent_is_told_again(made, site, owner, slack, monkeypatch):
    add(owner, site, kind="slack", address=SLACK)
    next_day(made, site, "a")
    tell_now()
    next_day(made, site)
    during(slack, monkeypatch, lambda: next_day(made, site, "a"))
    tell_now(2)
    assert titles(slack) == ["Clicks fell", "Over: Clicks fell", "Clicks fell"]


@pytest.mark.parametrize(
    ("answer", "then"), [(TimeoutError(), ["Clicks fell", "Over: Clicks fell"]), (503, ["Clicks fell"])]
)
def test_what_may_have_arrived_is_followed_up_and_what_did_not_is_dropped(
    made, site, owner, slack, monkeypatch, answer, then
):
    add(owner, site, kind="slack", address=SLACK)
    next_day(made, site, "a")
    slack.answers = [answer]
    during(slack, monkeypatch, lambda: next_day(made, site))
    tell_now(3)
    assert titles(slack) == then
    assert not Told.objects.exists()
    assert places(owner, site)["places"][0]["problem"] == ""


def test_what_may_have_arrived_is_followed_up_if_it_ends_before_the_next_try(made, site, owner, slack):
    add(owner, site, kind="slack", address=SLACK)
    slack.answers = [TimeoutError(), 503]
    next_day(made, site, "a")
    Job.objects.filter(kind=news.JOB_KIND).update(run_after=timezone.now())
    jobs.run_next((news.JOB_KIND,))
    next_day(made, site)
    # The next try is known to have failed, which says nothing about the first.
    tell_now(2)
    assert titles(slack) == ["Clicks fell", "Over: Clicks fell", "Over: Clicks fell"]
    assert not Told.objects.exists()


def test_the_end_is_told_even_if_it_had_become_less_serious(made, site, owner):
    row = add(owner, site, levels=["look"])
    next_day(made, site, "a")
    tell_now()
    next_day(made, site, "a", severity=WATCH)
    next_day(made, site)
    tell_now()
    assert [m.subject.split(":")[0] for m in mail.outbox] == ["Clicks fell", "Over"]
    # Or if they asked for less since they heard.
    next_day(made, site, "b")
    tell_now()
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}"
    assert (
        send(owner, "put", at, {"kind": "email", "person": str(me().id), "levels": ["good"]}).status_code
        == 200
    )
    next_day(made, site)
    tell_now()
    assert len(mail.outbox) == 4 and mail.outbox[3].subject.startswith("Over")


@pytest.mark.parametrize(("code", "again"), [(450, True), (550, False)])
def test_a_mail_server_that_says_not_now_is_asked_again(made, site, owner, monkeypatch, code, again):
    add(owner, site)
    next_day(made, site, "a")
    refused = smtplib.SMTPRecipientsRefused({"sam@example.com": (code, b"no")})
    monkeypatch.setattr(mail.EmailMessage, "send", lambda *a, **k: (_ for _ in ()).throw(refused))
    tell_now()
    assert Job.objects.filter(kind=news.JOB_KIND, status="queued").exists() is again


def test_a_problem_goes_with_what_could_not_be_sent(made, site, owner, slack):
    add(owner, site, kind="slack", address=SLACK)
    slack.answers = [503]
    next_day(made, site, "a")
    tell_now()
    mark(site, "dismissed")
    tell_now()
    (now,) = places(owner, site)["places"]
    assert now["problem"] == "" and now["sent"] is None and Destination.objects.get().tries == 0


def test_a_job_that_was_lost_is_queued_again(made, site, owner, monkeypatch):
    add(owner, site)
    next_day(made, site, "a")
    monkeypatch.setattr(tell, "send", lambda *a, **k: 1 / 0)
    Job.objects.filter(kind=news.JOB_KIND).update(run_after=timezone.now())
    jobs.run_next((news.JOB_KIND,))
    monkeypatch.undo()
    assert Job.objects.filter(kind=news.JOB_KIND, status="failed").count() == 1
    (again,) = Job.objects.filter(kind=news.JOB_KIND, status="queued")
    assert again.run_after > timezone.now()
    assert Destination.objects.get().problem == tell.STOPPED and waiting() == [("a", "new")]


def test_two_workers_do_not_send_the_same_news(made, site, owner):
    add(owner, site)
    next_day(made, site, "a")
    place = str(Destination.objects.get().id)
    other = jobs.enqueue(site.workspace, news.JOB_KIND, {"destination": place})
    Job.objects.filter(id=other.id).update(status="running", locked=timezone.now())
    Job.objects.filter(kind=news.JOB_KIND, status="queued").update(run_after=timezone.now())
    assert jobs.run_next((news.JOB_KIND,))
    assert not mail.outbox
    Job.objects.filter(id=other.id).delete()
    tell_now()
    assert len(mail.outbox) == 1


# --- secrets and access --------------------------------------------------------------------------


def test_a_slack_address_is_sealed_never_shown_and_never_logged(made, site, owner, slack, caplog):
    caplog.set_level(logging.DEBUG)
    row = add(owner, site, kind="slack", address=SLACK, name="#seo")
    stored = Destination.objects.get()
    assert "made-up" not in stored.address_sealed and stored.unseal() == SLACK
    slack.answers = [httpx.ConnectError(f"no route to {SLACK}")]
    next_day(made, site, "a")
    tell_now()
    said = json.dumps([row, places(owner, site)])
    assert "made-up" not in said and "#seo" in said
    assert "made-up" not in caplog.text and "Clicks fell" not in caplog.text
    # A copy in another row doesn't open.
    other = Destination(workspace=site.workspace, address_sealed=stored.address_sealed)
    assert other.unseal() is None


@pytest.mark.parametrize(
    "address",
    [
        "https://example.com/services/T/B/x",
        "http://hooks.slack.com/services/T/B/x",
        "https://hooks.slack.com.example.com/services/T/B/x",
        "https://hooks.slack.com@example.com/services/T/B/x",
        "https://hooks.slack.com:8443/services/T/B/x",
        "https://hooks.slack.com/",
        "https://127.0.0.1/services/T/B/x",
        "hooks.slack.com/services/T/B/x",
        "nonsense",
        "",
    ],
)
def test_only_a_slack_address_is_taken(site, owner, address):
    add(owner, site, 400, kind="slack", address=address)
    assert not Destination.objects.exists()


def test_no_ones_words_can_call_a_channel_or_make_a_link(made, site, owner, slack):
    add(owner, site, kind="slack", address=SLACK)
    made.found = lambda look: [
        Found("<!channel> & <https://evil.example|here>", LOOK, subject="a", what="<@U1>\nx")
    ]
    go(site)
    tell_now()
    ((_, text),) = slack.posts
    assert "<!channel>" not in text and "<https://evil" not in text and "<@U1>" not in text
    assert "&lt;!channel&gt; &amp; " in text


def test_a_strangers_web_address_is_no_link_in_slack():
    line = wording.Line(
        "", "https://evil.example/login", "see http://evil.example", "https://a.example/?a=1&b=<x|y>"
    )
    message = wording.Message("Weekly", [wording.Part("", [line])], "To stop:", "https://a.example/stop")
    said = wording.as_slack(message)
    # Slack makes a link of any whole address, and shows a preview of where it goes.
    assert "://evil" not in said["text"] and "evil.example/login" in said["text"]
    assert "<https://a.example/?a=1&amp;b=%3Cx%7Cy%3E|" in said["text"]
    assert (said["unfurl_links"], said["unfurl_media"]) == (False, False)


def test_unseen_characters_are_left_out():
    assert wording.one_line("a\x1b[31m\u202eb\n\x07c \u2066d") == "a [31mb c d"


def test_a_subject_is_one_line(site):
    site.name = "Two\r\nBcc: x@example.com"
    message = wording.test(Destination(site_id=site.id), site, "https://a.example")
    assert "\n" not in message.subject and "\r" not in message.subject


def test_nothing_goes_once_someone_can_no_longer_see_alerts(made, place):
    owner = place["owner"]
    here = Site.objects.create(
        workspace=place["a"], name="Here", home="https://here.example.com/", is_default=True
    )
    ada = place["people"]["admin"]
    to_ada = add(owner, here, person=str(ada.id))
    add(_login("ada@example.com"), here, person=str(place["people"]["owner"].id))
    ada.memberships.update(suspended=timezone.now())
    next_day(made, here, "a")
    tell_now()
    assert not mail.outbox
    problems = {p["id"]: p["problem"] for p in places(owner, here)["places"]}
    assert problems[to_ada["id"]] == tell.PERSON_LEFT
    assert set(problems.values()) == {tell.PERSON_LEFT, tell.MAKER_LEFT}


def test_only_those_who_can_see_alerts_can_be_chosen_or_choose(place):
    here = Site.objects.create(
        workspace=place["a"], name="Here", home="https://here.example.com/", is_default=True
    )
    people = place["people"]
    assert {p["email"] for p in places(place["owner"], here)["people"]} == {
        "sam@example.com",
        "ada@example.com",
    }
    for who in ("member", "viewer", "other_owner"):
        add(place["owner"], here, 400, person=str(people[who].id))
    for who in ("mel@example.com", "vic@example.com", "gus@example.com"):
        client = _login(who)
        assert client.get(f"/api/sites/{here.id}/alerts/places").status_code == 403
        add(client, here, 403)


def test_another_workspaces_places_are_out_of_reach(place, slack):
    owner, there = place["owner"], place["b"]
    here = Site.objects.create(
        workspace=place["a"], name="Here", home="https://here.example.com/", is_default=True
    )
    theirs = Destination.objects.create(workspace=there, kind="email", person=me(), by=me(), levels=["look"])
    hook = Webhook.objects.create(
        workspace=there, url="https://b.example.com", events=[], secret="s", created_by=me()
    )
    at = f"/api/sites/{here.id}/alerts/places/{theirs.id}"
    body = {"kind": "email", "person": str(me().id), "levels": ["look"]}
    assert send(owner, "put", at, body).status_code == 404
    assert send(owner, "delete", at).status_code == 404
    assert send(owner, "post", f"{at}/test").status_code == 404
    add(owner, here, 400, kind="webhook", webhook=str(hook.id))
    assert places(owner, here)["places"] == places(owner, here)["webhooks"] == []


# --- webhooks -------------------------------------------------------------------------------------


def hook_for(site, **more) -> Webhook:
    return Webhook.objects.create(
        workspace=site.workspace,
        url="https://a.example.com/h",
        events=[],
        secret="s",
        created_by=me(),
        **more,
    )


def test_a_webhook_gets_the_figures_and_has_its_own_tries(made, site, owner):
    hook = hook_for(site)
    add(owner, site, kind="webhook", webhook=str(hook.id))
    next_day(made, site, "a", what="Down.")
    tell_now()
    (delivery,) = WebhookDelivery.objects.all()
    assert delivery.event == "alerts.changed" and delivery.payload["brief"] is None
    (alert,) = delivery.payload["alerts"]
    assert (alert["news"], alert["title"], alert["severity"]) == ("new", "Clicks fell", "look")
    assert alert["site"]["id"] == str(site.id) and str(alert["id"]) in alert["url"]
    assert waiting() == []


def test_a_webhook_turned_off_keeps_the_news_and_says_why(made, site, owner):
    hook = hook_for(site)
    add(owner, site, kind="webhook", webhook=str(hook.id))
    Webhook.objects.update(revoked=timezone.now())
    next_day(made, site, "a")
    tell_now()
    assert not WebhookDelivery.objects.exists() and waiting() == [("a", "new")]
    assert places(owner, site)["places"][0]["problem"] == tell.HOOK_OFF


def test_a_webhook_turned_off_as_its_news_is_queued_keeps_the_news(made, site, owner, monkeypatch):
    add(owner, site, kind="webhook", webhook=str(hook_for(site).id))
    next_day(made, site, "a")
    # It was on when asked, just before.
    Webhook.objects.update(revoked=timezone.now())
    monkeypatch.setattr(tell, "stopped", lambda to: "")
    tell_now()
    assert not WebhookDelivery.objects.exists() and waiting() == [("a", "new")]
    (now,) = places(owner, site)["places"]
    assert now["problem"] == tell.HOOK_OFF and now["sent"] is None


def test_queued_figures_are_not_sent_once_the_maker_can_no_longer_see_alerts(made, place, slack):
    here = site_in(place["a"])
    ada = place["people"]["admin"]
    hook = hook_for(here)
    Webhook.objects.update(created_by=ada)
    add(place["owner"], here, kind="webhook", webhook=str(hook.id))
    next_day(made, here, "a")
    tell_now()
    ada.memberships.update(role="viewer")
    while jobs.run_next():
        pass
    (delivery,) = WebhookDelivery.objects.all()
    assert (delivery.status, delivery.error) == ("failed", webhooks.NO_ACCESS)
    assert not slack.posts
    # What it may still hear of, it does.
    assert Webhook.objects.get().revoked is None


def test_a_webhook_swapped_as_its_news_is_queued_does_not_get_it(made, site, owner, monkeypatch):
    old, new = hook_for(site), hook_for(site)
    row = add(owner, site, kind="webhook", webhook=str(old.id))
    next_day(made, site, "a")
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}"
    body = {"kind": "webhook", "webhook": str(new.id), "levels": ["look"]}
    left = [lambda: send(owner, "put", at, body)]
    really = tell.send

    def then_swapped(*given, **more):
        really(*given, **more)
        if left:
            left.pop()()

    monkeypatch.setattr(tell, "send", then_swapped)
    tell_now()
    assert [d.webhook_id for d in WebhookDelivery.objects.all()] == [new.id]
    # Turned off just then, it gets nothing.
    next_day(made, site)
    left.append(lambda: send(owner, "put", at, body | {"on": False}))
    tell_now()
    assert WebhookDelivery.objects.count() == 1 and not Told.objects.exists()


# --- changing one ----------------------------------------------------------------------------------


def test_changing_one_keeps_its_address_and_sends_what_waits(made, site, owner, slack):
    row = add(owner, site, kind="slack", address=SLACK, when="weekly")
    next_day(made, site, "a")
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}"
    changed = send(owner, "put", at, {"kind": "slack", "levels": ["look"], "when": "now"})
    assert changed.status_code == 200 and changed.json()["when"] == "now"
    assert Destination.objects.get().unseal() == SLACK
    tell_now()
    assert len(slack.posts) == 1
    # As another kind it keeps nothing of the address.
    send(owner, "put", at, {"kind": "email", "person": str(me().id), "levels": ["look"]})
    assert Destination.objects.get().address_sealed == ""


def test_turned_off_it_hears_nothing_and_starts_afresh(made, site, owner):
    row = add(owner, site, when="daily")
    next_day(made, site, "a")
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}"
    body = {"kind": "email", "person": str(me().id), "levels": ["look"]}
    assert send(owner, "put", at, body | {"on": False}).status_code == 200
    assert not Told.objects.exists()
    next_day(made, site, "a", "b")
    assert send(owner, "put", at, body).status_code == 200
    assert not Told.objects.exists()
    assert send(owner, "delete", at).status_code == 204
    assert places(owner, site)["places"] == []


def test_one_that_can_get_nothing_any_more_can_be_turned_off(place):
    owner, here = place["owner"], site_in(place["a"])
    ada = place["people"]["admin"]
    hook = hook_for(here)
    to_ada = add(owner, here, person=str(ada.id))
    to_hook = add(owner, here, kind="webhook", webhook=str(hook.id))
    ada.memberships.update(suspended=timezone.now())
    Webhook.objects.update(revoked=timezone.now())
    at = f"/api/sites/{here.id}/alerts/places"
    for row, given in (
        (to_ada, {"kind": "email", "person": str(ada.id)}),
        (to_hook, {"kind": "webhook", "webhook": str(hook.id)}),
    ):
        given["levels"] = ["look"]
        assert send(owner, "put", f"{at}/{row['id']}", given).status_code == 400
        off = send(owner, "put", f"{at}/{row['id']}", given | {"on": False})
        assert off.status_code == 200 and off.json()["on"] is False
    # Not a way to choose someone who can't see alerts.
    vic = str(place["people"]["viewer"].id)
    body = {"kind": "email", "person": vic, "levels": ["look"], "on": False}
    assert send(owner, "put", f"{at}/{to_ada['id']}", body).status_code == 400


def test_one_kept_for_a_single_site_forgets_the_others(made, site, owner):
    other = Site.objects.create(workspace=site.workspace, name="Other", home="https://other.example.com/")
    row = add(owner, site, all_sites=True, when="daily")
    next_day(made, site, "a")
    next_day(made, other, "b")
    assert waiting() == [("a", "new"), ("b", "new")]
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}"
    send(owner, "put", at, {"kind": "email", "person": str(me().id), "levels": ["look"], "when": "now"})
    assert waiting() == [("a", "new")]
    tell_now()
    assert f"sends alerts for {site.name} here" in mail.outbox[0].body


def test_one_can_be_narrowed_while_another_site_is_deleted(made, site, owner, monkeypatch):
    other = Site.objects.create(workspace=site.workspace, name="Other", home="https://other.example.com/")
    row = add(owner, site, all_sites=True, when="daily")
    next_day(made, other, "b")
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}"
    body = {"kind": "email", "person": str(me().id), "levels": ["look"], "when": "daily"}
    forgot, answers = threading.Event(), {}
    forget = tell._forget

    def then_wait(told):
        forget(told)
        forgot.set()
        # Long enough for the deletion to take what it can.
        time.sleep(1)

    monkeypatch.setattr(tell, "_forget", then_wait)

    def run(name, *asked):
        try:
            answers[name] = send(owner, *asked).status_code
        finally:
            connection.close()

    saving = threading.Thread(target=run, args=("save", "put", at, body))
    saving.start()
    assert forgot.wait(30)
    deleting = threading.Thread(target=run, args=("delete", "delete", f"/api/sites/{other.id}"))
    deleting.start()
    saving.join(60)
    deleting.join(60)
    assert answers == {"save": 200, "delete": 204}


def test_a_message_queued_for_the_old_time_does_not_go(made, site, owner):
    row = add(owner, site)
    next_day(made, site, "a")
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}"
    send(owner, "put", at, {"kind": "email", "person": str(me().id), "levels": ["look"], "when": "weekly"})
    tell_now()
    assert not mail.outbox and waiting() == [("a", "new")]


def test_an_old_address_says_nothing_about_the_new_one(made, site, owner, slack):
    row = add(owner, site, kind="slack", address=SLACK, when="daily")
    next_day(made, site, "a")
    news.queue(site.workspace, Destination.objects.get().id, timezone.now())
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}"
    body = {"kind": "slack", "address": f"{SLACK}-2", "levels": ["look"], "when": "daily"}
    # Changed just after the old one was sent to, and before it answered.
    slack.answers = [lambda: 404 if send(owner, "put", at, body) else 200]
    tell_now()
    assert places(owner, site)["places"][0]["problem"] == ""
    assert [url for url, _ in slack.posts] == [SLACK, f"{SLACK}-2"] and waiting() == []


def test_one_that_is_off_can_be_tested(site, owner, slack):
    row = add(owner, site, kind="slack", address=SLACK, on=False)
    at = f"/api/sites/{site.id}/alerts/places/{row['id']}/test"
    assert send(owner, "post", at).json() == {"problem": ""}


def test_a_test_says_at_once_whether_it_went(site, owner, slack):
    email = add(owner, site)
    at = f"/api/sites/{site.id}/alerts/places"
    assert send(owner, "post", f"{at}/{email['id']}/test").json() == {"problem": ""}
    assert mail.outbox[0].subject == f"Test: alerts for {site.name}"
    to = add(owner, site, kind="slack", address=SLACK)
    slack.answers = [403]
    assert "403" in send(owner, "post", f"{at}/{to['id']}/test").json()["problem"]
    hook = add(owner, site, kind="webhook", webhook=str(hook_for(site).id))
    assert send(owner, "post", f"{at}/{hook['id']}/test").json() == {"problem": ""}
    assert WebhookDelivery.objects.get().payload["test"] is True


def test_deleting_a_site_takes_its_places_and_leaves_those_for_all(made, site, owner):
    other = Site.objects.create(workspace=site.workspace, name="Other", home="https://other.example.com/")
    add(owner, site)
    add(owner, site, all_sites=True)
    next_day(made, site, "a")
    assert Told.objects.count() == 2
    assert send(owner, "delete", f"/api/sites/{site.id}").status_code in (200, 204)
    assert not Told.objects.exists()
    assert [to.site_id for to in Destination.objects.all()] == [None]
    assert len(places(owner, other)["places"]) == 1


def test_levels_and_zone_are_checked(site, owner):
    add(owner, site, 400, zone="Mars/Olympus")
    add(owner, site, 400, levels=[])
    add(owner, site, 422, hour=24)
    add(owner, site, 422, name="a\x00b")
    with pytest.raises(changes.Gone), held(site):
        tell.remove(Workspace.objects.get(), site.id, site.id)


def test_tests_cant_be_sent_without_end(site, owner, slack):
    at = f"/api/sites/{site.id}/alerts/places"

    def tested(**body) -> str:
        """In a place made for it and gone again, which mustn't start the count anew."""
        row = add(owner, site, **body)
        said = send(owner, "post", f"{at}/{row['id']}/test").json()["problem"]
        assert send(owner, "delete", f"{at}/{row['id']}").status_code == 204
        return said

    # One person's inbox.
    assert [tested() for _ in range(6)] == [""] * 5 + [webhooks.TOO_MANY_TESTS]
    assert len(mail.outbox) == 5
    # A refused one isn't counted. The rest of the workspace's ten can go elsewhere, and no more.
    to_slack = {"kind": "slack", "address": SLACK}
    assert [tested(**to_slack) for _ in range(6)] == [""] * 5 + [webhooks.TOO_MANY_TESTS]
    assert len(slack.posts) == 5
    # Nor from the webhook's own button.
    hook = hook_for(site)
    ping = f"/api/automation/webhooks/{hook.id}/test"
    assert send(owner, "post", ping).status_code == 429 and not WebhookDelivery.objects.exists()
    SignInAttempt.objects.update(at=timezone.now() - timedelta(minutes=2))
    assert send(owner, "post", ping).status_code == 202
    assert tested(**to_slack) == "" and tested() == webhooks.TOO_MANY_TESTS


def test_a_test_never_waits_for_a_sign_in_that_clears_old_tries(site):
    old = timezone.now() - timedelta(minutes=30)
    SignInAttempt.objects.create(key=f"test:{site.workspace_id}", at=old)
    said = []

    def ask():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '2s'")
            said.append(webhooks.may_test(site.workspace_id))
        finally:
            connection.close()

    with transaction.atomic():
        SignInAttempt.objects.filter(at=old).delete()
        thread = threading.Thread(target=ask)
        thread.start()
        thread.join(20)
        assert said == [True]
    assert SignInAttempt.objects.count() == 1
