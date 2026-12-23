import json
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from PIL import ExifTags, Image, PngImagePlugin

from accounts.models import Membership, Organisation, User, Workspace
from briefs import limits, uploads
from briefs.linktokens import hash_token
from briefs.models import Brief, Draft, ShareLink, Upload

from .helpers import member_of, send, without_workspace_keys

pytestmark = pytest.mark.django_db


def image_bytes(format: str, **options) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (4, 3), "red").save(buffer, format=format, **options)
    return buffer.getvalue()


PNG = image_bytes("PNG")
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
HTML = b"<!doctype html><script>alert(1)</script>"


def put(client: Client, path: str, data: bytes = PNG, name: str = "gutter.png", kind: str = "image/png"):
    client.get("/api/session")
    return client.post(
        path,
        {"file": SimpleUploadedFile(name, data, content_type=kind)},
        headers={"X-CSRFToken": client.cookies["csrftoken"].value},
    )


@pytest.fixture
def brief_id(owner) -> str:
    return send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()["id"]


@pytest.mark.parametrize(
    ("data", "kind"),
    [(image_bytes(fmt), f"image/{fmt.lower()}") for fmt in ("PNG", "JPEG", "GIF", "WebP")],
)
def test_an_image_is_stored_and_served_as_what_its_bytes_say(owner, brief_id, data, kind):
    # The name and the stated type are wrong on purpose: neither is believed.
    made = put(owner, f"/api/briefs/{brief_id}/uploads", data, "photo.html", "text/html")
    assert made.status_code == 201
    body = made.json()
    assert body["kind"] == kind and body["size"] == len(data)
    assert body["url"] == f"/api/uploads/{body['id']}"
    assert body["outside"] == f"/api/uploads/{body['id']}/{Upload.objects.get().key}"

    # The same file, with the same guards, in the app and outside it.
    for seen in (owner.get(body["url"]), Client().get(body["outside"])):
        assert seen.status_code == 200 and seen.content == data
        assert seen["Content-Type"] == kind
        assert seen["X-Content-Type-Options"] == "nosniff"
        assert seen["Content-Security-Policy"] == "default-src 'none'; sandbox"
        assert seen["Content-Disposition"].startswith('inline; filename="photo.')


@pytest.mark.parametrize("orientation", [None, 6])
def test_jpeg_camera_metadata_is_removed_from_the_stored_image(owner, brief_id, orientation):
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "Camera Co"
    exif[ExifTags.Base.Model] = "Camera Model"
    exif[ExifTags.Base.DateTime] = "2026:12:16 12:00:00"
    exif[ExifTags.Base.GPSInfo] = {1: "S", 2: (33, 52, 0), 3: "E", 4: (151, 12, 0)}
    if orientation is not None:
        exif[ExifTags.Base.Orientation] = orientation
    sent = image_bytes("JPEG", exif=exif, progressive=True, xmp=b"private location", comment=b"private note")
    with Image.open(BytesIO(sent)) as original:
        assert original.getexif().get_ifd(ExifTags.IFD.GPSInfo)[1] == "S"
        original_pixels = original.tobytes()

    made = put(owner, f"/api/briefs/{brief_id}/uploads", sent)

    assert made.status_code == 201
    stored = bytes(Upload.objects.get().data)
    assert owner.get(made.json()["url"]).content == stored
    assert made.json()["size"] == len(stored) < len(sent)
    with Image.open(BytesIO(stored)) as image:
        assert image.format == "JPEG"
        assert dict(image.getexif()) == (
            {} if orientation is None else {ExifTags.Base.Orientation: orientation}
        )
        assert "xmp" not in image.info
        assert "comment" not in image.info
        assert image.tobytes() == original_pixels


@pytest.mark.parametrize("format", ["PNG", "WebP"])
def test_png_and_webp_keep_only_the_orientation_from_exif(owner, brief_id, format):
    if format == "PNG":
        info = PngImagePlugin.PngInfo()
        info.add_text("Location", "private location")
        options = {"pnginfo": info}
    else:
        options = {"xmp": b"private location", "lossless": True}
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "Camera Co"
    exif[ExifTags.Base.Orientation] = 6
    made = put(owner, f"/api/briefs/{brief_id}/uploads", image_bytes(format, exif=exif, **options))

    assert made.status_code == 201
    with Image.open(BytesIO(owner.get(made.json()["url"]).content)) as image:
        assert dict(image.getexif()) == {ExifTags.Base.Orientation: 6}
        assert "Location" not in image.info
        assert "xmp" not in image.info
        assert image.tobytes() == bytes([255, 0, 0]) * 12


@pytest.mark.parametrize("format", ["PNG", "GIF", "WebP"])
def test_animated_images_keep_their_frames_and_timing(owner, brief_id, format):
    metadata = {
        "PNG": {},
        "GIF": {"comment": b"private note"},
        "WebP": {"xmp": b"private location"},
    }[format]
    sent = image_bytes(
        format,
        save_all=True,
        append_images=[Image.new("RGB", (4, 3), "blue")],
        duration=[200, 300],
        loop=2,
        **metadata,
    )
    made = put(owner, f"/api/briefs/{brief_id}/uploads", sent)

    assert made.status_code == 201
    with (
        Image.open(BytesIO(sent)) as original,
        Image.open(BytesIO(owner.get(made.json()["url"]).content)) as image,
    ):
        assert image.is_animated and image.n_frames == 2
        assert image.info["loop"] == 2
        assert not (metadata.keys() & image.info.keys())
        for frame, duration in enumerate([200, 300]):
            original.seek(frame)
            image.seek(frame)
            assert image.tobytes() == original.tobytes()
            assert image.info["duration"] == duration


@pytest.mark.parametrize("format", ["PNG", "JPEG", "GIF", "WebP"])
def test_a_truncated_image_with_a_valid_signature_is_refused(owner, brief_id, format):
    broken = image_bytes(format)[:-6]
    refused = put(owner, f"/api/briefs/{brief_id}/uploads", broken)

    assert refused.status_code == 415
    assert Upload.objects.count() == 0


