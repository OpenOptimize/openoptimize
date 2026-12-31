# ruff: noqa: F811
"""A brief's WordPress section: where its draft goes, how it is filed, the site's own lists, and
what was sent. See docs/decisions/0068."""

import json
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from briefs.models import Brief, Draft, Job, ShareLink
from publishing.models import Publication, PublishAttempt, PublishConnection
from sites.models import Site

from .fake_wordpress import SITE, refused, web_page
from .helpers import send
from .test_publishing_send import (  # noqa: F401 - fixtures, used by name
    PASSWORD,
    brief,
    connected,
    person,
    picture,
    press,
    sent,
    work,
    workspace,
    wp,
)

pytestmark = pytest.mark.django_db(transaction=True)


def section(client, brief):
    answer = client.get(f"/api/publishing/briefs/{brief.id}")
    assert answer.status_code == 200, answer.content
    return answer.json()


def keep(client, brief, connected, **changes):
    body = {"connection": str(connected.id), **changes}
    return send(client, "put", f"/api/publishing/briefs/{brief.id}/settings", body)


def terms(client, connected, kind="categories", search=""):
    return client.get(f"/api/publishing/connections/{connected.id}/terms", {"kind": kind, "search": search})


def another(connected, **more) -> PublishConnection:
    return PublishConnection.objects.create(
        workspace=connected.workspace,
        name="Staging",
        rest_root="https://staging.example.test/wp-json/",
        address="https://staging.example.test/",
        login="editor",
        post_types=connected.post_types,
        connected_by=connected.connected_by,
        password=PASSWORD,
        **more,
    )


# --- choosing -------------------------------------------------------------------------------------


def test_what_is_chosen_is_what_is_sent(owner, wp, connected, brief):
    gutters, leaves = {"id": 3, "name": "Gutters"}, {"id": 7, "name": "Leaves"}
    kept = keep(owner, brief, connected, status="pending", categories=[gutters], tags=[leaves])
    assert kept.status_code == 200
    assert kept.json()["settings"] == {
        "post_type": "post",
        "status": "pending",
        "date": None,
        "categories": [gutters],
        "tags": [leaves],
    }
    assert not wp.requests and not Job.objects.exists()  # nothing is sent by choosing
    keep(owner, brief, connected, tags=[])
    sent(owner, brief, connected)
    body = wp.posts[0]["body"]
    assert (body["status"], body["categories"], "tags" in body) == ("pending", [3], False)


def test_the_section_opens_where_it_was_last_left(owner, wp, workspace, connected, brief):
    staging = another(connected)
    # Nothing chosen: the brief's own site first, then by name.
    assert section(owner, brief)["chosen"] == str(connected.id)
    other = Site.objects.create(workspace=workspace, name="Staging", home="https://staging.example.test/")
    PublishConnection.objects.filter(id=staging.id).update(site=other)
    Brief.objects.update(site=other)
    assert section(owner, brief)["chosen"] == str(staging.id)
    keep(owner, brief, connected)
    assert section(owner, brief)["chosen"] == str(connected.id)
    keep(owner, brief, staging)
    assert section(owner, brief)["chosen"] == str(staging.id)
    # Each keeps its own settings, and a disconnected one is never where it opens.
    keep(owner, brief, connected, status="pending")
    found = {p["connection"]: p["settings"]["status"] for p in section(owner, brief)["publications"]}
    assert found == {str(connected.id): "pending", str(staging.id): "draft"}
    send(owner, "delete", f"/api/publishing/connections/{connected.id}")
    assert section(owner, brief)["chosen"] == str(staging.id)


def test_what_a_writer_is_told_of_a_site(owner, connected, brief):
    PublishConnection.objects.update(capabilities=["edit_posts"], seo_plugin="rank_math")
    (row,) = section(owner, brief)["connections"]
    assert (row["can_add_categories"], row["seo"]) == (False, "unconfirmed")
    assert "login" not in row and PASSWORD not in json.dumps(row)
    PublishConnection.objects.update(capabilities=["manage_categories"], seo_plugin="none")
    (row,) = section(owner, brief)["connections"]
    assert (row["can_add_categories"], row["seo"]) == (True, "no")


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"status": "trash"}, 409),
        ({"status": "future", "date": "tomorrow"}, 422),
        ({"status": "future", "date": "2027-02-30T09:00"}, 409),
        ({"post_type": "product"}, 409),
        ({"categories": [{"id": -1, "name": "x"}]}, 422),
        ({"tags": [{"id": n + 1, "name": "x"} for n in range(101)]}, 422),
    ],
)
def test_what_cant_be_kept(owner, connected, brief, changes, status):
    assert keep(owner, brief, connected, **changes).status_code == status
    assert not Publication.objects.exists()


