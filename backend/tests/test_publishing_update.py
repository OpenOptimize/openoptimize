"""Sending a draft again: the same post, and never over an edit made in WordPress unless someone
chooses to. See docs/decisions/0068."""
# ruff: noqa: F811

import httpx
import pytest

import publishing.send
from briefs.models import Draft, Job
from publicapi.shapes import publication_out
from publishing.models import Publication, PublishAttempt, PublishConnection
from publishing.posts import TryAgain

from .fake_wordpress import elsewhere, refused, web_page
from .helpers import send
from .test_publishing_section import keep, section
from .test_publishing_send import (  # noqa: F401 - fixtures, used by name
    LOST,
    brief,
    connected,
    image,
    lose_one,
    paragraph,
    picture,
    press,
    sent,
    work,
    workspace,
    wp,
    write,
)

pytestmark = pytest.mark.django_db(transaction=True)

WRITES = r"wp/v2/posts/\d+"


@pytest.fixture
def post(owner, wp, connected, brief) -> dict:
    """The post an earlier send made, with the draft changed since."""
    sent(owner, brief, connected)
    write(brief, paragraph("New words."), revision=4)
    return wp.posts[0]


def again(client, brief, connected, **answers) -> tuple[Publication, PublishAttempt]:
    answer = press(client, brief, connected, **answers)
    assert answer.status_code == 202, answer.content
    work()
    return Publication.objects.get(), PublishAttempt.objects.first()


def asks(client, brief) -> dict | None:
    return section(client, brief)["publications"][0]["asks"]


# --- the same post --------------------------------------------------------------------------------


def test_a_second_send_updates_the_same_post(owner, wp, connected, brief, post):
    publication, attempt = again(owner, brief, connected)
    assert len(wp.posts) == 1 and "New words." in post["content"]["raw"]
    assert (attempt.action, attempt.error, attempt.asked) == ("update", "", "")
    assert publication.post_id == post["id"] and publication.sent_revision == 4 and not publication.sending
    # And again, with nothing changed on either side.
    again(owner, brief, connected)
    assert len(wp.posts) == 1 and PublishAttempt.objects.count() == 3
    assert asks(owner, brief) is None


def test_only_what_changed_here_is_emptied_there(owner, wp, connected, brief):
    """An empty field here may have been filled in by hand in WordPress."""
    own = picture(brief, "roof.png")
    write(brief, image(f"/api/uploads/{own.id}", alt="Roof"), excerpt="Short", seo_title="Title")
    keep(owner, brief, connected, tags=[{"id": 7, "name": "Leaves"}])
    sent(owner, brief, connected)
    write(brief, paragraph("No image."), excerpt="", seo_title="")
    keep(owner, brief, connected, tags=[])
    again(owner, brief, connected)
    body = wp.posts[0]["body"]
    assert (body["excerpt"], body["tags"], body["featured_media"]) == ("", [], 0)
    assert body["meta"]["_yoast_wpseo_title"] == ""
    assert "categories" not in body
    again(owner, brief, connected)
    assert not {"excerpt", "tags", "featured_media", "categories"} & set(wp.posts[0]["body"])


def test_a_slug_wordpress_changed_is_not_asked_for_again(owner, wp, connected, brief):
    wp.add_post("Another", "best-gutter-guards")
    again(owner, brief, connected, as_new=True)
    again(owner, brief, connected)
    assert "slug" not in wp.posts[1]["body"] and wp.posts[1]["slug"] == "best-gutter-guards-2"
    Draft.objects.update(slug="guards")
    again(owner, brief, connected)
    assert wp.posts[1]["body"]["slug"] == "guards"


def test_an_unchanged_image_is_not_uploaded_again(owner, wp, connected, brief):
    first, second = picture(brief, "one.png", b"1"), picture(brief, "two.png", b"2")
    write(brief, image(f"/api/uploads/{first.id}", alt="One"))
    sent(owner, brief, connected)
    write(brief, image(f"/api/uploads/{first.id}", alt="One"), image(f"/api/uploads/{second.id}", alt="Two"))
    again(owner, brief, connected)
    assert [m["bytes"] for m in wp.media] == [1, 1] and len(wp.calls("POST", r"wp/v2/media$")) == 2
    # One deleted from the library goes again.
    del wp.media[0]
    again(owner, brief, connected)
    assert len(wp.calls("POST", r"wp/v2/media$")) == 3 and len(wp.media) == 2