@pytest.mark.parametrize("data", [SVG, HTML, b"", b"just some words"])
def test_a_file_that_is_not_an_image_is_refused_whatever_it_is_called(owner, brief_id, data):
    refused = put(owner, f"/api/briefs/{brief_id}/uploads", data, "picture.png", "image/png")
    assert refused.status_code in (400, 415)
    assert Upload.objects.count() == 0


def test_an_image_over_the_limit_is_refused_and_the_limit_is_said(owner, brief_id, settings):
    settings.MAX_UPLOAD_BYTES = 1_000_000
    refused = put(owner, f"/api/briefs/{brief_id}/uploads", PNG + b"\x00" * 1_000_000)
    assert refused.status_code == 413 and "1 MB" in refused.json()["detail"]
    assert Upload.objects.count() == 0
    assert owner.get(f"/api/briefs/{brief_id}").json()["max_upload_bytes"] == 1_000_000


def test_one_brief_cannot_hold_more_than_the_install_allows(owner, brief_id, settings):
    settings.MAX_UPLOAD_BYTES_PER_BRIEF = len(PNG) * 2
    path = f"/api/briefs/{brief_id}/uploads"
    assert put(owner, path).status_code == 201
    assert put(owner, path).status_code == 201
    full = put(owner, path)
    assert full.status_code == 413 and "this install allows" in full.json()["detail"]


def test_an_upload_needs_a_sign_in_and_a_request_without_a_file_is_refused(owner, brief_id):
    assert put(Client(enforce_csrf_checks=True), f"/api/briefs/{brief_id}/uploads").status_code == 401
    assert send(owner, "post", f"/api/briefs/{brief_id}/uploads", {}).status_code == 400
    assert Upload.objects.count() == 0


def test_another_workspace_cannot_upload_to_a_brief(owner):
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Brief.objects.create(workspace=other, keyword="theirs", country="AU")
    Draft.objects.create(workspace=other, brief=theirs)
    assert put(owner, f"/api/briefs/{theirs.id}/uploads").status_code == 404
    assert Upload.objects.count() == 0


def test_a_share_link_that_can_write_uploads_to_its_brief_only(owner, brief_id):
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": "For Kim"}).json()
    view = send(owner, "post", f"/api/briefs/{brief_id}/links", {"can_edit": False}).json()
    writer = Client(enforce_csrf_checks=True)

    made = put(writer, f"/api/shared/{link['token']}/uploads")
    assert made.status_code == 201
    upload = Upload.objects.get()
    assert str(upload.brief_id) == brief_id and upload.created_by is None
    in_draft(made.json()["url"])
    # A writer's copy carries no token: a key made for this link alone.
    outside = made.json()["outside"]
    assert link["token"] not in outside
    assert outside.startswith(f"/api/uploads/{upload.id}/{link['id']}/")
    assert Client().get(outside).content == PNG
    shared = writer.get(f"/api/shared/{link['token']}").json()
    assert shared["max_upload_bytes"] > 0
    assert shared["images"] == {str(upload.id): outside}

    assert put(writer, f"/api/shared/{view['token']}/uploads").status_code == 403
    assert put(writer, "/api/shared/not-a-token/uploads").status_code == 404
    ShareLink.objects.filter(id=link["id"]).update(revoked="2026-01-01T00:00:00Z")
    assert put(writer, f"/api/shared/{link['token']}/uploads").status_code == 404
    assert Upload.objects.count() == 1


def test_deleting_a_brief_removes_its_images(owner, brief_id):
    url = put(owner, f"/api/briefs/{brief_id}/uploads").json()["url"]
    assert send(owner, "delete", f"/api/briefs/{brief_id}").status_code == 204
    assert Upload.objects.count() == 0
    assert owner.get(url).status_code == 404
    assert owner.get("/api/uploads/00000000-0000-4000-8000-000000000000").status_code == 404


# --- who can see an image, and for how long (decision 0041) ------------------------


def in_draft(*urls: str) -> None:
    """Put images in the draft: a link lists only the images its brief shows."""
    Draft.objects.update(
        doc={"type": "doc", "content": [{"type": "image", "attrs": {"src": url}} for url in urls]}
    )


def shared_link(owner: Client, brief_id: str, **options) -> str:
    return send(owner, "post", f"/api/briefs/{brief_id}/links", options).json()["token"]


def test_an_image_loads_in_the_app_through_a_live_link_and_outside(owner, brief_id):
    token = shared_link(owner, brief_id)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()

    assert owner.get(made["url"]).content == PNG
    assert Client().get(f"/api/shared/{token}/uploads/{made['id']}").content == PNG
    assert Client().get(made["outside"]).content == PNG
    # The brief says where each of its images is seen outside the app.
    assert owner.get(f"/api/briefs/{brief_id}").json()["images"] == {made["id"]: made["outside"]}


def test_the_bare_address_needs_a_session_in_the_images_workspace(owner, brief_id):
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    assert Client().get(made["url"]).status_code == 401

    other_org = Organisation.objects.create(name="Other")
    Workspace.objects.create(organisation=other_org, name="Other")
    lee = User.objects.create_user("lee@example.com", "a long enough passphrase", name="Lee")
    member_of(user=lee, organisation=other_org, role="owner")
    stranger = Client()
    stranger.force_login(lee)
    assert stranger.get(made["url"]).status_code == 404


def test_a_wrong_or_missing_key_finds_nothing(owner, brief_id):
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    key = made["outside"].rsplit("/", 1)[1]
    assert len(key) >= 32
    # A last character that always differs from the real one.
    wrong = key[:-1] + ("y" if key[-1] == "x" else "x")
    assert Client().get(f"{made['url']}/{wrong}").status_code == 404
    assert Client().get(f"{made['url']}/").status_code == 404
    other = put(owner, f"/api/briefs/{brief_id}/uploads", image_bytes("GIF")).json()
    # One image's key opens no other image.
    assert Client().get(f"{other['url']}/{key}").status_code == 404


def test_an_image_stops_loading_everywhere_when_its_brief_is_deleted(owner, brief_id):
    token = shared_link(owner, brief_id)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    in_draft(made["url"])
    writers_copy = Client().get(f"/api/shared/{token}").json()["images"][made["id"]]
    assert send(owner, "delete", f"/api/briefs/{brief_id}").status_code == 204

    assert owner.get(made["url"]).status_code == 404
    assert Client().get(made["outside"]).status_code == 404
    assert Client().get(writers_copy).status_code == 404
    assert Client().get(f"/api/shared/{token}/uploads/{made['id']}").status_code == 404


