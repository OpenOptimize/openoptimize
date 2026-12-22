"""Publishing, scheduling and private posts: who may, when it goes live, and where. See
docs/decisions/0068."""
# ruff: noqa: F811

from datetime import UTC, datetime

import pytest
from django.test import Client

from briefs.models import Job, ShareLink
from publishing import times
from publishing.models import Publication, PublishAttempt, PublishConnection

from .fake_wordpress import SITE, web_page
from .helpers import send
from .test_publishing_section import history, keep, section
from .test_publishing_send import (  # noqa: F401 - fixtures, used by name
    LOST,
    brief,
    connected,
    paragraph,
    person,
    press,
    sent,
    work,
    workspace,
    wp,
    write,
)
from .test_publishing_update import again, asks, edited

pytestmark = pytest.mark.django_db(transaction=True)

LIVE = ("future", "publish", "private")
# 09:00 on 5 January in Auckland, which is 13 hours ahead then.
WHEN, WHEN_UTC = "2027-01-05T09:00", "2027-01-04T20:00:00"


@pytest.fixture(autouse=True)
def _before_then(monkeypatch):
    """The dates here stay in the future whenever this runs."""
    monkeypatch.setattr("publishing.send._now", lambda: datetime(2026, 12, 22, 9, tzinfo=UTC))


def go(client, brief, connected, status, **more):
    return keep(
        client, brief, connected, status=status, **({"date": WHEN} if status == "future" else {}), **more
    )


def admins_only() -> None:
    PublishConnection.objects.update(who_publishes_live="admins")


# --- each status -------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["draft", "pending", *LIVE])
def test_a_post_gets_the_status_that_was_chosen(owner, wp, connected, brief, status):
    assert go(owner, brief, connected, status).status_code == 200
    publication, attempt = sent(owner, brief, connected)
    assert (wp.posts[0]["status"], publication.post_status, attempt.status) == (status, status, status)
    assert ("date_gmt" in wp.posts[0]["body"]) is (status == "future")


def test_a_scheduled_post_shows_the_time_the_site_shows(owner, wp, connected, brief):
    go(owner, brief, connected, "future")
    sent(owner, brief, connected)
    assert wp.posts[0]["date_gmt"] == WHEN_UTC
    found = section(owner, brief)
    assert found["publications"][0]["post"]["date"] == WHEN
    assert found["connections"][0]["time_zone"] == "Pacific/Auckland"


@pytest.mark.parametrize(
    ("zone", "wall", "utc"),
    [
        ("Pacific/Auckland", "2027-01-05T09:00", "2027-01-04T20:00"),
        ("Pacific/Auckland", "2027-07-05T09:00", "2027-07-04T21:00"),  # not their summer
        ("America/Los_Angeles", "2027-01-05T09:00", "2027-01-05T17:00"),
        ("Asia/Kathmandu", "2027-01-05T09:00", "2027-01-05T03:15"),
        ("+10:00", "2027-07-05T09:00", "2027-07-04T23:00"),
        ("-03:30", "2027-01-05T09:00", "2027-01-05T12:30"),
        ("Australia/Sydney", "2027-04-04T02:30", "2027-04-03T15:30"),  # it comes twice: the first
    ],
)
def test_a_sites_time_wherever_it_is(zone, wall, utc):
    found = times.moment(wall, zone)
    assert found.strftime(times.WALL) == utc and times.wall(found, zone) == wall


@pytest.mark.parametrize(
    ("zone", "wall", "said"),
    [
        ("Australia/Sydney", "2026-10-04T02:30", "skips that time"),
        ("Australia/Sydney", "2027-13-01T09:00", "isn't a date"),
        ("Mars/Olympus", "2027-01-05T09:00", "doesn't know"),
        ("../etc/passwd", "2027-01-05T09:00", "doesn't know"),
        ("", "2027-01-05T09:00", "doesn't know"),
    ],
)
def test_a_time_there_isnt(zone, wall, said):
    with pytest.raises(times.NoSuchTime, match=said):
        times.moment(wall, zone)


