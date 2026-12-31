"""Sending a draft to WordPress for the first time: what arrives, never twice, and what is said
when it doesn't work. Against a small WordPress of the tests' own, with no network.
See docs/decisions/0068."""

import base64
import hashlib
import json
import time
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from django.db import transaction
from django.test import Client
from django.utils import timezone

from accounts.models import Membership, User, Workspace, WorkspaceAccess
from briefs import history, jobs, properties
from briefs.models import Brief, Draft, DraftVersion, Job, ShareLink, Upload
from publishing import posts, requests
from publishing import send as sending
from publishing.models import Publication, PublishAttempt, PublishConnection, PublishedMedia, default_settings
from publishing.wordpress import POST_TYPES
from sites.models import Site

from .fake_wordpress import ROOT, SITE, FakeWordPress, elsewhere, refused, web_page
from .helpers import send

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "abcdEFGH1234ijklMNOP5678"
LOST = httpx.ReadTimeout("gone quiet")
# What only the search for a lost post asks.
LOOKING = "orderby=id"


@pytest.fixture
def wp(monkeypatch, settings) -> FakeWordPress:
    settings.PUBLISH_ALLOW_PRIVATE = False
    fake = FakeWordPress()
    monkeypatch.setattr(requests, "_resolve", lambda host: ["93.184.216.34"])
    monkeypatch.setattr(
        requests, "_client", lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))
    )
    return fake


@pytest.fixture
def workspace(owner) -> Workspace:
    return Workspace.objects.get()


@pytest.fixture
def connected(workspace) -> PublishConnection:
    site = Site.objects.create(workspace=workspace, name="Main", home=f"{SITE}/", is_default=True)
    return PublishConnection.objects.create(
        workspace=workspace,
        site=site,
        name="Live",
        rest_root=ROOT,
        address=f"{SITE}/",
        home=SITE,
        searched=[{"type": "post", "path": "wp/v2/posts"}, {"type": "page", "path": "wp/v2/pages"}],
        login="editor",
        remote_user_id=2,
        capabilities=["edit_posts", "edit_others_posts", "publish_posts", "publish_pages"],
        time_zone="Pacific/Auckland",
        post_types=POST_TYPES,
        seo_plugin="yoast",
        connected_by=User.objects.get(),
        password=PASSWORD,
    )


def heading(text: str) -> dict:
    return {"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": text}]}


