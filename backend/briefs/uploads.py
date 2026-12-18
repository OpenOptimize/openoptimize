"""Images uploaded into a draft: checked by content, kept in Postgres, served so they cannot run as pages.

Who may see an image, and by which address, is decision 0041.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Sum
from django.http import HttpRequest, HttpResponse
from django.utils.crypto import constant_time_compare
from ninja.errors import HttpError

from .image_metadata import clean_image
from .models import Brief, ShareLink, Upload

# What a multipart request adds around the file itself.
_ENVELOPE = 64_000
# First half of the advisory lock that makes one upload to a brief at a time check its quota.
_QUOTA_LOCK = 7_061_003
_UNSAFE = re.compile(r"[^A-Za-z0-9._ -]+")
_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
TYPES = "PNG, JPEG, GIF or WebP"
# How long a browser may keep an image without asking again.
CACHE_SECONDS = 300


def kind_of(data: bytes) -> str | None:
    """The image type the bytes themselves say they are. SVG is left out on purpose: it can carry script."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _megabytes(size: int) -> str:
    return f"{size / 1_000_000:g} MB"


def address(upload_id: UUID) -> str:
    """Where the draft keeps an image. It loads with a session in the image's workspace."""
    return f"/api/uploads/{upload_id}"


def outside_address(upload_id: UUID, key: str) -> str:
    """Where an image is seen outside the app, by anyone, until its brief is deleted."""
    return f"/api/uploads/{upload_id}/{key}"


def link_address(token: str, upload_id: UUID) -> str:
    """Where an image is seen through a share link, until that link is revoked."""
    return f"/api/shared/{token}/uploads/{upload_id}"


def out(upload: Upload, outside: str) -> dict:
    return {
        "id": upload.id,
        "url": address(upload.id),
        "outside": outside,
        "name": upload.name,
        "kind": upload.kind,
        "size": upload.size,
    }


def outside_addresses(brief: Brief) -> dict[str, str]:
    """Each of the brief's images by id, with its address for outside the app. For members only."""
    rows = Upload.objects.in_workspace(brief.workspace).filter(brief=brief).values_list("id", "key")
    return {str(upload_id): outside_address(upload_id, key) for upload_id, key in rows}


def _held(brief: Brief) -> int:
    """Bytes of images this brief holds already."""
    return Upload.objects.in_workspace(brief.workspace).filter(brief=brief).aggregate(n=Sum("size"))["n"] or 0


def store(request: HttpRequest, brief: Brief, user=None, hold: Callable[[], None] | None = None) -> Upload:
    """Keep the one file in the request as an image of this brief.

    `hold` runs inside the transaction that stores the image, after the slow work of
    reading and cleaning it, so a share link can be locked and checked again there.
    """
    limit = settings.MAX_UPLOAD_BYTES
    too_big = HttpError(413, f"That image is too big. Images can be up to {_megabytes(limit)}.")
    # Refused on the stated length, before the body is read.
    try:
        stated = int(request.headers.get("content-length") or 0)
    except ValueError:
        stated = 0
    if stated > limit + _ENVELOPE:
        raise too_big
    file = request.FILES.get("file")
    if file is None:
        raise HttpError(400, "No image was sent")
    if file.size > limit:
        raise too_big
    data = file.read()
    kind = kind_of(data)
    try:
        if kind is None:
            raise ValueError("Unsupported image type")
        data = clean_image(data, kind)
    except ValueError as error:
        raise HttpError(415, f"That file is not an image this draft can hold. Use {TYPES}.") from error
    name = _UNSAFE.sub("-", (file.name or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]).strip(" .-")[:120]
    with transaction.atomic():
        if hold is not None:
            hold()
        # One upload to a brief at a time from here to the insert, whichever link or
        # session it came through, so two cannot both read the old total and both fit.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", [_QUOTA_LOCK, str(brief.id)])
        held = _held(brief)
        if held + len(data) > settings.MAX_UPLOAD_BYTES_PER_BRIEF:
            raise HttpError(
                413,
                f"This brief already holds {_megabytes(settings.MAX_UPLOAD_BYTES_PER_BRIEF)} of images, "
                "the most this install allows for one brief.",
            )
        return Upload.objects.create(
            workspace=brief.workspace,
            brief=brief,
            name=name,
            kind=kind,
            size=len(data),
            data=data,
            created_by=user if getattr(user, "is_authenticated", False) else None,
        )


def for_member(workspace, upload_id: UUID) -> Upload | None:
    """An image seen in the app, by a member of the workspace it belongs to."""
    return Upload.objects.in_workspace(workspace).filter(id=upload_id).first()


def for_link(link: ShareLink, upload_id: UUID) -> Upload | None:
    """An image seen through a live share link: only one of the link's own brief."""
    return Upload.objects.in_workspace(link.workspace).filter(id=upload_id, brief_id=link.brief_id).first()


def for_outside(upload_id: UUID, key: str) -> Upload | None:
    """An image seen outside the app. The key is the proof, as a share link's token is.

    Looked up by id alone, across workspaces, because whoever opens it has no session.
    A wrong key answers as a missing image does.
    """
    upload = Upload.objects.filter(id=upload_id).first()
    if upload is None or not constant_time_compare(upload.key, key):
        return None
    return upload


def serve(upload: Upload | None) -> HttpResponse:
    """Send an image so it is shown and never run, and is not kept long once it is gone."""
    if upload is None:
        raise HttpError(404, "Image not found")
    response = HttpResponse(bytes(upload.data), content_type=upload.kind)
    # Always an image of a known type, shown and never run: no script, no frames, no guessing the type.
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    stem = upload.name.rsplit(".", 1)[0] or "image"
    response["Content-Disposition"] = f'inline; filename="{stem}.{_EXTENSIONS[upload.kind]}"'
    # Kept by the browser for a few minutes and never by a shared cache, so an image
    # stops loading soon after its brief is deleted, its link revoked or its member removed.
    response["Cache-Control"] = f"private, max-age={CACHE_SECONDS}"
    return response
