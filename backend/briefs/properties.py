"""A draft's page properties: slug, excerpt, featured image (decision 0054) and how the page
looks when it is shared (decision 0120).

They are saved with the doc, in the same revision, and are never read by the scorer.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal
from uuid import UUID

from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from . import uploads
from .models import (
    ALT_MAX,
    DESCRIPTION_MAX,
    EXCERPT_MAX,
    FEATURED_CHOSEN,
    FEATURED_FIRST,
    FEATURED_NONE,
    SEO_TITLE_MAX,
    SLUG_MAX,
    SOCIAL_CHOSEN,
    SOCIAL_FEATURED,
    Brief,
    Draft,
    Upload,
)

Mode = Literal["first", "none", "chosen"]
SocialMode = Literal["featured", "chosen"]


class FeaturedIn(Schema):
    """Any key left out is kept. `image` is an upload of this brief, and only goes with `chosen`."""

    mode: Mode | None = None
    image: UUID | None = None
    alt: str | None = Field(default=None, max_length=ALT_MAX)


class SocialImageIn(Schema):
    """`image` is an upload of this brief, and only goes with `chosen`."""

    mode: SocialMode | None = None
    image: UUID | None = None


class SocialIn(Schema):
    """Any key left out is kept. A blank title or description uses the page's own."""

    title: str | None = Field(default=None, max_length=SEO_TITLE_MAX)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX)
    image: SocialImageIn | None = None


class PropertiesIn(Schema):
    excerpt: str | None = Field(default=None, max_length=EXCERPT_MAX)
    featured: FeaturedIn | None = None
    social: SocialIn | None = None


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


class SocialImageOut(Schema):
    mode: SocialMode
    image: UUID | None
    # The chosen image, or else the featured one.
    resolved: ResolvedImage | None


class SocialOut(Schema):
    # As written: blank means the SEO title and the meta description are used.
    title: str
    description: str
    image: SocialImageOut


class PropertiesOut(Schema):
    excerpt: str
    featured: FeaturedOut
    social: SocialOut


def _slug_ok(slug: str) -> bool:
    # Letters and decimal digits in any script (WordPress keeps such slugs and only encodes them
    # on the wire), plus the marks that belong to a letter, such as a Hindi vowel sign. Each part
    # between hyphens starts with a letter or digit, so a lone accent or "½" is not a slug.
    for part in slug.split("-"):
        if not part or unicodedata.category(part[0])[0] != "L" and unicodedata.category(part[0]) != "Nd":
            return False
        if not all(unicodedata.category(ch)[0] in "LM" or unicodedata.category(ch) == "Nd" for ch in part):
            return False
    return True


def check_slug(slug: str) -> str:
    """The slug as typed, or a 400 naming the field. Lower case letters, digits and single
    hyphens between them, at most 200 characters; empty is allowed and means none yet."""
    if len(slug) > SLUG_MAX:
        raise HttpError(400, f"The slug can be at most {SLUG_MAX} characters")
    if slug != slug.lower():
        raise HttpError(400, "The slug can use lower case letters, digits and hyphens only")
    if slug and not _slug_ok(slug):
        raise HttpError(
            400,
            "The slug can use lower case letters, digits and hyphens only, "
            "with no hyphen at either end or doubled",
        )
    return slug


def slug_of(keyword: str) -> str:
    """The slug a keyword makes, for a page sent with none of its own. The same as the editor
    offers (`slugOf` in frontend/src/lib/slug.ts): both are tested on one table."""

    def kept(ch: str) -> bool:
        kind = unicodedata.category(ch)
        return kind[0] in "LM" or kind == "Nd"

    text = unicodedata.normalize("NFC", keyword).lower()
    text = "".join(ch if kept(ch) else "-" for ch in text)
    text = "-".join(part for part in text.split("-") if part)[:SLUG_MAX]
    # A part can't start with a mark that belonged to a letter before it.
    parts = []
    for part in text.split("-"):
        while part and unicodedata.category(part[0])[0] == "M":
            part = part[1:]
        if part:
            parts.append(part)
    return "-".join(parts)


def named(slug: str | None, properties: PropertiesIn | None) -> list[str]:
    """The page fields a save carries, by the name a person gives them."""
    found = ["slug"] if slug is not None else []
    if properties is None:
        return found
    if properties.excerpt is not None:
        found.append("excerpt")
    featured = properties.featured
    if featured is not None:
        if featured.mode is not None or featured.image is not None:
            found.append("featured image")
        if featured.alt is not None:
            found.append("featured image alt text")
    social = properties.social
    if social is not None:
        if social.title is not None:
            found.append("social title")
        if social.description is not None:
            found.append("social description")
        if social.image is not None:
            found.append("social image")
    return found