def test_revoking_a_link_ends_its_images_and_no_others(owner, brief_id):
    kim = shared_link(owner, brief_id, label="Kim")
    lee = shared_link(owner, brief_id, label="Lee")
    writer = Client(enforce_csrf_checks=True)
    sent = put(writer, f"/api/shared/{kim}/uploads").json()
    through_kim = f"/api/shared/{kim}/uploads/{sent['id']}"
    in_draft(sent["url"])
    copied = sent["outside"]
    assert writer.get(through_kim).content == PNG
    assert Client().get(copied).content == PNG
    lees_copy = Client().get(f"/api/shared/{lee}").json()["images"][sent["id"]]
    assert lees_copy != copied

    link_id = ShareLink.objects.get(token_hash=hash_token(kim)).id
    assert send(owner, "delete", f"/api/links/{link_id}").status_code == 204

    # The writer's link and every address it gave out stop working.
    assert writer.get(through_kim).status_code == 404
    assert Client().get(copied).status_code == 404
    # The brief is still there: its members, its other links and its copies outside keep working.
    assert owner.get(sent["url"]).content == PNG
    assert Client().get(f"/api/shared/{lee}/uploads/{sent['id']}").content == PNG
    assert Client().get(lees_copy).content == PNG
    assert Client().get(owner.get(f"/api/briefs/{brief_id}").json()["images"][sent["id"]]).content == PNG


def test_a_link_opens_only_its_own_briefs_images(owner, brief_id):
    other_brief = send(owner, "post", "/api/briefs", {"keyword": "rye bread"}).json()["id"]
    token = shared_link(owner, other_brief)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    assert Client().get(f"/api/shared/{token}/uploads/{made['id']}").status_code == 404
    assert Client().get(f"/api/shared/not-a-token/uploads/{made['id']}").status_code == 404


def test_a_removed_member_cannot_load_an_image_through_a_session(owner, brief_id):
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    invite = send(owner, "post", "/api/invites", {"email": "alex@example.com", "role": "member"}).json()
    alex = Client(enforce_csrf_checks=True)
    joined = send(
        alex,
        "post",
        f"/api/access/invite/{invite['token']}",
        {"name": "Alex", "password": "another long passphrase"},
    )
    assert joined.status_code == 200
    assert alex.get(made["url"]).content == PNG
    alex_id = alex.get("/api/session").json()["user"]["id"]

    # A session kept from before the removal, as a second device might hold one.
    kept = Client()
    kept.force_login(Membership.objects.get(user_id=alex_id).user)
    assert send(owner, "delete", f"/api/people/{alex_id}").status_code == 204

    assert alex.get(made["url"]).status_code == 401
    assert kept.get(made["url"]).status_code in (401, 403)


def test_no_shared_cache_may_keep_an_image(owner, brief_id):
    token = shared_link(owner, brief_id)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    for seen in (
        owner.get(made["url"]),
        Client().get(made["outside"]),
        Client().get(f"/api/shared/{token}/uploads/{made['id']}"),
    ):
        assert seen.status_code == 200
        cache = seen["Cache-Control"]
        assert "private" in cache and "public" not in cache and "immutable" not in cache
        assert int(cache.split("max-age=")[1]) <= 300


def test_loading_images_through_a_link_has_its_own_budget(owner, brief_id, settings, monkeypatch):
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "read": 1, "image": 3}
    settings.SHARED_LIMIT_WINDOW_SECONDS = 60
    # Every request in one window, whatever the wall clock says.
    now = datetime(2026, 12, 19, 10, 0, 30, tzinfo=UTC)
    monkeypatch.setattr(limits.timezone, "now", lambda: now)
    token = shared_link(owner, brief_id)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    in_draft(made["url"])
    writer = Client()
    shared = writer.get(f"/api/shared/{token}")
    assert shared.status_code == 200
    address = f"/api/shared/{token}/uploads/{made['id']}"
    copied = shared.json()["images"][made["id"]]
    # In the page and in a writer's copy, the link's one image budget.
    assert [writer.get(address).status_code for _ in range(2)] == [200, 200]
    assert [Client().get(copied).status_code for _ in range(2)] == [200, 429]
    # A new window starts a new count.
    now = now + timedelta(seconds=60)
    assert writer.get(address).status_code == 200


def test_a_writers_copy_opens_only_with_its_own_link_and_image(owner, brief_id):
    kim = Client().get(f"/api/shared/{shared_link(owner, brief_id)}")
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    other = put(owner, f"/api/briefs/{brief_id}/uploads", image_bytes("GIF")).json()
    token = shared_link(owner, brief_id)
    in_draft(made["url"], other["url"])
    copied = Client().get(f"/api/shared/{token}").json()["images"][made["id"]]
    _, link_id, key = copied.rsplit("/", 2)
    assert kim.status_code == 200 and token not in copied
    assert Client().get(copied).content == PNG
    # The key is made for one link and one image: another link, image or a changed key opens nothing.
    another_link = ShareLink.objects.exclude(id=link_id).get().id
    assert Client().get(f"/api/uploads/{made['id']}/{another_link}/{key}").status_code == 404
    assert Client().get(f"/api/uploads/{other['id']}/{link_id}/{key}").status_code == 404
    wrong = key[:-1] + ("y" if key[-1] == "x" else "x")
    assert Client().get(f"/api/uploads/{made['id']}/{link_id}/{wrong}").status_code == 404
    # A link to another brief opens none of this brief's images, even with a key made for it.
    elsewhere = send(owner, "post", "/api/briefs", {"keyword": "rye bread"}).json()["id"]
    shared_link(owner, elsewhere)
    far = ShareLink.objects.get(brief_id=elsewhere)
    from briefs.uploads import link_key

    forged = link_key(Upload.objects.get(id=made["id"]).key, far.id)
    assert Client().get(f"/api/uploads/{made['id']}/{far.id}/{forged}").status_code == 404


