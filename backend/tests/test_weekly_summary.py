# ruff: noqa: F811 - fixtures from other tests
"""The weekly summary (docs/decisions/0215). Nothing here reaches Slack or a mail server."""

from datetime import UTC, datetime, timedelta

import pytest
from django.core import mail
from django.utils import timezone

from accounts.models import Workspace
from alerts import digest, tell, wording
from alerts.models import Alert, Destination
from alerts.registry import CannotSay
from briefs import jobs
from briefs.models import Brief, Job
from googledata import digest as figures
from googledata.models import SearchDay
from publicapi.models import Webhook, WebhookDelivery
from publishing.models import Publication, PublishAttempt, PublishConnection
from sites.models import Site

from .helpers import send
from .test_alert_delivery import add, mail_on, me, places, slack  # noqa: F401
from .test_search_alerts import DAY, TODAY, make, since, steady  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)

NOW = datetime(2026, 6, 30, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def now(monkeypatch):
    monkeypatch.setattr(tell.timezone, "now", lambda: NOW)


def summary(client, site, **more) -> dict:
    return add(client, site, levels=[], digest=True, zone="UTC", hour=9, weekday=1, **more)


def work() -> None:
    Job.objects.filter(kind=tell.DIGEST_KIND, status="queued").update(run_after=NOW)
    while jobs.run_next(jobs.ALERT_KINDS):
        pass
    assert not Job.objects.filter(kind=tell.DIGEST_KIND, status="failed").exists()


def turn(times: int = 1) -> None:
    """Its hour has come."""
    for _ in range(times):
        Destination.objects.update(digest_due=NOW - timedelta(minutes=1))
        tell.tick()
        work()


def alert(site: Site, title: str = "Clicks fell 40%", severity: str = "look", **more) -> Alert:
    own = {"workspace": site.workspace, "site": site, "updated": NOW, "changed": NOW}
    return Alert.objects.create(
        check_name="search.x", subject=title, title=title, severity=severity, **own, **more
    )


def sent(site: Site, title: str, status: str = "publish", at: datetime = NOW - DAY, brief=None, **more):
    workspace = site.workspace
    where = PublishConnection.objects.filter(site=site).first() or PublishConnection.objects.create(
        workspace=workspace,
        site=site,
        name="Site",
        rest_root="https://a.example/",
        password="abcdEFGH1234ijklMNOP5678",
        connected_by=me(),
    )
    brief = brief or Brief.objects.create(workspace=workspace, keyword=title, country="AU")
    own = {"workspace": workspace, "brief": brief, "connection": where}
    post = Publication.objects.filter(brief=brief).first() or Publication.objects.create(**own)
    said = {"finished": at, "post_id": 1, "post_status": status, "post_link": "https://a.example/p"} | more
    PublishAttempt.objects.create(
        workspace=workspace,
        publication=post,
        connection=where,
        action="create",
        status=status,
        sent={"title": title},
        **said,
    )
    return brief


def test_the_week_beside_the_one_before_and_what_moved(make):
    made = make(40)
    made.page("up", since(7, (30, 300), (10, 200)))
    made.page("down", since(7, (5, 100), (20, 200)))
    made.page("steady", steady(100))
    made.page("tiny", since(7, (1, 5), (0, 5)))
    made.search("rising search", lambda n: (50, 4.0), clicks=3)
    week = figures.week(made.site.workspace, made.site, TODAY)
    assert week.now == (TODAY - 6 * DAY, TODAY) and week.before == (TODAY - 13 * DAY, TODAY - 7 * DAY)
    assert week.clicks == (7 * 136, 7 * 130) and week.missing == (0, 0)
    assert week.impressions == (7 * 505, 7 * 505)
    # Seven clicks where there were none could be chance.
    assert [(m.name[-3:], m.now, m.before) for m in week.pages.rose] == [("/up", 210, 70)]
    assert [(m.name[-5:], m.now, m.before) for m in week.pages.fell] == [("/down", 35, 140)]
    assert (week.searches.rose, week.searches.fell) == ([], [])


@pytest.mark.parametrize(("day", "clicks", "missing"), [(3, (None, 70), (1, 0)), (9, (70, None), (0, 1))])
def test_a_missing_day_is_never_a_fall(make, day, clicks, missing):
    made = make(40)
    made.page("a", steady(10))
    made.lose(day)
    week = figures.week(made.site.workspace, made.site, TODAY)
    assert (week.clicks, week.missing) == (clicks, missing)
    assert week.pages is None and week.searches is None


def test_a_site_too_new_to_compare_says_so(make, owner):
    made = make(10)
    made.page("a", steady(10))
    summary(owner, made.site)
    turn()
    assert "Clicks: 70. The week before has 4 days missing, so it isn't compared" in mail.outbox[0].body


def test_the_email_says_it_all_and_how_to_stop_it(make, owner):
    made = make(40)
    made.page("up", since(7, (30, 300), (10, 200)))
    made.page("down", since(7, (5, 100), (20, 200)))
    site = made.site
    alert(site, "A page rose", "good")
    worst = alert(site)
    alert(site, "Put away", status="dismissed")
    alert(site, "Ended", over=NOW)
    alert(site, "Put off", "watch", status="snoozed", snoozed_until=NOW + DAY)
    alert(site, "Back from a snooze", "watch", status="snoozed", snoozed_until=NOW - DAY)
    sent(site, "A new guide")
    summary(owner, site)
    turn()
    (email,) = mail.outbox
    assert email.subject == f"Weekly summary: {site.name}, clicks up 17%"
    assert email.to == [me().email]
    base = f"https://briefs.example.com/sites/{site.id}"
    said = email.body
    for line in (
        f"{site.name}, 22 to 28 June 2026\n",
        "Clicks: 245, up 17% from 210\n",
        "Pages that rose\n---------------\n/up: 210 clicks, from 70\n",
        f"See more: {base}/search-console?range=7&by=pages&show=declining\n",
        f"Open alerts: 3\n--------------\nNeeds a look: Clicks fell 40%: {base}/alerts?open={worst.id}\n",
        "Published: A new guide: https://a.example/p\n",
        f"OpenOptimize sends a weekly summary of {site.name} here.",
        f"{base}/alerts?tab=settings#where",
    ):
        assert line in said, said
    assert "Watch: Back from a snooze" in said and "Put off" not in said
    assert "Put away" not in said and "Ended" not in said
    assert places(owner, site)["places"][0]["sent"] and not places(owner, site)["places"][0]["problem"]


def test_what_was_published_is_told_from_drafts_updates_and_failures(make):
    site = make(1).site
    old = sent(site, "Old", at=NOW - 9 * DAY)
    sent(site, "Old, updated", brief=old, at=NOW - 3 * DAY)
    sent(site, "Only a draft", status="draft")
    sent(site, "Failed", error="No")
    sent(site, "Long ago", at=NOW - 8 * DAY)
    sent(site, "To come", status="future", at=NOW - 2 * DAY)
    was_draft = sent(site, "Was a draft", status="draft", at=NOW - 9 * DAY)
    sent(site, "Live now", brief=was_draft)
    due = sent(site, "Due", status="future", at=NOW - 9 * DAY)
    Publication.objects.filter(brief=due).update(post_status="future", post_date=NOW - DAY)
    said = [(p.label, p.title) for p in digest.posts(site.workspace, site, NOW)]
    assert said == [
        ("Updated", "Old, updated"),
        ("Scheduled", "To come"),
        ("Published", "Live now"),
        ("Was due to go live", "Due"),
    ]


def test_all_sites_are_one_message_and_one_with_nothing_is_left_out(make, owner, slack):
    made = make(40)
    made.page("a", steady(10))
    workspace = made.site.workspace
    second = Site.objects.create(workspace=workspace, name="B & <Co>", home="https://b.example/")
    alert(second)
    Site.objects.create(workspace=workspace, name="Quiet", home="https://c.example/")
    other = Workspace.objects.create(organisation=workspace.organisation, name="Other")
    alert(Site.objects.create(workspace=other, name="Theirs", home="https://d.example/"))
    url = "https://hooks.slack.com/services/T0/B0/made-up"
    add(owner, made.site, kind="slack", address=url, all_sites=True, digest=True, levels=["look"])
    turn()
    ((_url, said),) = slack.posts
    assert said.startswith("*Weekly summary: 2 sites*")
    assert "Clicks: 70, the same as the week before" in said
    assert "*B &amp; &lt;Co&gt;*\nNo figures from Search Console yet." in said
    assert "*B &amp; &lt;Co&gt;: open alerts: 1*" in said
    assert "Quiet" not in said and "Theirs" not in said


def test_with_nothing_to_sum_up_nothing_is_sent(owner, make):
    summary(owner, make(0).site)
    turn()
    assert not mail.outbox


def test_figures_that_stopped_are_not_told_as_this_week(make, owner):
    made = make(40)
    made.page("a", steady(10))
    SearchDay.objects.filter(day__gt=TODAY - 9 * DAY).delete()
    summary(owner, made.site)
    turn()
    assert "No new figures since 19 June 2026." in mail.outbox[0].body
    assert "Clicks:" not in mail.outbox[0].body


def test_it_comes_once_a_week_on_its_own_clock(make, owner):
    made = make(40)
    made.page("a", steady(10))
    summary(owner, made.site)
    to = Destination.objects.get()
    # Tuesday at nine has just gone.
    assert to.digest_due == datetime(2026, 7, 7, 9, tzinfo=UTC) and to.due is None
    tell.tick()
    work()
    assert not mail.outbox
    turn()
    tell.tick()
    work()
    assert len(mail.outbox) == 1
    assert Destination.objects.get().digest_due == datetime(2026, 7, 7, 9, tzinfo=UTC)


def test_off_or_without_a_summary_nothing_comes(make, owner):
    made = make(40)
    made.page("a", steady(10))
    add(owner, made.site)
    summary(owner, made.site, on=False)
    turn()
    assert not mail.outbox and not Job.objects.filter(kind=tell.DIGEST_KIND).exists()


def test_a_place_needs_alerts_or_a_summary(owner, make):
    said = add(owner, make(1).site, 400, levels=[])
    assert said["detail"] == "Choose which alerts to send, or a weekly summary."


def test_one_that_did_not_go_is_tried_again_and_says_why(make, owner, slack):
    made = make(40)
    made.page("a", steady(10))
    url = "https://hooks.slack.com/services/T0/B0/made-up"
    summary(owner, made.site, kind="slack", address=url)
    slack.answers = [500]
    Destination.objects.update(digest_due=NOW - DAY)
    tell.tick()
    assert jobs.run_next(jobs.ALERT_KINDS)
    assert places(owner, made.site)["places"][0]["problem"] == "Slack had a problem (500)."
    again = Job.objects.get(kind=tell.DIGEST_KIND, status="queued")
    assert again.run_after == NOW + timedelta(seconds=tell.WAITS[0]) and again.payload["tries"] == 1
    work()
    assert len(slack.posts) == 2 and places(owner, made.site)["places"][0]["problem"] == ""
    # Refused for good, it isn't.
    slack.answers = [404]
    turn()
    assert len(slack.posts) == 3 and not Job.objects.filter(status="queued", kind=tell.DIGEST_KIND).exists()


def test_one_that_is_added_later_waits_for_its_day(make, owner):
    made = make(40)
    made.page("a", steady(10))
    row = add(owner, made.site)
    # Its turn came and went while there was no summary to send.
    Destination.objects.update(digest_due=NOW - DAY)
    at = f"/api/sites/{made.site.id}/alerts/places/{row['id']}"
    body = {"kind": "email", "person": str(me().id), "levels": ["look"], "digest": True}
    assert send(owner, "put", at, body).status_code == 200
    assert Destination.objects.get().digest_due > NOW


def test_one_to_be_tried_again_goes_with_a_change_but_not_at_an_old_time(make, owner, slack):
    made = make(40)
    made.page("a", steady(10))
    url = "https://hooks.slack.com/services/T0/B0/made-up"
    row = summary(owner, made.site, kind="slack", address=url)
    to = Destination.objects.get()
    body = {"kind": "slack", "address": f"{url}-2", "levels": [], "digest": True}
    body |= {"weekday": to.weekday, "hour": to.hour, "zone": to.zone, "when": to.when}
    at = f"/api/sites/{made.site.id}/alerts/places/{row['id']}"
    tell._queue_digest(made.site.workspace, to.id, NOW + DAY, 2)
    assert send(owner, "put", at, body).status_code == 200
    (job,) = Job.objects.filter(kind=tell.DIGEST_KIND, status="queued")
    assert job.run_after == NOW and job.payload["tries"] == 0
    assert send(owner, "put", at, body | {"hour": (to.hour + 1) % 24}).status_code == 200
    assert not Job.objects.filter(kind=tell.DIGEST_KIND, status="queued").exists()


def test_a_site_still_importing_does_not_hold_up_the_others(make, owner):
    made = make(40)
    made.page("a", steady(10))
    new = Site.objects.create(workspace=made.site.workspace, name="New", home="https://new.example.com/")
    really = figures.last_day

    def not_yet(workspace, site):
        if site.id == new.id:
            raise CannotSay("The first import hasn't finished.")
        return really(workspace, site)

    figures.last_day, kept = not_yet, figures.last_day
    try:
        summary(owner, made.site, all_sites=True)
        turn()
        assert mail.outbox[0].subject == "Weekly summary: 1 site"
        alert(new, "Imports stopped")
        turn()
        assert "The first import hasn't finished." in mail.outbox[1].body
    finally:
        figures.last_day = kept


@pytest.mark.parametrize("kind", ["email", "webhook"])
def test_one_changed_while_it_is_worked_out_is_not_sent_to_the_old_place(make, owner, monkeypatch, kind):
    made = make(40)
    made.page("a", steady(10))
    hooks = [
        Webhook.objects.create(
            workspace=made.site.workspace, url=f"https://{n}.example/", secret="x", created_by=me()
        )
        for n in "ab"
    ]
    given = {"person": str(me().id)} if kind == "email" else {"webhook": str(hooks[0].id)}
    row = summary(owner, made.site, kind=kind, **given)
    at = f"/api/sites/{made.site.id}/alerts/places/{row['id']}"
    body = {"levels": [], "digest": True, "zone": "UTC", "hour": 9, "weekday": 1}
    left = []
    work_out = digest.message

    def meanwhile(*asked):
        said = work_out(*asked)
        if left:
            assert send(owner, "put", at, body | left.pop()).status_code == 200
        return said

    monkeypatch.setattr(digest, "message", meanwhile)
    left.append({"kind": "webhook", "webhook": str(hooks[1].id)})
    turn()
    assert not mail.outbox
    assert [d.webhook_id for d in WebhookDelivery.objects.all()] == [hooks[1].id]
    left.append({"kind": "webhook", "webhook": str(hooks[1].id), "on": False})
    turn()
    assert WebhookDelivery.objects.count() == 1 and Destination.objects.get().problem == ""


def test_posts_are_called_what_is_known_of_them(make):
    made = make(1)
    due = sent(made.site, "Due", "future", NOW - 5 * DAY)
    Publication.objects.filter(brief=due).update(post_status="future", post_date=NOW - 2 * DAY)
    later = sent(made.site, "Later", "future", NOW - 4 * DAY)
    Publication.objects.filter(brief=later).update(post_status="future", post_date=NOW + DAY)
    linked = sent(made.site, "Linked", at=NOW - 3 * DAY)
    Publication.objects.filter(brief=linked).update(linked=True)
    was = sent(made.site, "Was scheduled", "future", NOW - 20 * DAY)
    sent(made.site, "Was scheduled", at=NOW - 2 * DAY, brief=was)
    said = {p.title: p.label for p in digest.posts(made.site.workspace, made.site, NOW)}
    assert said == {
        "Due": "Was due to go live",
        "Later": "Scheduled",
        "Linked": "Published or updated",
        "Was scheduled": "Published or updated",
    }
    # A later send that stopped to ask saw what became of it.
    Publication.objects.filter(brief=later).update(post_status="publish", post_date=None)
    Publication.objects.filter(brief=due).update(post_status="trash", post_date=None)
    said = {p.title: p.label for p in digest.posts(made.site.workspace, made.site, NOW)}
    assert said["Later"] == "Published" and "Due" not in said


def test_a_new_post_in_place_of_an_old_one_is_not_an_update(make):
    made = make(1)
    brief = sent(made.site, "Old", at=NOW - 30 * DAY)
    sent(made.site, "New", brief=brief, post_id=2)
    assert [p.label for p in digest.posts(made.site.workspace, made.site, NOW)] == ["Published"]


def test_how_often_alerts_come_is_nothing_to_the_summary(make, owner, monkeypatch):
    made = make(40)
    made.page("a", steady(10))
    row = add(owner, made.site, levels=["look"], when="now", digest=True, zone="UTC", hour=9, weekday=1)
    at = f"/api/sites/{made.site.id}/alerts/places/{row['id']}"
    body = {
        "kind": "email",
        "person": str(me().id),
        "levels": ["look"],
        "digest": True,
        "when": "daily",
        "zone": row["zone"],
        "hour": row["hour"],
        "weekday": row["weekday"],
    }
    due = Destination.objects.get().digest_due
    work_out = digest.message

    def meanwhile(*asked):
        said = work_out(*asked)
        assert send(owner, "put", at, body).status_code == 200
        return said

    monkeypatch.setattr(digest, "message", meanwhile)
    turn()
    assert len(mail.outbox) == 1
    # Nor does a change put off one that is due.
    Destination.objects.update(digest_due=due)
    assert send(owner, "put", at, body | {"when": "now"}).status_code == 200
    assert Destination.objects.get().digest_due == due


def test_many_posts_are_counted(make, owner):
    made = make(1)
    for n in range(8):
        sent(made.site, f"Post {n}")
    summary(owner, made.site)
    turn()
    body = mail.outbox[0].body
    assert body.count("Published: ") == 5 and "And 3 more" in body


def test_a_long_one_keeps_how_to_stop_it_in_slack():
    parts = [wording.Part(f"Site {n}", [wording.Line("", "x" * 900)], tight=True) for n in range(80)]
    text = wording.as_slack(wording.Message("Weekly summary", parts, "To stop:", "https://a.example/stop"))[
        "text"
    ]
    assert (
        len(text) < 40_000 and "more than fits" in text and text.endswith("<https://a.example/stop|settings>")
    )


def test_a_webhook_gets_the_numbers(make, owner):
    made = make(40)
    made.page("a", since(7, (30, 300), (10, 200)))
    hook = Webhook.objects.create(
        workspace=made.site.workspace, url="https://receiver.example/", secret="x", created_by=me()
    )
    summary(owner, made.site, kind="webhook", webhook=str(hook.id))
    turn()
    said = WebhookDelivery.objects.get(event="summary.ready").payload
    ((one),) = said["sites"]
    assert one["week"]["clicks"] == {"now": 210, "before": 70}
    assert one["week"]["pages"]["rose"][0]["clicks"] == {"now": 210, "before": 70}
    assert (one["week"]["start"], one["week"]["end"], one["note"]) == ("2026-06-22", "2026-06-28", "")


def test_nothing_goes_once_its_maker_may_not_see_alerts(make, owner, monkeypatch):
    made = make(40)
    made.page("a", steady(10))
    summary(owner, made.site)
    monkeypatch.setattr(tell, "stopped", lambda to: tell.MAKER_LEFT)
    turn()
    assert not mail.outbox and timezone.now() == NOW
    assert Destination.objects.get().problem == tell.MAKER_LEFT
