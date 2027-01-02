"""Keeps link tokens out of the logs.

A share, invite or reset link is its own proof of access, and it is in the
address, so a log line that holds the address holds a working copy of the link.
The address WordPress returns to with a new password is hidden the same way.
"""

from __future__ import annotations

import logging
import re

_TOKEN = re.compile(
    r"(/(?:api/shared|api/view|api/access/invite|api/access/reset|s|view|invite|reset)/)[A-Za-z0-9_-]{16,}"
)
# An image's address outside the app ends in its key, and a writer's copy in the link and its key
# (0041). All that follows the image's id is hidden, whatever form the id is written in.
_IMAGE_KEY = re.compile(r"(/api/uploads/[^\s\"?#/]+/)[^\s\"?#]+")
# What Google sends someone back with: a code that can be traded for access (decision 0070).
_GOOGLE = re.compile(r"(/api/google/callback/?\?)\S+")
# WordPress sends a new application password back in this address's query string (0068). All of
# it is hidden, up to the next space: a password can hold any other mark once decoded.
_CONNECTED = re.compile(r"(/api/publishing/callback[^\s?]*\?)\S*")
# What signs a request in, such as the Cloudflare token someone pastes (decision 0240).
_BEARER = re.compile(r"(\bbearer\s+)[A-Za-z0-9._~+/=-]{16,}", re.IGNORECASE)
# A percent-encoded letter, digit or mark. The server decodes these before it routes a request,
# so an address can spell a token or a key in them and still work. Spaces and control
# characters are left encoded, so a log line stays one line.
_ENCODED = re.compile(r"%(2[1-9A-Fa-f]|[3-6][0-9A-Fa-f]|7[0-9A-Ea-e])")


def _readable(text: str) -> str:
    for _ in range(4):
        plain = _ENCODED.sub(lambda found: chr(int(found.group(1), 16)), text)
        if plain == text:
            break
        text = plain
    return text


def redact(text: str) -> str:
    text = _readable(text)
    text = _GOOGLE.sub(r"\1[redacted]", _CONNECTED.sub(r"\1[redacted]", text))
    text = _BEARER.sub(r"\1[redacted]", text)
    return _IMAGE_KEY.sub(r"\1[redacted]", _TOKEN.sub(r"\1[redacted]", text))


class RedactTokens(logging.Filter):
    """For the app's own log lines, such as Django's "Forbidden: <address>"."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = redact(record.getMessage()), ()
        return True
