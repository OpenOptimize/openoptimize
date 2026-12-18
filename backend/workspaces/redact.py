"""Take credentials out of what people wrote before it goes into an export.

Columns that hold secrets are never written (see `archive.SECRET_FIELDS`). This is
for the rest: a share link pasted into a draft, an invite link in a writer's brief,
an access token in a note. Any of those would open something to whoever holds the
archive, so the secret part is replaced wherever it appears.

`deep` runs on the stored values before anything else touches them: JSON writes a
newline as `\\n` and Markdown escapes underscores, and either can hide a token from a
pattern run on the text afterwards. `text` also runs on each file as written, and on
every name inside the archive.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from typing import Any

from django.conf import settings

REDACTED = "redacted"

# The app's own links that carry a token in the path, on any host:
# share links, the shared API, invites and password resets.
_LINK = re.compile(r"(/(?:s|api/shared|invite|reset|access/invite|access/reset)/)([A-Za-z0-9_-]{16,})")
# Access tokens and webhook secrets have their own prefixes (decision 0033). No word
# boundary before them: a token pasted straight after `_` or a letter is still a token.
_KEY = re.compile(r"(oo_|whsec_)[A-Za-z0-9_-]{20,}")
# Keys the install holds in its environment. Someone may paste one into a note.
_INSTALL_KEYS = ("DATAFORSEO_PASSWORD", "FIRECRAWL_API_KEY")


def install_secrets() -> list[str]:
    return [settings.SECRET_KEY, *(os.environ.get(name, "") for name in _INSTALL_KEYS)]


class Redactor:
    def __init__(self, known: Iterable[str] = ()) -> None:
        # Longest first, so a token that contains another is replaced whole.
        known = [*known, *install_secrets()]
        # Whatever their length: an install's key is a secret however short it is.
        known = sorted({k for k in known if k}, key=len, reverse=True)
        # Any case: a file name is lower-cased, and a token in it must still be found.
        self.known = re.compile("|".join(map(re.escape, known)), re.IGNORECASE) if known else None

    def text(self, value: str) -> str:
        value = _LINK.sub(lambda m: m.group(1) + REDACTED, value)
        value = _KEY.sub(lambda m: m.group(1) + REDACTED, value)
        if self.known is not None:
            value = self.known.sub(REDACTED, value)
        return value

    def deep(self, value: Any) -> Any:
        """Every string in a stored value, keys included, at any depth."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {self.deep(k): self.deep(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.deep(v) for v in value]
        return value