def paragraph(text: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def image(src: str, **attrs) -> dict:
    return {"type": "image", "attrs": {"src": src, **attrs}}


def picture(brief: Brief, name: str, data: bytes = b"png") -> Upload:
    return Upload.objects.create(
        workspace=brief.workspace, brief=brief, name=name, kind="image/png", size=len(data), data=data
    )


@pytest.fixture
def brief(workspace) -> Brief:
    made = Brief.objects.create(
        workspace=workspace, keyword="Best Gutter Guards", country="AU", status="ready", data={"keyword": "x"}
    )
    Draft.objects.create(
        workspace=workspace,
        brief=made,
        doc={"type": "doc", "content": [heading("Gutters & guards"), paragraph("They keep leaves out.")]},
        seo_title="Gutter guards compared",
        description="Which guards are worth it?",
        revision=3,
        score=71,
    )
    return made


def write(brief: Brief, *nodes: dict, **fields) -> None:
    content = [heading("Gutters & guards"), *nodes]
    Draft.objects.filter(brief=brief).update(doc={"type": "doc", "content": content}, **fields)


def on_screen(brief, connected) -> dict:
    """What the page says it showed: how the post is filed, and which draft."""
    row = Publication.objects.filter(brief=brief, connection=connected).first()
    filing = default_settings() | (row.settings if row else {})
    return {"shown": filing, "revision": Draft.objects.get(brief=brief).revision}


def press(client, brief, connected, **more):
    body = {"connection": str(connected.id), **on_screen(brief, connected), **more}
    return send(client, "post", f"/api/publishing/briefs/{brief.id}/send", body)


def work(*, due: bool = True) -> None:
    """Run what is queued, and with `due`, what is waiting to be tried again as well."""
    while True:
        if due:
            Job.objects.filter(status="queued").update(run_after=timezone.now() - timedelta(seconds=1))
        if not jobs.run_next(jobs.SEND_KINDS):
            return


def sent(client, brief, connected) -> tuple[Publication, PublishAttempt]:
    answer = press(client, brief, connected)
    assert answer.status_code == 202, answer.content
    work()
    return Publication.objects.get(), PublishAttempt.objects.first()


# --- what arrives -----------------------------------------------------------------------------


def test_a_draft_arrives_with_its_images_and_seo_fields(owner, wp, workspace, connected, brief):
    guard, roof = picture(brief, "Leaf Guard.PNG", b"guard"), picture(brief, "roof.png", b"roof!")
    shown = image(f"/api/uploads/{guard.id}", alt="A leaf guard", caption="Fitted <in> May")
    write(brief, paragraph("Text."), shown, slug="gutter-guards", excerpt="Leaves & rain")
    Draft.objects.update(featured_mode="chosen", featured_upload=roof, featured_alt="A roof")

    publication, attempt = sent(owner, brief, connected)

    (post,) = wp.posts
    first, second = wp.media
    assert first["slug"] == f"leaf-guard-{guard.id.hex[:12]}" and first["bytes"] == 5
    assert (first["alt_text"], first["caption"]) == ("A leaf guard", "Fitted &lt;in&gt; May")
    assert (second["alt_text"], second["kind"]) == ("A roof", "image/png")
    body = post["body"]
    assert (body["title"], body["slug"], body["status"]) == ("Gutters &amp; guards", "gutter-guards", "draft")
    assert body["excerpt"] == "Leaves &amp; rain" and body["featured_media"] == second["id"]
    assert f'"id":{first["id"]}' in body["content"] and first["source_url"] in body["content"]
    assert "/api/uploads/" not in body["content"] and "Gutters" not in body["content"]
    assert {name: words for name, words in post["meta"].items() if words} == {
        "_yoast_wpseo_title": "Gutter guards compared",
        "_yoast_wpseo_metadesc": "Which guards are worth it?",
    }

    assert (publication.post_id, publication.post_status, publication.post_slug) == (
        post["id"],
        "draft",
        "gutter-guards",
    )
    assert publication.post_link == post["link"] and publication.post_modified is not None
    assert (publication.sent_revision, publication.sent_score, publication.sending) == (3, 71, False)
    assert (attempt.error, attempt.left_out, attempt.tries, attempt.response_code) == ("", {}, 1, 201)
    assert attempt.finished is not None and attempt.user == User.objects.get()
    assert set(PublishedMedia.objects.values_list("media_id", flat=True)) == {first["id"], second["id"]}


def test_the_featured_images_own_alt_text_goes_to_the_library(owner, wp, connected, brief):
    roof = picture(brief, "roof.png")
    write(brief, image(f"/api/uploads/{roof.id}", alt="In the text", caption="Below it"))
    Draft.objects.update(featured_mode="chosen", featured_upload=roof, featured_alt="At the top")
    sent(owner, brief, connected)
    assert (wp.media[0]["alt_text"], wp.media[0]["caption"]) == ("At the top", "Below it")
    assert 'alt="In the text"' in wp.posts[0]["body"]["content"]


def test_the_attempt_holds_exactly_what_was_sent_and_no_credential(owner, wp, connected, brief):
    guard = picture(brief, "a.png")
    write(brief, image(f"/api/uploads/{guard.id}"), image("https://b.example/c.png"))
    _, attempt = sent(owner, brief, connected)

    body, held = wp.posts[0]["body"], attempt.sent
    assert {k: held[k] for k in ("title", "slug", "status", "content")} == {
        k: body[k] for k in ("title", "slug", "status", "content")
    }
    assert held["content_hash"] == hashlib.sha256(body["content"].encode()).hexdigest()
    assert held["featured_media"] == body["featured_media"] == wp.media[0]["id"]
    assert held["media"] == {str(guard.id): wp.media[0]["id"]}
    assert held["outside_images"] == ["https://b.example/c.png"]
    assert held["seo"]["title"] == body["meta"]["_yoast_wpseo_title"]
    header = base64.b64encode(f"editor:{PASSWORD}".encode()).decode()
    row = str(PublishAttempt.objects.values().get()) + str(Publication.objects.values().get())
    row += str(list(Job.objects.values()))
    assert PASSWORD not in row and header not in row and connected.password_sealed not in row


def test_what_is_empty_is_filled_or_left_alone(owner, wp, connected, brief):
    PublishConnection.objects.update(description_as_excerpt=True)
    Draft.objects.update(seo_title="", featured_mode="none")
    sent(owner, brief, connected)
    body = wp.posts[0]["body"]
    assert (body["slug"], body["excerpt"]) == ("best-gutter-guards", "Which guards are worth it?")
    assert body["meta"] == {"_yoast_wpseo_metadesc": "Which guards are worth it?"}
    assert not {"featured_media", "categories", "tags"} & set(body)


def test_the_description_is_not_the_excerpt_unless_the_site_says_so(owner, wp, connected, brief):
    sent(owner, brief, connected)
    assert wp.posts[0]["body"]["excerpt"] == ""


def test_the_settings_on_the_publication_are_used(owner, wp, workspace, connected, brief):
    settings = {
        "post_type": "post",
        "status": "pending",
        "categories": [{"id": 3, "name": "Gutters"}],
        "tags": [{"id": 7, "name": "Leaves"}],
    }
    Publication.objects.create(workspace=workspace, brief=brief, connection=connected, settings=settings)
    sent(owner, brief, connected)
    body = wp.posts[0]["body"]
    assert (body["status"], body["categories"], body["tags"]) == ("pending", [3], [7])


def test_a_page_has_no_categories(owner, wp, workspace, connected, brief):
    settings = {"post_type": "page", "status": "draft", "categories": [{"id": 3, "name": "Gutters"}]}
    Publication.objects.create(workspace=workspace, brief=brief, connection=connected, settings=settings)
    publication, _ = sent(owner, brief, connected)
    assert publication.post_type == "page" and "categories" not in wp.posts[0]["body"]


@pytest.mark.parametrize("plugin", ["yoast", "seopress", "aioseo"])
def test_seo_fields_are_read_back(owner, wp, connected, brief, plugin):
    PublishConnection.objects.update(seo_plugin=plugin)
    wp.seo = plugin
    _, attempt = sent(owner, brief, connected)
    assert attempt.left_out == {}


@pytest.mark.parametrize("plugin", ["yoast", "seopress", "aioseo", "seo_framework", "none"])
def test_fields_the_site_did_not_keep_are_listed(owner, wp, connected, brief, plugin):
    """Such as Yoast before 27.7: it answers 200 and drops them."""
    PublishConnection.objects.update(seo_plugin=plugin)
    wp.seo = "none"
    publication, attempt = sent(owner, brief, connected)
    nowhere = {"seo_nowhere": True} if plugin in ("seo_framework", "none") else {}
    assert attempt.left_out == {"seo": ["title", "description"]} | nowhere
    assert publication.sent and attempt.error == ""


def test_rank_math_takes_them_in_a_request_of_its_own(owner, wp, connected, brief):
    PublishConnection.objects.update(seo_plugin="rank_math")
    publication, attempt = sent(owner, brief, connected)
    assert wp.rank_math == {
        publication.post_id: {
            "rank_math_title": "Gutter guards compared",
            "rank_math_description": "Which guards are worth it?",
        }
    }
    assert attempt.left_out == {"seo_unconfirmed": True}


def test_rank_math_failing_does_not_undo_the_post(owner, wp, connected, brief):
    PublishConnection.objects.update(seo_plugin="rank_math")
    wp.fails("POST", "rankmath/v1/updateMeta", web_page(500))
    publication, attempt = sent(owner, brief, connected)
    assert publication.sent and attempt.left_out == {"seo": ["title", "description"]} and not attempt.error


def test_an_image_from_another_site_stays_there(owner, wp, connected, brief):
    write(brief, image("https://b.example/c.png"))
    _, attempt = sent(owner, brief, connected)
    assert not wp.media and "https://b.example/c.png" in wp.posts[0]["body"]["content"]
    assert attempt.left_out == {"featured": True} and attempt.sent["featured_media"] is None


def test_the_slug_wordpress_gives_is_kept_beside_the_one_asked_for(owner, wp, connected, brief):
    wp.add_post("Another", "best-gutter-guards")
    press(owner, brief, connected, as_new=True)
    work()
    publication, attempt = Publication.objects.get(), PublishAttempt.objects.first()
    assert publication.post_slug == "best-gutter-guards-2"
    assert attempt.sent["slug"] == "best-gutter-guards" and Draft.objects.get().slug == ""


def test_a_slug_in_another_script_is_read_back_plainly():
    post = posts._post({"id": 1, "slug": "%e6%89%8b", "link": "javascript:alert(1)"}, 200)
    assert (post.slug, post.link) == ("手", "")


# --- never twice --------------------------------------------------------------------------------


def test_a_lost_answer_does_not_make_a_second_post(owner, wp, connected, brief):
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    publication, attempt = sent(owner, brief, connected)
    assert len(wp.posts) == 1 and publication.post_id == wp.posts[0]["id"]
    assert attempt.tries == 2 and attempt.create_began is None and attempt.error == ""


def test_a_job_killed_after_the_post_was_made_adopts_it(owner, wp, connected, brief, monkeypatch):
    picked = picture(brief, "a.png")
    write(brief, image(f"/api/uploads/{picked.id}"))
    press(owner, brief, connected)

    class Killed(BaseException):
        pass

    def die(*args):
        raise Killed

    with monkeypatch.context() as patched:
        patched.setattr(sending, "_record", die)
        with pytest.raises(Killed):
            jobs.run_next()
    assert len(wp.posts) == 1 and not Publication.objects.get().sent
    assert PublishAttempt.objects.get().create_began is not None

    Job.objects.update(locked=timezone.now() - timedelta(minutes=5))
    jobs.requeue_stale()
    work()

    publication = Publication.objects.get()
    assert (len(wp.posts), len(wp.media)) == (1, 1) and publication.post_id == wp.posts[0]["id"]
    assert not publication.sending and PublishAttempt.objects.get().error == ""


def test_killed_while_the_post_is_finished_off(owner, wp, connected, brief, monkeypatch):
    class Killed(BaseException):
        pass

    def die(*args):
        raise Killed

    press(owner, brief, connected)
    with monkeypatch.context() as patched:
        patched.setattr(Client, "read", die, raising=False)
        patched.setattr(posts.Client, "read", die)
        with pytest.raises(Killed):
            jobs.run_next()
    Job.objects.update(locked=timezone.now() - timedelta(minutes=5))
    jobs.requeue_stale()
    work()
    assert len(wp.posts) == 1 and PublishAttempt.objects.get().finished is not None


def test_a_post_that_was_made_is_never_reported_as_failed(owner, wp, connected, brief):
    """Access ends between the post and the request that gives Rank Math its fields."""
    PublishConnection.objects.update(seo_plugin="rank_math")
    original = wp._create

    def create(kind, body):
        made = original(kind, body)
        lose()
        return made

    def lose():
        elsewhere(lambda: PublishConnection.objects.update(suspended=True))

    wp._create = create
    publication, attempt = sent(owner, brief, connected)
    assert publication.sent and not publication.sending and not wp.rank_math
    assert (attempt.error, attempt.left_out) == ("", {"unchecked": True})
    assert attempt.finished is not None


def test_sending_again_much_later_still_finds_the_lost_post(owner, wp, connected, brief):
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    wp.fails("GET", "wp/v2/posts", web_page(503), times=2, asking=LOOKING)
    publication, attempt = sent(owner, brief, connected)
    assert not publication.sent and "tried 3 times" in attempt.error and len(wp.posts) == 1
    # The draft has moved on since.
    write(brief, paragraph("New words."), revision=9)
    wp.now += timedelta(days=2)

    publication, attempt = sent(owner, brief, connected)

    assert len(wp.posts) == 1 and publication.post_id == wp.posts[0]["id"]
    # What is there is what the lost request held, and it says so.
    assert publication.sent_revision == 3 and "New words" not in attempt.sent["content"]
    assert attempt.left_out == {"older": True, "adopted": True}


def test_a_refusal_after_the_post_was_made_finds_it(owner, wp, connected, brief):
    """WordPress stores the post before its fields, so it can make one and still say no."""
    said = refused(403, "rest_cannot_update", "Sorry, you are not allowed to edit that custom field.")
    wp.seo = "none"
    wp.fails("POST", "wp/v2/posts", said, after=True)
    publication, attempt = sent(owner, brief, connected)
    assert len(wp.posts) == 1 and publication.post_id == wp.posts[0]["id"] and not attempt.error
    assert attempt.left_out == {"seo": ["title", "description"], "recovered": True}


def test_a_firewall_that_blocks_only_the_answer(owner, wp, connected, brief):
    wp.fails("POST", "wp/v2/posts", web_page(403), after=True)
    wp.fails("GET", "wp/v2/posts", web_page(403), asking=LOOKING)
    publication, attempt = sent(owner, brief, connected)
    assert "blocked" in attempt.error and attempt.create_began is not None
    assert sent(owner, brief, connected)[0].sent and len(wp.posts) == 1


def lose_one(owner, wp, brief, connected):
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    wp.fails("GET", "wp/v2/posts", web_page(503), times=2, asking=LOOKING)
    sent(owner, brief, connected)
    assert len(wp.posts) == 1 and not Publication.objects.get().sent


def test_a_lost_post_is_found_after_reconnecting_as_someone_else(owner, wp, connected, brief):
    lose_one(owner, wp, brief, connected)
    PublishConnection.objects.update(remote_user_id=5, login="sam", capabilities=["edit_posts"])
    _, attempt = sent(owner, brief, connected)
    assert "the user connected now can't see that user's posts" in attempt.error and len(wp.posts) == 1
    PublishConnection.objects.update(capabilities=["edit_posts", "edit_others_posts"])
    assert sent(owner, brief, connected)[0].sent and len(wp.posts) == 1


def test_a_lost_post_edited_in_wordpress_is_still_found(owner, wp, connected, brief):
    """Saving a draft in WordPress moves its date, which is seen in WordPress 7.2."""
    lose_one(owner, wp, brief, connected)
    wp.now += timedelta(hours=3)
    at = wp.now.strftime("%Y-%m-%dT%H:%M:%S")
    wp.posts[0].update(date_gmt=at, modified_gmt=at)
    publication, attempt = sent(owner, brief, connected)
    assert len(wp.posts) == 1 and publication.post_id == wp.posts[0]["id"]
    # Whether it was edited can't be told, so nothing may later take it as untouched.
    assert publication.post_modified is None and attempt.left_out == {"adopted": True}


def test_adopting_a_post_writes_nothing_to_it(owner, wp, connected, brief):
    PublishConnection.objects.update(seo_plugin="rank_math")
    lose_one(owner, wp, brief, connected)
    _, attempt = sent(owner, brief, connected)
    assert attempt.left_out == {"adopted": True, "seo": ["title", "description"]}
    assert not wp.rank_math and len(wp.posts) == 1


def test_what_is_known_of_an_adopted_post_outlives_a_failure(owner, wp, connected, brief):
    lose_one(owner, wp, brief, connected)
    Draft.objects.update(revision=9)
    press(owner, brief, connected)
    attempt = PublishAttempt.objects.latest("created")
    job = Job.objects.filter(kind="publish").latest("created")
    found = {"older": True, "adopted": True}
    PublishAttempt.objects.filter(id=attempt.id).update(post_id=4, left_out=found)
    with transaction.atomic():
        Workspace.objects.select_for_update().get(id=job.workspace_id)
        sending.failed(Job.objects.select_for_update().get(id=job.id))
    attempt.refresh_from_db()
    assert attempt.left_out == {**found, "unchecked": True}


def test_a_hostile_message_is_not_slow():
    from publishing.requests import SignIn

    began = time.monotonic()
    said = posts.Client(ROOT, SignIn("a", PASSWORD))._said({"message": "<" * 2_000_000})
    assert len(said) <= 200 and time.monotonic() - began < 1


def test_nothing_is_made_while_it_cant_look(owner, wp, connected, brief):
    wp.fails("POST", "wp/v2/posts", LOST)
    wp.fails("GET", "wp/v2/posts", web_page(503), times=2, asking=LOOKING)
    sent(owner, brief, connected)
    assert len(wp.calls("POST", r"^wp/v2/posts$")) == 1


def test_a_post_that_isnt_ours_is_not_adopted(owner, wp, workspace, connected, brief):
    title, slug = "Gutters & guards", "best-gutter-guards"
    wp.add_post(title, slug)  # there before
    wp.now += timedelta(minutes=5)
    wp.fails("POST", "wp/v2/posts", lambda: (others(), web_page(502))[1])
    known = {}

    def others():
        wp.add_post(title, slug, author=9)
        wp.add_post("Another title", slug)
        wp.add_post(title, "another-slug")
        known["id"] = wp.add_post(title, slug)["id"]
        other = Brief.objects.create(workspace=workspace, keyword="other", country="AU")
        Publication.objects.create(
            workspace=workspace, brief=other, connection=connected, post_id=known["id"]
        )

    answer = press(owner, brief, connected, as_new=True)
    assert answer.status_code == 202
    work()
    publication = Publication.objects.get(brief=brief)
    assert publication.sent and publication.post_id == wp.posts[-1]["id"] and len(wp.posts) == 6


def test_a_contributors_post_has_no_slug_to_compare(owner, wp, connected, brief):
    wp.contributor = True
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    press(owner, brief, connected, as_new=True)
    work()
    publication = Publication.objects.get()
    assert len(wp.posts) == 1 and publication.sent


def test_a_lost_answer_does_not_make_a_second_image(owner, wp, connected, brief):
    picked = picture(brief, "a.png")
    write(brief, image(f"/api/uploads/{picked.id}", alt="Alt"))
    wp.fails("POST", "wp/v2/media", LOST, after=True)
    wp.fails("POST", r"wp/v2/media/\d+", web_page(502))
    sent(owner, brief, connected)
    assert len(wp.media) == 1 and wp.media[0]["alt_text"] == "Alt" and len(wp.posts) == 1


def test_images_already_sent_are_kept_when_a_later_one_fails(owner, wp, connected, brief):
    one, two = picture(brief, "one.png"), picture(brief, "two.png")
    write(brief, image(f"/api/uploads/{one.id}"), image(f"/api/uploads/{two.id}"))
    wp.fails("POST", "wp/v2/media", refused(200, "x", "x"), times=0)
    original = wp._upload

    def upload(request):
        return (
            web_page(413) if b"two" in request.headers["content-disposition"].encode() else original(request)
        )

    wp._upload = upload
    _, attempt = sent(owner, brief, connected)
    assert "“two.png” is too big" in attempt.error and not wp.posts
    assert [m.upload_id for m in PublishedMedia.objects.all()] == [one.id]

    wp._upload = original
    sent(owner, brief, connected)
    assert len(wp.media) == 2 and len(wp.posts) == 1


def test_an_image_deleted_from_the_library_goes_again(owner, wp, workspace, connected, brief):
    picked = picture(brief, "a.png")
    write(brief, image(f"/api/uploads/{picked.id}"))
    PublishedMedia.objects.create(
        workspace=workspace, upload=picked, connection=connected, media_id=5, address=f"{SITE}/a.png"
    )
    sent(owner, brief, connected)
    assert PublishedMedia.objects.get().media_id == wp.media[0]["id"]


def test_two_presses_send_once(owner, wp, connected, brief):
    assert press(owner, brief, connected).status_code == 202
    again = press(owner, brief, connected)
    assert again.status_code == 409 and "already being sent" in again.json()["detail"]
    work()
    assert len(wp.posts) == 1 and Job.objects.count() == 1


# --- when it doesn't work -------------------------------------------------------------------------

RETRIED = [
    LOST,
    httpx.ConnectError("no route to 10.0.0.1"),
    web_page(502),
    web_page(429),
    refused(500, "internal_server_error", "Fatal"),
    httpx.Response(200, text="<html>", headers={"content-type": "text/html"}),
]


@pytest.mark.parametrize("answer", RETRIED, ids=str)
def test_what_may_work_later_is_tried_three_times(owner, wp, connected, brief, answer):
    wp.fails("GET", "wp/v2/users/me", answer, times=5)
    press(owner, brief, connected)
    waits = []
    for _ in range(3):
        assert jobs.run_next(jobs.SEND_KINDS)
        waiting = Job.objects.filter(status="queued").first()
        if waiting:
            # To the nearest ten: the clock runs on between the two.
            waits.append(round((waiting.run_after - timezone.now()).total_seconds(), -1))
            assert "Trying again soon" in Publication.objects.get().progress
            assert not jobs.run_next(jobs.SEND_KINDS)  # not before its time
            Job.objects.filter(id=waiting.id).update(run_after=timezone.now())
    assert waits == [30, 90] and not Job.objects.filter(status="queued").exists()
    attempt = PublishAttempt.objects.get()
    assert attempt.tries == 3 and "tried 3 times" in attempt.error and "10.0.0.1" not in attempt.error
    assert not Publication.objects.get().sending
    assert len(wp.calls("GET", "users/me")) == 3


FORBIDDEN = refused(403, "rest_cannot_create", "Sorry, you are not allowed")
TERMINAL = [
    ("POST", "wp/v2/posts", FORBIDDEN, "“edit_posts” permission"),
    ("POST", "wp/v2/media", FORBIDDEN, "“upload_files” permission"),
    ("POST", "wp/v2/media", web_page(413), "“a.png” is too big"),
    (
        "POST",
        "wp/v2/media",
        refused(500, "rest_upload_sideload_error", "Not this <b>type</b>."),
        "“a.png”: Not this type .",
    ),
    (
        "POST",
        "wp/v2/posts",
        refused(400, "rest_invalid_param", f"Bad {PASSWORD}"),
        "wouldn't take the post: Bad …",
    ),
    ("POST", "wp/v2/posts", web_page(403), "blocked the post"),
    (
        "GET",
        "wp/v2/users/me",
        httpx.Response(301, headers={"location": "https://b.example/"}),
        "another address",
    ),
]


@pytest.mark.parametrize(("method", "path", "answer", "said"), TERMINAL)
def test_what_wont_work_is_said_at_once(owner, wp, connected, brief, method, path, answer, said):
    picked = picture(brief, "a.png")
    write(brief, image(f"/api/uploads/{picked.id}"))
    wp.fails(method, path, answer)
    publication, attempt = sent(owner, brief, connected)
    assert said in attempt.error and attempt.tries == 1 and not publication.sending
    # Nothing was made, so pressing it again starts clean.
    assert attempt.create_began is None and not wp.posts
    publication, attempt = sent(owner, brief, connected)
    assert publication.sent and len(wp.posts) == 1


def test_a_refused_password_marks_the_connection(owner, wp, connected, brief):
    wp.fails("GET", "wp/v2/users/me", refused(401, "rest_not_logged_in", "You are not logged in."))
    _, attempt = sent(owner, brief, connected)
    assert "Reconnect it" in attempt.error and attempt.tries == 1
    assert owner.get("/api/publishing").json()["connections"][0]["stopped"] == "refused"
    calls = len(wp.requests)
    again = press(owner, brief, connected)
    assert again.status_code == 409 and "Reconnect it" in again.json()["detail"] and len(wp.requests) == calls


def test_a_reconnection_made_meanwhile_is_not_undone(owner, wp, connected, brief):
    def reconnect():
        PublishConnection.objects.update(connected_at=timezone.now())
        return refused(401, "rest_not_logged_in", "You are not logged in.")

    wp.fails("GET", "wp/v2/users/me", reconnect)
    sent(owner, brief, connected)
    assert PublishConnection.objects.get().refused is False
    assert "Reconnect it" in PublishAttempt.objects.get().error


def test_a_password_that_cant_be_read(owner, wp, connected, brief):
    press(owner, brief, connected)
    PublishConnection.objects.update(password_sealed="v1:unreadable")
    work()
    assert "Reconnect it" in PublishAttempt.objects.get().error and not wp.requests


def test_a_category_that_is_gone_is_named(owner, wp, workspace, connected, brief):
    settings = {"post_type": "post", "status": "draft", "categories": [{"id": 9, "name": "Old news"}]}
    Publication.objects.create(workspace=workspace, brief=brief, connection=connected, settings=settings)
    _, attempt = sent(owner, brief, connected)
    assert "category “Old news”" in attempt.error and not wp.posts


def test_a_draft_that_cant_be_sent_as_it_is(owner, wp, workspace, connected, brief):
    other = Brief.objects.create(workspace=workspace, keyword="other", country="AU")
    write(brief, image(f"/api/uploads/{picture(other, 'theirs.png').id}"))
    assert sent(owner, brief, connected)[1].error == sending.LOST_IMAGE
    Draft.objects.update(doc={"type": "doc", "content": [paragraph("No heading.")]})
    assert "needs a heading" in sent(owner, brief, connected)[1].error
    assert not wp.posts and not wp.media
    Draft.objects.update(revision=0)
    assert press(owner, brief, connected).status_code == 409


def test_a_job_that_dies_twice_says_so_and_can_be_sent_again(owner, wp, connected, brief):
    press(owner, brief, connected)
    for _ in range(2):
        jobs.claim()
        Job.objects.update(locked=timezone.now() - timedelta(minutes=5))
        jobs.requeue_stale()
    attempt = PublishAttempt.objects.get()
    assert attempt.error == sending.BROKE and not Publication.objects.get().sending
    assert sent(owner, brief, connected)[0].sent


def test_a_brief_deleted_while_it_is_sent(owner, wp, connected, brief):
    def delete():
        assert send(owner, "delete", f"/api/briefs/{brief.id}").status_code == 204
        return httpx.Response(200, json={"id": 2})

    press(owner, brief, connected)
    wp.fails("GET", "wp/v2/users/me", delete)
    work()
    assert not wp.posts
    assert (Job.objects.get().status, Job.objects.get().result) == ("done", None)


# --- who may --------------------------------------------------------------------------------------


def person(workspace, role: str) -> Client:
    user = User.objects.create_user(f"{role}@example.com", "a-long-password", name=role.title())
    membership = Membership.objects.create(user=user, organisation=workspace.organisation, role="member")
    WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role=role)
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.parametrize(("role", "may"), [("member", True), ("viewer", False), ("guest", False)])
def test_who_can_send(owner, wp, workspace, connected, brief, role, may):
    them = person(workspace, role)
    assert (press(them, brief, connected).status_code == 202) is may
    assert Job.objects.exists() is may