def test_an_image_whose_brief_moved_workspace_opens_nowhere(owner, brief_id):
    token = shared_link(owner, brief_id)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    in_draft(made["url"])
    copied = Client().get(f"/api/shared/{token}").json()["images"][made["id"]]
    elsewhere = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    with without_workspace_keys("briefs_draft", "briefs_upload", "briefs_sharelink"):
        # Rows that disagree: the brief moved, its image and link did not.
        Brief.objects.filter(id=brief_id).update(workspace=elsewhere)
        assert owner.get(made["url"]).status_code == 404
        assert Client().get(made["outside"]).status_code == 404
        assert Client().get(copied).status_code == 404
        assert Client().get(f"/api/shared/{token}/uploads/{made['id']}").status_code == 404


def test_a_wrong_key_never_reads_the_image(owner, brief_id):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    token = shared_link(owner, brief_id)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    link_id = ShareLink.objects.get(token_hash=hash_token(token)).id
    data_column = f'"{Upload._meta.db_table}"."data"'
    for address in (f"{made['url']}/{'x' * 32}", f"{made['url']}/{link_id}/{'x' * 43}"):
        with CaptureQueriesContext(connection) as seen:
            assert Client().get(address).status_code == 404
        assert not any(data_column in query["sql"] for query in seen.captured_queries)
    with CaptureQueriesContext(connection) as seen:
        assert Client().get(made["outside"]).status_code == 200
    assert any(data_column in query["sql"] for query in seen.captured_queries)


# --- what a saved draft and a share link carry (second review) --------------------


def draft_with(*srcs: str) -> dict:
    return {
        "type": "doc",
        "content": [{"type": "image", "attrs": {"src": src, "alt": "A jar"}} for src in srcs],
    }


def srcs_of(doc: dict) -> list[str]:
    return [node["attrs"]["src"] for node in doc["content"] if node["type"] == "image"]


def test_a_saved_draft_keeps_no_key_or_link_in_an_image(owner, brief_id):
    token = shared_link(owner, brief_id)
    view = shared_link(owner, brief_id, can_edit=False)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    writers_copy = Client().get(f"/api/shared/{token}").json()["images"]
    key = made["outside"].rsplit("/", 1)[1]
    compact = made["id"].replace("-", "")
    carried = [
        f"http://testserver{made['outside']}",
        made["outside"],
        f"http://testserver/api/shared/{token}/uploads/{made['id']}",
        f"/api/uploads/{compact}/{key}",
        f"http://testserver/api/uploads/{made['id']}",
        "https://a.example/a.png",
        f"https://other.example/api/uploads/{made['id']}/elsewhere",
    ]
    stored = f"/api/uploads/{made['id']}"
    expected = [stored] * 5 + carried[5:]
    # Whoever saves, by whatever way the address got in (an HTML paste, Add image, the API).
    assert (
        send(
            owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": draft_with(*carried), "revision": 0}
        ).status_code
        == 200
    )
    assert srcs_of(Draft.objects.get().doc) == expected
    writer = Client()
    saved = writer.put(
        f"/api/shared/{token}/draft",
        data={"doc": draft_with(*carried), "revision": 1},
        content_type="application/json",
    )
    assert saved.status_code == 200
    assert srcs_of(Draft.objects.get().doc) == expected
    assert (
        send(
            owner, "put", f"/api/briefs/{brief_id}/writer-brief", {"doc": draft_with(*carried), "revision": 0}
        ).status_code
        == 200
    )
    assert srcs_of(Brief.objects.get().writer_brief) == expected
    # A view-only reader is never handed another link's token or an image key.
    seen = Client().get(f"/api/shared/{view}").content.decode()
    assert token not in seen and key not in seen
    assert writers_copy == {}


def test_a_link_lists_only_the_images_the_draft_or_writers_brief_shows(owner, brief_id):
    token = shared_link(owner, brief_id, can_edit=False)
    shown = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    taken_out = put(owner, f"/api/briefs/{brief_id}/uploads", image_bytes("GIF")).json()
    briefed = put(owner, f"/api/briefs/{brief_id}/uploads", image_bytes("WEBP")).json()
    listed = lambda: set(Client().get(f"/api/shared/{token}").json()["images"])  # noqa: E731
    assert listed() == set()
    send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": draft_with(shown["url"]), "revision": 0})
    assert listed() == {shown["id"]}
    send(
        owner,
        "put",
        f"/api/briefs/{brief_id}/writer-brief",
        {"doc": draft_with(briefed["url"]), "revision": 0},
    )
    assert listed() == {shown["id"], briefed["id"]}
    # A draft saved before this change, holding an absolute address, still counts.
    Draft.objects.update(doc=draft_with(f"http://testserver{taken_out['url']}"))
    assert listed() == {taken_out["id"], briefed["id"]}
    assert taken_out["id"] in listed() and shown["id"] not in listed()


def test_an_id_without_hyphens_is_redacted_and_kept_like_any_other(owner, brief_id):
    from briefs.uploads import kept_doc
    from config.redact import redact

    token = shared_link(owner, brief_id)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": draft_with(made["url"]), "revision": 0})
    compact = made["id"].replace("-", "")
    key = made["outside"].rsplit("/", 1)[1]
    link_id, link_key = Client().get(f"/api/shared/{token}").json()["images"][made["id"]].rsplit("/", 2)[1:]
    for address in (f"/api/uploads/{compact}/{key}", f"/api/uploads/{compact}/{link_id}/{link_key}"):
        # The API takes the id either way, so the redactor and the draft do too.
        assert Client().get(address).status_code == 200
        line = redact(f'"GET {address} HTTP/1.1" 200')
        assert key not in line and link_key not in line and f"/api/uploads/{compact}/[redacted]" in line
        assert srcs_of(kept_doc(draft_with(address), "testserver")) == [f"/api/uploads/{made['id']}"]


def test_the_development_servers_request_lines_hide_image_keys(settings):
    import logging
    from io import StringIO

    image = "f7ddcaf2-efa3-4230-b9d2-da823302570f"
    key = "Zx9_-aB3cD4eF5gH6iJ7kL8mN9oP0qR1"
    logger = logging.getLogger("django.server")
    handlers = [h for h in logger.handlers if isinstance(h, logging.StreamHandler)]
    # The request line runserver writes goes through the filter, not a handler of its own.
    assert handlers and not logger.propagate
    written = StringIO()
    old = [h.setStream(written) for h in handlers]
    # Whatever level this install logs at, the line is written here, so the filter is what is tested.
    level = logger.level
    logger.setLevel(logging.INFO)
    try:
        logger.info('"%s" %s %s', f"GET /api/uploads/{image}/{key} HTTP/1.1", "200", "512")
    finally:
        logger.setLevel(level)
        for h, stream in zip(handlers, old, strict=True):
            h.setStream(stream)
    assert key not in written.getvalue() and f"/api/uploads/{image}/[redacted]" in written.getvalue()


