"""Sending to WordPress with an access token, and the webhooks that say how it went. See
docs/decisions/0033 and 0068."""
# ruff: noqa: F811

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from django.test import Client
from django.utils import timezone

from accounts.models import User
from briefs import jobs
from briefs.models import Brief, Draft, Job
from publicapi import webhooks
from publicapi.models import ApiToken, Webhook, WebhookDelivery
from publishing.models import Publication, PublishAttempt, PublishConnection

from .fake_wordpress import SITE, web_page
from .test_publicapi import bearer, make_workspace
from .test_publishing_section import keep
from .test_publishing_send import (  # noqa: F401 - fixtures, used by name
    PASSWORD,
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

pytestmark = pytest.mark.django_db(transaction=True)

WHEN = "2027-01-05T09:00"
LIVE = ("future", "publish", "private")


@pytest.fixture(autouse=True)
def _before_then(monkeypatch):
    monkeypatch.setattr("publishing.send._now", lambda: datetime(2026, 12, 22, 9, tzinfo=UTC))


class Api:
    def __init__(self, secret: str) -> None:
        self.secret = secret

    def __call__(self, method: str, path: str, body: dict | None = None):
        more = {} if body is None else {"data": body, "content_type": "application/json"}
        return getattr(Client(), method)(f"/api/v1{path}", headers=bearer(self.secret), **more)


@pytest.fixture
def api(owner, workspace) -> Api:
    return Api(ApiToken.issue(workspace, "script", User.objects.get())[1])


def at(brief, connected) -> str:
    return f"/briefs/{brief.id}/publications/{connected.id}"


def go(api, brief, connected, **body) -> dict:
    """Send, let the worker run, and read the publication."""
    answer = api("post", f"{at(brief, connected)}/send", body)
    assert answer.status_code == 202, answer.content
    assert answer.json()["status"] == "sending"
    work()
    return api("get", f"/publications/{answer.json()['publication_id']}").json()


def file(api, brief, connected, **settings):
    return api("put", at(brief, connected), settings)


def allow() -> None:
    PublishConnection.objects.update(tokens_publish_live=True)


# --- connections ------------------------------------------------------------------------------


def test_connections_are_listed_without_credentials(api, connected):
    answer = api("get", "/connections")
    (row,) = answer.json()
    assert row["id"] == str(connected.id) and row["name"] == "Live" and row["address"] == f"{SITE}/"
    assert row["site"] == {"id": str(connected.site_id), "name": "Main"}
    assert (row["seo_plugin"], row["suspended"], row["reason"]) == ("yoast", False, "")
    assert row["time_zone"] == "Pacific/Auckland" and row["can_publish_live"] is False
    assert {"type": "post", "name": "Posts"} in row["post_types"]
    text = answer.content.decode()
    assert PASSWORD not in text and connected.password_sealed not in text
    assert "login" not in row and "editor" not in text
    PublishConnection.objects.update(refused=True, tokens_publish_live=True)
    (row,) = api("get", "/connections").json()
    assert row["suspended"] is True and "Reconnect" in row["reason"] and row["can_publish_live"] is True


def test_a_disconnected_site_is_not_listed_or_sent_to(api, wp, connected, brief):
    PublishConnection.objects.update(removed=datetime.now(UTC), password_sealed="")
    assert api("get", "/connections").json() == []
    assert file(api, brief, connected, status="draft").status_code == 404
    assert api("post", f"{at(brief, connected)}/send", {}).status_code == 404
    assert not Publication.objects.exists()


# --- a draft ------------------------------------------------------------------------------------


def test_a_token_files_and_sends_a_draft(api, wp, connected, brief):
    kept = file(api, brief, connected, status="pending", tags=[{"id": 7, "name": "Leaves"}])
    assert kept.status_code == 200, kept.content
    assert kept.json()["settings"] == {
        "post_type": "post",
        "status": "pending",
        "date": None,
        "categories": [],
        "tags": [{"id": 7, "name": "Leaves"}],
    }
    assert kept.json()["post"] is None and not wp.posts
    found = go(api, brief, connected)
    assert found["post"]["status"] == "pending" and found["post"]["link"] and not found["sending"]
    (attempt,) = found["attempts"]
    assert (attempt["action"], attempt["status"], attempt["error"]) == ("create", "sent", "")
    assert api("get", f"/briefs/{brief.id}/publications").json() == [
        {name: value for name, value in found.items() if name != "attempts"}
    ]
    assert len(wp.posts) == 1 and wp.posts[0]["status"] == "pending"
    found = go(api, brief, connected)
    assert [one["action"] for one in found["attempts"]] == ["update", "create"] and len(wp.posts) == 1


def test_what_went_wrong_is_said(api, wp, connected, brief):
    PublishConnection.objects.update(post_types=[])
    found = go(api, brief, connected)
    assert found["post"] is None and found["attempts"][0]["status"] == "failed"
    assert "post type" in found["attempts"][0]["error"]


def test_a_send_already_under_way_is_not_doubled(api, wp, connected, brief):
    assert api("post", f"{at(brief, connected)}/send", {}).status_code == 202
    again = api("post", f"{at(brief, connected)}/send", {})
    assert again.status_code == 409 and "already being sent" in again.json()["detail"]
    work()
    assert len(wp.posts) == 1


# --- conflicts ------------------------------------------------------------------------------------


def test_an_edit_in_wordpress_is_a_conflict_with_the_choices(api, wp, connected, brief):
    go(api, brief, connected)
    wp.edit(wp.posts[0], content="Theirs")
    write(brief, paragraph("Ours."))
    found = go(api, brief, connected)
    conflict = found["conflict"]
    assert found["attempts"][0]["status"] == "conflict" and "changed in WordPress" in conflict["detail"]
    assert found["attempts"][0]["error"] == conflict["detail"]
    assert conflict["why"] == "changed" and wp.posts[0]["content"]["raw"] == "Theirs"
    overwrite, as_new = conflict["choices"]
    assert set(overwrite) == {"overwrite"} and as_new == {"as_new": True}
    # Sent again without a choice, it stops again.
    assert go(api, brief, connected)["conflict"] == conflict
    # A later edit isn't covered by the choice made before it.
    wp.edit(wp.posts[0], content="Theirs again")
    found = go(api, brief, connected, **overwrite)
    assert wp.posts[0]["content"]["raw"] == "Theirs again"
    found = go(api, brief, connected, **found["conflict"]["choices"][0])
    assert found["conflict"] is None and "Ours." in wp.posts[0]["content"]["raw"] and len(wp.posts) == 1


def test_or_a_new_post_is_made_beside_it(api, wp, connected, brief):
    go(api, brief, connected)
    assert api("post", f"{at(brief, connected)}/send", {"as_new": True}).status_code == 409
    wp.edit(wp.posts[0], status="trash")
    found = go(api, brief, connected)
    assert found["conflict"]["why"] == "trashed" and found["conflict"]["choices"] == [{"as_new": True}]
    found = go(api, brief, connected, **found["conflict"]["choices"][0])
    assert len(wp.posts) == 2 and wp.posts[0]["status"] == "trash" and found["post"]["status"] == "draft"


def test_a_post_that_is_there_already_is_a_conflict(api, wp, connected, brief):
    link = "https://wp.example.test/guards/"
    page = wp.add_post("Guards", "best-gutter-guards", type="page", status="publish", link=link)
    found = go(api, brief, connected)
    conflict = found["conflict"]
    assert (conflict["why"], conflict["link"], found["post"]) == ("exists", link, None)
    assert conflict["found"] == {
        "id": page["id"],
        "type": "page",
        "title": "Guards",
        "status": "publish",
        "slug": "best-gutter-guards",
        "by": "slug",
    }
    # It is live, and a token may not change what is.
    assert conflict["choices"] == [{"as_new": True}]
    allow()
    overwrite, as_new = go(api, brief, connected)["conflict"]["choices"]
    assert overwrite.keys() == {"overwrite", "live"} and as_new == {"as_new": True}
    refused = api("post", f"{at(brief, connected)}/send", {"overwrite": overwrite["overwrite"]})
    assert refused.status_code == 409 and "`live`" in refused.json()["detail"]
    found = go(api, brief, connected, **overwrite)
    assert found["conflict"] is None and found["post"]["id"] == page["id"] and len(wp.posts) == 1
    assert found["settings"]["post_type"] == "page" and "slug" not in page["body"]


def test_a_conflict_says_what_updating_would_do(api, wp, connected, brief):
    allow()
    link = "https://wp.example.test/guards/best/"
    page = wp.add_post("Guards", "best", type="page", status="publish", link=link)
    Brief.objects.update(imported_from=link)
    Draft.objects.update(slug="new", excerpt="Short.")
    conflict = go(api, brief, connected)["conflict"]
    assert conflict["moves"] == {"was": link, "now": "https://wp.example.test/guards/new/"}
    assert conflict["status_change"] is None
    assert conflict["replaces"] == ["title", "content", "seo_title", "description", "excerpt"]

    # Moved again before the answer: it was to another address, so it is asked again.
    Draft.objects.update(slug="newer", revision=4)
    again = go(api, brief, connected, **conflict["choices"][0])["conflict"]
    assert (again["why"], again["moves"]["now"]) == ("unsure", "https://wp.example.test/guards/newer/")
    assert "first update" in again["detail"] and "body" not in page
    found = go(api, brief, connected, **again["choices"][0])
    assert found["conflict"] is None and page["slug"] == "newer"


def test_a_conflict_over_a_live_post_says_where_it_would_move(api, owner, wp, connected, brief):
    allow()
    go(api, brief, connected)
    page = wp.posts[0]
    page.update(status="publish", link=f"https://wp.example.test/{page['slug']}/")
    Draft.objects.update(slug="newest", revision=5)
    # Someone on screen was told it had gone live since.
    assert press(owner, brief, connected).status_code == 202
    work()
    row = Publication.objects.get()
    asked = api("get", f"/publications/{row.id}").json()["conflict"]
    assert (asked["why"], asked["moves"]["now"]) == ("live", "https://wp.example.test/newest/")
    before = page["slug"]
    Draft.objects.update(slug="last", revision=6)
    asked = go(api, brief, connected, **asked["choices"][0])["conflict"]
    assert (asked["why"], asked["moves"]["now"]) == ("live", "https://wp.example.test/last/")
    assert page["slug"] == before
    assert go(api, brief, connected, **asked["choices"][0])["conflict"] is None and page["slug"] == "last"


def test_a_conflict_says_when_the_status_would_change(api, wp, connected, brief):
    wp.add_post("Guards", "best-gutter-guards", status="pending")
    assert go(api, brief, connected)["conflict"]["status_change"] is None
    conflict = go(api, brief, connected, settings={"status": "draft"})["conflict"]
    assert conflict["status_change"] == {"was": "pending", "now": "draft"}


def test_a_site_that_cannot_be_looked_through_is_a_conflict(api, wp, connected, brief):
    wp.fails("GET", "wp/v2/pages", web_page(403), times=2)
    conflict = go(api, brief, connected)["conflict"]
    assert (conflict["why"], conflict["found"], conflict["replaces"]) == ("unchecked", None, [])
    assert "couldn't check" in conflict["detail"] and conflict["choices"] == [{"as_new": True}, {}]
    # The second choice asks the site again.
    assert go(api, brief, connected, **conflict["choices"][1])["post"]["status"] == "draft"


def test_trying_again_can_still_go_live(api, wp, connected, brief):
    allow()
    wp.fails("GET", "wp/v2/pages", web_page(403), times=2)
    conflict = go(api, brief, connected, settings={"status": "publish"}, live=True)["conflict"]
    assert conflict["choices"] == [{"as_new": True}, {"live": True}]
    assert go(api, brief, connected, **conflict["choices"][1])["post"]["status"] == "publish"


def test_a_page_that_could_not_be_read_is_named(api, wp, connected, brief):
    link = "https://wp.example.test/guards/"
    page = wp.add_post("Guards", "best-gutter-guards", status="publish", link=link)
    wp.fails("GET", rf"wp/v2/posts/{page['id']}", web_page(403))
    conflict = go(api, brief, connected)["conflict"]
    assert (conflict["why"], conflict["link"]) == ("unchecked", link) and "“Guards”" in conflict["detail"]


@pytest.mark.parametrize("status", ["publish", "private"])
def test_a_script_is_asked_before_it_moves_a_live_page(api, wp, connected, brief, status):
    """However sure it was: it says `live` for the words, and may not know of the slug."""
    allow()
    go(api, brief, connected, settings={"status": status}, live=True)
    page = wp.posts[0]
    page["link"] = f"https://wp.example.test/{page['slug']}/"
    write(brief, paragraph("Newer."), revision=5)
    # Nothing to ask while the slug is as it was.
    assert go(api, brief, connected, live=True)["conflict"] is None
    was = page["slug"]
    page["link"] = f"https://wp.example.test/{was}/"
    Draft.objects.update(slug="newest", revision=6)
    conflict = go(api, brief, connected, live=True)["conflict"]
    assert (conflict["why"], page["slug"]) == ("live", was)
    assert conflict["moves"] == {"was": page["link"], "now": "https://wp.example.test/newest/"}
    assert conflict["detail"].startswith("Updating the post would change its address.")
    assert go(api, brief, connected, **conflict["choices"][0])["conflict"] is None
    assert page["slug"] == "newest"
    # Once is enough.
    assert go(api, brief, connected, live=True)["conflict"] is None


def test_what_was_found_is_not_told_to_a_token_that_only_reads(owner, wp, workspace, connected, brief, api):
    wp.add_post("Not for everyone", "best-gutter-guards")
    found = go(api, brief, connected)
    assert found["conflict"]["found"]["title"] == "Not for everyone"
    person(workspace, "viewer")
    viewer = User.objects.get(email="viewer@example.com")
    reads = Api(ApiToken.issue(workspace, "reads", viewer)[1])
    for path in (f"/publications/{found['id']}", f"/briefs/{brief.id}/publications"):
        answer = reads("get", path)
        assert answer.status_code == 403 and "Not for everyone" not in answer.content.decode()


def test_a_new_draft_can_be_asked_for_from_the_start(api, wp, connected, brief):
    allow()
    wp.add_post("Guards", "best-gutter-guards")
    found = go(api, brief, connected, as_new=True, settings={"status": "publish"})
    assert found["conflict"] is None and len(wp.posts) == 2
    assert (found["post"]["status"], found["settings"]["status"]) == ("draft", "draft")


def test_the_choices_for_a_live_post_are_enough_to_change_it(api, wp, connected, brief):
    allow()
    go(api, brief, connected)
    wp.edit(wp.posts[0], status="publish", content="Theirs")
    choice = go(api, brief, connected)["conflict"]["choices"][0]
    assert choice["live"] is True
    write(brief, paragraph("Ours."))
    found = go(api, brief, connected, **choice)
    assert found["conflict"] is None and found["post"]["status"] == "publish"
    assert "Ours." in wp.posts[0]["content"]["raw"]


# --- going live ----------------------------------------------------------------------------------


@pytest.mark.parametrize("status", LIVE)
def test_a_token_cannot_go_live_where_the_connection_does_not_allow_it(
    api, owner, wp, connected, brief, status
):
    refused = file(api, brief, connected, status=status, date=WHEN)
    assert refused.status_code == 403 and "API tokens" in refused.json()["detail"]
    assert not Publication.objects.exists()
    # Nor when a person has chosen it.
    keep(owner, brief, connected, status=status, date=WHEN)
    refused = api("post", f"{at(brief, connected)}/send", {"live": True})
    assert refused.status_code == 403
    assert not PublishAttempt.objects.exists() and not wp.posts


@pytest.mark.parametrize("status", LIVE)
def test_where_it_is_allowed_live_has_to_be_said(api, wp, connected, brief, status):
    allow()
    assert file(api, brief, connected, status=status, date=WHEN).status_code == 200
    refused = api("post", f"{at(brief, connected)}/send", {})
    assert refused.status_code == 409 and "`live`" in refused.json()["detail"]
    assert not PublishAttempt.objects.exists()
    found = go(api, brief, connected, live=True)
    assert found["post"]["status"] == wp.posts[0]["status"] == status
    assert found["post"]["date"] == (WHEN if status == "future" else None)


def test_a_live_post_is_not_changed_by_a_token_that_may_not(api, owner, wp, connected, brief):
    go(api, brief, connected)
    wp.edit(wp.posts[0], status="publish")
    before = wp.posts[0]["content"]["raw"]
    write(brief, paragraph("Ours."))
    # It was a draft when last seen, so the worker finds out.
    found = go(api, brief, connected, live=True)
    assert found["attempts"][0]["status"] == "conflict"
    assert api("post", f"{at(brief, connected)}/send", {"live": True}).status_code == 403
    assert wp.posts[0]["content"]["raw"] == before


def test_a_member_s_token_goes_by_the_setting_for_members_too(owner, wp, workspace, connected, brief):
    person(workspace, "member")
    mel = User.objects.get(email="member@example.com")
    api = Api(ApiToken.issue(workspace, "mel's", mel)[1])
    allow()
    PublishConnection.objects.update(who_publishes_live="admins")
    assert api("get", "/connections").json()[0]["can_publish_live"] is False
    refused = file(api, brief, connected, status="publish")
    assert refused.status_code == 403 and "owners and admins" in refused.json()["detail"]


def test_what_changes_while_it_waits_stops_it(api, wp, connected, brief):
    allow()
    file(api, brief, connected, status="publish")
    api("post", f"{at(brief, connected)}/send", {"live": True})
    PublishConnection.objects.update(tokens_publish_live=False)
    work()
    assert "API tokens" in PublishAttempt.objects.get().error and not wp.posts
    allow()
    api("post", f"{at(brief, connected)}/send", {"live": True})
    ApiToken.objects.update(revoked=datetime.now(UTC))
    work()
    assert "revoked" in PublishAttempt.objects.first().error and not wp.posts


def test_words_saved_after_it_was_asked_for_do_not_go_live(api, wp, connected, brief):
    allow()
    file(api, brief, connected, status="publish")
    api("post", f"{at(brief, connected)}/send", {"live": True})
    write(brief, paragraph("Someone else's."), revision=9)
    work()
    assert "nothing went live" in PublishAttempt.objects.get().error and not wp.posts


def test_a_post_found_to_be_scheduled_is_not_changed_without_live(api, wp, connected, brief):
    allow()
    go(api, brief, connected)
    # As after an update whose answer was lost: nobody here knows it is scheduled.
    wp.posts[0]["status"] = "future"
    before = wp.posts[0]["content"]["raw"]
    write(brief, paragraph("Ours."))
    found = go(api, brief, connected)
    assert "`live`" in found["attempts"][0]["error"] and wp.posts[0]["content"]["raw"] == before
    found = go(api, brief, connected, live=True)
    assert found["attempts"][0]["status"] == "sent" and "Ours." in wp.posts[0]["content"]["raw"]


def test_a_refused_send_leaves_how_it_is_filed_alone(api, wp, connected, brief):
    allow()
    file(api, brief, connected, status="pending")
    settings = {"status": "publish"}
    refused = api("post", f"{at(brief, connected)}/send", {"settings": settings})
    assert refused.status_code == 409 and Publication.objects.get().settings["status"] == "pending"
    found = go(api, brief, connected, settings=settings, live=True)
    assert found["settings"]["status"] == found["post"]["status"] == "publish"
    PublishConnection.objects.update(tokens_publish_live=False)
    refused = api("post", f"{at(brief, connected)}/send", {"settings": settings})
    assert refused.status_code == 403


def test_a_draft_changed_since_the_revision_that_was_read_is_not_sent(api, wp, connected, brief):
    write(brief, paragraph("Someone else's."), revision=9)
    refused = api("post", f"{at(brief, connected)}/send", {"revision": 8})
    assert refused.status_code == 409 and "Read it again" in refused.json()["detail"]
    assert go(api, brief, connected, revision=9)["post"]


def test_a_conflict_offers_only_what_a_token_may_do(api, wp, connected, brief):
    allow()
    go(api, brief, connected)
    wp.edit(wp.posts[0], status="publish", content="Theirs")
    PublishConnection.objects.update(tokens_publish_live=False)
    assert go(api, brief, connected)["conflict"]["choices"] == [{"as_new": True}]


def test_no_answer_names_the_wordpress_login(api, wp, connected, brief):
    allow()
    PublishConnection.objects.update(capabilities=["edit_posts"])
    assert api("get", "/connections").json()[0]["can_publish_live"] is False
    refused = file(api, brief, connected, status="publish")
    assert refused.status_code == 403 and "WordPress user can't publish" in refused.json()["detail"]
    assert connected.login not in refused.json()["detail"].replace("Editor", "")


# --- who -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["viewer", "guest"])
def test_a_token_whose_maker_may_not_send_does_none_of_it(owner, wp, workspace, connected, brief, role):
    person(workspace, role)
    maker = User.objects.get(email=f"{role}@example.com")
    api = Api(ApiToken.issue(workspace, "theirs", maker)[1])
    made = Api(ApiToken.issue(workspace, "own", User.objects.get(email="sam@example.com"))[1])
    file(made, brief, connected, status="draft")
    publication = Publication.objects.get()
    asked = [
        api("get", "/connections"),
        api("get", f"/briefs/{brief.id}/publications"),
        api("get", f"/publications/{publication.id}"),
        file(api, brief, connected, status="pending"),
        api("post", f"{at(brief, connected)}/send", {}),
    ]
    assert all(one.status_code in (403, 404) for one in asked), [one.status_code for one in asked]
    assert not PublishAttempt.objects.exists() and Publication.objects.get().settings["status"] == "draft"


def test_another_workspace_s_are_not_found(owner, wp, api, connected, brief):
    go(api, brief, connected)
    publication = Publication.objects.get()
    other, user = make_workspace("other@example.com")
    theirs = Api(ApiToken.issue(other, "theirs", user)[1])
    own = Brief.objects.create(workspace=other, keyword="theirs", country="AU", status="ready", data={})
    Draft.objects.create(workspace=other, brief=own, revision=1)
    assert theirs("get", "/connections").json() == []
    asked = [
        theirs("get", f"/publications/{publication.id}"),
        theirs("get", f"/briefs/{brief.id}/publications"),
        file(theirs, brief, connected, status="draft"),
        file(theirs, own, connected, status="draft"),
        theirs("post", f"{at(own, connected)}/send", {}),
        theirs("post", f"{at(brief, connected)}/send", {}),
    ]
    assert [one.status_code for one in asked] == [404] * 6
    assert Publication.objects.count() == PublishAttempt.objects.count() == 1


# --- webhooks --------------------------------------------------------------------------------------


@pytest.fixture
def heard(monkeypatch, settings, owner, workspace) -> list[dict]:
    """What a receiver of both events is sent, once it is delivered."""
    settings.WEBHOOKS_ALLOW_PRIVATE = True
    Webhook.objects.create(
        workspace=workspace,
        url="https://receiver.example/",
        events=["publication.sent", "publication.failed"],
        secret=Webhook.new_secret(),
        created_by=User.objects.get(),
    )
    calls = []

    def fake(url, body, headers, still_active=None):
        assert headers["OpenOptimize-Signature"].startswith("t=")
        calls.append(json.loads(body))
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake)
    return calls


