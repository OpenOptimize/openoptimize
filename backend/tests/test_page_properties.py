"""A draft's page properties (docs/decisions/0054): slug, excerpt and featured image are saved
with the draft, kept when left out, checked, copied by Duplicate and never read by the scorer."""

import uuid

import pytest
from django.test import Client
from django.utils import timezone

from accounts.models import User, Workspace, WorkspaceAccess
from briefs import sample
from briefs.models import Brief, Draft, Upload
from engine import scorer
from publicapi.models import ApiToken

from .helpers import DOC, OWNER, member_of, send, without_workspace_keys
from .test_publicapi import make_workspace
from .test_uploads import PNG, put
from .test_workspace_export_delete import _export

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def ready(owner):
    workspace = Workspace.objects.get()
    user = User.objects.get(email=OWNER["email"].lower())
    brief, _ = sample.install(workspace, user)
    return {"client": owner, "workspace": workspace, "user": user, "brief": brief}


def _draft(client: Client, brief) -> dict:
    return client.get(f"/api/briefs/{brief.id}").json()["draft"]


def _save(client: Client, brief, body: dict | None = None, **extra):
    current = _draft(client, brief)
    payload = {"doc": current["doc"], "revision": current["revision"], **(body or {}), **extra}
    return send(client, "put", f"/api/briefs/{brief.id}/draft", payload)


def _image(client: Client, brief) -> dict:
    made = put(client, f"/api/briefs/{brief.id}/uploads", PNG)
    assert made.status_code == 201, made.content
    return made.json()


def _doc_with(src: str, alt: str = "") -> dict:
    return {
        "type": "doc",
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "Feed the starter."}]},
            {"type": "image", "attrs": {"src": src, "alt": alt}},
        ],
    }


# --- defaults and the round trip ---------------------------------------------------


def test_a_new_draft_has_no_slug_no_excerpt_and_the_first_image(ready):
    draft = _draft(ready["client"], ready["brief"])
    assert draft["slug"] == ""
    assert draft["properties"] == {
        "excerpt": "",
        "featured": {"mode": "first", "image": None, "alt": "", "resolved": None},
        "social": {
            "title": "",
            "description": "",
            "image": {"mode": "featured", "image": None, "resolved": None},
        },
    }