@pytest.mark.parametrize(("date", "said"), [(None, "Choose when"), ("2026-12-22T21:59", "has passed")])
def test_a_schedule_needs_a_time_to_come(owner, wp, connected, brief, date, said):
    # 09:00 UTC is 22:00 in Auckland.
    keep(owner, brief, connected, status="future", **({"date": date} if date else {}))
    answer = press(owner, brief, connected)
    assert answer.status_code == 409 and said in answer.json()["detail"]
    assert not Job.objects.exists() and not PublishAttempt.objects.exists()


# --- who may -----------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["draft", "pending", *LIVE])
@pytest.mark.parametrize("only", [False, True], ids=["anyone", "admins_only"])
@pytest.mark.parametrize("role", ["owner", "admin", "member", "viewer", "guest"])
def test_who_may_send_with_each_status(owner, wp, workspace, connected, brief, role, only, status):
    if only:
        admins_only()
    them = _client(owner, workspace, role)
    may = role in ("owner", "admin") or (role == "member" and not (only and status in LIVE))
    chose = go(them, brief, connected, status)
    assert (chose.status_code == 200) is may, chose.content
    if not may:
        assert chose.status_code == 403 and not Publication.objects.exists()
        # Nor by sending what someone else chose.
        go(owner, brief, connected, status)
        assert press(them, brief, connected).status_code == 403
        assert not Job.objects.exists() and not PublishAttempt.objects.exists()
        assert not Publication.objects.get().sending
        return
    sent(them, brief, connected)
    assert wp.posts[0]["status"] == status


def _client(owner, workspace, role):
    if role == "owner":
        return owner
    if role != "admin":
        return person(workspace, role)
    from accounts.models import Membership

    them = person(workspace, "member")
    Membership.objects.filter(user__email="member@example.com").update(role="admin")
    return them


@pytest.mark.parametrize("can_edit", [False, True], ids=["reads", "writes"])
def test_a_share_link_can_do_none_of_it(owner, wp, workspace, connected, brief, can_edit):
    link = ShareLink.objects.create(workspace=workspace, brief=brief, can_edit=can_edit)
    visitor, path = Client(), f"/api/publishing/briefs/{brief.id}"
    for status in ("draft", "publish"):
        body = {"connection": str(connected.id), "status": status}
        for query in ("", f"?token={link.token}", f"?share={link.token}"):
            assert send(visitor, "put", f"{path}/settings{query}", body).status_code == 401
            assert send(visitor, "post", f"{path}/send{query}", body).status_code == 401
    assert not Publication.objects.exists() and not Job.objects.exists()


def test_what_a_member_is_offered(owner, wp, workspace, connected, brief):
    member = person(workspace, "member")
    assert section(member, brief)["connections"][0]["can_go_live"] is True
    admins_only()
    assert section(member, brief)["connections"][0]["can_go_live"] is False
    assert section(owner, brief)["connections"][0]["can_go_live"] is True
    # Everything but the live statuses is still theirs, on a draft someone else will publish.
    go(owner, brief, connected, "publish")
    assert keep(member, brief, connected, tags=[{"id": 7, "name": "Leaves"}]).status_code == 200
    assert keep(member, brief, connected, status="draft").status_code == 200
    sent(member, brief, connected)
    assert wp.posts[0]["status"] == "draft"


def test_a_member_cant_change_a_live_page_where_only_admins_publish(owner, wp, workspace, connected, brief):
    go(owner, brief, connected, "publish")
    sent(owner, brief, connected)
    keep(owner, brief, connected, status="draft")
    write(brief, paragraph("New words."))
    admins_only()
    member = person(workspace, "member")
    body = {"connection": str(connected.id), "live": True}
    answer = send(member, "post", f"/api/publishing/briefs/{brief.id}/send", body)
    assert answer.status_code == 403 and "New words." not in wp.posts[0]["content"]["raw"]
    again(owner, brief, connected, live=True)
    assert "New words." in wp.posts[0]["content"]["raw"] and wp.posts[0]["status"] == "publish"


@pytest.mark.parametrize("live", [False, True])
def test_nor_one_that_went_live_in_wordpress(owner, wp, workspace, connected, brief, live):
    """What is stored here still says it is a draft."""
    sent(owner, brief, connected)
    wp.posts[0]["status"] = "private"
    write(brief, paragraph("New words."))
    admins_only()
    _, attempt = again(person(workspace, "member"), brief, connected, live=live)
    assert "Only owners and admins" in attempt.error
    assert "New words." not in wp.posts[0]["content"]["raw"]


