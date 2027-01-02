"""Request limits on shared links. See docs/decisions/0031.

Counts live in Postgres, one row per key per window, bumped with a single upsert, so
every web worker sees the same count and a burst sent at once cannot slip past.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from django.conf import settings
from django.db import connection
from django.http import HttpRequest
from django.utils import timezone

from accounts.throttle import client_address

from .models import SharedRequestCount

MESSAGES = {
    "read": "Too many requests for this link.",
    "save": "Too many changes through this link.",
    "upload": "Too many images sent through this link.",
    "image": "Too many images loaded through this link.",
    "icons": "Too many requests for icons through this link.",
    "miss": "Too many tries with links that do not work.",
    "crawlers": "Too many batches for this site.",
    "cloudflare": "Too many tries at connecting Cloudflare.",
}


class TooManyRequests(Exception):
    def __init__(self, kind: str, seconds: float) -> None:
        self.retry_after = max(1, math.ceil(seconds))
        unit = "second" if self.retry_after == 1 else "seconds"
        self.message = f"{MESSAGES[kind]} Try again in {self.retry_after} {unit}."
        super().__init__(self.message)


def _count(key: str, started: datetime) -> int:
    table = SharedRequestCount._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            INSERT INTO {table} (key, started, count) VALUES (%s, %s, 1)
            ON CONFLICT (key, started) DO UPDATE SET count = {table}.count + 1
            RETURNING count
            """,
            [key, started],
        )
        (count,) = cursor.fetchone()
    if count == 1:
        # A new window has begun for this key: clear windows that have ended.
        SharedRequestCount.objects.filter(started__lt=started - timedelta(seconds=_window())).delete()
    return count


def _window() -> int:
    return settings.SHARED_LIMIT_WINDOW_SECONDS


def _take(kind: str, key: str, limit: int) -> None:
    if limit <= 0:
        return
    now = timezone.now()
    window = _window()
    started = datetime.fromtimestamp(now.timestamp() // window * window, tz=now.tzinfo)
    if _count(f"{kind}:{key}", started) > limit:
        raise TooManyRequests(kind, (started + timedelta(seconds=window) - now).total_seconds())


def by_link(link_id: object, kind: str) -> None:
    """Count this request against the link it used. Call before the brief is read."""
    _take(kind, f"link:{link_id}", settings.SHARED_LIMITS[kind])


def by_crawler_log(log_id: object) -> None:
    """Count a batch against the site it is for, once its secret has been checked."""
    _take("crawlers", f"log:{log_id}", settings.CRAWLER_BATCHES_PER_SITE)


def by_cloudflare(site_id: object) -> None:
    """Count a try at connecting a site to Cloudflare. Each makes about a dozen requests there."""
    _take("cloudflare", f"site:{site_id}", settings.CLOUDFLARE_TRIES_PER_SITE)


def miss(request: HttpRequest) -> None:
    """Count a request whose link does not work against its address.

    Only misses count per address. A request with a working link is already held to
    that link's budget, and counting it here too would let one person at an office
    stop everyone else there.
    """
    _take("miss", "address:" + client_address(request), settings.SHARED_MISSES_PER_ADDRESS)