def test_every_property_round_trips(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    sent = {
        "seo_title": "Best sourdough starter",
        "slug": "best-sourdough-starter",
        "properties": {
            "excerpt": "How to keep a starter alive.",
            "featured": {"mode": "chosen", "image": image["id"], "alt": "A jar of starter"},
        },
    }
    saved = _save(client, brief, sent)
    assert saved.status_code == 200, saved.content
    # The answer says what was stored, so a writer never has to read it back.
    assert saved.json()["slug"] == "best-sourdough-starter"
    assert saved.json()["properties"]["featured"]["resolved"] == {
        "id": image["id"],
        "url": image["url"],
        "alt": "A jar of starter",
    }

    draft = _draft(client, brief)
    assert draft["slug"] == "best-sourdough-starter"
    assert draft["properties"]["excerpt"] == "How to keep a starter alive."
    assert draft["properties"]["featured"] == {
        "mode": "chosen",
        "image": image["id"],
        "alt": "A jar of starter",
        "resolved": {"id": image["id"], "url": image["url"], "alt": "A jar of starter"},
    }


def test_a_save_that_leaves_a_property_out_keeps_it(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    first = {
        "slug": "kept",
        "properties": {
            "excerpt": "Kept",
            "featured": {"mode": "chosen", "image": image["id"], "alt": "Kept alt"},
        },
    }
    assert _save(client, brief, first).status_code == 200
    before = _draft(client, brief)

    # Text only, an empty properties object, and a featured object that names nothing.
    for body in ({}, {"properties": {}}, {"properties": {"featured": {}}}):
        assert _save(client, brief, body).status_code == 200
        after = _draft(client, brief)
        assert after["slug"] == "kept"
        assert after["properties"] == before["properties"]

    # One key inside featured changes that key only.
    assert _save(client, brief, {"properties": {"featured": {"alt": "New alt"}}}).status_code == 200
    featured = _draft(client, brief)["properties"]["featured"]
    assert featured["alt"] == "New alt" and featured["mode"] == "chosen" and featured["image"] == image["id"]

    # An empty string clears: left out and empty are different.
    assert _save(client, brief, {"slug": "", "properties": {"excerpt": ""}}).status_code == 200
    draft = _draft(client, brief)
    assert draft["slug"] == "" and draft["properties"]["excerpt"] == ""


def test_a_property_change_counts_as_an_edit_since_done(ready):
    client, brief = ready["client"], ready["brief"]
    assert send(client, "put", f"/api/briefs/{brief.id}/done", {"done": True}).status_code == 200
    assert _draft(client, brief)["done"]["edited_since"] is False
    assert _save(client, brief, {"slug": "after-done"}).status_code == 200
    assert _draft(client, brief)["done"]["edited_since"] is True


def test_properties_save_with_the_revision_and_a_stale_tab_is_refused(ready):
    client, brief = ready["client"], ready["brief"]
    stale = _draft(client, brief)["revision"]
    assert _save(client, brief, {"slug": "one"}).status_code == 200
    refused = send(
        client, "put", f"/api/briefs/{brief.id}/draft", {"doc": DOC, "revision": stale, "slug": "two"}
    )
    assert refused.status_code == 409
    assert _draft(client, brief)["slug"] == "one"


# --- the slug ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "slug",
    ["best-gutter-guards", "a", "2027-guide", "café-guide", "cómo-hacer-pan", "パン-レシピ", "मसाला-चाय"],
)
def test_a_slug_in_lower_case_letters_digits_and_hyphens_is_kept_as_typed(ready, slug):
    assert _save(ready["client"], ready["brief"], {"slug": slug}).status_code == 200
    assert _draft(ready["client"], ready["brief"])["slug"] == slug


@pytest.mark.parametrize(
    "slug",
    [
        "Best-Guards",
        "has space",
        "under_score",
        "double--hyphen",
        "-leading",
        "trailing-",
        "slash/path",
        "dot.dot",
        "x" * 201,
    ],
)
def test_a_bad_slug_is_not_saved_and_says_why_but_the_rest_of_the_draft_is(ready, slug):
    client, brief = ready["client"], ready["brief"]
    assert _save(client, brief, {"slug": "kept-slug"}).status_code == 200
    before = _draft(client, brief)
    doc = _doc_with("https://example.com/pic.png", "A picture")
    sent = _save(
        client,
        brief,
        {"slug": slug, "doc": doc, "seo_title": "Kept title", "description": "Kept description"},
    )
    assert sent.status_code == 200
    body = sent.json()
    # The slug it had stays, and the answer names the slug and says why.
    assert body["slug"] == "kept-slug"
    assert "slug" in body["slug_note"].lower()
    # The text, title and description went through, in a new revision.
    assert body["revision"] == before["revision"] + 1
    after = _draft(client, brief)
    assert (after["doc"], after["seo_title"], after["description"], after["slug"]) == (
        doc,
        "Kept title",
        "Kept description",
        "kept-slug",
    )
    # A slug that is fine carries no note.
    assert _save(client, brief, {"slug": "new-slug"}).json()["slug_note"] is None


def test_a_slug_of_exactly_200_characters_is_allowed(ready):
    assert _save(ready["client"], ready["brief"], {"slug": "a" * 200}).status_code == 200


# --- the featured image ------------------------------------------------------------


def test_the_first_image_in_the_draft_is_worked_out_for_the_reader(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    assert _save(client, brief, {"doc": _doc_with(image["url"], "Starter in a jar")}).status_code == 200
    featured = _draft(client, brief)["properties"]["featured"]
    assert featured["mode"] == "first" and featured["image"] is None
    assert featured["resolved"] == {"id": image["id"], "url": image["url"], "alt": "Starter in a jar"}

    # The writer's own alt wins over the image's.
    assert _save(client, brief, {"properties": {"featured": {"alt": "Mine"}}}).status_code == 200
    assert _draft(client, brief)["properties"]["featured"]["resolved"]["alt"] == "Mine"

    # An image from another site is shown as it is, with no upload behind it.
    other = _doc_with("https://example.com/pic.png", "Elsewhere")
    assert _save(client, brief, {"doc": other, "properties": {"featured": {"alt": ""}}}).status_code == 200
    resolved = _draft(client, brief)["properties"]["featured"]["resolved"]
    assert resolved == {"id": None, "url": "https://example.com/pic.png", "alt": "Elsewhere"}


def test_the_brief_lists_its_own_images_the_draft_shows_or_has_chosen_and_no_other(ready):
    client, brief = ready["client"], ready["brief"]
    other = Brief.objects.get(id=send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).json()["id"])
    shown, hidden, elsewhere = _image(client, brief), _image(client, brief), _image(client, other)
    doc = _doc_with(shown["url"])
    doc["content"].append({"type": "image", "attrs": {"src": elsewhere["url"], "alt": ""}})
    assert _save(client, brief, {"doc": doc}).status_code == 200
    assert client.get(f"/api/briefs/{brief.id}").json()["draft_images"] == [shown["id"]]
    # Chosen but not in the text, it counts too; an upload that is neither does not.
    chosen = {"properties": {"featured": {"mode": "chosen", "image": hidden["id"]}}}
    assert _save(client, brief, chosen).status_code == 200
    assert client.get(f"/api/briefs/{brief.id}").json()["draft_images"] == sorted([shown["id"], hidden["id"]])


def test_none_means_no_image_even_when_the_draft_has_one(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    assert _save(client, brief, {"doc": _doc_with(image["url"])}).status_code == 200
    assert _save(client, brief, {"properties": {"featured": {"mode": "none"}}}).status_code == 200
    featured = _draft(client, brief)["properties"]["featured"]
    assert featured["mode"] == "none" and featured["resolved"] is None


def test_a_chosen_image_has_to_be_an_image_of_this_brief(ready):
    client, brief = ready["client"], ready["brief"]
    other = Brief.objects.get(id=send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).json()["id"])
    elsewhere = _image(client, other)
    refused = _save(client, brief, {"properties": {"featured": {"mode": "chosen", "image": elsewhere["id"]}}})
    assert refused.status_code == 400 and "image" in refused.json()["detail"].lower()
    missing = "00000000-0000-4000-8000-000000000000"
    assert (
        _save(client, brief, {"properties": {"featured": {"mode": "chosen", "image": missing}}}).status_code
        == 400
    )
    assert _draft(client, brief)["properties"]["featured"]["mode"] == "first"


def test_chosen_needs_an_image_and_an_image_needs_chosen(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    assert _save(client, brief, {"properties": {"featured": {"mode": "chosen"}}}).status_code == 400
    for mode in ("first", "none"):
        sent = {"properties": {"featured": {"mode": mode, "image": image["id"]}}}
        assert _save(client, brief, sent).status_code == 400
    # Only an image, while the mode is "first": the same refusal.
    assert _save(client, brief, {"properties": {"featured": {"image": image["id"]}}}).status_code == 400
    assert _draft(client, brief)["properties"]["featured"]["image"] is None


def test_going_back_to_first_or_none_lets_go_of_the_chosen_image(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    choose = {"properties": {"featured": {"mode": "chosen", "image": image["id"]}}}
    assert _save(client, brief, choose).status_code == 200
    assert Draft.objects.get(brief=brief).featured_upload_id is not None
    assert _save(client, brief, {"properties": {"featured": {"mode": "first"}}}).status_code == 200
    assert Draft.objects.get(brief=brief).featured_upload_id is None
    # The upload itself stays: it may be in the text.
    assert Upload.objects.filter(id=image["id"]).exists()


def test_deleting_the_chosen_upload_puts_the_draft_back_to_first(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    choose = {"properties": {"featured": {"mode": "chosen", "image": image["id"], "alt": "Jar"}}}
    assert _save(client, brief, choose).status_code == 200
    Upload.objects.filter(id=image["id"]).delete()
    draft = Draft.objects.get(brief=brief)
    assert draft.featured_mode == "first" and draft.featured_upload_id is None
    featured = _draft(client, brief)["properties"]["featured"]
    assert featured["mode"] == "first" and featured["image"] is None


# --- the score never reads them ----------------------------------------------------


def test_the_scorer_is_given_the_same_input_with_or_without_properties(ready, monkeypatch):
    client, brief = ready["client"], ready["brief"]
    calls = []
    real = scorer.score_doc

    def spy(*args, **kwargs):
        calls.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(scorer, "score_doc", spy)
    image = _image(client, brief)
    plain = _save(client, brief, {"seo_title": "Title", "description": "Description"})
    full = _save(
        client,
        brief,
        {
            "slug": "a-slug",
            "properties": {
                "excerpt": "Words words",
                "featured": {"mode": "chosen", "image": image["id"], "alt": "Alt"},
            },
        },
    )
    assert plain.status_code == full.status_code == 200
    assert len(calls) == 2 and calls[0] == calls[1]
    assert plain.json()["score"] == full.json()["score"]


# --- share links -------------------------------------------------------------------


def _link(client: Client, brief, can_edit: bool = True) -> str:
    made = send(client, "post", f"/api/briefs/{brief.id}/links", {"can_edit": can_edit})
    assert made.status_code == 201, made.content
    return made.json()["token"]


def test_a_writing_link_edits_properties_and_a_view_only_link_reads_them(ready):
    client, brief = ready["client"], ready["brief"]
    writer, viewer = Client(), Client()
    token, view_token = _link(client, brief), _link(client, brief, can_edit=False)

    shown = writer.get(f"/api/shared/{token}").json()["draft"]
    body = {
        "doc": shown["doc"],
        "revision": shown["revision"],
        "slug": "from-a-writer",
        "properties": {"excerpt": "Hi"},
    }
    saved = writer.put(f"/api/shared/{token}/draft", body, content_type="application/json")
    assert saved.status_code == 200, saved.content
    assert saved.json()["slug"] == "from-a-writer"

    seen = viewer.get(f"/api/shared/{view_token}").json()["draft"]
    assert seen["slug"] == "from-a-writer" and seen["properties"]["excerpt"] == "Hi"
    refused = viewer.put(
        f"/api/shared/{view_token}/draft",
        {"doc": seen["doc"], "revision": seen["revision"], "slug": "nope"},
        content_type="application/json",
    )
    assert refused.status_code == 403
    assert "slug" in refused.json()["detail"] and "slug was not saved" in refused.json()["detail"]
    assert Draft.objects.get(brief=brief).slug == "from-a-writer"


def test_a_chosen_image_loads_for_a_writers_copy_even_when_the_text_does_not_show_it(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    choose = {"properties": {"featured": {"mode": "chosen", "image": image["id"]}}}
    assert _save(client, brief, choose).status_code == 200
    token = _link(client, brief)
    shown = Client().get(f"/api/shared/{token}").json()
    assert image["id"] in shown["images"]


# --- duplicate, export and delete --------------------------------------------------


def test_a_duplicate_keeps_the_properties_and_its_own_copy_of_a_chosen_image(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    sent = {
        "slug": "starter",
        "properties": {
            "excerpt": "Copied",
            "featured": {"mode": "chosen", "image": image["id"], "alt": "Jar"},
        },
    }
    assert _save(client, brief, sent).status_code == 200
    made = send(client, "post", f"/api/briefs/{brief.id}/duplicate", {})
    assert made.status_code == 201, made.content
    copy = made.json()["draft"]
    assert copy["slug"] == "starter" and copy["properties"]["excerpt"] == "Copied"
    featured = copy["properties"]["featured"]
    assert featured["mode"] == "chosen" and featured["alt"] == "Jar"
    # Images belong to one brief: the copy has its own, under a new id.
    assert featured["image"] and featured["image"] != image["id"]
    assert str(Upload.objects.get(id=featured["image"]).brief_id) == made.json()["id"]
    assert Upload.objects.filter(id=image["id"], brief=brief).exists()


def test_the_workspace_export_carries_the_properties(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    sent = {
        "slug": "exported",
        "properties": {"excerpt": "In the export", "featured": {"mode": "chosen", "image": image["id"]}},
    }
    assert _save(client, brief, sent).status_code == 200
    files, _ = _export(client)
    import json

    rows = json.loads(files["drafts.json"])
    mine = next(r for r in rows if r["brief"] == str(brief.id))
    assert mine["slug"] == "exported" and mine["excerpt"] == "In the export"
    assert mine["featured_mode"] == "chosen" and mine["featured_upload"] == image["id"]


def test_deleting_a_brief_with_a_chosen_image_works(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    choose = {"properties": {"featured": {"mode": "chosen", "image": image["id"]}}}
    assert _save(client, brief, choose).status_code == 200
    assert send(client, "delete", f"/api/briefs/{brief.id}").status_code == 204
    assert not Upload.objects.filter(id=image["id"]).exists()


# --- the public API ----------------------------------------------------------------


def _v1(secret: str, method: str, path: str, body: dict | None = None):
    c = Client()
    headers = {"Authorization": f"Bearer {secret}"}
    if method == "get":
        return c.get(path, headers=headers)
    return getattr(c, method)(path, data=body, content_type="application/json", headers=headers)


def test_the_public_api_reads_and_saves_every_property(ready):
    brief = ready["brief"]
    _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    path = f"/api/v1/briefs/{brief.id}/draft"
    read = _v1(secret, "get", path)
    assert read.status_code == 200, read.content
    first = read.json()
    assert first["slug"] == "" and first["properties"]["featured"]["mode"] == "first"

    sent = {
        "doc": first["doc"],
        "revision": first["revision"],
        "slug": "from-the-api",
        "properties": {"excerpt": "Short", "featured": {"mode": "none", "alt": "Nothing"}},
    }
    saved = _v1(secret, "put", path, sent)
    assert saved.status_code == 200, saved.content
    assert saved.json()["revision"] == first["revision"] + 1
    after = _v1(secret, "get", path).json()
    assert after["slug"] == "from-the-api"
    assert after["properties"] == {
        "excerpt": "Short",
        "featured": {"mode": "none", "image": None, "alt": "Nothing", "resolved": None},
        "social": {
            "title": "",
            "description": "",
            "image": {"mode": "featured", "image": None, "resolved": None},
        },
    }
    # The title and description were left out, so they are kept.
    assert after["seo_title"] == first["seo_title"] and after["description"] == first["description"]

    # The same properties through the app.
    assert _draft(ready["client"], brief)["slug"] == "from-the-api"


def test_the_public_api_refuses_a_stale_revision_a_bad_slug_and_another_briefs_image(ready):
    brief = ready["brief"]
    _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    path = f"/api/v1/briefs/{brief.id}/draft"
    current = _v1(secret, "get", path).json()
    base = {"doc": current["doc"], "revision": current["revision"]}
    assert _v1(secret, "put", path, {**base, "revision": current["revision"] + 5}).status_code == 409
    # A slug that is refused is not saved, and the answer says so; the rest of the save stands.
    bad = _v1(secret, "put", path, {**base, "slug": "Not Valid"})
    assert bad.status_code == 200 and bad.json()["slug"] == "" and "slug" in bad.json()["slug_note"].lower()
    current = _v1(secret, "get", path).json()
    assert current["revision"] == base["revision"] + 1
    base = {"doc": current["doc"], "revision": current["revision"]}
    other = Brief.objects.get(
        id=send(ready["client"], "post", f"/api/briefs/{brief.id}/duplicate", {}).json()["id"]
    )
    elsewhere = _image(ready["client"], other)
    sent = {**base, "properties": {"featured": {"mode": "chosen", "image": elsewhere["id"]}}}
    assert _v1(secret, "put", path, sent).status_code == 400
    assert Draft.objects.get(brief=brief).revision == current["revision"]


def test_a_token_of_someone_who_cannot_write_reads_but_does_not_save(ready):
    brief, workspace = ready["brief"], ready["workspace"]
    viewer = User.objects.create_user("viewer@example.com", "a long enough passphrase", name="Vee")
    member = member_of(viewer, workspace.organisation, "member")
    WorkspaceAccess.objects.filter(membership=member, workspace=workspace).update(role="viewer")
    _, secret = ApiToken.issue(workspace, "viewer token", viewer)
    path = f"/api/v1/briefs/{brief.id}/draft"
    seen = _v1(secret, "get", path)
    assert seen.status_code == 200
    refused = _v1(
        secret, "put", path, {"doc": seen.json()["doc"], "revision": seen.json()["revision"], "slug": "no"}
    )
    assert refused.status_code == 403
    assert "slug" in refused.json()["detail"]
    assert Draft.objects.get(brief=brief).slug == ""


def test_a_revoked_token_saves_nothing_and_another_workspace_sees_nothing(ready):
    brief = ready["brief"]
    token, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    path = f"/api/v1/briefs/{brief.id}/draft"
    current = _v1(secret, "get", path).json()
    body = {"doc": current["doc"], "revision": current["revision"], "slug": "late"}
    other, person = make_workspace("bravo@example.com")
    _, theirs = ApiToken.issue(other, "bravo", person)
    assert _v1(theirs, "get", path).status_code == 404
    assert _v1(theirs, "put", path, body).status_code == 404
    token.revoked = timezone.now()
    token.save(update_fields=["revoked"])
    assert _v1(secret, "put", path, body).status_code in (401, 403)
    assert Draft.objects.get(brief=brief).slug == ""


# --- review fixes ------------------------------------------------------------------


@pytest.mark.parametrize("slug", ["½", "\u0301", "a-\u0301b", "x-½", "a\u0378b"])
def test_a_slug_needs_letters_or_digits_not_other_numbers_or_a_lone_mark(ready, slug):
    # "\u0378" is a code point no Unicode version has assigned: the stand-in for a letter added in a
    # version newer than the backend's Python, which a current browser accepts and this refuses.
    saved = _save(ready["client"], ready["brief"], {"slug": slug})
    assert saved.status_code == 200 and saved.json()["slug"] == "" and saved.json()["slug_note"]


def test_an_excerpt_or_alt_with_a_null_character_is_refused_not_a_server_error(ready):
    client, brief = ready["client"], ready["brief"]
    assert _save(client, brief, {"properties": {"excerpt": "a\u0000b"}}).status_code == 400
    assert _save(client, brief, {"properties": {"featured": {"alt": "a\u0000b"}}}).status_code == 400


def test_a_chosen_image_takes_its_alt_text_from_the_draft_when_none_was_set(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    sent = {
        "doc": _doc_with(image["url"], "Starter in a jar"),
        "properties": {"featured": {"mode": "chosen", "image": image["id"]}},
    }
    assert _save(client, brief, sent).status_code == 200
    assert _draft(client, brief)["properties"]["featured"]["resolved"]["alt"] == "Starter in a jar"


def test_the_first_image_never_repeats_a_key_or_link_token_an_old_draft_kept(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    stored = _doc_with(f"{image['outside']}")
    Draft.objects.filter(brief=brief).update(doc=stored)
    featured = _draft(client, brief)["properties"]["featured"]
    assert featured["resolved"]["url"] == image["url"]
    assert Upload.objects.get(id=image["id"]).key not in str(featured)


def test_a_draft_filed_under_another_workspace_is_never_read_through_the_brief(ready):
    brief = ready["brief"]
    other, _ = make_workspace("bravo@example.com")
    with without_workspace_keys("briefs_draft"):
        Draft.objects.filter(brief=brief).update(workspace=other)
        _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
        assert _v1(secret, "get", f"/api/v1/briefs/{brief.id}/draft").status_code == 404


def test_the_chosen_image_reset_leaves_a_draft_that_switched_meanwhile(ready):
    from briefs.models import reset_featured

    client, brief = ready["client"], ready["brief"]
    first, second = _image(client, brief), _image(client, brief)
    choose = lambda image: {"properties": {"featured": {"mode": "chosen", "image": image["id"]}}}  # noqa: E731
    assert _save(client, brief, choose(first)).status_code == 200
    stale = [Draft.objects.get(brief=brief)]
    assert _save(client, brief, choose(second)).status_code == 200
    reset_featured(None, Draft._meta.get_field("featured_upload"), stale, "default")
    draft = Draft.objects.get(brief=brief)
    assert str(draft.featured_upload_id) == second["id"] and draft.featured_mode == "chosen"


def test_the_public_brief_never_shows_a_draft_filed_under_another_workspace(ready):
    brief = ready["brief"]
    other, _ = make_workspace("bravo2@example.com")
    assert _save(ready["client"], brief, {"slug": "mine", "properties": {"excerpt": "Hi"}}).status_code == 200
    with without_workspace_keys("briefs_draft"):
        Draft.objects.filter(brief=brief).update(workspace=other)
        _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
        got = _v1(secret, "get", f"/api/v1/briefs/{brief.id}").json()
        assert got["slug"] == "" and got["properties"] is None and got["words"] == 0


def test_the_public_brief_resolves_an_old_absolute_image_address_as_the_draft_does(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    Draft.objects.filter(brief=brief).update(doc=_doc_with(f"http://testserver{image['url']}"))
    _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    got = _v1(secret, "get", f"/api/v1/briefs/{brief.id}").json()
    assert got["properties"]["featured"]["resolved"]["id"] == image["id"]


def test_a_duplicate_copies_an_image_the_text_and_the_featured_image_share_only_once(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    sent = {
        "doc": _doc_with(image["url"]),
        "properties": {"featured": {"mode": "chosen", "image": image["id"]}},
    }
    assert _save(client, brief, sent).status_code == 200
    Brief.objects.filter(id=brief.id).update(writer_brief=_doc_with(image["url"]))
    made = send(client, "post", f"/api/briefs/{brief.id}/duplicate", {})
    assert made.status_code == 201, made.content
    assert Upload.objects.filter(brief_id=made.json()["id"]).count() == 1
    assert made.json()["draft"]["properties"]["featured"]["image"] in {
        str(u.id) for u in Upload.objects.filter(brief_id=made.json()["id"])
    }


def test_the_public_brief_carries_the_slug_and_properties(ready):
    brief = ready["brief"]
    _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    assert (
        _save(ready["client"], brief, {"slug": "in-the-brief", "properties": {"excerpt": "Hi"}}).status_code
        == 200
    )
    got = _v1(secret, "get", f"/api/v1/briefs/{brief.id}").json()
    assert got["slug"] == "in-the-brief" and got["properties"]["excerpt"] == "Hi"


# --- round three -------------------------------------------------------------------


def test_a_duplicate_refuses_a_draft_filed_under_another_workspace(ready):
    client, brief = ready["client"], ready["brief"]
    other, _ = make_workspace("bravo3@example.com")
    assert _save(client, brief, {"slug": "mine", "properties": {"excerpt": "Hi"}}).status_code == 200
    with without_workspace_keys("briefs_draft"):
        Draft.objects.filter(brief=brief).update(workspace=other)
        assert send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).status_code == 404


def test_a_featured_reset_leaves_a_draft_filed_under_another_workspace(ready):
    from briefs.models import reset_featured

    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    choose = {"properties": {"featured": {"mode": "chosen", "image": image["id"]}}}
    assert _save(client, brief, choose).status_code == 200
    other, _ = make_workspace("bravo4@example.com")
    with without_workspace_keys("briefs_draft"):
        Draft.objects.filter(brief=brief).update(workspace=other)
        reset_featured(
            None, Draft._meta.get_field("featured_upload"), [Draft._base_manager.get(brief=brief)], "default"
        )
        assert Draft._base_manager.get(brief=brief).featured_mode == "chosen"


def test_an_upload_delete_and_the_featured_reset_land_together(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    choose = {"properties": {"featured": {"mode": "chosen", "image": image["id"]}}}
    assert _save(client, brief, choose).status_code == 200
    Upload.objects.get(id=image["id"]).delete()
    draft = Draft.objects.get(brief=brief)
    assert draft.featured_upload_id is None and draft.featured_mode == "first"


def test_the_public_api_gives_an_uploaded_image_an_address_a_token_can_open(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    choose = {"properties": {"featured": {"mode": "chosen", "image": image["id"]}}}
    assert _save(client, brief, choose).status_code == 200
    _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    resolved = _v1(secret, "get", f"/api/v1/briefs/{brief.id}/draft").json()["properties"]["featured"][
        "resolved"
    ]
    assert resolved["url"] == f"/api/v1/uploads/{image['id']}"
    opened = _v1(secret, "get", resolved["url"])
    assert opened.status_code == 200 and opened["Content-Type"].startswith("image/")
    assert _v1(secret, "get", f"/api/v1/uploads/{uuid.uuid4()}").status_code == 404


def test_the_first_image_skips_one_whose_upload_is_gone(ready):
    client, brief = ready["client"], ready["brief"]
    gone, kept = _image(client, brief), _image(client, brief)
    doc = _doc_with(gone["url"], "Gone")
    doc["content"].append(_doc_with(kept["url"], "Kept")["content"][1])
    assert _save(client, brief, {"doc": doc}).status_code == 200
    Upload.objects.filter(id=gone["id"]).delete()
    resolved = _draft(client, brief)["properties"]["featured"]["resolved"]
    assert resolved["id"] == kept["id"] and resolved["alt"] == "Kept"


# --- follow-up -----------------------------------------------------------------------


def test_a_queryset_upload_delete_resets_the_featured_image_with_it(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    choose = {"properties": {"featured": {"mode": "chosen", "image": image["id"]}}}
    assert _save(client, brief, choose).status_code == 200
    Upload.objects.filter(id=image["id"]).delete()
    draft = Draft.objects.get(brief=brief)
    assert draft.featured_upload_id is None and draft.featured_mode == "first"
    assert not Upload.objects.filter(id=image["id"]).exists()


def test_the_address_the_public_api_gives_an_image_is_one_of_this_installs_images(ready):
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    sent = {"doc": _doc_with(f"/api/v1/uploads/{image['id']}"), "revision": _draft(client, brief)["revision"]}
    assert _v1(secret, "put", f"/api/v1/briefs/{brief.id}/draft", sent).status_code == 200
    stored = Draft.objects.get(brief=brief).doc
    assert stored["content"][1]["attrs"]["src"] == f"/api/uploads/{image['id']}"
    resolved = _v1(secret, "get", f"/api/v1/briefs/{brief.id}/draft").json()["properties"]["featured"][
        "resolved"
    ]
    assert resolved["id"] == image["id"]


def test_a_duplicate_copies_the_source_as_it_is_once_locked(ready, monkeypatch):
    # A writer-brief save that lands after the duplicate read the brief but before it locked it
    # is part of the copy: the copy is made from the locked row.
    from briefs import api as briefs_api

    client, brief = ready["client"], ready["brief"]
    real = briefs_api.groups.snapshot

    def snapshot_then_change(source):
        out = real(source)
        Brief.objects.filter(id=source.id).update(target=77)
        return out

    monkeypatch.setattr(briefs_api.groups, "snapshot", snapshot_then_change)
    made = send(client, "post", f"/api/briefs/{brief.id}/duplicate", {})
    assert made.status_code == 201, made.content
    assert Brief.objects.get(id=made.json()["id"]).target == 77


def test_a_duplicate_asks_to_try_again_if_the_brief_was_refiled_meanwhile(ready, monkeypatch):
    from briefs import api as briefs_api
    from briefs.models import Folder

    client, brief = ready["client"], ready["brief"]
    folder = Folder.objects.create(workspace=ready["workspace"], name="Late")
    real = briefs_api.groups.snapshot
    calls = []

    def snapshot_then_refile(source):
        out = real(source)
        if not calls:
            Brief.objects.filter(id=source.id).update(folder=folder)
        calls.append(1)
        return out

    monkeypatch.setattr(briefs_api.groups, "snapshot", snapshot_then_refile)
    assert send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).status_code == 409
