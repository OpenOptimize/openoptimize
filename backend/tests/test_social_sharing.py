"""How a page looks when it is shared (docs/decisions/0120): a title, description and image saved
with the draft, blank until someone wants something else than the page's own."""

import json

import pytest
from django.test import Client

from briefs.models import Brief, Draft, Upload
from engine import scorer
from publicapi.models import ApiToken

from .helpers import send, without_workspace_keys
from .test_page_properties import _doc_with, _draft, _image, _link, _save, _v1, ready  # noqa: F401
from .test_publicapi import make_workspace
from .test_workspace_export_delete import _export

pytestmark = pytest.mark.django_db(transaction=True)


def _social(client: Client, brief) -> dict:
    return _draft(client, brief)["properties"]["social"]


def _set(client: Client, brief, **social):
    return _save(client, brief, {"properties": {"social": social}})


def _choose(image: dict) -> dict:
    return {"mode": "chosen", "image": image["id"]}


def test_every_field_round_trips_and_one_left_out_is_kept(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    saved = _set(client, brief, title="Share me", description="Go on", image=_choose(image))
    assert saved.status_code == 200, saved.content
    whole = {
        "title": "Share me",
        "description": "Go on",
        "image": {
            "mode": "chosen",
            "image": image["id"],
            "resolved": {"id": image["id"], "url": image["url"], "alt": ""},
        },
    }
    assert saved.json()["properties"]["social"] == _social(client, brief) == whole
    for properties in ({}, {"social": {}}, {"social": {"image": {}}}, {"excerpt": "Other"}):
        assert _save(client, brief, {"properties": properties}).status_code == 200
        assert _social(client, brief) == whole
    # Empty clears, and only what was named.
    assert _set(client, brief, title="").status_code == 200
    assert _social(client, brief) == whole | {"title": ""}


def test_blank_uses_the_featured_image(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    _save(client, brief, {"doc": _doc_with(image["url"], "A jar")})
    properties = _draft(client, brief)["properties"]
    assert properties["social"]["image"]["mode"] == "featured"
    assert properties["social"]["image"]["resolved"] == properties["featured"]["resolved"] is not None
    # With an image of its own, whatever becomes of the featured one.
    own = _image(client, brief)
    _save(client, brief, {"properties": {"featured": {"mode": "none"}, "social": {"image": _choose(own)}}})
    assert _social(client, brief)["image"]["resolved"]["id"] == own["id"]
    assert _draft(client, brief)["properties"]["featured"]["resolved"] is None


@pytest.mark.parametrize(
    "social",
    [
        {"image": {"mode": "chosen"}},
        {"image": {"mode": "featured", "image": "00000000-0000-4000-8000-000000000000"}},
        {"image": {"mode": "chosen", "image": "00000000-0000-4000-8000-000000000000"}},
        {"title": "a\u0000b"},
        {"description": "a\u0000b"},
    ],
)
def test_what_cannot_be_kept_is_refused(ready, social):  # noqa: F811
    assert _set(ready["client"], ready["brief"], **social).status_code == 400


def test_spaces_around_the_text_are_dropped(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    _set(client, brief, title="  Share me ", description=" \n ")
    draft = Draft._base_manager.get(brief=brief)
    assert (draft.social_title, draft.social_description) == ("Share me", "")


def test_too_long_or_an_unknown_mode_is_refused(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    for social in ({"title": "t" * 301}, {"description": "d" * 1001}, {"image": {"mode": "none"}}):
        assert _set(client, brief, **social).status_code == 422
    assert _set(client, brief, title="t" * 300, description="d" * 1000).status_code == 200


def test_an_image_of_another_brief_or_workspace_is_refused(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    copy = Brief.objects.get(id=send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).json()["id"])
    other, _ = make_workspace("bravo@example.com")
    theirs = Brief.objects.create(workspace=other, keyword="x", country="AU")
    foreign = Upload.objects.create(
        workspace=other, brief=theirs, name="a.png", kind="image/png", size=1, data=b"x"
    )
    for image in (_image(client, copy), {"id": str(foreign.id)}):
        refused = _set(client, brief, image=_choose(image))
        assert refused.status_code == 400 and "social image" in refused.json()["detail"]
    assert Draft.objects.get(brief=brief).social_upload_id is None


def test_the_scorer_never_sees_them(ready, monkeypatch):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    calls, real = [], scorer.score_doc
    monkeypatch.setattr(scorer, "score_doc", lambda *a, **k: calls.append((a, k)) or real(*a, **k))
    plain = _save(client, brief)
    full = _set(client, brief, title="Starter", description="Starter", image=_choose(_image(client, brief)))
    assert calls[0] == calls[1] and plain.json()["score"] == full.json()["score"]


# --- the image -------------------------------------------------------------------------------


def test_deleting_the_image_goes_back_to_the_featured_one(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    image, featured = _image(client, brief), _image(client, brief)
    _save(
        client,
        brief,
        {"properties": {"featured": _choose(featured), "social": {"title": "T", "image": _choose(image)}}},
    )
    Upload.objects.filter(id=image["id"]).delete()
    draft = Draft.objects.get(brief=brief)
    assert (draft.social_mode, draft.social_upload_id, draft.social_title) == ("featured", None, "T")
    assert str(draft.featured_upload_id) == featured["id"]
    assert _social(client, brief)["image"]["resolved"]["id"] == featured["id"]


def test_one_image_used_for_both_is_let_go_of_by_both(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    _save(client, brief, {"properties": {"featured": _choose(image), "social": {"image": _choose(image)}}})
    Upload.objects.filter(id=image["id"]).delete()
    draft = Draft.objects.get(brief=brief)
    assert (draft.featured_mode, draft.social_mode) == ("first", "featured")


def test_the_reset_leaves_a_draft_that_switched_and_one_of_another_workspace(ready):  # noqa: F811
    from briefs.models import reset_social

    client, brief = ready["client"], ready["brief"]
    first, second = _image(client, brief), _image(client, brief)
    _set(client, brief, image=_choose(first))
    stale = [Draft.objects.get(brief=brief)]
    _set(client, brief, image=_choose(second))
    field = Draft._meta.get_field("social_upload")
    reset_social(None, field, stale, "default")
    assert str(Draft.objects.get(brief=brief).social_upload_id) == second["id"]
    other, _ = make_workspace("bravo@example.com")
    with without_workspace_keys("briefs_draft"):
        Draft.objects.filter(brief=brief).update(workspace=other)
        reset_social(None, field, [Draft._base_manager.get(brief=brief)], "default")
        assert Draft._base_manager.get(brief=brief).social_mode == "chosen"


def test_an_image_only_used_for_sharing_is_shown_copied_and_exported(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    _set(client, brief, title="Share me", description="Go on", image=_choose(image))
    assert client.get(f"/api/briefs/{brief.id}").json()["draft_images"] == [image["id"]]
    # Someone with a link can load it.
    assert image["id"] in Client().get(f"/api/shared/{_link(client, brief)}").json()["images"]

    made = send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).json()
    copied = made["draft"]["properties"]["social"]
    assert (copied["title"], copied["description"], copied["image"]["mode"]) == (
        "Share me",
        "Go on",
        "chosen",
    )
    assert copied["image"]["image"] != image["id"]
    assert str(Upload.objects.get(id=copied["image"]["image"]).brief_id) == made["id"]

    files, _ = _export(client)
    mine = next(r for r in json.loads(files["drafts.json"]) if r["brief"] == str(brief.id))
    assert (mine["social_title"], mine["social_description"]) == ("Share me", "Go on")
    assert (mine["social_mode"], mine["social_upload"]) == ("chosen", image["id"])
    assert any(image["id"] in name for name in files)
    text = next(body for name, body in files.items() if "drafts/" in name and image["id"] in str(body))
    text = text.decode() if isinstance(text, bytes) else text
    assert 'social_title: "Share me"\nsocial_description: "Go on"\nsocial_image: "../' in text

    assert send(client, "delete", f"/api/briefs/{brief.id}").status_code == 204
    assert not Upload.objects.filter(id=image["id"]).exists()
    assert Upload.objects.filter(id=copied["image"]["image"]).exists()


def test_a_copy_and_an_export_keep_them_beside_the_skipped_links(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    _set(client, brief, title="Share me", image=_choose(_image(client, brief)))
    skipped = ["https://example.com/gutters"]
    Draft.objects.filter(brief=brief).update(links_skipped=skipped)
    made = send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).json()
    files, _ = _export(client)
    drafts = {row["brief"]: row for row in json.loads(files["drafts.json"])}
    for one in (str(brief.id), made["id"]):
        kept = drafts[one]
        assert (kept["social_title"], kept["social_mode"], kept["links_skipped"]) == (
            "Share me",
            "chosen",
            skipped,
        )
    assert drafts[made["id"]]["social_upload"] != drafts[str(brief.id)]["social_upload"]


def test_a_duplicate_copies_an_image_used_for_both_once(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    _save(client, brief, {"properties": {"featured": _choose(image), "social": {"image": _choose(image)}}})
    made = send(client, "post", f"/api/briefs/{brief.id}/duplicate", {}).json()
    (copy,) = Upload.objects.filter(brief_id=made["id"])
    properties = made["draft"]["properties"]
    assert properties["featured"]["image"] == properties["social"]["image"]["image"] == str(copy.id)


# --- who may ---------------------------------------------------------------------------------


def test_a_link_that_only_reads_is_told_which_fields_were_not_saved(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    _set(client, brief, title="Theirs to read")
    writer, viewer = _link(client, brief), _link(client, brief, can_edit=False)

    def put(token: str, social: dict):
        shown = Client().get(f"/api/shared/{token}").json()["draft"]
        assert shown["properties"]["social"]["title"] == "Theirs to read"
        body = {"doc": shown["doc"], "revision": shown["revision"], "properties": {"social": social}}
        return Client().put(f"/api/shared/{token}/draft", body, content_type="application/json")

    refused = put(viewer, {"title": "No", "description": "No", "image": {"mode": "featured"}})
    assert refused.status_code == 403
    for name in ("social title", "social description", "social image"):
        assert name in refused.json()["detail"]
    assert put(writer, {"title": "By a writer"}).status_code == 200
    assert _social(client, brief)["title"] == "By a writer"


def test_the_public_api_reads_and_saves_them(ready):  # noqa: F811
    client, brief = ready["client"], ready["brief"]
    image = _image(client, brief)
    _, secret = ApiToken.issue(ready["workspace"], "token", ready["user"])
    path = f"/api/v1/briefs/{brief.id}/draft"
    first = _v1(secret, "get", path).json()
    social = {"title": "From the API", "image": _choose(image)}
    body = {"doc": first["doc"], "revision": first["revision"], "properties": {"social": social}}
    assert _v1(secret, "put", path, body).status_code == 200
    after = _v1(secret, "get", path).json()["properties"]["social"]
    # An address the token can open.
    assert after["image"]["resolved"]["url"] == f"/api/v1/uploads/{image['id']}"
    assert (after["title"], after["description"]) == ("From the API", "")
    assert _v1(secret, "get", f"/api/v1/briefs/{brief.id}").json()["properties"]["social"] == after
