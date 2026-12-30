# ruff: noqa: F811
"""A draft for a page that is on the site already: finding it, updating it instead of making a second
post, and linking to one by hand. See docs/decisions/0127."""

import pytest
from django.utils import timezone

from briefs.models import Brief, Draft, Job
from publishing import existing
from publishing.models import Publication, PublishAttempt, PublishConnection

from .fake_wordpress import SITE, refused, web_page
from .helpers import send
from .test_publishing_section import keep, section
from .test_publishing_send import (  # noqa: F401 - fixtures, used by name
    LOST,
    brief,
    connected,
    paragraph,
    person,
    picture,
    press,
    sent,
    work,
    workspace,
    wp,
    write,
)

pytestmark = pytest.mark.django_db(transaction=True)

GUIDE = f"{SITE}/guides/gutter-guards/"


def live(wp, title="Gutter guards, the guide", slug="gutter-guards", link=GUIDE, **more) -> dict:
    return wp.add_post(title, slug, status="publish", link=link, **more)


def came_from(address: str) -> None:
    Brief.objects.update(imported_from=address)


def before(client, brief, connected, slug=""):
    """What the Send window is told when it opens."""
    path = f"/api/publishing/briefs/{brief.id}/connections/{connected.id}/address"
    return client.get(path, {"slug": slug})


def link(client, brief, connected, post):
    path = f"/api/publishing/briefs/{brief.id}/connections/{connected.id}/link"
    return send(client, "put", path, {"type": post["type"], "id": post["id"]})


def unlink(client, brief, connected):
    return send(client, "delete", f"/api/publishing/briefs/{brief.id}/connections/{connected.id}/link")


def go(client, brief, connected, **answers) -> tuple[Publication, PublishAttempt]:
    answer = press(client, brief, connected, **answers)
    assert answer.status_code == 202, answer.content
    work()
    return Publication.objects.get(brief=brief), PublishAttempt.objects.order_by("-created").first()


# --- before sending ---------------------------------------------------------------------------------


def test_the_page_a_draft_came_from_is_found_and_updated(owner, wp, connected, brief):
    page = live(wp, type="page", content={"raw": "Old words."})
    came_from("http://www.wp.example.test/guides/gutter-guards?utm_source=x")
    found = before(owner, brief, connected).json()["found"]
    assert (found["id"], found["type"], found["title"]) == (page["id"], "page", "Gutter guards, the guide")
    assert (found["by"], found["status"], found["link"], found["can_update"]) == (
        "source",
        "publish",
        GUIDE,
        True,
    )
    # Looking writes nothing, here or there.
    assert not Publication.objects.exists() and not wp.calls("POST", ".")

    linked = link(owner, brief, connected, page).json()
    assert linked["settings"]["post_type"] == "page"
    assert (linked["post"]["linked"], linked["post"]["can_unlink"], linked["sent_at"]) == (True, True, None)
    assert not wp.calls("POST", ".")

    publication, attempt = go(owner, brief, connected, overwrite=found["version"], live=True)
    assert (attempt.action, attempt.asked, attempt.error) == ("update", "", "")
    assert len(wp.posts) == 1 and "They keep leaves out." in page["content"]["raw"]
    # The draft has no slug of its own, so the page's address is left alone, and so is its status.
    assert "slug" not in page["body"] and page["slug"] == "gutter-guards"
    assert (page["status"], publication.post_status) == ("publish", "publish")
    assert not {"categories", "featured_media", "author", "date_gmt"} & set(page["body"])
    # From then on it is an ordinary update, with nothing to ask.
    write(brief, paragraph("Newer words."), revision=4)
    publication, attempt = go(owner, brief, connected, live=True)
    assert (attempt.asked, attempt.error) == ("", "") and "Newer words." in page["content"]["raw"]
    assert page["slug"] == "gutter-guards" and publication.linked