def test_a_share_link_and_a_token_cant_send(owner, wp, workspace, connected, brief):
    link = ShareLink.objects.create(workspace=workspace, brief=brief, can_edit=True)
    nobody = Client()
    assert press(nobody, brief, connected).status_code == 401
    for path in (f"/api/shared/{link.token}/send", f"/api/v1/briefs/{brief.id}/send"):
        assert send(nobody, "post", path, {"connection": str(connected.id)}).status_code in (401, 404, 405)
    assert not Job.objects.exists()


def test_losing_access_stops_a_send_already_queued(owner, wp, workspace, connected, brief):
    them = person(workspace, "member")
    press(them, brief, connected)
    WorkspaceAccess.objects.update(role="viewer")
    work()
    assert PublishAttempt.objects.get().error == sending.NO_ACCESS and not wp.requests


@pytest.mark.parametrize("change", ["removed", "suspended"])
def test_a_site_stopped_part_way_through_is_sent_nothing_more(owner, wp, connected, brief, change):
    def stop():
        if change == "removed":
            PublishConnection.objects.update(password_sealed="", removed=timezone.now())
        else:
            PublishConnection.objects.update(suspended=True)
        return httpx.Response(200, json={"id": 2})

    press(owner, brief, connected)
    wp.fails("GET", "wp/v2/users/me", stop)
    work()
    assert PublishAttempt.objects.get().error == (
        sending.GONE if change == "removed" else sending.STOPPED["access"]
    )
    assert not wp.posts


