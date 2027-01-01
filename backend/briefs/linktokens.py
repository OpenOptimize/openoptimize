"""Secrets at rest: share link tokens (a hash to find a link, and a sealed copy to show it again)
webhook secrets, publishing passwords, Google tokens and Slack addresses (all sealed only).

A copy of the database alone opens no shared brief, signs no webhook delivery, and signs in to
no website or Google account, and posts nothing to Slack. See docs/decisions/0042, 0044, 0068, 0070
and 0214. Each kind has its own
key label, derived from the one link
key. A label can't change: it would make everything sealed with it unreadable.
"""

from __future__ import annotations

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

# Part of the derived key. Changing it makes every sealed token unreadable.
_PURPOSE = b"openoptimize share link tokens"
# Webhook secrets get a key of their own from the same link key, so a sealed value of one kind
# never opens as the other (decision 0044). Changing it makes every sealed webhook secret unreadable.
WEBHOOK_PURPOSE = b"openoptimize webhook secrets"
# Google refresh tokens, likewise (decision 0070).
GOOGLE_PURPOSE = b"openoptimize google tokens"
# Bing Webmaster Tools API keys (decision 0180).
BING_PURPOSE = b"openoptimize bing api keys"
# The application passwords of connected websites (decision 0068), for the same reason.
PUBLISH_PURPOSE = b"openoptimize publishing passwords"
# The secrets sites send their crawler requests with (decision 0185), likewise.
CRAWLER_PURPOSE = b"openoptimize crawler log secrets"
# The Slack addresses alerts go to (decision 0214): anyone who has one can post there.
SLACK_PURPOSE = b"openoptimize slack addresses"


def hash_token(token: str) -> str:
    """The lookup hash. Unkeyed, so links keep opening if the link key changes.

    A token is 192 random bits, so its SHA-256 cannot be worked back, as in decision 0020.
    """
    return hashlib.sha256(token.encode()).hexdigest()


@lru_cache(maxsize=8)
def _fernet(key: str, purpose: bytes) -> Fernet:
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose).derive(key.encode())
    return Fernet(base64.urlsafe_b64encode(derived))


def seal(token: str, key: str | None = None, purpose: bytes = _PURPOSE) -> str:
    return _fernet(key or settings.LINK_KEY, purpose).encrypt(token.encode()).decode()


def unseal(sealed: str, key: str | None = None, purpose: bytes = _PURPOSE) -> str | None:
    """The token, or None when it was sealed with a key this server no longer has."""
    try:
        return _fernet(key or settings.LINK_KEY, purpose).decrypt(sealed.encode()).decode()
    except InvalidToken:
        return None
