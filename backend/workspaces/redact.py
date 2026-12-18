"""Take credentials out of what people wrote before it goes into an export.

Columns that hold secrets are never written (see `archive.SECRET_FIELDS`). This is
for the rest: a share link pasted into a draft, an invite link in a writer's brief,
an access token in a note. Any of those would open something to whoever holds the
archive, so the secret part is replaced wherever it appears.

Values are redacted before anything is serialised, so the JSON's own syntax is never
touched. Two kinds of string are told apart:

- Text people wrote: every string value in a document or a free-text column. Every
  credential is removed from it, and every install key, however short.
- Names the app gives things: object keys, a document node's `type`, values of
  fields with a fixed set of values or a generated path, and a value that is exactly
  an id or an upload's address. A short install key could be any word, so it is not
  looked for in these; credentials and install keys of `LONG_KEY` characters or more
  are, since no name the app gives contains one by chance. Keys come from people too
  (a draft is JSON anyone with a share link can write), so they are checked as well.

In a document, the text a reader sees as one run, split into pieces by formatting or
wrapped in other inline nodes, is checked as one text: a token half in bold is still
found. The check takes time in proportion to the document's size.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable
from typing import Any

from django.conf import settings

from briefs.models import new_token

REDACTED = "redacted"

# The app's own links that carry a token in the path, on any host:
# share links, the shared API, invites and password resets.
_LINK = re.compile(r"(/(?:s|api/shared|invite|reset|access/invite|access/reset)/)([A-Za-z0-9_-]{16,})")
# Access tokens and webhook secrets have their own prefixes (decision 0033). No word
# boundary before them: a token pasted straight after `_` or a letter is still a token.
_KEY = re.compile(r"(oo_|whsec_)[A-Za-z0-9_-]{20,}")
# Keys the install holds in its environment. Someone may paste one into a note.
_INSTALL_KEYS = ("DATAFORSEO_PASSWORD", "FIRECRAWL_API_KEY")
# Share link tokens all have one length, from one alphabet.
_SHARE_TOKEN_LENGTH = len(new_token())
_TOKEN_RUN = re.compile(rf"[A-Za-z0-9_-]{{{_SHARE_TOKEN_LENGTH},}}")
# A value that is exactly an id, or the address of an uploaded image.
_NAMED_VALUE = re.compile(
    r"(?:/api/uploads/)?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
# An install key this long is looked for in names too: no name the app gives contains
# one by chance (an id's longest run without a hyphen is 12 characters).
LONG_KEY = 16
# Where Markdown starts a new line. Text either side of one never reads as one word.
_BLOCKS = frozenset(
    {
        "doc",
        "paragraph",
        "heading",
        "bulletList",
        "orderedList",
        "listItem",
        "taskList",
        "taskItem",
        "blockquote",
        "codeBlock",
        "horizontalRule",
        "hardBreak",
        "table",
        "tableRow",
        "tableCell",
        "tableHeader",
        "image",
    }
)


def install_secrets() -> list[str]:
    return [settings.SECRET_KEY, *(os.environ.get(name, "") for name in _INSTALL_KEYS)]


def hash_share_token(token: str) -> str:
    """How a share link token is looked up (decision 0042)."""
    return hashlib.sha256(token.encode()).hexdigest()


class Redactor:
    def __init__(self, share_token_hashes: Iterable[str] = ()) -> None:
        # Share tokens are found by hash: one lookup per place a token could start, so
        # the cost grows with the text, not with how many links a workspace has.
        self.share_hashes = frozenset(share_token_hashes)
        # Longest first, so a key that contains another is replaced whole.
        keys = sorted({k for k in install_secrets() if k}, key=len, reverse=True)
        self.every_key = _alternation(keys)
        self.long_keys = _alternation([k for k in keys if len(k) >= LONG_KEY])

    def _spans(self, text: str, *, name: bool = False) -> list[tuple[int, int]]:
        """Where the secrets in `text` are, as sorted ranges to replace, merged where
        they overlap. In a name, short install keys are not looked for."""
        found = [m.span(2) for m in _LINK.finditer(text)]
        found += [(m.end(1), m.end()) for m in _KEY.finditer(text)]
        keys = self.long_keys if name else self.every_key
        if keys is not None:
            found += [m.span() for m in keys.finditer(text)]
        if self.share_hashes:
            n = _SHARE_TOKEN_LENGTH
            for run in _TOKEN_RUN.finditer(text):
                word, start = run.group(), run.start()
                for i in range(len(word) - n + 1):
                    # In any case: a file name is lower-cased, and a token in it must
                    # still be found.
                    piece = word[i : i + n]
                    if (
                        hash_share_token(piece.lower()) in self.share_hashes
                        or hash_share_token(piece) in self.share_hashes
                    ):
                        found.append((start + i, start + i + n))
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

    def _rebuild(self, value: Any, texts) -> Any:
        if isinstance(value, str):
            return self._value(value)
        if isinstance(value, (list, tuple)):
            out = []
            for item in value:
                if _is_text(item):
                    node = self._node(item, next(texts))
                    if node is not None:
                        out.append(node)
                elif _is_block(item):
                    next(texts)  # the line break that stands for its edges
                    out.append(self._dict(item, texts))
                    next(texts)
                else:
                    out.append(self._rebuild(item, texts))
            return out
        if isinstance(value, dict):
            return self._dict(value, texts)
        return value

    def _dict(self, value: dict, texts) -> dict:
        out: dict = {}
        for key, item in value.items():
            name = self.name(key) if isinstance(key, str) else key
            # Two keys that both held a secret must not become one and lose a value.
            if name in out:
                n = 2
                while f"{name}-{n}" in out:
                    n += 1
                name = f"{name}-{n}"
            if key == "type" and isinstance(item, str):
                out[name] = self.name(item)
            else:
                out[name] = self._rebuild(item, texts)
        return out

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


def _collect(value: Any, pieces: list[str]) -> None:
    """A document's text pieces in reading order, with a line break at the edges of each
    block. Other values hold no text pieces."""
    if isinstance(value, (list, tuple)):
        for item in value:
            if _is_text(item):
                pieces.append(item["text"])
            elif _is_block(item):
                pieces.append("\n")
                _collect_dict(item, pieces)
                pieces.append("\n")
            else:
                _collect(item, pieces)
    elif isinstance(value, dict):
        _collect_dict(value, pieces)


def _collect_dict(value: dict, pieces: list[str]) -> None:
    # In the order `_rebuild` reads them; a text node's own marks hold no text pieces.
    for key, item in value.items():
        if not (key == "type" and isinstance(item, str)):
            _collect(item, pieces)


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


def _is_block(node: Any) -> bool:
    return isinstance(node, dict) and node.get("type") in _BLOCKS


def _is_text(node: Any) -> bool:
    return isinstance(node, dict) and node.get("type") == "text" and isinstance(node.get("text"), str)
