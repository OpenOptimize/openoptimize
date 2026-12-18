"""Take credentials out of what people wrote before it goes into an export.

Columns that hold secrets are never written (see `archive.SECRET_FIELDS`). This is
for the rest: a share link pasted into a draft, an invite link in a writer's brief,
an access token in a note. Any of those would open something to whoever holds the
archive, so the secret part is replaced wherever it appears.

Only the text people wrote is changed, string by string, before anything is
serialised: JSON keys, numbers, ids and file paths are never touched, so a short
install key cannot break the archive's structure. In a document, a run of text split
into several pieces by formatting is read as the one text a reader sees, so a token
half in bold is still found.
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
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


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
        # Whatever their length: an install's key is a secret however short it is.
        # Longest first, so a key that contains another is replaced whole.
        keys = sorted({k for k in install_secrets() if k}, key=len, reverse=True)
        self.installed = re.compile("|".join(map(re.escape, keys)), re.IGNORECASE) if keys else None

    def _spans(self, text: str) -> list[tuple[int, int]]:
        """Where the secrets in `text` are, as ranges to replace, merged where they overlap."""
        found = [m.span(2) for m in _LINK.finditer(text)]
        found += [(m.end(1), m.end()) for m in _KEY.finditer(text)]
        if self.installed is not None:
            # An id is never changed, even by a key short enough to turn up inside one:
            # images and rows are found by id.
            ids = [m.span() for m in _UUID.finditer(text)]
            for m in self.installed.finditer(text):
                if not any(a <= m.start() and m.end() <= b for a, b in ids):
                    found.append(m.span())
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
        spans = self._spans(value)
        if not spans:
            return value
        out, last = [], 0
        for start, end in spans:
            out += [value[last:start], REDACTED]
            last = end
        out.append(value[last:])
        return "".join(out)

    def deep(self, value: Any) -> Any:
        """Every string in a stored value, at any depth. Keys are the app's own names and
        stay as they are. A node's text pieces are checked together, as a reader sees
        them (see `_runs`)."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            out = {k: self.deep(v) for k, v in value.items() if k != "content"}
            if "content" in value:
                content = value["content"]
                out["content"] = self._runs(content) if isinstance(content, list) else self.deep(content)
            return out
        if isinstance(value, (list, tuple)):
            return [self.deep(v) for v in value]
        return value

    def _runs(self, nodes: list) -> list:
        """A node's children, each side-by-side run of text pieces checked as one text.
        A redacted range takes the place of the text where it starts; the rest of it is
        removed from the pieces it ran on into, which keep their own formatting."""
        out: list = []
        i = 0
        while i < len(nodes):
            if not _is_text(nodes[i]):
                out.append(self.deep(nodes[i]))
                i += 1
                continue
            j = i
            while j < len(nodes) and _is_text(nodes[j]):
                j += 1
            out.extend(self._redact_run(nodes[i:j]))
            i = j
        return out

    def _redact_run(self, run: list[dict]) -> list[dict]:
        texts = [node["text"] for node in run]
        spans = self._spans("".join(texts))
        pieces: list[str] = []
        offset = 0
        for text in texts:
            begin, end = offset, offset + len(text)
            kept, last = [], begin
            for start, stop in spans:
                if stop <= begin or start >= end:
                    continue
                kept.append(text[last - begin : max(start, begin) - begin])
                if start >= begin:
                    kept.append(REDACTED)
                last = min(stop, end)
            kept.append(text[last - begin :])
            pieces.append("".join(kept))
            offset = end
        out = []
        for node, text in zip(run, pieces, strict=True):
            if not text:
                continue  # wholly inside a secret that an earlier piece now stands for
            # Its marks and attributes are checked too: a link's address is one.
            out.append({**self.deep({k: v for k, v in node.items() if k != "text"}), "text": text})
        return out


def _is_text(node: Any) -> bool:
    return isinstance(node, dict) and node.get("type") == "text" and isinstance(node.get("text"), str)