@contextmanager
def naming_refusals(slug: str | None, properties: PropertiesIn | None) -> Iterator[None]:
    """A 403 on a save that carries page fields says which ones were not saved, so a refusal
    reads as "view only" for the field and not only for the text (decision 0054)."""
    try:
        yield
    except HttpError as error:
        fields = named(slug, properties)
        if error.status_code != 403 or not fields:
            raise
        listed = fields[0] if len(fields) == 1 else ", ".join(fields[:-1]) + " and " + fields[-1]
        verb = "was" if len(fields) == 1 else "were"
        raise HttpError(403, f"{str(error).rstrip('.')}, so the {listed} {verb} not saved") from error


def _text(value: str, what: str) -> str:
    # Postgres refuses a NUL in text: answer with the field, not a server error.
    if "\x00" in value:
        raise HttpError(400, f"The {what} can't contain a null character")
    return value


def _own_upload(brief: Brief, upload_id: UUID, what: str) -> Upload:
    upload = (
        Upload.objects.in_workspace(brief.workspace).filter(id=upload_id, brief=brief).defer("data").first()
    )
    if upload is None:
        raise HttpError(400, f"The {what} has to be an image of this brief")
    return upload


def apply(brief: Brief, draft: Draft, slug: str | None, properties: PropertiesIn | None) -> str | None:
    """Change the draft's properties in memory; the caller saves them with the doc. A key left
    out keeps what the draft holds.

    A slug that is refused does not stop the rest saving (decision 0065): the draft keeps the slug
    it had, and the answer is the reason, for the save to hand back as `slug_note`."""
    note = None
    if slug is not None:
        try:
            draft.slug = check_slug(slug)
        except HttpError as refused:
            note = str(refused)
    _apply_properties(brief, draft, properties)
    return note


def _apply_properties(brief: Brief, draft: Draft, properties: PropertiesIn | None) -> None:
    if properties is None:
        return
    if properties.excerpt is not None:
        draft.excerpt = _text(properties.excerpt, "excerpt")
    if properties.featured is not None:
        _apply_featured(brief, draft, properties.featured)
    if properties.social is not None:
        _apply_social(brief, draft, properties.social)


def _apply_featured(brief: Brief, draft: Draft, featured: FeaturedIn) -> None:
    mode = featured.mode or draft.featured_mode
    if mode == FEATURED_CHOSEN:
        image_id = featured.image or draft.featured_upload_id
        if image_id is None:
            raise HttpError(400, "Choose an image for the featured image, or use first or none")
        if featured.image is not None or draft.featured_upload_id is None:
            _own_upload(brief, image_id, "featured image")
        draft.featured_upload_id = image_id
    else:
        if featured.image is not None:
            raise HttpError(400, "An image can only be sent with the mode chosen")
        draft.featured_upload_id = None
    draft.featured_mode = mode
    if featured.alt is not None:
        draft.featured_alt = _text(featured.alt, "featured image alt text")


def _apply_social(brief: Brief, draft: Draft, social: SocialIn) -> None:
    if social.title is not None:
        draft.social_title = _text(social.title, "social title").strip()
    if social.description is not None:
        draft.social_description = _text(social.description, "social description").strip()
    if social.image is None:
        return
    mode = social.image.mode or draft.social_mode
    if mode == SOCIAL_CHOSEN:
        image_id = social.image.image or draft.social_upload_id
        if image_id is None:
            raise HttpError(400, "Choose an image for social sharing, or use featured")
        if image_id != draft.social_upload_id:
            _own_upload(brief, image_id, "social image")
        draft.social_upload_id = image_id
    else:
        if social.image.image is not None:
            raise HttpError(400, "A social image can only be sent with the mode chosen")
        draft.social_upload_id = None
    draft.social_mode = mode


def images_in(doc: object):
    """Each image node's attributes, in document order."""
    stack = [doc]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(reversed(node))
        elif isinstance(node, dict):
            attrs = node.get("attrs")
            if node.get("type") == "image" and isinstance(attrs, dict) and isinstance(attrs.get("src"), str):
                yield attrs
            stack.append(node.get("content"))


def _described(attrs: dict) -> str:
    return str(attrs.get("alt") or attrs.get("title") or "")[:ALT_MAX]


def own_shown(brief: Brief, draft: Draft, host: str) -> list[str]:
    """The brief's own images that its draft shows or has chosen, by id. Another brief's image pasted
    into the text is left out, as the featured image can't be one."""
    shown = uploads.used_in(host, draft.doc) | chosen_ids(draft)
    if not shown:
        return []
    rows = (
        Upload.objects.in_workspace(brief.workspace)
        .filter(brief=brief, id__in=shown)
        .values_list("id", flat=True)
    )
    return sorted(str(i) for i in rows)