# --- every spelling of an address, and what each page learns (third review) ---------------


def writer_put(token: str, path: str, doc: dict, revision: int):
    return Client().put(
        f"/api/shared/{token}/{path}",
        data={"doc": doc, "revision": revision},
        content_type="application/json",
    )


def test_no_spelling_of_an_address_keeps_a_key_or_a_token_in_a_draft(owner, brief_id, settings):
    settings.ALLOWED_HOSTS = ["testserver", ".oo.example"]
    token = shared_link(owner, brief_id, can_edit_brief=True)
    view = shared_link(owner, brief_id, can_edit=False)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    image = made["id"]
    key = made["outside"].rsplit("/", 1)[1]
    in_draft(made["url"])
    link_id, link_key = Client().get(f"/api/shared/{token}").json()["images"][image].rsplit("/", 2)[1:]
    # Each of these loads, so each is a working copy of the key or the link.
    loads = {
        f"/api/uploads/urn:uuid:{image}/{key}": Client(),
        f"/api/uploads/{{{image}}}/{link_id}/{link_key}": Client(),
        f"/api/uploads/{image.replace('-', '%2D')}/{key}": Client(),
        f"/api/uploads/{image}%2F{key}": Client(),
        f"/api/shared/{token}/uploads/urn:uuid:{image}": Client(),
    }
    for address, client in loads.items():
        assert client.get(address).status_code == 200, address
    spellings = [
        *loads,
        f"/api/shared/{token}/uploads/{image.replace('-', '%252D')}",
        f"//testserver/api/shared/{token}/uploads/{image}",
        f"http://testserver:80/api/shared/{token}/uploads/{image}",
        f"HTTPS://TestServer.:8443/api/uploads/{image}/{key}",
        f"https://cdn.oo.example/api/uploads/{image}/{link_id}/{link_key}",
        f"http://user@testserver/api/shared/{token}/uploads/{image}",
        f"http:\\\\testserver\\api\\shared\\{token}\\uploads\\{image}",
        f"/api/sha\tred/{token}/up\nloads/{image}",
        f"/api/shared/{token}/./uploads/{image}",
        f"http:/api/uploads/{image}/{key}",
        # Not an address of this install at all, but it carries the link and names the image.
        f"https://elsewhere.example/a.png?t={token}&i={image}",
    ]
    revision = 0
    for src in spellings:
        assert writer_put(token, "draft", draft_with(src), revision).status_code == 200, src
        revision += 1
        assert srcs_of(Draft.objects.get().doc) == [made["url"]], src
    # Carrying the link but naming none of the brief's images, it is taken out.
    assert (
        writer_put(
            token, "draft", draft_with(f"https://elsewhere.example/a.png?t={token}"), revision
        ).status_code
        == 200
    )
    assert srcs_of(Draft.objects.get().doc) == []
    assert writer_put(token, "writer-brief", draft_with(*spellings), 0).status_code == 200
    assert srcs_of(Brief.objects.get().writer_brief) == [made["url"]] * len(spellings)
    # A draft that holds one already, saved before this, is sent without it.
    Draft.objects.update(doc=draft_with(*spellings))
    seen = Client().get(f"/api/shared/{view}").content.decode()
    # A member's page lists each image's key on purpose; the documents themselves hold none.
    member = owner.get(f"/api/briefs/{brief_id}").json()
    for secret in (token, key, link_key):
        assert secret not in seen
        assert secret not in json.dumps([member["draft"], member["writer_brief"]])
    assert Client().get(f"/api/shared/{view}").json()["draft"]["doc"] == draft_with(
        *[made["url"]] * len(spellings)
    )


def test_a_full_address_on_any_of_the_installs_host_names_comes_back_as_the_image(owner, brief_id, settings):
    settings.ALLOWED_HOSTS = ["testserver", "alias.example"]
    token = shared_link(owner, brief_id, can_edit=False)
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    legacy = f"https://alias.example{made['url']}"
    Draft.objects.update(doc=draft_with(legacy, "https://a.example/a.png"))
    Brief.objects.update(writer_brief=draft_with(legacy))
    expected = [made["url"], "https://a.example/a.png"]
    member = owner.get(f"/api/briefs/{brief_id}").json()
    assert srcs_of(member["draft"]["doc"]) == expected and srcs_of(member["writer_brief"]["doc"]) == [
        made["url"]
    ]
    writer = Client().get(f"/api/shared/{token}").json()
    assert srcs_of(writer["draft"]["doc"]) == expected and srcs_of(writer["writer_brief"]["doc"]) == [
        made["url"]
    ]
    # The address a writer's copy carries is listed for it, and works without a session.
    assert Client().get(writer["images"][made["id"]]).status_code == 200


def test_a_save_through_a_link_gives_each_image_it_shows_its_writers_copy(owner, brief_id):
    token = shared_link(owner, brief_id, can_edit_brief=True)
    made = put(Client(), f"/api/shared/{token}/uploads").json()
    # Taken out and the page reloaded: the link no longer lists it.
    assert Client().get(f"/api/shared/{token}").json()["images"] == {}
    # Pasted back in, the save says what a copy of it carries.
    saved = writer_put(token, "draft", draft_with(made["url"], "https://a.example/a.png"), 0)
    assert saved.json()["images"] == {made["id"]: made["outside"]}
    assert Client().get(made["outside"]).status_code == 200
    briefed = writer_put(token, "writer-brief", draft_with(made["url"]), 0)
    assert briefed.json()["images"] == {made["id"]: made["outside"]}
    # A member's save needs none: a member's page knows every image of the brief.
    member = send(
        owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": draft_with(made["url"]), "revision": 1}
    )
    assert member.json()["images"] is None