def test_the_page_a_brief_is_for_counts_before_where_it_was_brought_in_from(
    owner, wp, workspace, connected, brief
):
    from sites.models import Page

    live(wp)
    other = live(wp, "Leaf guards", "leaf-guards", f"{SITE}/leaf-guards/")
    came_from(GUIDE)
    page = Page.objects.create(
        workspace=workspace,
        address=f"{SITE}/leaf-guards/",
        first_seen=timezone.now(),
        last_seen=timezone.now(),
    )
    Brief.objects.update(page=page)
    assert before(owner, brief, connected).json()["found"]["id"] == other["id"]


@pytest.mark.parametrize("address", [f"{SITE}/?p=41", f"{SITE}/?page_id=41", f"{SITE}/archives/41"])
def test_a_plain_address_is_known_by_its_number(owner, wp, connected, brief, address):
    page = live(wp, "Team", "team", f"{SITE}/archives/41", type="page")
    assert page["id"] == 41
    came_from(address)
    found = before(owner, brief, connected).json()["found"]
    assert (found["id"], found["by"]) == (41, "source")


@pytest.mark.parametrize("address", [f"{SITE}/", f"{SITE}/old/gutter-guards/", f"{SITE}/gone/"])
def test_a_source_with_no_post_at_its_address_is_said_to_be_missing(owner, wp, connected, brief, address):
    live(wp, slug="gutter-guards")
    came_from(address)
    told = before(owner, brief, connected).json()
    assert (told["found"], told["missing"]) == (None, address)
    # Nothing to ask about, so it is sent as a new post.
    _, attempt = go(owner, brief, connected)
    assert (attempt.asked, attempt.action, len(wp.posts)) == ("", "create", 2)


def test_a_page_on_another_site_is_not_looked_for(owner, wp, connected, brief):
    live(wp)
    came_from("https://elsewhere.example/guides/gutter-guards/")
    assert before(owner, brief, connected).json() | {"address": ""} == {
        "address": "",
        "found": None,
        "missing": "",
    }


def test_a_site_in_a_folder_is_not_the_whole_host(connected):
    connected.address = f"{SITE}/blog/"
    assert existing.on_site(f"{SITE}/blog/one/", connected) and existing.on_site(f"{SITE}/blog", connected)
    assert not existing.on_site(f"{SITE}/blogger/", connected)
    assert not existing.on_site(f"{SITE}/", connected)


@pytest.mark.parametrize("kind", ["post", "page"])
def test_a_post_or_page_with_the_same_slug_is_found(owner, wp, connected, brief, kind):
    there = wp.add_post("Another", "best-gutter-guards", type=kind)
    told = before(owner, brief, connected).json()
    assert (told["found"]["id"], told["found"]["by"], told["found"]["status"]) == (
        there["id"],
        "slug",
        "draft",
    )
    # The draft's own slug is what counts, once it has one.
    assert before(owner, brief, connected, "other").json()["found"] is None


def test_the_source_comes_before_a_slug(owner, wp, connected, brief):
    wp.add_post("Another", "best-gutter-guards")
    page = live(wp)
    came_from(GUIDE)
    found = before(owner, brief, connected).json()["found"]
    assert (found["id"], found["by"]) == (page["id"], "source")


def test_a_binned_post_does_not_count(owner, wp, connected, brief):
    wp.add_post("Another", "best-gutter-guards", status="trash")
    assert before(owner, brief, connected).json()["found"] is None


def test_a_post_its_user_cannot_edit_is_found_and_not_offered(owner, wp, connected, brief):
    PublishConnection.objects.update(capabilities=["edit_posts"])
    wp.edits_others = False
    theirs = live(wp, "Guards &amp; gutters", "best-gutter-guards", author=9)
    found = before(owner, brief, connected).json()["found"]
    assert (found["id"], found["title"], found["can_update"]) == (theirs["id"], "Guards & gutters", False)
    assert link(owner, brief, connected, theirs).status_code == 409

    publication, attempt = go(owner, brief, connected)
    assert (attempt.asked, publication.sent, publication.asks["found"]["can_update"]) == (
        "exists",
        False,
        False,
    )
    refused_ = press(owner, brief, connected, overwrite=publication.asks["version"], live=True)
    assert refused_.status_code == 409 and "can't edit that post" in refused_.json()["detail"]
    assert not Publication.objects.get().sent