def deliver() -> None:
    while jobs.run_next((webhooks.JOB_KIND,)):
        pass


def test_a_send_is_told_once(api, wp, connected, brief, heard):
    found = go(api, brief, connected)
    deliver()
    (body,) = heard
    assert body["event"] == "publication.sent" and body["brief"]["id"] == str(brief.id)
    assert body["publication"] == {
        "id": found["id"],
        "attempt_id": found["attempts"][0]["id"],
        "brief_id": str(brief.id),
        "connection_id": str(connected.id),
        "status": "draft",
        "link": found["post"]["link"],
        "left_out": {},
        "error": "",
    }
    assert PASSWORD not in json.dumps(body)


def test_a_failure_and_a_conflict_are_told(owner, api, wp, connected, brief, heard):
    kinds = connected.post_types
    PublishConnection.objects.update(post_types=[])
    go(api, brief, connected)
    PublishConnection.objects.update(post_types=kinds)
    # The same for one sent on screen.
    sent(owner, brief, connected)
    wp.edit(wp.posts[0], content="Theirs")
    go(api, brief, connected)
    deliver()
    assert [one["event"] for one in heard] == ["publication.failed", "publication.sent", "publication.failed"]
    failed, _, conflict = (one["publication"] for one in heard)
    assert "post type" in failed["error"] and failed["link"] == failed["status"] == ""
    assert "changed in WordPress" in conflict["error"] and conflict["status"] == "draft"