@pytest.mark.parametrize(
    "line",
    [
        "GET /api/uploads/urn:uuid:{image}/{key} HTTP/1.1",
        "GET /api/uploads/{{{image}}}/{key} HTTP/1.1",
        "GET /api/uploads/{dashed}/{key} HTTP/1.1",
        "GET /api/uploads/{image}%2F{key} HTTP/1.1",
        "GET /api/uploads/{image}%252F{key} HTTP/1.1",
        "GET /api%2Fuploads%2F{image}%2F{key} HTTP/1.1",
        "GET /api/shared/%{token_hex} HTTP/1.1",
    ],
)
def test_every_spelling_of_an_image_key_or_link_is_redacted(line):
    from config.redact import redact

    image = "f7ddcaf2-efa3-4230-b9d2-da823302570f"
    key = "Zx9_-aB3cD4eF5gH6iJ7kL8mN9oP0qR1"
    token = "Qw3rTy-UiOp_AsDfGhJkL9876"
    written = line.format(
        image=image,
        key=key,
        dashed=image.replace("-", "%2D"),
        token_hex="%".join(f"{ord(c):02X}" for c in token),
    )
    out = redact(written)
    assert key not in out and token not in out and "[redacted]" in out, out


def test_database_queries_are_never_logged_at_any_level():
    import logging

    # Each query carries its values, keys and link tokens among them. Django writes them at DEBUG,
    # so they are left out even when the install logs everything else at DEBUG.
    django_logger, root = logging.getLogger("django"), logging.getLogger()
    levels = django_logger.level, root.level
    django_logger.setLevel(logging.DEBUG)
    root.setLevel(logging.DEBUG)
    try:
        assert not logging.getLogger("django.db.backends").isEnabledFor(logging.DEBUG)
    finally:
        django_logger.setLevel(levels[0])
        root.setLevel(levels[1])


def test_a_duplicated_brief_has_its_own_copy_of_each_image_its_writers_brief_shows(owner, brief_id):
    Brief.objects.filter(id=brief_id).update(status=Brief.Status.READY, data={"terms": []})
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    send(
        owner, "put", f"/api/briefs/{brief_id}/writer-brief", {"doc": draft_with(made["url"]), "revision": 0}
    )
    copy = send(owner, "post", f"/api/briefs/{brief_id}/duplicate").json()
    [src] = srcs_of(copy["writer_brief"]["doc"])
    assert src != made["url"]
    copied = Upload.objects.get(brief_id=copy["id"])
    assert src == f"/api/uploads/{copied.id}"
    assert bytes(copied.data) == bytes(Upload.objects.get(id=made["id"]).data)
    assert copied.key != Upload.objects.get(id=made["id"]).key
    token = shared_link(owner, copy["id"])
    assert list(Client().get(f"/api/shared/{token}").json()["images"]) == [str(copied.id)]
    assert Client().get(f"/api/shared/{token}/uploads/{copied.id}").status_code == 200
    send(owner, "delete", f"/api/briefs/{brief_id}")
    assert owner.get(src).status_code == 200
    assert Client().get(f"/api/shared/{token}/uploads/{copied.id}").status_code == 200


def test_another_briefs_key_in_any_spelling_of_this_installs_host_is_not_kept(owner, brief_id, settings):
    settings.ALLOWED_HOSTS = ["testserver", "127.0.0.1", "::1"]
    other = send(owner, "post", "/api/briefs", {"keyword": "rye starter"}).json()["id"]
    made = put(owner, f"/api/briefs/{other}/uploads").json()
    key = made["outside"].rsplit("/", 1)[1]
    path = f"/api/uploads/{made['id']}/{key}"
    srcs = [
        f"http://127.1{path}",
        f"http://0x7f.0.0.1{path}",
        f"http://[0:0::1]{path}",
        f"http://ｔｅｓｔｓｅｒｖｅｒ{path}",
        f"http://t%65stserver{path}",
        f"\x01{path}",
        f" \x00http://testserver{path}\x1f",
    ]
    view = shared_link(owner, brief_id, can_edit=False)
    assert (
        send(
            owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": draft_with(*srcs), "revision": 0}
        ).status_code
        == 200
    )
    assert srcs_of(Draft.objects.get(brief_id=brief_id).doc) == [made["url"]] * len(srcs)
    assert key not in Client().get(f"/api/shared/{view}").content.decode()


def test_no_key_or_token_is_kept_in_a_link_or_in_written_text(owner, brief_id):
    made = put(owner, f"/api/briefs/{brief_id}/uploads").json()
    key = made["outside"].rsplit("/", 1)[1]
    writer = shared_link(owner, brief_id)
    full = f"http://testserver{made['outside']}"
    through = f"http://testserver/api/shared/{writer}/uploads/{made['id']}"
    stray = f"http://elsewhere.example/a?t={writer}"

    def linked(text: str, href: str) -> dict:
        return {
            "type": "text",
            "text": text,
            "marks": [{"type": "bold"}, {"type": "link", "attrs": {"href": href}}],
        }

    doc = {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    linked("full size", full),
                    linked("through the link", through),
                    linked("stray", stray),
                    {"type": "text", "text": f' ![A jar]({full}) and <img src="{through}"> and {stray} end.'},
                ],
            }
        ],
    }
    view = shared_link(owner, brief_id, can_edit=False)
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": doc, "revision": 0}).status_code == 200
    [paragraph] = Draft.objects.get(brief_id=brief_id).doc["content"]
    first, second, third, text = paragraph["content"]
    assert first["marks"] == [{"type": "bold"}, {"type": "link", "attrs": {"href": made["url"]}}]
    assert second["marks"][1]["attrs"]["href"] == made["url"]
    assert third["marks"] == [{"type": "bold"}]
    assert text["text"] == (
        f' ![A jar]({made["url"]}) and <img src="{made["url"]}"> and [image address removed] end.'
    )
    seen = Client().get(f"/api/shared/{view}").content.decode()
    assert key not in seen and writer not in seen