def test_the_featured_images_alt_text_follows_the_draft(owner, wp, connected, brief):
    own = picture(brief, "roof.png")
    write(brief, image(f"/api/uploads/{own.id}", alt="Roof"))
    sent(owner, brief, connected)
    wp.media[0]["alt_text"] = "Written in WordPress"
    again(owner, brief, connected)
    assert wp.media[0]["alt_text"] == "Written in WordPress"
    write(brief, image(f"/api/uploads/{own.id}", alt="A new roof"))
    again(owner, brief, connected)
    assert wp.media[0]["alt_text"] == "A new roof"


def test_another_connection_gets_its_own_post(owner, wp, workspace, connected, brief, post):
    from .test_publishing_section import another

    staging = another(connected)
    # Both are the one site in this test, so the first post is found there.
    body = {"connection": str(staging.id), "as_new": True}
    send(owner, "post", f"/api/publishing/briefs/{brief.id}/send", body)
    work()
    assert len(wp.posts) == 2 and Publication.objects.count() == 2
    assert "New words." not in post["content"]["raw"]


# --- an edit made in WordPress ----------------------------------------------------------------------


def edited(wp, post, **fields):
    wp.edit(post, **{"content": "<p>Theirs</p>", **fields})


def test_an_edit_in_wordpress_stops_the_send(owner, wp, connected, brief, post):
    edited(wp, post)
    uploaded = len(wp.requests)
    publication, attempt = again(owner, brief, connected)
    assert post["content"]["raw"] == "<p>Theirs</p>" and len(wp.posts) == 1
    assert not wp.calls("POST", WRITES) and all(r.method == "GET" for r in wp.requests[uploaded:])
    assert (attempt.asked, attempt.error, attempt.sent) == ("changed", "", {}) and attempt.finished
    assert not publication.sending
    asked = asks(owner, brief)
    assert asked["why"] == "changed" and asked["keeps_versions"] and asked["link"] == post["link"]
    # Asking again without choosing changes nothing.
    again(owner, brief, connected)
    assert post["content"]["raw"] == "<p>Theirs</p>"


def test_overwriting_covers_only_the_version_that_was_seen(owner, wp, connected, brief, post):
    edited(wp, post)
    again(owner, brief, connected)
    seen = asks(owner, brief)["version"]
    edited(wp, post, content="<p>Newer</p>")
    again(owner, brief, connected, overwrite=seen)
    assert post["content"]["raw"] == "<p>Newer</p>"
    _, attempt = again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    assert "New words." in post["content"]["raw"] and len(wp.posts) == 1
    assert attempt.left_out == {} and asks(owner, brief) is None
    # It was for that once.
    edited(wp, post)
    again(owner, brief, connected, overwrite=seen)
    assert post["content"]["raw"] == "<p>Theirs</p>"


def test_a_site_that_keeps_no_old_versions_says_so(owner, wp, connected, brief, post):
    wp.keeps_versions = False
    edited(wp, post)
    again(owner, brief, connected)
    assert asks(owner, brief)["keeps_versions"] is False


def test_an_edit_while_the_send_was_finishing_is_not_missed(owner, wp, connected, brief):
    """Between the post being made and being read back."""
    wp.fails("GET", WRITES, lambda: _edited_answer(wp))
    sent(owner, brief, connected)
    again(owner, brief, connected)
    assert asks(owner, brief)["why"] == "changed" and wp.posts[0]["content"]["raw"] == "<p>Theirs</p>"


def _edited_answer(wp) -> httpx.Response:
    edited(wp, wp.posts[0])
    return httpx.Response(200, json=wp._read(wp.posts[0]["id"]))


def test_send_as_a_new_draft(owner, wp, connected, brief, post):
    keep(owner, brief, connected, status="pending")
    edited(wp, post, status="publish")
    again(owner, brief, connected)
    publication, attempt = again(owner, brief, connected, as_new=True)
    assert len(wp.posts) == 2 and wp.posts[1]["status"] == "draft"
    assert (post["content"]["raw"], post["status"]) == ("<p>Theirs</p>", "publish")
    assert publication.post_id == wp.posts[1]["id"] and attempt.action == "create"
    # From then on, the new one is the post.
    write(brief, paragraph("Later."))
    again(owner, brief, connected)
    assert "Later." in wp.posts[1]["content"]["raw"] and len(wp.posts) == 2


