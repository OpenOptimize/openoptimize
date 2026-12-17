"""Take credentials out of what people wrote before it goes into an export.

Columns that hold secrets are never written (see `archive.SECRET_FIELDS`). This is
for the rest: a share link pasted into a draft, an invite link in a writer's brief,
an access token in a note. Any of those would open something to whoever holds the
archive, so the secret part is replaced wherever it appears. It runs on the text of
each JSON row and Markdown file as written, so nesting depth does not matter.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

from django.conf import settings

REDACTED = "redacted"

# The app's own links that carry a token in the path, on any host:
# share links, the shared API, invites and password resets.
_LINK = re.compile(r"(/(?:s|api/shared|invite|reset|access/invite|access/reset)/)([A-Za-z0-9_-]{16,})")
# Access tokens and webhook secrets have their own prefixes (decision 0033).
_KEY = re.compile(r"\b(oo_|whsec_)[A-Za-z0-9_-]{20,}")
# Keys the install holds in its environment. Someone may paste one into a note.
_INSTALL_KEYS = ("DATAFORSEO_PASSWORD", "FIRECRAWL_API_KEY")


def install_secrets() -> list[str]:
    return [settings.SECRET_KEY, *(os.environ.get(name, "") for name in _INSTALL_KEYS)]


class Redactor:
    def __init__(self, known: Iterable[str] = ()) -> None:
        # Longest first, so a token that contains another is replaced whole.
        known = [*known, *install_secrets()]
        self.known = sorted({k for k in known if k and len(k) >= 16}, key=len, reverse=True)

    def text(self, value: str) -> str:
        value = _LINK.sub(lambda m: m.group(1) + REDACTED, value)
        value = _KEY.sub(lambda m: m.group(1) + REDACTED, value)
        for secret in self.known:
            if secret in value:
                value = value.replace(secret, REDACTED)
        return value