def test_a_link_token_is_found_in_an_image_address_even_when_it_can_no_longer_be_unsealed(owner, brief_id):
    token = shared_link(owner, brief_id)
    # As after the link key changes: the link still opens, but its token cannot be read back.
    ShareLink.objects.filter(brief_id=brief_id).update(token_sealed="")
    assert ShareLink.objects.get(brief_id=brief_id).token is None
    srcs = [
        f"http://elsewhere.example/a.png?t={token}",
        f"http://elsewhere.example/x{token}.png",
        f"http://elsewhere.example/{token}-y.png",
    ]
    doc = draft_with(*srcs, "http://elsewhere.example/b.png")
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": doc, "revision": 0}).status_code == 200
    assert srcs_of(Draft.objects.get(brief_id=brief_id).doc) == ["http://elsewhere.example/b.png"]


def test_a_long_run_of_letters_costs_no_token_hashing(owner, brief_id, monkeypatch):
    shared_link(owner, brief_id)
    calls = []
    real = uploads.hash_token
    monkeypatch.setattr(uploads, "hash_token", lambda text: calls.append(text) or real(text))
    big = "A" * 200_000
    doc = draft_with(f"data:image/png;base64,{big}", f"http://elsewhere.example/{big}.png")
    doc["content"].append({"type": "paragraph", "content": [{"type": "text", "text": f"/{big}"}]})
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": doc, "revision": 0}).status_code == 200
    assert owner.get(f"/api/briefs/{brief_id}").status_code == 200
    assert len(calls) < 100


def test_a_draft_made_of_many_short_runs_costs_at_most_a_few_hashes_a_run(owner, brief_id, monkeypatch):
    shared_link(owner, brief_id)
    calls = []
    real = uploads.hash_token
    monkeypatch.setattr(uploads, "hash_token", lambda text: calls.append(text) or real(text))
    runs = 2_000
    text = "/" + "%2F".join(f"{i:062d}" for i in range(runs))
    doc = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": doc, "revision": 0}).status_code == 200
    # Two places a run, in each of the two forms an address is read in.
    assert len(calls) <= 4 * runs


@pytest.mark.parametrize(
    "form",
    [
        # Part of a scheme, or more slashes than one needs.
        "https:/{host}{path}",
        "https:{host}{path}",
        "https:///{host}{path}",
        "///{host}{path}",
        "///api/uploads/{tail}",
        "https:///api/uploads/{tail}",
        "https://{host}:x{path}",
        "/\\/{host}{path}",
        "/\t//{host}{path}",
        # `.` and `..` beside parts that are empty or encoded, and in a relative address.
        "https://{host}/api//../uploads/{tail}",
        "https://{host}/api/x//../../uploads/{tail}",
        "https://{host}/api/a%2Fb/../uploads/{tail}",
        "https://{host}/api/%252e%252e/../uploads/{tail}",
        "https://{host}/api/x/.%2E/uploads/{tail}",
        "https://{host}//..{path}",
        "../..{path}",
        "x/..{path}",
        # Anything before an @, and a port.
        "https://[@{host}{path}",
        "https://a:[x]@{host}{path}",
        "https://\u2100@{host}{path}",
        "https://a@b@{host}:8443{path}",
        # A host name a browser folds.
        "https://{host}\u3002{path}",
        "https://{host}\uff61{path}",
        "https://{host}%E3%80%82{path}",
        "https://app\u2064.example.test{path}",
        "https://app\U000e0100.example.test{path}",
        "https://app" + "\u00ad" * 2_000 + ".example.test{path}",
        "https://app" + "\u200b\ufe0f" * 2_000 + ".example.test{path}",
    ],
)
def test_an_address_is_read_as_a_browser_reads_it(settings, form):
    settings.ALLOWED_HOSTS = ["app.example.test"]
    image = "0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10"
    tail = f"{image}/a-key"
    src = form.format(host="app.example.test", path=f"/api/uploads/{tail}", tail=tail)
    assert str(uploads.upload_of(src, "app.example.test")) == image
    assert srcs_of(uploads.kept_doc(draft_with(src), "app.example.test")) == [f"/api/uploads/{image}"]


@pytest.mark.parametrize(
    "src",
    [
        "https://other.example/api/uploads/{tail}",
        "https://app.example.test@other.example/api/uploads/{tail}",
        "https://notapp.example.test/api/uploads/{tail}",
        "https://app.example.test.other.example/api/uploads/{tail}",
        "https://app.example.test/wp-content/uploads/{tail}",
        "https://app.example.test/docs/api/uploads/{tail}",
        "https://app.example.test/?next=/api/uploads/{tail}",
        "https://app.example.test/#/api/uploads/{tail}",
        "ftp://app.example.test/api/uploads/{tail}",
        "mailto:/api/uploads/{tail}",
        "https://app.example.test/api/uploads/not-an-id/of-any-kind/at-all/really",
        "https://[::1/api/uploads/{tail}",
        "https://" + "a" * 5_000 + "/api/uploads/{tail}",
        "https://" + "\u4e2d" * 64 + ".example/api/uploads/{tail}",
        "https://xn--\u00e9.example/api/uploads/{tail}",
    ],
)
def test_an_address_that_leads_elsewhere_is_left_as_it_is(settings, src):
    settings.ALLOWED_HOSTS = ["app.example.test"]
    src = src.format(tail="0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10/a-key")
    assert srcs_of(uploads.kept_doc(draft_with(src), "app.example.test")) == [src]


def test_a_draft_saved_before_this_opens_without_another_briefs_key(owner, brief_id):
    other = send(owner, "post", "/api/briefs", {"keyword": "rye starter"}).json()["id"]
    made = put(owner, f"/api/briefs/{other}/uploads").json()
    key = made["outside"].rsplit("/", 1)[1]
    old = draft_with(f"///testserver{made['outside']}", f"http://testserver/api//..{made['outside'][4:]}")
    Draft.objects.filter(brief_id=brief_id).update(doc=old)
    Brief.objects.filter(id=brief_id).update(writer_brief=old)
    view = shared_link(owner, brief_id, can_edit=False)
    seen = Client().get(f"/api/shared/{view}")
    assert key not in seen.content.decode()
    assert srcs_of(seen.json()["draft"]["doc"]) == [made["url"]] * 2
    # Another brief's image still does not open through this brief's link.
    assert Client().get(f"/api/shared/{view}/uploads/{made['id']}").status_code == 404