@pytest.mark.parametrize("why", ["changed", "trashed", "deleted"])
def test_a_new_post_leaves_status_at_draft_so_the_next_send_stays_off_the_site(
    owner, wp, connected, brief, why
):
    """Status had said Published, so the update after the new draft put it live."""
    keep(owner, brief, connected, status="publish")
    sent(owner, brief, connected)
    old = wp.posts[0]
    if why == "changed":
        edited(wp, old)
    elif why == "trashed":
        wp.edit(old, status="trash")
    else:
        wp.posts.clear()
    write(brief, paragraph("New words."), revision=4)
    again(owner, brief, connected, live=True)
    assert asks(owner, brief)["why"] == why
    again(owner, brief, connected, as_new=True)
    new = wp.posts[-1]
    assert new["status"] == "draft"
    assert section(owner, brief)["publications"][0]["settings"]["status"] == "draft"
    write(brief, paragraph("Later."))
    publication, attempt = again(owner, brief, connected)
    assert (attempt.error, publication.post_id) == ("", new["id"])
    assert "Later." in new["content"]["raw"] and new["status"] == "draft"


def test_status_stays_until_the_new_post_is_made(owner, wp, connected, brief):
    keep(owner, brief, connected, status="publish")
    sent(owner, brief, connected)
    edited(wp, wp.posts[0])
    write(brief, paragraph("New words."), revision=4)
    again(owner, brief, connected, live=True)
    wp.fails("POST", "wp/v2/posts", refused(403, "rest_cannot_create", "No"))
    again(owner, brief, connected, as_new=True)
    assert len(wp.posts) == 1
    assert Publication.objects.get().settings["status"] == "publish"


def test_a_new_post_is_only_for_when_it_was_asked(owner, wp, connected, brief, post):
    body = {"connection": str(connected.id), "as_new": True}
    answer = send(owner, "post", f"/api/publishing/briefs/{brief.id}/send", body)
    assert answer.status_code == 409 and not Job.objects.filter(status="queued").exists()
    assert len(wp.posts) == 1


def test_a_new_draft_whose_answer_was_lost_is_made_once(owner, wp, connected, brief, post):
    edited(wp, post)
    again(owner, brief, connected)
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    wp.fails("GET", "wp/v2/posts", web_page(503), times=2)
    publication, _ = again(owner, brief, connected, as_new=True)
    assert len(wp.posts) == 2 and publication.post_id == post["id"]
    # The choice can be made again, and finds the one it made.
    publication, _ = again(owner, brief, connected, as_new=True)
    assert len(wp.posts) == 2 and publication.post_id == wp.posts[1]["id"]
    assert publication.settings["status"] == "draft"


# --- a change of SEO plugin ----------------------------------------------------------------------

OURS = {"title": "Our title", "description": "Our description"}
NEW_PLUGINS = {
    "aioseo": lambda post: post.__setitem__("aioseo_meta_data", dict(OURS)),
    "seopress": lambda post: post.__setitem__(
        "meta", {"_seopress_titles_title": "Our title", "_seopress_titles_desc": "Our description"}
    ),
}


@pytest.fixture
def seo_post(owner, wp, connected, brief) -> dict:
    """A post sent with Yoast on, with the draft changed since."""
    write(brief, paragraph("Words."), seo_title="Our title", description="Our description")
    sent(owner, brief, connected)
    write(brief, paragraph("New words."), revision=4)
    return wp.posts[0]


def reconnected(connected, plugin: str) -> None:
    PublishConnection.objects.filter(id=connected.id).update(seo_plugin=plugin)


@pytest.mark.parametrize("plugin", ["aioseo", "seopress", "none"])
@pytest.mark.parametrize("reconnect", [False, True])
def test_a_change_of_seo_plugin_is_not_an_edit(owner, wp, connected, brief, seo_post, plugin, reconnect):
    wp.switch_seo(plugin)
    if reconnect:
        reconnected(connected, plugin)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and "New words." in seo_post["content"]["raw"]
    write(brief, paragraph("Later."), revision=5)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and "Later." in seo_post["content"]["raw"]
    assert len(wp.posts) == 1