def test_another_brief_that_sent_to_it_is_named(owner, wp, workspace, connected, brief):
    sent(owner, brief, connected)
    second = Brief.objects.create(
        workspace=workspace, keyword="best gutter guards", country="AU", status="ready", data={"keyword": "x"}
    )
    write(brief, paragraph("Text."))
    Draft.objects.create(
        workspace=workspace, brief=second, doc=Draft.objects.get(brief=brief).doc, revision=1
    )
    found = before(owner, second, connected).json()["found"]
    assert found["other"] == "Best Gutter Guards"
    # Both may be linked to it: each asks if the other changed it.
    link(owner, second, connected, wp.posts[0])
    publication, attempt = go(owner, second, connected, overwrite=found["version"])
    assert (attempt.error, attempt.asked, len(wp.posts)) == ("", "", 1)
    assert Publication.objects.get(brief=brief).post_id == publication.post_id
    write(brief, paragraph("More."), revision=4)
    _, attempt = go(owner, brief, connected)
    assert attempt.asked == "changed"


def test_a_look_that_fails_is_said_and_not_taken_for_none(owner, wp, connected, brief):
    live(wp, slug="best-gutter-guards")
    wp.fails("GET", "wp/v2/pages", web_page(503))
    assert before(owner, brief, connected).status_code == 502
    # In the worker it is tried again, and nothing is made meanwhile.
    wp.fails("GET", "wp/v2/pages", web_page(503), times=3)
    publication, attempt = go(owner, brief, connected)
    assert "tried 3 times" in attempt.error and len(wp.posts) == 1 and not publication.sent


def test_a_type_its_user_may_not_list_is_passed_over(owner, wp, connected, brief):
    wp.fails("GET", "wp/v2/pages", refused(403, "rest_forbidden_context", "Sorry."), times=2)
    there = wp.add_post("Another", "best-gutter-guards")
    assert before(owner, brief, connected).json()["found"]["id"] == there["id"]


# --- in the worker ----------------------------------------------------------------------------------


def test_a_send_nobody_was_asked_about_stops(owner, wp, connected, brief):
    page = live(wp, slug="best-gutter-guards", content={"raw": "Old words."})
    picture(brief, "a.png")
    publication, attempt = go(owner, brief, connected)
    assert (attempt.asked, attempt.error, publication.sent) == ("exists", "", False)
    assert not wp.calls("POST", ".") and len(wp.posts) == 1
    asks = section(owner, brief)["publications"][0]["asks"]
    assert (asks["why"], asks["found"]["id"], asks["found"]["by"]) == ("exists", page["id"], "slug")

    # Its real status decides what is needed, not the one chosen for a new post.
    assert press(owner, brief, connected, overwrite=asks["version"], shown=None).status_code == 409
    assert not Publication.objects.get().sent
    publication, attempt = go(owner, brief, connected, overwrite=asks["version"], live=True)
    assert (attempt.action, attempt.asked, attempt.error) == ("update", "", "")
    assert len(wp.posts) == 1 and "They keep leaves out." in page["content"]["raw"]
    assert publication.linked and publication.asks == {}


def test_a_live_post_is_not_changed_by_someone_who_may_not(owner, wp, workspace, connected, brief):
    live(wp, slug="best-gutter-guards")
    PublishConnection.objects.update(who_publishes_live="admins")
    member = person(workspace, "member")
    publication, _ = go(member, brief, connected)
    answer = press(member, brief, connected, overwrite=publication.asks["version"], live=True)
    assert answer.status_code == 403 and not Publication.objects.get().sent


