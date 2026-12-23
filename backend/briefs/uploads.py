"""Images uploaded into a draft: checked by content, kept in Postgres, served so they cannot run as pages.

Who may see an image, and by which address, is decision 0041.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import posixpath
import re
import socket
import unicodedata
from collections.abc import Callable
from functools import lru_cache
from urllib.parse import unquote
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F, Sum
from django.http import HttpRequest, HttpResponse
from django.http.request import split_domain_port, validate_host
from django.utils.crypto import constant_time_compare
from ninja.errors import HttpError

from accounts.models import hold_workspace

from . import limits
from .image_metadata import clean_image
from .linktokens import hash_token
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


# An upload's id in any form the API takes: hyphens anywhere or none, in braces, or as a URN.
_ID = r"(?:urn:uuid:)?\{?[0-9a-f](?:-*[0-9a-f]){31}\}?"
# Any address this install gives an upload: the kept one, one with a key, one through a link, or
# the one the public API gives a token.
_CARRIED = re.compile(
    rf"^/api/(?:(?:v1/)?uploads/({_ID})(?:/.*)?|shared/[^/]+/uploads/({_ID}))$", re.IGNORECASE | re.DOTALL
)
# The fewest characters an address with an upload's id in it can have: "/uploads/" and 32 digits.
_SHORTEST = 41
# A browser drops these from an address before it follows it: tabs and line breaks anywhere,
# and control characters and spaces at either end.
_LINE_BREAKS = str.maketrans("", "", "\t\n\r")
_AT_ENDS = "".join(map(chr, range(0x21)))
# Characters with no shape of their own, which a browser drops from a host name.
_UNSEEN = dict.fromkeys(
    [0xAD, 0x34F, 0x1806, *range(0x180B, 0x1810), *range(0x200B, 0x200E), 0x2060, 0x2064, 0xFEFF]
    + [*range(0xFE00, 0xFE10), *range(0x1BCA0, 0x1BCA4), *range(0xE0100, 0xE01F0)]
)
# Longer than any host name that resolves, whatever its letters fold to. Folding takes time that
# grows with the square of a run of accents, so nothing longer is folded.
_HOST_MAX = 1_000
# The longest a host name and each part of one can be.
_NAME_MAX = 253
_LABEL_MAX = 63
_IN_SCHEME = str.maketrans("", "", "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+-.")


def _id_of(text: str) -> UUID:
    return UUID(re.sub(r"(?i)urn:uuid:|[{}-]", "", text))


def _decoded(text: str) -> str:
    """Percent-encoding undone, as often as it was applied (a browser asks once; the server decodes once)."""
    for _ in range(4):
        plain = unquote(text)
        if plain == text:
            break
        text = plain
    return text


def _as_followed(src: str) -> str:
    """An address as a browser reads it: tabs and line breaks dropped, backslashes as slashes.

    An address can be as long as a draft, so this and all that reads one takes time in step
    with its length: no pattern here looks for a run that ends the text."""
    return src.strip().translate(_LINE_BREAKS).strip(_AT_ENDS).replace("\\", "/")


def _folded(name: str) -> str:
    """Letters that a browser takes for the same, made the same. Lower case last, as Django compares
    names in it and case folding leaves Cherokee in capitals."""
    folded = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", name).casefold())
    return folded.lower().translate(_UNSEEN)


def _label(label: str) -> str:
    """One part of a host name in the letters it stands for: `xn--strae-oqa` is `straße`."""
    if not label.startswith("xn--"):
        return label
    try:
        return _folded(label[4:].encode("ascii").decode("punycode"))
    except UnicodeError:
        return label


def _host_name(name: str) -> str:
    """A host name as a browser resolves it, or "" for one that can't be: percent-encoding undone,
    full-width and other look-alike letters folded, its ASCII form (`xn--`) as the letters it
    stands for, an IPv4 address in short or hex form written out (127.1 is 127.0.0.1), and an
    IPv6 address in one spelling.

    Names are compared as letters, never turned into their ASCII form: that takes time that grows
    with the square of a part's length, and a draft can hold thousands of names."""
    name = unquote(name).translate(_UNSEEN)
    if len(name) > _HOST_MAX:
        return ""
    name = _folded(name).replace("\u3002", ".").strip("[]").rstrip(".")
    if not name or len(name) > _NAME_MAX:
        return ""
    if name[0].isdigit() or ":" in name:
        try:
            return ipaddress.ip_address(name).compressed
        except ValueError:
            pass
        if re.fullmatch(r"[0-9a-fx.]+", name):
            try:
                return socket.inet_ntoa(socket.inet_aton(name))
            except OSError:
                pass
    labels = name.split(".")
    if any(len(label) > _LABEL_MAX for label in labels):
        return ""
    return ".".join(map(_label, labels))