@pytest.mark.parametrize("plugin", ["aioseo", "seopress"])
def test_a_new_plugin_that_copied_the_fields_is_not_an_edit(owner, wp, connected, brief, seo_post, plugin):
    wp.switch_seo(plugin)
    NEW_PLUGINS[plugin](seo_post)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "")


# None of these moves the modified time, so only the comparison itself can catch them.


@pytest.mark.parametrize("edit", ["text", "new title", "one copy changed", "old plugin still on, emptied"])
def test_an_edit_beside_a_change_of_seo_plugin_is_still_asked_about(
    owner, wp, connected, brief, seo_post, edit
):
    if edit == "old plugin still on, emptied":
        seo_post["meta"]["_yoast_wpseo_title"] = ""
    else:
        wp.switch_seo("aioseo")
    if edit == "text":
        seo_post["content"] = {"raw": "<p>Theirs</p>"}
    elif edit == "new title":
        seo_post["aioseo_meta_data"] = {"title": "Their title", "description": None}
    elif edit == "one copy changed":
        seo_post["aioseo_meta_data"] = {"title": "Our title", "description": "Their description"}
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed" and not wp.calls("POST", WRITES)
    # And overwriting it is still a choice that works.
    _, attempt = again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    assert (attempt.asked, attempt.error) == ("", "")


def test_a_plugin_switched_on_again_is_not_an_edit(owner, wp, connected, brief, seo_post):
    held = dict(seo_post["meta"])
    wp.switch_seo("none")
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "")
    wp.switch_seo("yoast")
    seo_post["meta"] = held
    write(brief, paragraph("Later."), revision=5)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and "Later." in seo_post["content"]["raw"]


def test_an_edit_made_before_a_plugin_is_switched_on_again_is_asked_about(
    owner, wp, connected, brief, seo_post
):
    wp.switch_seo("none")
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "")
    wp.switch_seo("yoast")
    seo_post["meta"] = {"_yoast_wpseo_title": "Their title", "_yoast_wpseo_metadesc": "Our description"}
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed"


def test_an_update_lost_across_a_change_of_seo_plugin_is_still_ours(owner, wp, connected, brief, seo_post):
    lost_then(wp, lambda: wp.switch_seo("aioseo"))
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and "New words." in seo_post["content"]["raw"]


def test_a_lost_update_is_remembered_as_it_was_sent(owner, wp, connected, brief, seo_post):
    write(brief, paragraph("Newer."), seo_title="Newer title", revision=5)
    held: dict = {}

    def switched_off() -> None:
        held.update(seo_post["meta"])
        wp.switch_seo("none")

    lost_then(wp, switched_off)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "")
    wp.switch_seo("yoast")
    seo_post["meta"] = held
    write(brief, paragraph("Later."), revision=6)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and "Later." in seo_post["content"]["raw"]


def test_a_field_a_lost_update_emptied_is_not_remembered(owner, wp, connected, brief, seo_post):
    write(brief, paragraph("Newer."), seo_title="", revision=5)
    held: dict = {}

    def switched_off() -> None:
        held.update(seo_post["meta"])
        wp.switch_seo("none")

    lost_then(wp, switched_off)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "")
    wp.switch_seo("yoast")
    seo_post["meta"] = held
    write(brief, paragraph("Later."), revision=6)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and "Later." in seo_post["content"]["raw"]


def test_a_lost_update_beside_a_copy_of_the_old_fields_is_still_ours(owner, wp, connected, brief, seo_post):
    wp.switch_seo("aioseo")
    NEW_PLUGINS["aioseo"](seo_post)
    write(brief, paragraph("Newer."), seo_title="Newer title", revision=5)
    lost_then(wp, lambda: None)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and "Newer." in seo_post["content"]["raw"]


@pytest.mark.parametrize(("title", "asked"), [("Our title", ""), ("Their title", "changed")])
def test_leaving_rank_math_for_a_copy_of_what_was_sent(owner, wp, connected, brief, title, asked):
    wp.seo = "rank_math"
    reconnected(connected, "rank_math")
    write(brief, paragraph("Words."), seo_title="Our title", description="Our description")
    sent(owner, brief, connected)
    write(brief, paragraph("New words."), revision=4)
    wp.switch_seo("aioseo")
    wp.posts[0]["aioseo_meta_data"] = {"title": title, "description": "Our description"}
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == (asked, "")