def _run_to_an_end(parsed) -> bool:
    """Whether a pattern can look for a run of any length that must finish the text. It is tried
    again from every place in the run, so its time grows with the square of the run."""
    from re import _constants as op

    def walk(items, anchored: bool) -> bool:
        run = False
        for kind, value in items:
            if kind is op.AT:
                if value in (op.AT_END, op.AT_END_STRING) and run and not anchored:
                    return True
                anchored = anchored or value in (op.AT_BEGINNING, op.AT_BEGINNING_STRING)
            elif kind in (op.MAX_REPEAT, op.MIN_REPEAT):
                run = run or value[1] is op.MAXREPEAT
            else:
                inner = [value[3]] if kind is op.SUBPATTERN else value[1] if kind is op.BRANCH else []
                if any(walk(part, anchored) for part in inner):
                    return True
        return False

    return walk(parsed, False)


def test_no_pattern_that_reads_a_draft_looks_for_a_run_that_ends_it():
    from re import _parser

    assert _run_to_an_end(_parser.parse(r"[\t]|^[\x00-\x20]+|[\x00-\x20]+$"))
    patterns = {name: p for name, p in vars(uploads).items() if isinstance(p, re.Pattern)}
    assert patterns
    for name, pattern in patterns.items():
        if isinstance(pattern.pattern, str):
            assert not _run_to_an_end(_parser.parse(pattern.pattern, pattern.flags)), name


def test_only_a_short_host_name_is_folded(monkeypatch, settings):
    """Folding takes time that grows with the square of a run of accents. What it is given is
    counted here, not timed: never a long run, however long the address."""
    settings.ALLOWED_HOSTS = ["app.example.test"]
    folded = []

    class Counting:
        def __getattr__(self, name):
            return getattr(unicodedata, name)

        def normalize(self, form, text):
            folded.append(len(text))
            return unicodedata.normalize(form, text)

    monkeypatch.setattr(uploads, "unicodedata", Counting())
    accents = "\u0301\u0316" * 50_000
    image = "0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10"
    for src in (
        f"https://a{accents}/api/uploads/{image}/k",
        f"https://app.example.test/{accents}",
        f"https://app.example.test/api/uploads/{image}/{accents}",
        "https://" + "%CC%81%CC%96" * 20_000 + f"/api/uploads/{image}",
    ):
        uploads.kept_doc(draft_with(src), "app.example.test")
    assert folded and max(folded) <= uploads._HOST_MAX


def test_a_key_is_looked_up_once_however_many_images_a_brief_has():
    """The work is counted, not timed: a set that is asked about, never gone through."""

    class Asked(set):
        asked = 0

        def __contains__(self, item):
            type(self).asked += 1
            return super().__contains__(item)

    keys = Asked(f"{n:032d}" for n in range(5_000))
    text = "x" * 20 + f"{4_999:032d}" + "y"
    assert uploads._holds_one_of(text, keys, {32})
    assert uploads._holds_one_of(f"https://a.example/?k={text}&z=1", keys, {32})
    Asked.asked = 0
    assert not uploads._holds_one_of("/" + "x" * 1_000, keys, {32})
    assert Asked.asked <= 1_000


def test_a_briefs_keys_are_gone_through_once_for_a_whole_draft(monkeypatch):
    class Gone(set):
        times = 0

        def __iter__(self):
            type(self).times += 1
            return super().__iter__()

    keys = Gone(f"{n:032d}" for n in range(100))
    monkeypatch.setattr(uploads._Credentials, "_load", lambda self: (keys, set(), {}))
    uploads.kept_doc(draft_with(*(f"https://a.example/{'b' * 40}{n}" for n in range(500))), "", Brief())
    assert Gone.times <= 1


@pytest.mark.parametrize("name", ["xn--strae-oqa.test", "straße.test"])
def test_an_install_with_other_letters_in_its_name_knows_it_in_either_form(settings, name):
    settings.ALLOWED_HOSTS = [name]
    image = "0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10"
    for host in ("xn--strae-oqa.test", "straße.test", "STRAßE.test", "XN--STRAE-OQA.test."):
        assert str(uploads.upload_of(f"https://{host}/api/uploads/{image}/k", name)) == image
    assert uploads.upload_of(f"https://strase.test/api/uploads/{image}/k", name) is None


def test_no_long_part_of_a_host_name_is_read_as_another_alphabet(monkeypatch, settings):
    """Reading one takes time that grows with the square of its length, so what is read is measured."""
    settings.ALLOWED_HOSTS = ["app.example.test"]
    read = []
    real = uploads._label
    monkeypatch.setattr(uploads, "_label", lambda label: read.append(len(label)) or real(label))
    image = "0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10"
    letters = "".join(chr(0x4E00 + n) for n in range(990))
    for host in (letters, "\ufdfa" * 990, "xn--" + "a" * 990, ".".join([letters[:60]] * 4), "a." * 120 + "b"):
        uploads.kept_doc(draft_with(f"https://{host}/api/uploads/{image}"), "app.example.test")
    assert read and max(read) <= 63


def test_an_image_is_named_from_a_set_however_many_a_brief_has(monkeypatch):
    class Images(dict):
        def items(self):
            raise AssertionError("gone through one by one")

    image = Upload(id="0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10")
    key = "k" * 32
    images = Images({"0b9c5c0e6a8e4d0c9f530d8f1f6f2a10": image.id})
    monkeypatch.setattr(uploads._Credentials, "_load", lambda self: ({key}, set(), images))
    doc = uploads.kept_doc(draft_with(f"https://a.example/?k={key}&i={image.id}"), "", Brief())
    assert srcs_of(doc) == [f"/api/uploads/{image.id}"]


@pytest.mark.parametrize(
    "letters", ["\u13e3\u13b3", "\uab73\uab83", "\u0646\u0627\u0645\u0647\u200c\u0627\u06cc"]
)
def test_an_install_named_in_any_alphabet_knows_its_own_addresses(settings, letters):
    # Cherokee, whose capitals are what case folding keeps, and Persian with a joiner inside a word.
    coded = "xn--" + letters.lower().encode("punycode").decode() + ".test"
    image = "0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10"
    for name in (coded, f"{letters}.test"):
        settings.ALLOWED_HOSTS = [name]
        for host in (coded, f"{letters}.test"):
            assert str(uploads.upload_of(f"https://{host}/api/uploads/{image}/k", name)) == image