def test_what_the_editor_is_shown(owner, wp, connected, brief):
    where = f"/api/publishing/briefs/{brief.id}"
    before = owner.get(where).json()
    assert before["publications"] == []
    (choice,) = before["connections"]
    assert (choice["id"], choice["name"], choice["stopped"]) == (str(connected.id), "Live", "")
    waiting = press(owner, brief, connected).json()
    assert waiting["sending"] is True and waiting["progress"] and waiting["post"] is None
    work()
    (after,) = owner.get(where).json()["publications"]
    assert (after["sending"], after["error"]) == (False, "")
    assert after["post"] == {
        "link": wp.posts[0]["link"],
        "status": "draft",
        "date": None,
        "slug": "best-gutter-guards",
        "asked_slug": "best-gutter-guards",
        "linked": False,
        "can_unlink": False,
        "edit_link": f"{SITE}/wp-admin/post.php?post={wp.posts[0]['id']}&action=edit",
    }


def test_the_keywords_slug_is_the_one_the_editor_offers():
    """The same table is read by the editor's own test (frontend/test/slug.test.ts)."""
    table = json.loads((Path(__file__).parent / "fixtures" / "slugs.json").read_text())
    for keyword, slug in table.items():
        assert properties.slug_of(keyword) == slug, keyword
    for long in ("word " * 80, "a" + "𠀀" * 300):
        made = properties.slug_of(long)
        assert len(made) <= 200 and properties.check_slug(made) == made