# --- in the Trash, deleted, live --------------------------------------------------------------------------


def test_a_post_in_the_trash_leads_to_a_new_one(owner, wp, connected, brief, post):
    keep(owner, brief, connected, status="pending")
    wp.edit(post, status="trash")
    again(owner, brief, connected)
    assert asks(owner, brief)["why"] == "trashed" and "New words." not in post["content"]["raw"]
    assert section(owner, brief)["publications"][0]["post"]["status"] == "trash"
    publication, _ = again(owner, brief, connected, as_new=True)
    assert publication.post_id == wp.posts[1]["id"] and wp.posts[1]["status"] == "pending"
    assert post["status"] == "trash"


def test_a_slug_in_the_trash_is_not_offered(owner, wp, connected, brief, post):
    slug = post["slug"]
    # WordPress renames what it bins.
    wp.edit(post, status="trash", slug=f"{slug}__trashed")
    again(owner, brief, connected)
    assert asks(owner, brief)["why"] == "trashed"
    assert section(owner, brief)["publications"][0]["post"]["slug"] == ""
    assert publication_out(Publication.objects.get())["post"]["slug"] == ""
    assert Publication.objects.get().post_slug == slug


def test_a_deleted_post_leads_to_a_new_one(owner, wp, connected, brief, post):
    wp.posts.clear()
    again(owner, brief, connected)
    nothing = {"version": "", "link": "", "keeps_versions": False, "found": None, "seen": None}
    assert asks(owner, brief) == {"why": "deleted", **nothing}
    publication, _ = again(owner, brief, connected, as_new=True)
    assert publication.post_id == wp.posts[0]["id"] and publication.asks == {}


def test_a_live_post_is_changed_only_when_that_was_agreed(owner, wp, connected, brief, post):
    # Published without another word changed, at the same second as the send.
    post.update(status="publish", link="https://wp.example.test/guards/")
    again(owner, brief, connected)
    assert "New words." not in post["content"]["raw"]
    asked = asks(owner, brief)
    assert (asked["why"], asked["link"]) == ("live", "https://wp.example.test/guards/")
    again(owner, brief, connected, live=True)
    # It stays published: the draft's own "draft" is for before it is live.
    assert "New words." in post["content"]["raw"] and post["status"] == "publish"
    assert "status" not in post["body"]


def test_an_edited_live_post_is_not_overwritten_by_agreeing_to_live(owner, wp, connected, brief, post):
    edited(wp, post, status="publish")
    again(owner, brief, connected, live=True)
    assert asks(owner, brief)["why"] == "changed" and post["content"]["raw"] == "<p>Theirs</p>"


# --- at the same moment ----------------------------------------------------------------------------


def test_an_edit_during_the_uploads_stops_it(owner, wp, connected, brief, post):
    own = picture(brief, "roof.png")
    write(brief, image(f"/api/uploads/{own.id}", alt="Roof"))
    upload = wp._upload

    def slow(request):
        edited(wp, post)
        return upload(request)

    wp._upload = slow
    again(owner, brief, connected)
    assert post["content"]["raw"] == "<p>Theirs</p>" and asks(owner, brief)["why"] == "changed"


def test_an_edit_between_our_read_and_our_write_is_reported(owner, wp, connected, brief, post):
    update = wp._update

    def beaten(post_id, body):
        edited(wp, post)
        return update(post_id, body)

    wp._update = beaten
    _, attempt = again(owner, brief, connected)
    assert "New words." in post["content"]["raw"] and attempt.left_out == {"raced": True}
    assert section(owner, brief)["publications"][0]["left_out"] == {"raced": True}


def test_an_update_whose_answer_was_lost_is_not_taken_for_an_edit(owner, wp, connected, brief, post):
    wp.fails("POST", WRITES, LOST, after=True)
    publication, attempt = again(owner, brief, connected)
    assert attempt.tries == 2 and attempt.asked == "" and attempt.left_out == {}
    assert publication.sent_revision == 4 and len(wp.posts) == 1