# Host names in the settings, and the one a request came to: a few, asked for with every address.
@lru_cache(maxsize=64)
def _allowed(pattern: str) -> str:
    return "." + _host_name(pattern[1:]) if pattern.startswith(".") else _host_name(pattern)


def _this_install(name: str, host: str) -> bool:
    """Whether a host name in an address is one this install serves. The port is not compared: an
    address on this install's host name is treated as this install's either way. Host names are
    compared as a browser resolves them, so no spelling of one gets past."""
    hostname = _host_name(name)
    domain, _ = split_domain_port(host)
    allowed = [domain, *(h for h in settings.ALLOWED_HOSTS if h != "*")]
    return bool(hostname) and validate_host(
        hostname, [a for h in allowed if h and (a := _allowed(h)).strip(".")]
    )


def _split(rest: str) -> tuple[str, str]:
    """The host name and the path of what follows an address's `//`, as a browser splits them:
    a name and password before an `@`, and a port, are not the host's, whatever is in them."""
    ends = [at for at in map(rest.find, "/?#") if at >= 0]
    end = min(ends, default=len(rest))
    name = rest[:end].rpartition("@")[2]
    before, colon, _ = name.rpartition(":")
    if colon and (":" not in before or before.endswith("]")):
        name = before
    return name, rest[end:]


def _paths(address: str, host: str) -> list[str]:
    """The paths on this install an address can lead to, or none when it leads elsewhere.

    `https:/x` is a path on a page read over https and a host on any other, so it is read as both.
    """
    scheme, colon, rest = address.partition(":")
    if not colon or scheme.lower() not in ("http", "https"):
        # Another scheme leads elsewhere. Anything else before a colon is part of a path.
        if colon and scheme[:1].isalpha() and scheme.isascii() and scheme.translate(_IN_SCHEME) == "":
            return []
        rest = address
        if not rest.startswith("//"):
            return [rest]
        paths = []
    else:
        paths = [] if rest.startswith("//") else [rest]
    if rest.startswith("///") and rest.lstrip("/")[:4].lower() == "api/":
        # A host left out, not one called "api".
        paths.append("/" + rest.lstrip("/"))
    name, path = _split(rest.lstrip("/"))
    return [*paths, path] if _this_install(name, host) else paths


def _dots_followed(path: str) -> str:
    """A path with its `.` and `..` parts followed as a browser follows them: before any other
    percent-encoding is undone, and with an empty part counted as a part."""
    out: list[str] = []
    for part in path.split("/"):
        plain = part.lower().replace("%2e", ".") if len(part) <= 6 else part
        if plain == "..":
            if len(out) > 1:
                out.pop()
        elif plain != ".":
            out.append(part)
    return "/".join(out)


def upload_of(src: object, host: str) -> UUID | None:
    """The upload an image address on this install points to, by any of its addresses, or None."""
    if not isinstance(src, str) or len(src) < _SHORTEST:
        return None
    for whole in _paths(_as_followed(src), host):
        path = "/" + whole.partition("#")[0].partition("?")[0].removeprefix("/")
        # Read as a browser follows it, and with everything undone first, as a proxy may.
        for read in (_dots_followed(path), path):
            plain = posixpath.normpath("/" + _decoded(read).replace("\\", "/").lstrip("/"))
            if found := _CARRIED.match(plain):
                return _id_of(found.group(1) or found.group(2))
    return None


