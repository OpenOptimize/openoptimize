"""A draft's page properties: slug, excerpt and featured image (decision 0054).

They are saved with the doc, in the same revision, and are never read by the scorer.
"""

from __future__ import annotations

import unicodedata
from typing import Literal
from uuid import UUID

from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from . import uploads
from .models import (
    ALT_MAX,
    EXCERPT_MAX,
    FEATURED_CHOSEN,
    FEATURED_FIRST,
    FEATURED_NONE,
    SLUG_MAX,
    Brief,
    Draft,
    Upload,
)

Mode = Literal["first", "none", "chosen"]


class FeaturedIn(Schema):
    """Any key left out is kept. `image` is an upload of this brief, and only goes with `chosen`."""

    mode: Mode | None = None
    image: UUID | None = None
    alt: str | None = Field(default=None, max_length=ALT_MAX)


class PropertiesIn(Schema):
    excerpt: str | None = Field(default=None, max_length=EXCERPT_MAX)
    featured: FeaturedIn | None = None


class ResolvedImage(Schema):
    # Null for an image from another site, which is not one of the brief's uploads.
    id: UUID | None
    url: str
    alt: str


class FeaturedOut(Schema):
    mode: Mode
    image: UUID | None
    alt: str
    # What "first" or "chosen" comes to, read-only, so a reader never has to work it out.
    resolved: ResolvedImage | None


class PropertiesOut(Schema):
    excerpt: str
    featured: FeaturedOut


def _slug_char(ch: str) -> bool:
    # Letters, numbers and the marks that belong to them (vowel signs in Hindi or Thai), in any
    # script: WordPress keeps such slugs and only encodes them on the wire.
    return unicodedata.category(ch)[0] in "LNM"


def check_slug(slug: str) -> str:
    """The slug as typed, or a 400 naming the field. Lower case letters, digits and single
    hyphens between them, at most 200 characters; empty is allowed and means none yet."""
    if len(slug) > SLUG_MAX:
        raise HttpError(400, f"The slug can be at most {SLUG_MAX} characters")
    if slug != slug.lower():
        raise HttpError(400, "The slug can use lower case letters, digits and hyphens only")
    if slug and (
        slug.startswith("-")
        or slug.endswith("-")
        or "--" in slug
        or not all(ch == "-" or _slug_char(ch) for ch in slug)
    ):
        raise HttpError(
            400,
            "The slug can use lower case letters, digits and hyphens only, "
            "with no hyphen at either end or doubled",
        )
    return slug


def _own_upload(brief: Brief, upload_id: UUID) -> Upload:
    upload = (
        Upload.objects.in_workspace(brief.workspace).filter(id=upload_id, brief=brief).defer("data").first()
    )
    if upload is None:
        raise HttpError(400, "The featured image has to be an image of this brief")
    return upload


def apply(brief: Brief, draft: Draft, slug: str | None, properties: PropertiesIn | None) -> None:
    """Change the draft's properties in memory; the caller saves them with the doc. A key left
    out keeps what the draft holds."""
    if slug is not None:
        draft.slug = check_slug(slug)
    if properties is None:
        return
    if properties.excerpt is not None:
        draft.excerpt = properties.excerpt
    featured = properties.featured
    if featured is None:
        return
    mode = featured.mode or draft.featured_mode
    if mode == FEATURED_CHOSEN:
        image_id = featured.image or draft.featured_upload_id
        if image_id is None:
            raise HttpError(400, "Choose an image for the featured image, or use first or none")
        if featured.image is not None or draft.featured_upload_id is None:
            _own_upload(brief, image_id)
        draft.featured_upload_id = image_id
    else:
        if featured.image is not None:
            raise HttpError(400, "An image can only be sent with the mode chosen")
        draft.featured_upload_id = None
    draft.featured_mode = mode
    if featured.alt is not None:
        draft.featured_alt = featured.alt


def _first_image(doc: object, host: str) -> dict | None:
    """The first image in document order: its address and its own description."""
    stack = [doc]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(reversed(node))
        elif isinstance(node, dict):
            attrs = node.get("attrs")
            if node.get("type") == "image" and isinstance(attrs, dict) and isinstance(attrs.get("src"), str):
                return attrs
            stack.append(node.get("content"))
    return None


def chosen_ids(draft: Draft) -> set[UUID]:
    """The upload a draft's featured image names, to show beside the images its text uses."""
    if draft.featured_mode == FEATURED_CHOSEN and draft.featured_upload_id:
        return {draft.featured_upload_id}
    return set()


def _mode(draft: Draft) -> str:
    # A chosen image whose upload is gone counts as "first"; the delete resets it, so this only
    # guards a row written some other way.
    if draft.featured_mode == FEATURED_CHOSEN and draft.featured_upload_id is None:
        return FEATURED_FIRST
    return draft.featured_mode


def _resolved(brief: Brief, draft: Draft, mode: str, host: str) -> dict | None:
    if mode == FEATURED_NONE:
        return None
    if mode == FEATURED_CHOSEN:
        upload_id = draft.featured_upload_id
        return {"id": upload_id, "url": uploads.address(upload_id), "alt": draft.featured_alt}
    attrs = _first_image(draft.doc, host)
    if attrs is None:
        return None
    upload_id = uploads.upload_of(attrs["src"], host)
    own = (
        upload_id is not None
        and Upload.objects.in_workspace(brief.workspace).filter(id=upload_id, brief=brief).exists()
    )
    alt = draft.featured_alt or str(attrs.get("alt") or attrs.get("title") or "")[:ALT_MAX]
    if own:
        return {"id": upload_id, "url": uploads.address(upload_id), "alt": alt}
    return {"id": None, "url": attrs["src"], "alt": alt}


def out(brief: Brief, draft: Draft, host: str) -> dict:
    """What the API shows of a draft's properties, with the featured image worked out."""
    mode = _mode(draft)
    return {
        "excerpt": draft.excerpt,
        "featured": {
            "mode": mode,
            "image": draft.featured_upload_id if mode == FEATURED_CHOSEN else None,
            "alt": draft.featured_alt,
            "resolved": _resolved(brief, draft, mode, host),
        },
    }


def copied_into(copy: Brief, source: Brief, user=None) -> dict:
    """The properties a duplicated brief's draft starts with. A chosen featured image is copied
    into the new brief, as images in a copied document are: images belong to one brief."""
    original = source.draft
    props = {
        "slug": original.slug,
        "excerpt": original.excerpt,
        "featured_mode": _mode(original),
        "featured_alt": original.featured_alt,
    }
    if props["featured_mode"] != FEATURED_CHOSEN:
        return props
    image = (
        Upload.objects.in_workspace(source.workspace)
        .filter(brief=source, id=original.featured_upload_id)
        .first()
    )
    if image is None:
        return {**props, "featured_mode": FEATURED_FIRST}
    made = Upload.objects.create(
        workspace=copy.workspace,
        brief=copy,
        name=image.name,
        kind=image.kind,
        size=image.size,
        data=image.data,
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )
    return {**props, "featured_upload_id": made.id}