def test_a_post_that_appears_after_the_window_opened(owner, wp, connected, brief):
    assert before(owner, brief, connected).json()["found"] is None
    guard = picture(brief, "a.png")
    write(brief, {"type": "image", "attrs": {"src": f"/api/uploads/{guard.id}"}})

    def made_meanwhile():
        wp.add_post("Another", "best-gutter-guards")
        return web_page(503)

    # While the images are on their way, so after the first look.
    wp.fails("POST", "wp/v2/media", made_meanwhile)
    publication, attempt = go(owner, brief, connected)
    assert (attempt.asked, len(wp.posts), publication.sent) == ("exists", 1, False)


def test_a_version_that_moved_on_is_asked_about_again(owner, wp, connected, brief):
    page = live(wp, slug="best-gutter-guards")
    publication, _ = go(owner, brief, connected)
    wp.edit(page, content="Someone else's words.")
    _, attempt = go(owner, brief, connected, overwrite=publication.asks["version"], live=True)
    assert attempt.asked == "unsure" and page["content"]["raw"] == "Someone else's words."
    # One nobody was shown links nothing.
    unlink(owner, brief, connected)
    publication, attempt = go(owner, brief, connected, overwrite="made-up", live=True)
    assert (attempt.asked, publication.sent) == ("exists", False)


@pytest.mark.parametrize("asked_first", [True, False])
def test_a_new_draft_beside_it(owner, wp, connected, brief, asked_first):
    page = live(wp, slug="best-gutter-guards")
    keep(owner, brief, connected, status="publish")
    if asked_first:
        _, attempt = go(owner, brief, connected, live=True)
        assert attempt.asked == "exists"
    publication, attempt = go(owner, brief, connected, as_new=True)
    assert (attempt.action, attempt.asked, attempt.error) == ("create", "", "")
    new = wp.posts[1]
    assert (new["status"], new["slug"], page["slug"]) == (
        "draft",
        "best-gutter-guards-2",
        "best-gutter-guards",
    )
    # The next update must not put it live by itself.
    assert (publication.linked, publication.settings["status"]) == (False, "draft")


def test_a_slug_of_the_drafts_own_moves_the_page_only_when_it_differs(owner, wp, connected, brief):
    page = live(wp)
    link(owner, brief, connected, page)
    Draft.objects.update(slug="gutter-guards")
    asked, _ = go(owner, brief, connected)
    assert asked.asks["why"] == "unsure"
    go(owner, brief, connected, overwrite=asked.asks["version"], live=True)
    assert "slug" not in page["body"]
    Draft.objects.update(slug="leaf-guards", revision=4)
    go(owner, brief, connected, live=True)
    assert page["slug"] == "leaf-guards"
    # Emptied again, it keeps the address it has: the keyword's would move it.
    Draft.objects.update(slug="", revision=5)
    go(owner, brief, connected, live=True)
    assert page["slug"] == "leaf-guards"


def test_the_address_shown_for_a_linked_page_is_its_own(owner, wp, connected, brief):
    wp.address = f"{SITE}/%postname%/"
    link(owner, brief, connected, live(wp))
    told = before(owner, brief, connected).json()
    assert told == {"address": f"{SITE}/gutter-guards/", "found": None, "missing": ""}
    assert before(owner, brief, connected, "new").json()["address"] == f"{SITE}/new/"


def test_a_lost_first_send_is_still_found_as_ours(owner, wp, connected, brief):
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    publication, attempt = go(owner, brief, connected)
    assert (attempt.asked, attempt.error, len(wp.posts)) == ("", "", 1)
    assert attempt.left_out.get("recovered") and not publication.linked


# --- by hand ----------------------------------------------------------------------------------------


def find(client, connected, search):
    return client.get(f"/api/publishing/connections/{connected.id}/posts", {"search": search})


