"""Take credentials out of what people wrote before it goes into an export.

Columns that hold secrets are never written (see `archive.SECRET_FIELDS`). This is
for the rest: a share link pasted into a draft, an invite link in a writer's brief,
an access token in a note. Any of those would open something to whoever holds the
archive, so the secret part is replaced wherever it appears.

Values are redacted before anything is serialized, so the JSON's own syntax is never
touched. Two kinds of string are told apart:

- Text people wrote: every string value in a document or a free-text column. Every
  credential is removed from it, and every install key, however short.
- Names the app gives things: object keys, a document node's `type`, values of
  fields with a fixed set of values or a generated path, and a value that is exactly
  an id or an upload's address. A short install key could be any word, so it is not
  looked for in these; credentials and install keys of `LONG_KEY` characters or more
  are, since no name the app gives contains one by chance. Keys come from people too
  (a draft is JSON anyone with a share link can write), so they are checked as well.

In a document, the text a reader sees as one run is checked as one text: a document
is read as the Markdown writer reads it, so pieces split by formatting or by other
inline nodes, or that a code block runs together, are checked together. Markdown made
from a document is checked once more as a whole (`Redactor.markdown`). The check takes
time in proportion to the document's size.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import unquote, urlsplit

from django.conf import settings

from briefs.models import new_token

REDACTED = "redacted"

# The app's own links that carry a token in the path, on any host:
# share links, the shared API, invites and password resets.
_LINK = re.compile(r"(/(?:s|api/shared|invite|reset|access/invite|access/reset)/)([A-Za-z0-9_-]{16,})")
# A link to a site's figures (decision 0232). Only at a token's exact length: other websites have
# pages under /view/ too.
_VIEW = re.compile(r"(/view/)([A-Za-z0-9_-]{32})(?![A-Za-z0-9_-])")
# Access tokens and webhook secrets have their own prefixes (decision 0033). No word
# boundary before them: a token pasted straight after `_` or a letter is still a token.
_KEY = re.compile(r"(oo_|whsec_)[A-Za-z0-9_-]{20,}")
# A WordPress application password as WordPress shows it: six groups of four, perhaps wrapped
# over a line and indented. The lookahead finds one that starts part way through a run of four-letter words.
_GROUPED = re.compile(r"(?<![A-Za-z0-9])(?=((?:[A-Za-z0-9]{4}\s{1,40}){5}[A-Za-z0-9]{4})(?![A-Za-z0-9]))")
_GROUPED_LENGTH = 24
_ORDINARY = re.compile(r"[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
# Secrets the install holds in its environment. Someone may paste one into a note.
# Left out on purpose: logins and names that are not secrets (DATAFORSEO_LOGIN, the mail
# user, the bucket) and the database password's shipped default (decision 0040).
_INSTALL_KEYS = (
    "DATAFORSEO_PASSWORD",
    "FIRECRAWL_API_KEY",
    "GOOGLE_LANGUAGE_API_KEY",
    "GOOGLE_CRUX_API_KEY",
    "OPENOPTIMIZE_MAIL_PASSWORD",
    "OPENOPTIMIZE_GOOGLE_CLIENT_SECRET",
    "CLOUDFLARE_TUNNEL_TOKEN",
    "TUNNEL_TOKEN",
    "OPENOPTIMIZE_CACHE_S3_ACCESS_KEY_ID",
    "OPENOPTIMIZE_CACHE_S3_SECRET_ACCESS_KEY",
    # What the s3 cache falls back to when it has no keys of its own.
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "PGPASSWORD",
)
# The password the compose file and the setup script give the database. It is in the
# public repository and is also the product's name, so it is not looked for.
_SHIPPED_DATABASE_PASSWORD = "openoptimize"
# Share link tokens all have one length, from one alphabet.
_SHARE_TOKEN_LENGTH = len(new_token())
# A value that is exactly an id, or the address of an uploaded image.
_NAMED_VALUE = re.compile(
    r"(?:/api/uploads/)?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
# An install key this long is looked for in names too: no name the app gives contains
# one by chance (an id's longest run without a hyphen is 12 characters).
LONG_KEY = 16
# How the Markdown writer reads a node's `content`: as inline text, as a code block's
# text, or (any other node) as blocks. The redactor reads a document the same way, so
# text the writer runs together is checked together (`_role`).
_CHILD = {"paragraph": "inline", "heading": "inline", "codeBlock": "code"}
# Attributes whose values people write. Every other attribute holds a name the app
# chose (an alignment, a link's target, a code block's language).
_FREE_TEXT_ATTRS = frozenset({"alt", "title", "caption", "href", "src"})
# A Markdown escape: the backslash goes, the character after it stays.
_ESCAPE = re.compile(r"\\(.)", re.DOTALL)


def _database_passwords() -> list[str]:
    """The database password as the settings hold it and as `DATABASE_URL` writes it
    (percent-encoded)."""
    found = [settings.DATABASES["default"].get("PASSWORD") or ""]
    try:
        written = urlsplit(os.environ.get("DATABASE_URL", "")).password or ""
        found += [written, unquote(written)]
    except ValueError:
        pass  # a malformed address stops the server at start; nothing more to read here
    return found


def install_secrets() -> list[str]:
    # The link key unseals share link tokens and webhook secrets (decisions 0042, 0044).
    found = [
        settings.SECRET_KEY,
        settings.LINK_KEY,
        *_database_passwords(),
        # Stripped, as the settings read them.
        *(os.environ.get(name, "").strip() for name in _INSTALL_KEYS),
    ]
    return [k for k in found if k != _SHIPPED_DATABASE_PASSWORD]


def hash_share_token(token: str) -> str:
    """How a share link token is looked up (decision 0042)."""
    return hashlib.sha256(token.encode()).hexdigest()


class Redactor:
    def __init__(self, share_token_hashes: Iterable[str] = (), secrets: Iterable[str] = ()) -> None:
        # Share tokens are found by hash: one lookup per place a token could start, so
        # the cost grows with the text, not with how many links a workspace has.
        # `secrets` (image keys and link keys, decision 0041, and website passwords without their
        # spaces, 0068) are found the same way,
        # by the hash of each in lower case, grouped by length.
        by_length: dict[int, set[str]] = {_SHARE_TOKEN_LENGTH: set(share_token_hashes)}
        for secret in secrets:
            if secret:
                by_length.setdefault(len(secret), set()).add(hash_share_token(secret.lower()))
        self.hashed = {n: frozenset(found) for n, found in by_length.items() if found}
        self.share_hashes = self.hashed.get(_SHARE_TOKEN_LENGTH, frozenset())
        # Longest first, so a key that contains another is replaced whole.
        keys = sorted({k for k in install_secrets() if k}, key=len, reverse=True)
        self.every_key = _alternation(keys)
        self.long_keys = _alternation([k for k in keys if len(k) >= LONG_KEY])

    def _spans(self, text: str, *, name: bool = False) -> list[tuple[int, int]]:
        """Where the secrets in `text` are, as sorted ranges to replace, merged where
        they overlap. In a name, short install keys are not looked for."""
        found = [m.span(2) for pattern in (_LINK, _VIEW) for m in pattern.finditer(text)]
        found += [(m.end(1), m.end()) for m in _KEY.finditer(text)]
        keys = self.long_keys if name else self.every_key
        if keys is not None:
            found += [m.span() for m in keys.finditer(text)]
        for n, hashes in self.hashed.items():
            for run in re.finditer(rf"[A-Za-z0-9_-]{{{n},}}", text):
                word, start = run.group(), run.start()
                for i in range(len(word) - n + 1):
                    # In any case: a file name is lower-cased, and a token in it must
                    # still be found.
                    piece = word[i : i + n]
                    if hash_share_token(piece.lower()) in hashes or hash_share_token(piece) in hashes:
                        found.append((start + i, start + i + n))
        for m in _GROUPED.finditer(text):
            password = re.sub(r"\s", "", m.group(1))
            known = hash_share_token(password.lower()) in self.hashed.get(_GROUPED_LENGTH, ())
            # One whose connection has gone may still work in WordPress. Its groups are random, so
            # most of them mix letters and digits, or cases, as words and numbers don't. A
            # four-letter word right beside it goes too.
            mixed = sum(_ORDINARY.fullmatch(group) is None for group in m.group(1).split())
            if known or mixed >= 3:
                found.append(m.span(1))
        merged: list[tuple[int, int]] = []
        for start, end in sorted(found):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        return merged

    def text(self, value: str) -> str:
        """Text people wrote."""
        return _replace(value, self._spans(value))

    def name(self, value: str) -> str:
        """A name the app gives something (see the module's notes)."""
        return _replace(value, self._spans(value, name=True))

    def markdown(self, text: str) -> str:
        """A last check of Markdown made from redacted values, with its escapes undone:
        whatever shape a document had, a credential that reads whole in the file is
        taken out. As names, so a short install key never changes an image's path."""
        plain = _ESCAPE.sub(r"\1", text)
        spans = self._spans(plain, name=True)
        if not spans:
            return text
        where = []  # for each character of `plain`, where it is in `text`
        i = 0
        while i < len(text):
            if text[i] == "\\" and i + 1 < len(text):
                i += 1
            where.append(i)
            i += 1
        return _replace(text, [(where[start], where[end - 1] + 1) for start, end in spans])

    def _value(self, value: str) -> str:
        return self.name(value) if _NAMED_VALUE.fullmatch(value) else self.text(value)

    def row(self, row: dict, named: Iterable[str] = ()) -> dict:
        """A stored row: the values of the `named` fields are names, the rest as `deep`."""
        named = set(named)
        out: dict = {}
        for key, value in row.items():
            if key in named and isinstance(value, str):
                out[key] = self.name(value)
            else:
                out[key] = self.deep(value)
        return out

    def deep(self, value: Any) -> Any:
        """Every string in a stored value, at any depth, keys included. A document's
        text pieces are checked as a reader sees them (see the module's notes)."""
        pieces: list[str] = []
        _collect(value, pieces)
        joined = "".join(pieces)
        new = _split(joined, self._spans(joined), pieces) if pieces else []
        return self._rebuild(value, iter(new))

    def _rebuild(self, value: Any, texts, context: str = "block") -> Any:
        if isinstance(value, str):
            return self._value(value)
        if isinstance(value, (list, tuple)):
            out = []
            for item in value:
                role, child = _role(item, context)
                if role == "piece":
                    node = self._node(item, next(texts))
                    if node is not None:
                        out.append(node)
                elif role == "edge":
                    next(texts)  # the line break that stands for its edges
                    out.append(self._dict(item, texts, child))
                    next(texts)
                elif isinstance(item, dict):
                    out.append(self._dict(item, texts, child))
                else:
                    out.append(self._rebuild(item, texts))
            return out
        if isinstance(value, dict):
            return self._dict(value, texts)
        return value

    def _dict(self, value: dict, texts, child: str = "block") -> dict:
        out: dict = {}
        renamed: dict[str, int] = {}
        for key, item in value.items():
            name = self._key(key, out, renamed)
            if key == "type" and isinstance(item, str):
                out[name] = self.name(item)
            elif key == "attrs" and isinstance(item, dict):
                out[name] = self._attrs(item, texts)
            else:
                out[name] = self._rebuild(item, texts, child if key == "content" else "block")
        return out

    def _attrs(self, value: dict, texts) -> dict:
        out: dict = {}
        renamed: dict[str, int] = {}
        for key, item in value.items():
            name = self._key(key, out, renamed)
            if isinstance(item, str) and key not in _FREE_TEXT_ATTRS:
                out[name] = self.name(item)
            else:
                out[name] = self._rebuild(item, texts)
        return out

    def _key(self, key: Any, out: dict, renamed: dict[str, int]) -> Any:
        """The key with its secrets out. Two keys that both held one must not become one
        and lose a value: the second is `redacted-2`. Each name remembers its last
        number, so thousands of such keys take time in proportion to their number."""
        name = self.name(key) if isinstance(key, str) else key
        if name not in out:
            return name
        n = renamed.get(name, 1) + 1
        while f"{name}-{n}" in out:
            n += 1
        renamed[name] = n
        return f"{name}-{n}"

    def _node(self, node: dict, text: str) -> dict | None:
        if not text:
            return None  # wholly inside a secret that an earlier piece now stands for
        # Its marks and attributes are checked too, on their own: a link's address is one.
        out = self.deep({k: v for k, v in node.items() if k != "text"})
        out["text"] = text
        return out


def _alternation(keys: list[str]) -> re.Pattern | None:
    return re.compile("|".join(map(re.escape, keys)), re.IGNORECASE) if keys else None


def _replace(value: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return value
    out, last = [], 0
    for start, end in spans:
        out += [value[last:start], REDACTED]
        last = end
    out.append(value[last:])
    return "".join(out)


def _role(item: Any, context: str) -> tuple[str | None, str]:
    """How the Markdown writer reads `item`, found in a list it reads in `context`:
    whether it is a piece of text ("piece"), a node with a line break at each edge
    ("edge") or neither, and how its own `content` is read.

    - Blocks: a text node is a piece; any other node is a block with edges, whose
      content is read as `_CHILD` says.
    - Inline: a text node is a piece; a hard break has edges; any other node (an
      image, even a paragraph) runs into the text around it.
    - A code block: the `text` of every child is a piece, whatever its type.
    """
    if not isinstance(item, dict):
        return None, "block"
    if context == "code":
        return ("piece" if isinstance(item.get("text"), str) else None), "block"
    kind = item.get("type")
    if kind == "text" and isinstance(item.get("text"), str):
        return "piece", "block"
    if context == "inline":
        return ("edge" if kind == "hardBreak" else None), "inline"
    if isinstance(kind, str):
        return "edge", _CHILD.get(kind, "block")
    return None, "block"


def _collect(value: Any, pieces: list[str], context: str = "block") -> None:
    """A document's text pieces in reading order, as `_role` finds them, with a line
    break at the edges of each block. Other values hold no text pieces."""
    if isinstance(value, (list, tuple)):
        for item in value:
            role, child = _role(item, context)
            if role == "piece":
                pieces.append(item["text"])
            elif role == "edge":
                pieces.append("\n")
                _collect_dict(item, pieces, child)
                pieces.append("\n")
            elif isinstance(item, dict):
                _collect_dict(item, pieces, child)
            else:
                _collect(item, pieces)
    elif isinstance(value, dict):
        _collect_dict(value, pieces)


def _collect_dict(value: dict, pieces: list[str], child: str = "block") -> None:
    # In the order `_rebuild` reads them; a text node's own marks hold no text pieces.
    for key, item in value.items():
        if not (key == "type" and isinstance(item, str)):
            _collect(item, pieces, child if key == "content" else "block")


def _split(joined: str, spans: list[tuple[int, int]], pieces: list[str]) -> list[str]:
    """Each piece with the secrets in `joined` taken out. A secret is replaced in the
    piece where it starts and removed from the pieces it runs on into. Spans and pieces
    are both in order, so each is passed once."""
    out: list[str] = []
    s = 0
    offset = 0
    for piece in pieces:
        begin, end = offset, offset + len(piece)
        while s < len(spans) and spans[s][1] <= begin:
            s += 1
        kept, last, t = [], begin, s
        while t < len(spans) and spans[t][0] < end:
            start, stop = spans[t]
            kept.append(piece[last - begin : max(start, begin) - begin])
            if start >= begin:
                kept.append(REDACTED)
            last = min(stop, end)
            if stop > end:
                break
            t += 1
        kept.append(piece[last - begin :])
        out.append("".join(kept))
        offset = end
    return out