def test_a_lost_update_is_known_to_the_next_send(owner, wp, connected, brief, post):
    wp.fails("POST", WRITES, LOST, after=True)
    wp.fails("GET", "wp/v2/users/me", web_page(503), times=2)
    # The first try signs in before those.
    signing_in = wp._faults.pop(), wp._faults.pop()
    lost = wp._update

    def then_down(post_id, body):
        wp._faults += signing_in
        wp._update = lost
        return lost(post_id, body)

    wp._update = then_down
    _, attempt = again(owner, brief, connected)
    assert attempt.error and attempt.update_began
    write(brief, paragraph("Newer still."), revision=5)
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "" and "Newer still." in post["content"]["raw"]


def test_an_edit_after_a_lost_update_is_still_an_edit(owner, wp, connected, brief, post):
    from datetime import timedelta

    wp.fails("POST", WRITES, LOST, after=True)
    lost = wp._update

    def then_edited(post_id, body):
        wp._update = lost
        made = lost(post_id, body)
        wp.now += timedelta(minutes=5)
        edited(wp, post)
        return made

    wp._update = then_edited
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed" and post["content"]["raw"] == "<p>Theirs</p>"


def test_an_adopted_post_is_asked_about_first(owner, wp, connected, brief):
    lose_one(owner, wp, brief, connected)
    sent(owner, brief, connected)
    write(brief, paragraph("New words."), revision=4)
    again(owner, brief, connected)
    assert asks(owner, brief)["why"] == "unsure" and "New words." not in wp.posts[0]["content"]["raw"]


def lost_then(wp, theirs) -> None:
    """The next update lands and its answer is lost. Then something else happens there, at once."""
    wp.fails("POST", WRITES, LOST, after=True)
    update = wp._update

    def landed(post_id, body):
        wp._update = update
        made = update(post_id, body)
        theirs()
        return made

    wp._update = landed


@pytest.mark.parametrize(
    "theirs",
    [
        {"categories": [3]},
        {"tags": [7]},
        {"excerpt": {"raw": "By hand"}},
        {"slug": "by-hand"},
        {"status": "pending"},
        {"meta": {"_yoast_wpseo_title": "By hand", "_yoast_wpseo_metadesc": ""}},
    ],
    ids=lambda fields: next(iter(fields)),
)
def test_an_edit_beside_the_text_is_not_taken_for_our_lost_update(owner, wp, connected, brief, post, theirs):
    lost_then(wp, lambda: wp.edit(post, **theirs))
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed" and theirs.items() <= post.items()


def test_a_page_taken_down_after_a_lost_update_stays_down(owner, wp, connected, brief, post):
    post["status"] = "publish"
    lost_then(wp, lambda: wp.edit(post, status="draft"))
    _, attempt = again(owner, brief, connected, live=True)
    assert attempt.asked == "changed" and post["status"] == "draft"
    again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    assert post["status"] == "draft"


@pytest.mark.parametrize("status", ["publish", "trash"])
def test_a_status_given_at_the_same_moment_stands(owner, wp, connected, brief, post, status):
    update = wp._update

    slug = post["slug"]

    def beaten(post_id, body):
        post["status"] = status
        if status == "trash":
            post["slug"] = f"{slug}__trashed"
        return update(post_id, body)

    wp._update = beaten
    publication, attempt = again(owner, brief, connected)
    assert post["status"] == publication.post_status == status
    assert attempt.asked == "trashed" if status == "trash" else attempt.left_out == {"raced": True}
    assert publication.post_slug == slug


def test_an_edit_in_the_same_second_is_seen(owner, wp, connected, brief, post):
    was = post["modified_gmt"]
    edited(wp, post)
    post["modified_gmt"] = was
    again(owner, brief, connected)
    seen = asks(owner, brief)
    assert seen["why"] == "changed" and post["content"]["raw"] == "<p>Theirs</p>"
    # And so is one in the same second as the version that was shown.
    edited(wp, post, content="<p>Newer</p>")
    post["modified_gmt"] = was
    again(owner, brief, connected, overwrite=seen["version"])
    assert post["content"]["raw"] == "<p>Newer</p>"


def test_an_edit_before_a_lost_new_post_was_found_is_asked_about(owner, wp, connected, brief):
    create = wp._create

    def landed(kind, body):
        create(kind, body)
        edited(wp, wp.posts[0])
        raise LOST

    wp._create = landed
    _, attempt = sent(owner, brief, connected)
    assert attempt.error == "" and len(wp.posts) == 1
    again(owner, brief, connected)
    assert asks(owner, brief)["why"] == "unsure" and wp.posts[0]["content"]["raw"] == "<p>Theirs</p>"
    again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    assert asks(owner, brief) is None and "Theirs" not in wp.posts[0]["content"]["raw"]