# A share link's token: 32 URL-safe characters (decision 0042).
_TOKEN_LENGTH = 32
# A run of URL-safe characters a token is looked for in.
_TOKEN_RUN = re.compile(rf"[A-Za-z0-9_-]{{{_TOKEN_LENGTH},}}")


def _token_places(run: str) -> set[str]:
    """Where a token can sit in a run so that it still works: the whole run, or its start or
    end with letters run on to the other side. Two places at most, so a draft made of many
    runs costs at most two hashes a run, and a token buried mid-run opens nothing."""
    return {run[:_TOKEN_LENGTH], run[-_TOKEN_LENGTH:]}


def _holds_one_of(text: str, secrets: set[str], lengths: set[int]) -> bool:
    """Whether any of these image keys, of these lengths, is anywhere in the text. Each place one
    could start is looked up, so the time taken does not grow with how many there are."""
    return any(
        run[at : at + length] in secrets
        for run in _TOKEN_RUN.findall(text)
        for length in lengths
        for at in range(len(run) - length + 1)
    )


class _Credentials:
    """A brief's link tokens and image keys, read only when an image address needs checking.

    Link tokens are kept sealed, so they are matched by their lookup hash: a token is found
    even when the link key has changed and it can no longer be unsealed.
    """

    def __init__(self, brief: Brief) -> None:
        self.brief = brief
        self._read: tuple[set[str], set[str], dict[str, UUID]] | None = None
        self._lengths: set[int] | None = None

    def _load(self) -> tuple[set[str], set[str], dict[str, UUID]]:
        if self._read is None:
            workspace = self.brief.workspace
            images = list(
                Upload.objects.in_workspace(workspace).filter(brief=self.brief).values_list("id", "key")
            )
            links = list(
                ShareLink.objects.in_workspace(workspace)
                .filter(brief=self.brief)
                .values_list("id", "token_hash")
            )
            held = {key for _, key in images} | {
                link_key(key, link_id) for _, key in images for link_id, _ in links
            }
            hashes = {token_hash for _, token_hash in links}
            self._read = (held, hashes, {upload_id.hex: upload_id for upload_id, _ in images})
        return self._read

    def carried_by(self, src: str) -> tuple[bool, UUID | None]:
        """Whether an address carries one of them, and which of the brief's images it names."""
        if len(src) < _TOKEN_LENGTH:
            # Shorter than any key or token, as most words are.
            return False, None
        held, hashes, images = self._load()
        if self._lengths is None:
            self._lengths = {len(key) for key in held}
        plain = _decoded(_as_followed(src))
        carries = any(_holds_one_of(text, held, self._lengths) for text in {plain, src}) or any(
            hash_token(place) in hashes
            for place in {
                place
                for text in {plain, src}
                for run in _TOKEN_RUN.findall(text)
                for place in _token_places(run)
            }
        )
        if not carries:
            return False, None
        digits = re.sub(r"[^0-9a-f]", "", plain.lower())
        places = (digits[at : at + 32] for at in range(len(digits) - 31))
        return True, next((images[place] for place in places if place in images), None)


def kept_doc(doc: object, host: str, brief: Brief | None = None) -> object:
    """A draft with every image from this install at the address the draft keeps.

    A copy pasted in, or an address typed into Add image, can carry a key or a share
    link. Kept in the draft, it would go on working for whoever reads the draft later,
    a writer on a view-only link included. Images from elsewhere are left as they are.

    With the brief, an address in any other form that still carries one of the brief's
    link tokens or image keys is caught too: it becomes the image's own address, or,
    naming none of the brief's images, it is taken out.
    """
    return _kept(doc, host, _Credentials(brief) if brief is not None else None)