def test_posts_are_found_by_title_or_address(owner, wp, connected):
    guide = live(wp)
    page = live(wp, "Guard dogs", "dogs", f"{SITE}/dogs/", type="page")
    wp.add_post("Roofs", "roofs")
    row = {
        "id": guide["id"],
        "type": "post",
        "title": guide["title"]["raw"],
        "link": GUIDE,
        "status": "publish",
    }
    assert [p["id"] for p in find(owner, connected, "guard").json()["posts"]] == [guide["id"], page["id"]]
    for address in (GUIDE, "wp.example.test/guides/gutter-guards"):
        assert find(owner, connected, address).json() == {"posts": [row]}
    assert find(owner, connected, f"{SITE}/nothing/").json() == {"posts": []}
    away = find(owner, connected, "https://elsewhere.example/dogs/")
    assert away.status_code == 409 and "isn't on this site" in away.json()["detail"]


def test_a_link_can_be_undone_until_something_is_sent(owner, wp, connected, brief):
    page, other = live(wp), wp.add_post("Another", "another")
    link(owner, brief, connected, page)
    # Another can be picked instead while nothing has gone there.
    assert link(owner, brief, connected, other).json()["post"]["slug"] == "another"
    undone = unlink(owner, brief, connected).json()
    assert undone["post"] is None and not Publication.objects.get().linked
    assert unlink(owner, brief, connected).status_code == 409

    link(owner, brief, connected, other)
    asked, _ = go(owner, brief, connected)
    go(owner, brief, connected, overwrite=asked.asks["version"])
    row = section(owner, brief)["publications"][0]
    assert (row["post"]["linked"], row["post"]["can_unlink"]) == (True, False)
    assert unlink(owner, brief, connected).status_code == 409
    assert link(owner, brief, connected, page).status_code == 409
    assert Publication.objects.get().post_id == other["id"]


def test_a_binned_or_missing_post_cannot_be_linked(owner, wp, connected, brief):
    assert link(owner, brief, connected, wp.add_post("Old", "old", status="trash")).status_code == 409
    assert link(owner, brief, connected, {"type": "post", "id": 999}).status_code == 409
    assert link(owner, brief, connected, {"type": "product", "id": 41}).status_code == 409
    assert not Publication.objects.filter(post_id__isnull=False).exists()


def test_a_new_post_in_place_of_a_linked_one_ends_the_link(owner, wp, connected, brief):
    page = live(wp)
    link(owner, brief, connected, page)
    asked, _ = go(owner, brief, connected)
    assert asked.linked
    publication, _ = go(owner, brief, connected, as_new=True)
    assert not publication.linked and publication.post_id != page["id"]


def test_only_people_who_can_send_can_look_or_link(owner, wp, workspace, connected, brief):
    page = live(wp)
    for role in ("viewer", "guest"):
        them = person(workspace, role)
        assert find(them, connected, "guard").status_code == 403
        assert link(them, brief, connected, page).status_code == 403
        assert unlink(them, brief, connected).status_code == 403
    assert not wp.requests


def test_another_workspaces_site_and_posts_stay_its_own(owner, wp, connected, brief):
    from accounts.models import Workspace

    page = live(wp)
    elsewhere = Workspace.objects.create(name="Other", organisation=connected.workspace.organisation)
    theirs = Brief.objects.create(workspace=elsewhere, keyword="secret", country="AU", status="ready")
    far = PublishConnection.objects.create(
        workspace=elsewhere,
        name="Far",
        rest_root=connected.rest_root,
        address=connected.address,
        login="x",
        password="abcdEFGH1234ijklMNOP5678",
    )
    Publication.objects.create(
        workspace=elsewhere, brief=theirs, connection=far, post_id=page["id"], sent_at=timezone.now()
    )
    came_from(GUIDE)
    assert before(owner, brief, connected).json()["found"]["other"] == ""
    assert find(owner, far, "guard").status_code == 404
    assert link(owner, brief, far, page).status_code == 404
    assert link(owner, theirs, connected, page).status_code == 404
    assert unlink(owner, theirs, connected).status_code == 404
    assert not Job.objects.exists()