def test_a_lost_new_draft_is_not_taken_for_the_one_before_last(owner, wp, connected, brief, post):
    edited(wp, post)
    again(owner, brief, connected)
    again(owner, brief, connected, as_new=True)
    edited(wp, wp.posts[1])
    again(owner, brief, connected)
    # Saving a draft in WordPress moves its date.
    create = wp._create

    def landed(kind, body):
        create(kind, body)
        wp._create = create
        post["date_gmt"] = wp.now.strftime("%Y-%m-%dT%H:%M:%S")
        raise LOST

    wp._create = landed
    publication, _ = again(owner, brief, connected, as_new=True)
    assert len(wp.posts) == 3 and publication.post_id == wp.posts[2]["id"]


def test_words_written_in_the_library_stay(owner, wp, connected, brief):
    own = picture(brief, "roof.png")
    write(brief, image(f"/api/uploads/{own.id}"))
    Draft.objects.update(featured_mode="none")
    sent(owner, brief, connected)
    wp.media[0] |= {"alt_text": "By hand", "caption": "By hand"}
    # Made the featured image, with no alt text of its own here.
    Draft.objects.update(featured_mode="chosen", featured_upload=own)
    again(owner, brief, connected)
    assert (wp.media[0]["alt_text"], wp.media[0]["caption"]) == ("By hand", "By hand")
    Draft.objects.update(featured_alt="A roof")
    again(owner, brief, connected)
    assert (wp.media[0]["alt_text"], wp.media[0]["caption"]) == ("A roof", "By hand")
    Draft.objects.update(featured_alt="")
    again(owner, brief, connected)
    assert (wp.media[0]["alt_text"], wp.media[0]["caption"]) == ("", "By hand")


def test_what_a_lost_update_filled_in_can_be_emptied(owner, wp, connected, brief, post):
    write(brief, paragraph("Words."), excerpt="Short", slug="short", revision=5)
    wp.fails("POST", WRITES, LOST, after=True)
    signing_in = "GET", "wp/v2/users/me", web_page(503), False, ""
    update = wp._update

    def then_down(post_id, body):
        wp._faults += [signing_in] * 2
        wp._update = update
        return update(post_id, body)

    wp._update = then_down
    _, attempt = again(owner, brief, connected)
    assert attempt.error and post["excerpt"]["raw"] == "Short"
    write(brief, paragraph("Words."), excerpt="", slug="", revision=6)
    _, attempt = again(owner, brief, connected)
    assert (attempt.error, attempt.asked) == ("", "")
    assert (post["excerpt"]["raw"], post["slug"]) == ("", "best-gutter-guards")


def test_rank_math_fields_are_emptied_until_it_works(owner, wp, connected, brief):
    wp.seo = "rank_math"
    PublishConnection.objects.update(seo_plugin="rank_math")
    sent(owner, brief, connected)
    Draft.objects.update(seo_title="", description="")
    wp.fails("POST", "rankmath/v1/updateMeta", web_page(503))
    _, attempt = again(owner, brief, connected)
    assert attempt.left_out == {"seo_still": ["title", "description"]}
    _, attempt = again(owner, brief, connected)
    held = wp.rank_math[wp.posts[0]["id"]]
    assert held == {"rank_math_title": "", "rank_math_description": ""}
    wp.rank_math.clear()
    again(owner, brief, connected)
    assert not wp.rank_math  # once is enough: it may be filled in by hand now


@pytest.mark.parametrize("landed", [True, False])
def test_a_refusal_after_it_was_written_is_not_called_unsent(owner, wp, connected, brief, post, landed):
    wp.fails("POST", WRITES, web_page(403), after=landed)
    publication, attempt = again(owner, brief, connected)
    if landed:
        assert (attempt.error, attempt.left_out) == ("", {"unchecked": True})
        assert publication.sent_revision == 4
    else:
        assert "blocked" in attempt.error and publication.sent_revision == 3