def test_a_sent_post_keeps_its_type(owner, wp, connected, brief):
    sent(owner, brief, connected)
    assert keep(owner, brief, connected, post_type="page").status_code == 409
    assert keep(owner, brief, connected, status="pending").status_code == 200


def test_what_was_agreed_to_is_what_goes(owner, wp, connected, brief):
    """Someone changes the choices in another tab while the send waits its turn."""
    leaves = [{"id": 7, "name": "Leaves"}]
    keep(owner, brief, connected, tags=leaves)
    press(owner, brief, connected)
    assert keep(owner, brief, connected, tags=[]).status_code == 409
    Publication.objects.update(settings={"post_type": "page", "status": "pending"})
    work()
    assert (wp.posts[0]["type"], wp.posts[0]["status"], wp.posts[0]["body"]["tags"]) == ("post", "draft", [7])


def test_what_was_shown_has_to_be_what_is_there(owner, wp, connected, brief):
    gutters, first = {"id": 3, "name": "Gutters"}, {"id": 1, "name": "Uncategorised"}
    keep(owner, brief, connected, status="pending", categories=[gutters, first])
    shown = {"post_type": "post", "status": "draft", "categories": [], "tags": []}
    body = {"connection": str(connected.id), "shown": shown}
    path = f"/api/publishing/briefs/{brief.id}/send"
    stale = send(owner, "post", path, body)
    assert stale.status_code == 409 and "changed how this is filed" in stale.json()["detail"]
    assert not Job.objects.exists() and not Publication.objects.get().sending
    shown |= {"status": "pending", "categories": [first, {**gutters, "name": "Renamed"}]}
    assert send(owner, "post", path, body).status_code == 202


def test_a_slow_site_cant_take_every_thread(owner, wp, connected):
    from publishing import choices

    with choices._in_turn(), choices._in_turn():
        assert terms(owner, connected).status_code == 429
        assert add(owner, connected, "tags", "New").status_code == 429
    assert terms(owner, connected).status_code == 200 and len(wp.requests) == 1


def test_a_null_in_a_name_is_refused(owner, connected, brief):
    assert keep(owner, brief, connected, tags=[{"id": 7, "name": "a\x00b"}]).status_code == 422


def test_a_disconnected_site_cant_be_chosen(owner, connected, brief):
    send(owner, "delete", f"/api/publishing/connections/{connected.id}")
    assert keep(owner, brief, connected).status_code == 404


def test_the_slug_wordpress_made_is_told_beside_the_one_asked_for(owner, wp, connected, brief):
    wp.add_post("Another", "best-gutter-guards")
    press(owner, brief, connected, as_new=True)
    work()
    post = section(owner, brief)["publications"][0]["post"]
    assert (post["asked_slug"], post["slug"]) == ("best-gutter-guards", "best-gutter-guards-2")
    assert Draft.objects.get().slug == ""  # the person decides


# --- the site's lists -------------------------------------------------------------------------------


def test_the_sites_own_categories_and_tags(owner, wp, connected):
    wp.terms["categories"][5] = "Roofs & walls"
    assert [t["name"] for t in terms(owner, connected).json()["terms"]] == [
        "Gutters",
        "Roofs & walls",
        "Uncategorised",
    ]
    assert terms(owner, connected, "tags", "lea").json() == {"terms": [{"id": 7, "name": "Leaves"}]}
    assert terms(owner, connected, "users").status_code == 422


def add(client, connected, kind, name):
    path = f"/api/publishing/connections/{connected.id}/terms"
    return send(client, "post", path, {"kind": kind, "name": name})


def test_a_new_tag_is_made_in_wordpress_once(owner, wp, connected):
    made = add(owner, connected, "tags", " Rain & hail ")
    assert made.status_code == 201 and made.json()["name"] == "Rain & hail"
    assert wp.terms["tags"][made.json()["id"]] == "Rain & hail"
    assert add(owner, connected, "tags", "rain & hail").json() == made.json()
    assert add(owner, connected, "tags", "  ").status_code == 400


def test_a_new_category_needs_the_permission(owner, wp, connected):
    refused_it = add(owner, connected, "categories", "New")
    assert refused_it.status_code == 409 and "manage_categories" in refused_it.json()["detail"]
    assert not wp.requests
    PublishConnection.objects.update(capabilities=["manage_categories"])
    assert add(owner, connected, "categories", "New").status_code == 201