@pytest.mark.parametrize("existing", [False, True])
def test_the_rule_is_asked_again_before_it_is_published(owner, wp, workspace, connected, brief, existing):
    """It changes while the send waits its turn."""
    member = person(workspace, "member")
    if existing:
        sent(owner, brief, connected)
    go(member, brief, connected, "publish")
    assert press(member, brief, connected).status_code == 202
    admins_only()
    work()
    assert "Only owners and admins" in PublishAttempt.objects.first().error
    assert [p["status"] for p in wp.posts] == (["draft"] if existing else [])


def test_what_the_wordpress_user_may_do(owner, wp, connected, brief):
    PublishConnection.objects.update(capabilities=["edit_posts", "publish_pages"])
    kinds = {k["type"]: k["can_publish"] for k in section(owner, brief)["connections"][0]["post_types"]}
    assert kinds["post"] is False and kinds["page"] is True
    answer = go(owner, brief, connected, "publish")
    assert answer.status_code == 403 and "can't publish" in answer.json()["detail"]
    assert keep(owner, brief, connected, status="pending").status_code == 200
    assert go(owner, brief, connected, "publish", post_type="page").status_code == 200


# --- the settings ------------------------------------------------------------------------------


def test_the_rules_are_an_admins_to_change(owner, workspace, connected):
    path = f"/api/publishing/connections/{connected.id}"
    rules = {"who_publishes_live": "admins", "tokens_publish_live": True, "description_as_excerpt": True}
    assert send(person(workspace, "member"), "patch", path, rules).status_code == 403
    connected.refresh_from_db()
    assert (connected.who_publishes_live, connected.tokens_publish_live) == ("members", False)
    assert rules.items() <= send(owner, "patch", path, rules).json().items()
    # One at a time leaves the others.
    changed = send(owner, "patch", path, {"tokens_publish_live": False}).json()
    assert (changed["who_publishes_live"], changed["tokens_publish_live"]) == ("admins", False)
    assert send(owner, "patch", path, {"who_publishes_live": "everyone"}).status_code == 422


# --- a post that is there ----------------------------------------------------------------------


@pytest.mark.parametrize("status", LIVE)
def test_a_draft_there_can_go_live(owner, wp, connected, brief, status):
    sent(owner, brief, connected)
    go(owner, brief, connected, status)
    again(owner, brief, connected)
    assert (len(wp.posts), wp.posts[0]["status"]) == (1, status)


def test_a_scheduled_post_can_be_moved_or_published_now(owner, wp, connected, brief):
    go(owner, brief, connected, "future")
    sent(owner, brief, connected)
    keep(owner, brief, connected, date="2027-02-01T09:00")
    again(owner, brief, connected)
    assert (wp.posts[0]["status"], wp.posts[0]["date_gmt"]) == ("future", "2027-01-31T20:00:00")
    keep(owner, brief, connected, status="publish")
    publication, _ = again(owner, brief, connected)
    assert wp.posts[0]["status"] == "publish" and publication.post_date is None


@pytest.mark.parametrize(
    ("there", "wanted", "ends"),
    [
        ("future", "draft", "future"),
        ("future", "private", "future"),
        ("publish", "draft", "publish"),
        ("publish", "private", "publish"),
        ("publish", "future", "publish"),
        ("private", "publish", "private"),
        ("private", "draft", "private"),
    ],
)
def test_nothing_is_taken_down(owner, wp, connected, brief, there, wanted, ends):
    go(owner, brief, connected, there)
    sent(owner, brief, connected)
    date = wp.posts[0]["date_gmt"]
    write(brief, paragraph("New words."))
    go(owner, brief, connected, wanted)
    again(owner, brief, connected, live=True)
    assert (wp.posts[0]["status"], wp.posts[0]["date_gmt"]) == (ends, date)
    assert "New words." in wp.posts[0]["content"]["raw"]