def test_a_try_that_will_be_made_again_is_not_told(api, wp, connected, brief, heard):
    wp.fails("GET", "wp/v2/users/me", web_page(503), times=1)
    api("post", f"{at(brief, connected)}/send", {})
    work(due=False)
    assert not WebhookDelivery.objects.exists() and PublishAttempt.objects.get().finished is None


def test_a_send_that_broke_after_the_post_was_made_is_told_as_sent(
    api, wp, connected, brief, heard, monkeypatch
):
    monkeypatch.setattr("publishing.send._finish", lambda *args: 1 / 0)
    go(api, brief, connected)
    deliver()
    assert [one["event"] for one in heard] == ["publication.sent"] and len(wp.posts) == 1


def test_a_deleted_post_has_no_status_or_link_in_a_webhook(api, wp, connected, brief, heard):
    go(api, brief, connected)
    wp.posts.clear()
    go(api, brief, connected)
    deliver()
    told = heard[-1]["publication"]
    assert "no longer in WordPress" in told["error"] and told["status"] == told["link"] == ""


def test_a_send_that_cannot_be_told_still_ends(api, wp, connected, brief, monkeypatch):
    """Rule 5 of 0038: after a day it is failed without telling anyone, so it can be sent again."""

    def broken(*args, **kwargs):
        raise RuntimeError("no deliveries")

    monkeypatch.setattr("publishing.signals.send_settled.send", broken)
    api("post", f"{at(brief, connected)}/send", {})
    job = Job.objects.get(kind="publish")
    long_ago = timezone.now() - jobs.GIVE_UP_AFTER - timedelta(hours=1)
    Job.objects.filter(id=job.id).update(
        status=Job.Status.RUNNING, attempts=jobs.MAX_ATTEMPTS, locked=long_ago
    )
    jobs.requeue_stale(("publish",))
    assert Publication.objects.get().sending
    Job.objects.filter(id=job.id).update(result={"unsettled_since": long_ago.isoformat()})
    jobs.requeue_stale(("publish",))
    assert not Publication.objects.get().sending and PublishAttempt.objects.get().error
