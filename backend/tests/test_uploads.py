import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from accounts.models import Organisation, Workspace
from briefs.models import Brief, Draft, ShareLink, Upload

from .helpers import send

pytestmark = pytest.mark.django_db

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
GIF = b"GIF89a" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 64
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
    [(PNG, "image/png"), (JPEG, "image/jpeg"), (GIF, "image/gif"), (WEBP, "image/webp")],
)
def test_an_image_is_stored_and_served_as_what_its_bytes_say(owner, brief_id, data, kind):
    # The name and the stated type are wrong on purpose: neither is believed.
    made = put(owner, f"/api/briefs/{brief_id}/uploads", data, "photo.html", "text/html")
    assert made.status_code == 201
    body = made.json()
    assert body["kind"] == kind and body["size"] == len(data)
    assert body["url"] == f"/api/uploads/{body['id']}"

    # No session is needed to see it: a shared draft and an export show the same address.
    seen = Client().get(body["url"])
    assert seen.status_code == 200 and seen.content == data
    assert seen["Content-Type"] == kind
    assert seen["X-Content-Type-Options"] == "nosniff"
    assert seen["Content-Security-Policy"] == "default-src 'none'; sandbox"
    assert seen["Content-Disposition"].startswith('inline; filename="photo.')
    assert "immutable" in seen["Cache-Control"]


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
    assert writer.get(made.json()["url"]).content == PNG
    assert writer.get(f"/api/shared/{link['token']}").json()["max_upload_bytes"] > 0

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