def _kept(doc: object, host: str, credentials: _Credentials | None) -> object:
    if isinstance(doc, list):
        kept = (_kept(item, host, credentials) for item in doc)
        return [item for item in kept if item is not _GONE]
    if not isinstance(doc, dict):
        return doc
    attrs = doc.get("attrs")
    if doc.get("type") == "image" and isinstance(attrs, dict):
        src = _clean(attrs.get("src"), host, credentials)
        if src is _GONE:
            return _GONE
        if src is not None:
            doc = {**doc, "attrs": {**attrs, "src": src}}
    if doc.get("type") == "text":
        doc = _kept_text(doc, host, credentials)
    return {key: _kept(value, host, credentials) if key == "content" else value for key, value in doc.items()}


def _clean(src: object, host: str, credentials: _Credentials | None) -> object:
    """The address an image address, or a link to an image, is kept at: None to keep it as it
    is, or `_GONE` when it carries one of the brief's secrets and names none of its images."""
    upload_id = upload_of(src, host)
    if upload_id is None and credentials is not None and isinstance(src, str):
        carries, upload_id = credentials.carried_by(src)
        if carries and upload_id is None:
            return _GONE
    return address(upload_id) if upload_id is not None else None


# Anything in written text that could be an address: up to a space, a quote or a bracket.
_WORD = re.compile(r"[^\s<>()\[\]\"'`]+")


def _kept_text(node: dict, host: str, credentials: _Credentials | None) -> dict:
    """Text, and the links on it, with no key or link token in any address to an image.

    A link to an image, or an export pasted in as text, would otherwise hand on the key
    as surely as the image itself.
    """
    marks = node.get("marks")
    if isinstance(marks, list):
        kept_marks = []
        for mark in marks:
            attrs = mark.get("attrs") if isinstance(mark, dict) else None
            if isinstance(mark, dict) and mark.get("type") == "link" and isinstance(attrs, dict):
                href = _clean(attrs.get("href"), host, credentials)
                if href is _GONE:
                    continue
                if href is not None:
                    mark = {**mark, "attrs": {**attrs, "href": href}}
            kept_marks.append(mark)
        node = {**node, "marks": kept_marks}
    text = node.get("text")
    if isinstance(text, str) and "/" in text:

        def plain(found: re.Match[str]) -> str:
            word = found.group(0)
            if "/" not in word:
                return word
            kept = _clean(word, host, credentials)
            if kept is _GONE:
                return "[image address removed]"
            return kept if isinstance(kept, str) and kept != word else word

        node = {**node, "text": _WORD.sub(plain, text)}
    return node


# An image taken out of a draft by `_kept`.
_GONE = object()