def test_a_list_that_cant_be_read_says_why(owner, wp, connected):
    wp.fails("GET", "wp/v2/categories", web_page(503))
    assert terms(owner, connected).status_code == 502
    wp.fails("GET", "wp/v2/categories", refused(401, "rest_not_logged_in", "No"))
    assert "Reconnect it" in terms(owner, connected).json()["detail"]
    assert PublishConnection.objects.get().refused
    calls = len(wp.requests)
    assert terms(owner, connected).status_code == 409 and len(wp.requests) == calls


# --- the history ------------------------------------------------------------------------------------


def history(client, brief):
    return client.get(f"/api/publishing/briefs/{brief.id}/history").json()["attempts"]


def test_every_send_is_listed_newest_first_with_what_it_sent(owner, wp, connected, brief):
    keep(owner, brief, connected, categories=[{"id": 3, "name": "Gutters"}])
    wp.fails("GET", "wp/v2/users/me", web_page(403))
    sent(owner, brief, connected)
    PublishAttempt.objects.update(created=timezone.now() - timedelta(hours=1))
    sent(owner, brief, connected)
    new, old = history(owner, brief)
    assert (new["status"], new["link"], new["error"]) == ("draft", wp.posts[0]["link"], "")
    assert new["site"] == "Live" and new["by"] and new["action"] == "create" and not new["sending"]
    assert "blocked" in old["error"] and old["link"] == ""

    where = f"/api/publishing/briefs/{brief.id}/history"
    held = owner.get(f"{where}/{new['id']}").json()
    assert (held["title"], held["slug"], held["categories"]) == (
        "Gutters & guards",
        "best-gutter-guards",
        ["Gutters"],
    )
    assert held["content"] == wp.posts[0]["body"]["content"] and held["images"] == 0
    assert owner.get(f"{where}/{old['id']}").status_code == 409


# --- who sees what ----------------------------------------------------------------------------------


def test_a_viewer_sees_the_site_status_and_link_only(owner, wp, workspace, connected, brief):
    keep(owner, brief, connected, categories=[{"id": 3, "name": "Gutters"}])
    viewer = person(workspace, "viewer")
    empty = {"can_send": False, "chosen": None, "connections": [], "publications": []}
    assert section(viewer, brief) == {**empty, "seen": []}
    sent(owner, brief, connected)
    link = wp.posts[0]["link"]
    assert section(viewer, brief) == {**empty, "seen": [{"site": "Live", "status": "draft", "link": link}]}

    (row,) = history(viewer, brief)
    assert {k: v for k, v in row.items() if v} == {"status": "draft", "link": link}
    attempt = PublishAttempt.objects.get()
    assert viewer.get(f"/api/publishing/briefs/{brief.id}/history/{attempt.id}").status_code == 403


@pytest.mark.parametrize("role", ["viewer", "guest"])
def test_who_cant_change_anything(owner, wp, workspace, connected, brief, role):
    them = person(workspace, role)
    calls = [
        keep(them, brief, connected, status="pending"),
        press(them, brief, connected),
        terms(them, connected),
        add(them, connected, "tags", "x"),
    ]
    if role == "guest":
        where = f"/api/publishing/briefs/{brief.id}"
        calls += [them.get(where), them.get(f"{where}/history")]
    assert {answer.status_code for answer in calls} == {403}
    assert not wp.requests and not Publication.objects.exists() and not Job.objects.exists()


def test_a_member_can_do_all_of_it(owner, wp, workspace, connected, brief):
    member = person(workspace, "member")
    assert section(member, brief)["can_send"] is True
    assert keep(member, brief, connected, status="pending").status_code == 200
    assert terms(member, connected).status_code == 200
    assert add(member, connected, "tags", "New").status_code == 201
    assert press(member, brief, connected).status_code == 202
    work()
    assert history(member, brief)[0]["by"] == "Member"


@pytest.mark.parametrize("can_edit", [True, False])
def test_a_share_link_tells_nothing_of_it(owner, wp, workspace, connected, brief, can_edit):
    sent(owner, brief, connected)
    link = ShareLink.objects.create(workspace=workspace, brief=brief, can_edit=can_edit)
    shown = Client().get(f"/api/shared/{link.token}")
    assert shown.status_code == 200
    text = shown.content.decode()
    assert SITE not in text and "wordpress" not in text.lower() and "publication" not in text.lower()