@pytest.mark.parametrize("plugin", ["yoast", "aioseo", "none"])
def test_a_plugins_empty_fields_are_not_an_edit(owner, wp, connected, brief, plugin):
    """A plugin installed since gives every post its fields, with nothing in them."""
    wp.seo = plugin
    PublishConnection.objects.update(seo_plugin=plugin)
    Draft.objects.update(seo_title="", description="")
    sent(owner, brief, connected)
    wp.posts[0]["meta"] |= {"_seopress_titles_title": "", "_seopress_titles_desc": ""}
    wp.posts[0]["aioseo_meta_data"] = {"title": None, "description": ""}
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == ""


@pytest.mark.parametrize("answer", [None, refused(403, "rest_cannot_update", "Sorry.")])
@pytest.mark.parametrize("theirs", [False, True])
def test_a_field_that_was_not_emptied_is_not_forgotten(owner, wp, connected, brief, answer, theirs):
    sent(owner, brief, connected)
    write(brief, paragraph("New words."), seo_title="")
    post, update, choice = wp.posts[0], wp._update, {}
    if theirs:
        wp.edit(post, meta=post["meta"] | {"_yoast_wpseo_title": "Theirs"})
        again(owner, brief, connected)
        choice = {"overwrite": asks(owner, brief)["version"]}

    def ignored(post_id, body):
        meta = dict(post["meta"])
        update(post_id, body)
        post["meta"] = meta
        wp._update = update
        return answer or wp._read(post_id)

    wp._update = ignored
    _, attempt = again(owner, brief, connected, **choice)
    assert attempt.error == "" and attempt.left_out["seo_still"] == ["title"]
    _, attempt = again(owner, brief, connected)
    assert attempt.left_out == {} and post["meta"]["_yoast_wpseo_title"] == ""


def test_rank_math_fields_are_not_written_after_a_break(owner, wp, connected, brief, monkeypatch):
    """The worker dies between the post and its SEO fields, and someone writes their own."""
    wp.seo = "rank_math"
    PublishConnection.objects.update(seo_plugin="rank_math")
    finish = publishing.send._finish

    def dies(*args):
        monkeypatch.setattr("publishing.send._finish", finish)
        raise TryAgain("Stopped.")

    monkeypatch.setattr("publishing.send._finish", dies)
    _, attempt = sent(owner, brief, connected)
    assert attempt.error == "" and attempt.left_out["seo"] == ["title", "description"]
    assert not wp.rank_math and len(wp.posts) == 1


# --- the rest ---------------------------------------------------------------------------------------


def test_losing_access_part_way_stops_an_update(owner, wp, connected, brief, post):
    read = wp._read

    def lose(post_id):
        wp._read = read
        elsewhere(lambda: PublishConnection.objects.update(suspended=True))
        return read(post_id)

    wp._read = lose
    _, attempt = again(owner, brief, connected)
    assert "reconnecting" in attempt.error and "New words." not in post["content"]["raw"]


def test_a_refused_update_says_why(owner, wp, connected, brief, post):
    wp.fails("POST", WRITES, refused(403, "rest_cannot_edit", "Sorry."))
    publication, attempt = again(owner, brief, connected)
    assert "permission" in attempt.error and publication.sent and not publication.sending


def test_the_history_says_when_it_stopped_to_ask(owner, wp, connected, brief, post):
    edited(wp, post)
    again(owner, brief, connected)
    rows = owner.get(f"/api/publishing/briefs/{brief.id}/history").json()["attempts"]
    assert [(r["action"], r["asked"]) for r in rows] == [("update", "changed"), ("create", "")]


def test_nothing_is_ever_deleted_or_unpublished(owner, wp, connected, brief, post):
    post["status"] = "publish"
    again(owner, brief, connected, live=True)
    assert not [r for r in wp.requests if r.method in ("DELETE", "PUT", "PATCH")]
    assert all(b'"trash"' not in r.content for r in wp.requests) and post["status"] == "publish"


@pytest.mark.parametrize("copied", [False, True])
def test_an_excerpt_of_only_spaces_does_not_empty_theirs(owner, wp, connected, brief, copied):
    PublishConnection.objects.update(description_as_excerpt=copied)
    Draft.objects.update(excerpt="", description="")
    sent(owner, brief, connected)
    wp.edit(wp.posts[0], excerpt={"raw": "Theirs"})
    again(owner, brief, connected)
    again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    assert wp.posts[0]["excerpt"]["raw"] == "Theirs"
    Draft.objects.update(excerpt=" ", description=" \n")
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and wp.posts[0]["excerpt"]["raw"] == "Theirs"