def used_in(host: str, *docs: object) -> set[UUID]:
    """The uploads these documents show."""
    found: set[UUID] = set()

    def walk(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            attrs = node.get("attrs")
            if node.get("type") == "image" and isinstance(attrs, dict):
                upload_id = upload_of(attrs.get("src"), host)
                if upload_id is not None:
                    found.add(upload_id)
            walk(node.get("content"))

    for doc in docs:
        walk(doc)
    return found


def copied_into(
    copy: Brief,
    source: Brief,
    doc: object,
    host: str,
    user=None,
    also: set[UUID] = frozenset(),
    moved: dict[UUID, UUID] | None = None,
) -> object:
    """A copy of `doc` for a duplicated brief, with each of the source brief's images it shows
    copied into the new brief, under a new id and key, and its address changed to match.

    Images belong to one brief: left pointing at the source, they would not load through the
    copy's share links and would stop when the source was deleted.
    """
    doc = kept_doc(doc, host, source)
    # `also` are images to copy that the text does not show, such as a chosen featured image;
    # `moved` is filled in with each image's new id for the caller.
    shown = used_in(host, doc) | set(also)
    moved = {} if moved is None else moved
    for image in Upload.objects.in_workspace(source.workspace).filter(brief=source, id__in=shown):
        made = Upload.objects.create(
            workspace=copy.workspace,
            brief=copy,
            name=image.name,
            kind=image.kind,
            size=image.size,
            data=image.data,
            created_by=user if getattr(user, "is_authenticated", False) else None,
        )
        moved[image.id] = made.id

    def walk(node: object) -> object:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        attrs = node.get("attrs")
        if node.get("type") == "image" and isinstance(attrs, dict):
            upload_id = upload_of(attrs.get("src"), host)
            if upload_id in moved:
                node = {**node, "attrs": {**attrs, "src": address(moved[upload_id])}}
        return {key: walk(value) if key == "content" else value for key, value in node.items()}

    return walk(doc)


def link_key(key: str, link_id: UUID) -> str:
    """An image's key for one share link. It opens the image only while that link is live.

    Made from the image's own key, so a writer's copy never carries the link's token,
    and nobody without the image's key can make one.
    """
    digest = hmac.new(key.encode(), f"link:{link_id}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def link_outside_address(upload_id: UUID, link_id: UUID, key: str) -> str:
    """Where an image a writer copies out is seen, by anyone, until that writer's link is revoked."""
    return f"/api/uploads/{upload_id}/{link_id}/{link_key(key, link_id)}"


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


def link_outside_addresses(link: ShareLink, shown: set[UUID]) -> dict[str, str]:
    """The address a writer's copy carries, for each image the draft or the writer's brief shows.

    Only those: an image uploaded and taken out again, or never put in, is not the
    writer's to see.
    """
    rows = (
        Upload.objects.in_workspace(link.workspace)
        .filter(brief_id=link.brief_id, brief__workspace=link.workspace, id__in=shown)
        .values_list("id", "key")
    )
    return {str(upload_id): link_outside_address(upload_id, link.id, key) for upload_id, key in rows}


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


def _consistent():
    """Images whose brief is in the image's own workspace. A row that disagrees opens nothing."""
    return Upload.objects.filter(brief__workspace_id=F("workspace_id"))


def for_member(workspace, upload_id: UUID) -> Upload | None:
    """An image seen in the app, by a member of the workspace it belongs to."""
    return Upload.objects.in_workspace(workspace).filter(id=upload_id, brief__workspace=workspace).first()


def for_link(link: ShareLink, upload_id: UUID) -> Upload | None:
    """An image seen through a live share link: only one of the link's own brief."""
    return (
        Upload.objects.in_workspace(link.workspace)
        .filter(id=upload_id, brief_id=link.brief_id, brief__workspace=link.workspace)
        .first()
    )


def for_outside(upload_id: UUID, key: str) -> Upload | None:
    """An image seen outside the app. The key is the proof, as a share link's token is.

    Looked up by id alone, across workspaces, because whoever opens it has no session.
    Only the key is read until it matches, so a wrong key never loads the image.
    A wrong key answers as a missing image does.
    """
    kept = _consistent().filter(id=upload_id).values_list("key", flat=True).first()
    if kept is None or not constant_time_compare(kept, key):
        return None
    return _consistent().filter(id=upload_id).first()


def for_link_outside(upload_id: UUID, link_id: UUID, key: str) -> Upload | None:
    """An image a writer copied out, seen while their link is live.

    The link must be live, for the image's own brief, in the image's workspace, and the
    key must be the one made for that link. Only then is the link's budget counted and
    the image read.
    """
    row = _consistent().filter(id=upload_id).values("key", "brief_id", "workspace_id").first()
    if row is None or not constant_time_compare(link_key(row["key"], link_id), key):
        return None
    live = ShareLink.objects.filter(
        id=link_id, revoked__isnull=True, brief_id=row["brief_id"], workspace_id=row["workspace_id"]
    ).exists()
    if not live:
        return None
    limits.by_link(link_id, "image")
    return _consistent().filter(id=upload_id).first()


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