# --- what the draft's history says (0132) -----------------------------------------------------


def _labels(brief) -> list[list[str]]:
    return [[label["what"] for label in version.labels] for version in history.kept_of(brief)]


def test_what_was_sent_is_kept_and_labelled(owner, wp, connected, brief):
    write(brief, paragraph("The words that went."))
    _, attempt = sent(owner, brief, connected)
    version = DraftVersion.objects.get()
    assert attempt.sent["kept"] == str(version.id) and version.revision == attempt.sent["revision"]
    assert "The words that went." in str(version.doc)
    (label,) = version.labels
    assert (label["what"], label["by"], label["link"]) == ("sent", attempt.user.name, False)
    listed = owner.get(f"/api/briefs/{brief.id}/versions?key=true").json()["versions"]
    assert [row["id"] for row in listed] == [str(version.id)]


def test_a_send_that_is_refused_is_kept_without_the_label(owner, wp, connected, brief):
    write(brief, paragraph("Words."))
    wp.fails("POST", "wp/v2/posts", refused(403, "rest_cannot_create", "No."))
    _, attempt = sent(owner, brief, connected)
    assert attempt.error and not wp.posts
    assert _labels(brief) == [[]]


def test_a_lost_answer_labels_what_reached_the_site_once(owner, wp, connected, brief):
    write(brief, paragraph("Words."))
    wp.fails("POST", "wp/v2/posts", LOST, after=True)
    sent(owner, brief, connected)
    assert len(wp.posts) == 1 and _labels(brief) == [["sent"]]