def test_a_scheduled_post_that_has_gone_live_is_asked_about(owner, wp, connected, brief):
    go(owner, brief, connected, "future")
    sent(owner, brief, connected)
    # WordPress changes nothing else about it, not even when it was last modified.
    wp.posts[0]["status"] = "publish"
    write(brief, paragraph("New words."))
    keep(owner, brief, connected, date="2027-02-01T09:00")
    again(owner, brief, connected)
    assert asks(owner, brief)["why"] == "live" and "New words." not in wp.posts[0]["content"]["raw"]


@pytest.mark.parametrize("how", ["changed", "trashed"])
def test_a_new_post_beside_or_instead_starts_as_a_draft(owner, wp, connected, brief, how):
    go(owner, brief, connected, "publish")
    sent(owner, brief, connected)
    if how == "changed":
        edited(wp, wp.posts[0])
    else:
        wp.edit(wp.posts[0], status="trash")
    again(owner, brief, connected)
    again(owner, brief, connected, as_new=True)
    assert wp.posts[1]["status"] == "draft"


# --- lost answers ------------------------------------------------------------------------------


@pytest.mark.parametrize("status", LIVE)
def test_a_live_post_whose_answer_was_lost_is_made_once(owner, wp, connected, brief, status):
    go(owner, brief, connected, status)
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    publication, attempt = sent(owner, brief, connected)
    assert len(wp.posts) == 1 and publication.post_id == wp.posts[0]["id"] and attempt.error == ""


def test_one_whose_time_came_before_it_was_asked_for_is_found_too(owner, wp, connected, brief):
    """It is dated for its time, which is before the request that made it."""
    go(owner, brief, connected, "future")
    assert press(owner, brief, connected).status_code == 202
    wp.now = datetime(2027, 1, 4, 20, 3, tzinfo=UTC)
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    work()
    assert len(wp.posts) == 1 and wp.posts[0]["status"] == "publish"
    assert Publication.objects.get().post_id == wp.posts[0]["id"]


def test_publishing_a_draft_isnt_asked_about_because_an_answer_was_lost(owner, wp, connected, brief):
    sent(owner, brief, connected)
    write(brief, paragraph("New words."), revision=4)
    go(owner, brief, connected, "publish")
    wp.fails("POST", r"wp/v2/posts/\d+", LOST, after=True)
    publication, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error, publication.post_status) == ("", "", "publish")


# --- where it will be --------------------------------------------------------------------------


def address(client, brief, connected, slug="gutter-guards"):
    path = f"/api/publishing/briefs/{brief.id}/connections/{connected.id}/address"
    return client.get(path, {"slug": slug})


def test_the_address_it_will_have(owner, wp, connected, brief):
    assert address(owner, brief, connected).json() == {"address": ""}  # nothing to go by
    wp.add_post("Another", "another", date_gmt="2025-06-01T00:00:00")
    go(owner, brief, connected, "future")
    assert address(owner, brief, connected).json() == {"address": f"{SITE}/2027/01/gutter-guards/"}
    assert address(owner, brief, connected, "").json()["address"].endswith("/best-gutter-guards/")
    wp.address = f"{SITE}/?p=1"
    assert address(owner, brief, connected).json() == {"address": ""}


def test_the_address_of_a_post_that_is_there(owner, wp, connected, brief):
    wp.address = f"{SITE}/news/%postname%/"
    wp.add_post("Another", "best-gutter-guards")
    sent(owner, brief, connected)
    # The slug WordPress gave it, unless another is about to be asked for.
    asked = PublishAttempt.objects.get().sent["slug"]
    assert address(owner, brief, connected, asked).json() == {"address": f"{SITE}/news/best-gutter-guards-2/"}
    assert address(owner, brief, connected, "other").json() == {"address": f"{SITE}/news/other/"}


def test_the_address_is_for_those_who_send(owner, wp, workspace, connected, brief):
    for role in ("viewer", "guest"):
        assert address(person(workspace, role), brief, connected).status_code == 403
    assert not wp.requests
    wp.fails("GET", "wp/v2/posts", web_page(503))
    assert address(owner, brief, connected).status_code == 502


def test_the_history_and_a_viewer_are_told_it_is_scheduled(owner, wp, workspace, connected, brief):
    go(owner, brief, connected, "future")
    sent(owner, brief, connected)
    assert history(owner, brief)[0]["status"] == "future"
    assert section(person(workspace, "viewer"), brief)["seen"][0]["status"] == "future"
