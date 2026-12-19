"""Images uploaded into a draft: checked by content, kept in Postgres, served so they cannot run as pages."""

from __future__ import annotations

import re
from collections.abc import Callable
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Sum
from django.http import HttpRequest, HttpResponse
from ninja.errors import HttpError

from accounts.models import hold_workspace

from .image_metadata import clean_image
from .models import Brief, Upload

# What a multipart request adds around the file itself.
_ENVELOPE = 64_000
# First half of the advisory lock that makes one upload to a brief at a time check its quota.
_QUOTA_LOCK = 7_061_003
_UNSAFE = re.compile(r"[^A-Za-z0-9._ -]+")
_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
TYPES = "PNG, JPEG, GIF or WebP"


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
    return f"/api/uploads/{upload_id}"


def out(upload: Upload) -> dict:
    return {
        "id": upload.id,
        "url": address(upload.id),
        "name": upload.name,
        "kind": upload.kind,
        "size": upload.size,
    }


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
        # The workspace before the link or brief `hold` locks (decision 0040, rule 1).
        if not hold_workspace(brief.workspace_id):
            raise HttpError(404, "Brief not found")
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


def serve(upload_id: UUID) -> HttpResponse:
    """Send an image to whoever has its address.

    The address is the proof of access, as a share link's token is: a draft is
    read on a share link and its exports are opened elsewhere, where there is no
    session. The id is random and unguessable, and the row is looked up by that
    alone, not through a workspace.
    """
    upload = Upload.objects.filter(id=upload_id).first()
    if upload is None:
        raise HttpError(404, "Image not found")
    response = HttpResponse(bytes(upload.data), content_type=upload.kind)
    # Always an image of a known type, shown and never run: no script, no frames, no guessing the type.
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    stem = upload.name.rsplit(".", 1)[0] or "image"
    response["Content-Disposition"] = f'inline; filename="{stem}.{_EXTENSIONS[upload.kind]}"'
    # An image never changes once stored, so it can be kept by any cache.
    response["Cache-Control"] = "public, max-age=31536000, immutable"
    return response
