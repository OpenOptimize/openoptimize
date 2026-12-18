"""Keeps link tokens out of the logs.

A share, invite or reset link is its own proof of access, and it is in the
address, so a log line that holds the address holds a working copy of the link.
"""

from __future__ import annotations

import logging
import re

_TOKEN = re.compile(r"(/(?:api/shared|api/access/invite|api/access/reset|s|invite|reset)/)[A-Za-z0-9_-]{16,}")
# An image's address outside the app ends in its key, and a writer's copy in the link and its key (0041).
_IMAGE_KEY = re.compile(r"(/api/uploads/[0-9A-Fa-f-]{32,36}/)[^\s\"?#]+")


def redact(text: str) -> str:
    return _IMAGE_KEY.sub(r"\1[redacted]", _TOKEN.sub(r"\1[redacted]", text))


class RedactTokens(logging.Filter):
    """For the app's own log lines, such as Django's "Forbidden: <address>"."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = redact(record.getMessage()), ()
        return True