def test_the_same_words_sent_again_are_one_version(owner, wp, connected, brief):
    write(brief, paragraph("Words."))
    sent(owner, brief, connected)
    sent(owner, brief, connected)
    assert PublishAttempt.objects.filter(error="", finished__isnull=False).count() == 2
    assert _labels(brief) == [["sent"]]


def test_words_saved_during_a_send_are_not_the_ones_labelled(owner, wp, connected, brief, monkeypatch):
    write(brief, paragraph("Sent words."))
    upload_all = sending._upload_all

    def meanwhile(*args):
        write(brief, paragraph("Later words."), revision=Draft.objects.get(brief=brief).revision + 1)
        return upload_all(*args)

    monkeypatch.setattr(sending, "_upload_all", meanwhile)
    sent(owner, brief, connected)
    version = DraftVersion.objects.get()
    assert "Sent words." in str(version.doc) and "Later words." not in str(version.doc)
    assert _labels(brief) == [["sent"]]


def test_a_send_cut_off_after_the_post_was_made_is_still_labelled(owner, wp, connected, brief, monkeypatch):
    write(brief, paragraph("Words."))

    def stop(sending_, text):
        if text == "Checking the post":
            raise jobs.JobFailed("Stopped.")

    monkeypatch.setattr(sending, "_say", stop)
    sent(owner, brief, connected)
    assert len(wp.posts) == 1 and _labels(brief) == [["sent"]]


def test_a_send_does_not_move_a_version_in_the_list(owner, wp, connected, brief):
    then = timezone.now() - timedelta(days=3)
    write(brief, paragraph("Words."), saved_at=then)
    sent(owner, brief, connected)
    assert history.shown_at(DraftVersion.objects.get()) == then
