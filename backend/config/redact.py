"""Keeps link tokens out of the logs.

A share, invite or reset link is its own proof of access, and it is in the
address, so a log line that holds the address holds a working copy of the link.
"""

from __future__ import annotations

import logging
import re

_TOKEN = re.compile(r"(/(?:api/shared|api/access/invite|api/access/reset|s|invite|reset)/)[A-Za-z0-9_-]{16,}")


def redact(text: str) -> str:
    return _TOKEN.sub(r"\1[redacted]", text)


class RedactTokens(logging.Filter):
    """For the app's own log lines, such as Django's "Forbidden: <address>"."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = redact(record.getMessage()), ()
        return True
