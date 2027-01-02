"""The workspace's name, logo and color on what it shares. See docs/decisions/0235."""

from __future__ import annotations

import base64
import binascii
import io
import logging

from django.db import transaction
from django.http import HttpRequest
from ninja import Field, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from PIL import Image, ImageCms, ImageOps

from accounts.access import Action
from accounts.api import allowed
from accounts.models import Workspace
from briefs.uploads import kind_of

from .holding import held
from .models import Brand

log = logging.getLogger(__name__)
router = Router(auth=django_auth)

# Twice the size it is shown at, for sharp screens.
WIDEST, TALLEST = 640, 160
MAX_SIDE = 4000
HEAVY = 60_000
# Less of a color than this, of 255, can't be seen.
FAINT = 6
MAX_BYTES = 1024 * 1024
FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
AS_PNG = "data:image/png;base64,"
UNREADABLE = "That picture can’t be used. Choose a PNG, JPEG or WebP file under 1 MB and 4,000 pixels a side."


class BrandIn(Schema):
    name: str = Field("", max_length=60, pattern=r"^[^\x00-\x1f\x7f]*$")
    # As #rrggbb, or empty for the app's own.
    accent: str = Field("", pattern=r"^(#[0-9a-fA-F]{6})?$")
    # A picture as a data address. Left out, the logo stays. Empty takes it away.
    logo: str | None = Field(None, max_length=MAX_BYTES * 4 // 3 + 100)


class BrandOut(Schema):
    name: str
    accent: str
    logo: str
    # Whether the logo is mostly light, and so needs something dark behind it.
    logo_light: bool


def of(workspace: Workspace) -> dict | None:
    """What goes on what this workspace shares, or None when nothing was set."""
    row = Brand.objects.in_workspace(workspace).first()
    if row is None or not (row.name or row.accent or row.logo):
        return None
    return _out(row)


def _out(row: Brand) -> dict:
    return {"name": row.name, "accent": row.accent, "logo": row.logo, "logo_light": row.logo_light}


@router.get("/brand", response=BrandOut)
def get_brand(request: HttpRequest):
    workspace = allowed(request, Action.MANAGE).workspace
    return _out(Brand.objects.in_workspace(workspace).first() or Brand())


@router.put("/brand", response=BrandOut)
def set_brand(request: HttpRequest, payload: BrandIn):
    """What is already shared shows it from now on."""
    workspace = allowed(request, Action.MANAGE).workspace
    given: dict = {"name": payload.name.strip(), "accent": payload.accent.lower()}
    if payload.logo is not None:
        given["logo"], given["logo_light"] = drawn(payload.logo) if payload.logo else ("", False)
    with transaction.atomic():
        held(request, workspace)
        row, _ = Brand.objects.in_workspace(workspace).update_or_create(
            defaults=given, create_defaults={**given, "workspace_id": workspace.id}
        )
    return _out(row)


def drawn(address: str) -> tuple[str, bool]:
    """The logo drawn again as a small PNG, and whether it is mostly light. Drawn again, it carries
    nothing but its pixels. What it is is read from the bytes. SVG isn't taken: it can carry script."""
    try:
        raw = base64.b64decode(address.partition(";base64,")[2], validate=True)
    except (binascii.Error, ValueError):
        raise HttpError(400, UNREADABLE) from None
    kind = FORMATS.get(kind_of(raw) or "")
    if kind is None or len(raw) > MAX_BYTES:
        raise HttpError(400, UNREADABLE)
    try:
        with Image.open(io.BytesIO(raw), formats=[kind]) as image:
            if max(image.size) > MAX_SIDE:
                raise ValueError("too large")
            logo = _plain(_eight_bit(ImageOps.exif_transpose(image)))
        # Cut to what is drawn, so an empty edge doesn't make it look small.
        edges = logo.getchannel("A").getbbox()
        if edges is None:
            raise ValueError("nothing drawn")
        logo = logo.crop(edges)
        logo.thumbnail((WIDEST, TALLEST))
        # What was rubbed out can still have its color under it.
        there = logo.getchannel("A").point(lambda alpha: 255 if alpha >= FAINT else 0)
        logo = Image.composite(logo, Image.new("RGBA", logo.size), there)
        out = io.BytesIO()
        logo.save(out, "PNG", optimize=True)
        if out.tell() > HEAVY:
            # It goes with every answer, so one like a photograph is kept to fewer colors.
            out = io.BytesIO()
            logo.quantize(256, Image.Quantize.FASTOCTREE).save(out, "PNG", optimize=True)
    # Pillow raises many kinds of error for a broken file.
    except Exception as e:
        log.info("Unreadable logo: %s", type(e).__name__)
        raise HttpError(400, UNREADABLE) from None
    return AS_PNG + base64.b64encode(out.getvalue()).decode(), _light(logo)


def _plain(image: Image.Image) -> Image.Image:
    """In the colors every screen has, without the profile that said how to read them: it can hold
    anything, and would go with the picture."""
    profile = image.info.get("icc_profile")
    # First, as a file can name one color that is see-through, which would be lost with it.
    plain = image.convert("RGBA")
    if profile:
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            plain = ImageCms.profileToProfile(plain, source, ImageCms.createProfile("sRGB")) or plain
        except (ImageCms.PyCMSError, OSError, ValueError):
            # Broken, or for print or gray. Its colors are close as they are.
            log.info("Unused color profile in a logo")
    plain.info.clear()
    return plain


def _eight_bit(image: Image.Image) -> Image.Image:
    """Pillow cuts deeper grays off at white rather than scaling them."""
    if not image.mode.startswith("I"):
        return image
    return image.convert("I").point(lambda value: value * (1 / 256)).convert("L")


def _light(logo: Image.Image) -> bool:
    small = logo.copy()
    small.thumbnail((64, 64))
    seen = [(r, g, b, a) for r, g, b, a in small.get_flattened_data() if a > 127]
    # One that fills its whole box brings its own background.
    if not seen or len(seen) > 0.97 * small.width * small.height:
        return False
    return sum(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b, _ in seen) / len(seen) > 170