def chosen_ids(draft: Draft) -> set[UUID]:
    """The uploads a draft names as its featured and social images, to show beside the images its
    text uses."""
    found = set()
    if draft.featured_mode == FEATURED_CHOSEN and draft.featured_upload_id:
        found.add(draft.featured_upload_id)
    if draft.social_mode == SOCIAL_CHOSEN and draft.social_upload_id:
        found.add(draft.social_upload_id)
    return found


def _mode(draft: Draft) -> str:
    # A chosen image whose upload is gone counts as "first"; the delete resets it, so this only
    # guards a row written some other way.
    if draft.featured_mode == FEATURED_CHOSEN and draft.featured_upload_id is None:
        return FEATURED_FIRST
    return draft.featured_mode


def _social_mode(draft: Draft) -> str:
    chosen = draft.social_mode == SOCIAL_CHOSEN and draft.social_upload_id is not None
    return SOCIAL_CHOSEN if chosen else SOCIAL_FEATURED


def _chosen(doc: object, upload_id: UUID, alt: str, host: str) -> dict:
    if not alt:
        shown = (_described(a) for a in images_in(doc) if uploads.upload_of(a["src"], host) == upload_id)
        alt = next(shown, "")
    return {"id": upload_id, "url": uploads.address(upload_id), "alt": alt}


def _resolved(brief: Brief, draft: Draft, mode: str, host: str) -> dict | None:
    if mode == FEATURED_NONE:
        return None
    # The text as the app shows it: an image address that carries a key or a link token is cut
    # back to the plain one first, so none of it is ever repeated here (decision 0041).
    doc = uploads.kept_doc(draft.doc, host, brief)
    if mode == FEATURED_CHOSEN:
        return _chosen(doc, draft.featured_upload_id, draft.featured_alt, host)
    images = [(a, uploads.upload_of(a["src"], host)) for a in images_in(doc)]
    local = {u for _, u in images if u is not None}
    own = (
        set(
            Upload.objects.in_workspace(brief.workspace)
            .filter(id__in=local, brief=brief)
            .values_list("id", flat=True)
        )
        if local
        else set()
    )
    # The first image that can still be shown: an outside one, or an upload of this brief that
    # is still there. A node left pointing at a deleted upload is passed over.
    for attrs, upload_id in images:
        alt = draft.featured_alt or _described(attrs)
        if upload_id is None:
            return {"id": None, "url": attrs["src"], "alt": alt}
        if upload_id in own:
            return {"id": upload_id, "url": uploads.address(upload_id), "alt": alt}
    return None


def out(brief: Brief, draft: Draft, host: str) -> dict:
    """What the API shows of a draft's properties, with the featured and social images worked out."""
    mode = _mode(draft)
    featured = _resolved(brief, draft, mode, host)
    social = _social_mode(draft)
    own = social == SOCIAL_CHOSEN
    return {
        "excerpt": draft.excerpt,
        "featured": {
            "mode": mode,
            "image": draft.featured_upload_id if mode == FEATURED_CHOSEN else None,
            "alt": draft.featured_alt,
            "resolved": featured,
        },
        "social": {
            "title": draft.social_title,
            "description": draft.social_description,
            "image": {
                "mode": social,
                "image": draft.social_upload_id if own else None,
                "resolved": _chosen(draft.doc, draft.social_upload_id, "", host) if own else featured,
            },
        },
    }


def copied_into(original: Draft, workspace_id: UUID, moved: dict[UUID, UUID]) -> dict:
    """The properties a duplicated brief's draft starts with. `original` is the source's draft,
    held by the caller; `moved` maps each of the source's images to its copy in the new brief
    (`uploads.copied_into` makes them, the chosen featured and social images among them, so no
    image is copied twice): images belong to one brief."""
    if original.workspace_id != workspace_id:
        # A draft filed under another workspace is nothing of this brief's to carry over.
        return {}
    props = {
        "slug": original.slug,
        "excerpt": original.excerpt,
        "featured_mode": _mode(original),
        "featured_alt": original.featured_alt,
        "social_title": original.social_title,
        "social_description": original.social_description,
    }
    social_id = moved.get(original.social_upload_id) if _social_mode(original) == SOCIAL_CHOSEN else None
    if social_id is not None:
        props |= {"social_mode": SOCIAL_CHOSEN, "social_upload_id": social_id}
    if props["featured_mode"] != FEATURED_CHOSEN:
        return props
    copy_id = moved.get(original.featured_upload_id)
    if copy_id is None:
        return {**props, "featured_mode": FEATURED_FIRST}
    return {**props, "featured_upload_id": copy_id}
