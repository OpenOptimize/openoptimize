"""Request limits on shared links. See docs/decisions/0031.

Counts live in Postgres, one row per key per window, bumped with a single upsert, so
every web worker sees the same count and a burst sent at once cannot slip past.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from django.conf import settings
from django.db import connection
from django.db.models import F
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
    "figures": "Too many requests for this link.",
    "report": "Too many requests for this link.",
    "locked": "Too many requests for this link.",
    "password": "Too many tries at the password.",
    "miss": "Too many tries with links that do not work.",
    "crawlers": "Too many batches for this site.",
    "cloudflare": "Too many tries at connecting Cloudflare.",
}


class TooManyRequests(Exception):
    def __init__(self, kind: str, seconds: float) -> None:
        self.retry_after = max(1, math.ceil(seconds))
        count, unit = self.retry_after, "second"
        if count > 120:
            count, unit = math.ceil(count / 60), "minute"
        self.message = f"{MESSAGES[kind]} Try again in {count} {unit}{'' if count == 1 else 's'}."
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
        longest = max(_window(), settings.SHARED_PASSWORD_WINDOW_SECONDS)
        SharedRequestCount.objects.filter(started__lt=started - timedelta(seconds=longest)).delete()
    return count


def _window() -> int:
    return settings.SHARED_LIMIT_WINDOW_SECONDS


def _began(now: datetime, window: int) -> datetime:
    return datetime.fromtimestamp(now.timestamp() // window * window, tz=now.tzinfo)


def _take(kind: str, key: str, limit: int, window: int = 0) -> None:
    if limit <= 0:
        return
    now = timezone.now()
    window = window or _window()
    started = _began(now, window)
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


def password(request: HttpRequest, link_id: object) -> None:
    """Count a try at a link's password before it is checked, so a burst sent at once gets no more
    tries. One address runs out long before the link does, so guessing doesn't soon keep out those
    the link is for. See docs/decisions/0232."""
    window, address = settings.SHARED_PASSWORD_WINDOW_SECONDS, _at(request, link_id)
    _take("password", address, settings.SHARED_PASSWORDS_PER_ADDRESS, window)
    _take("password", f"link:{link_id}", settings.SHARED_PASSWORDS_PER_LINK, window)


def unlocking(request: HttpRequest, link_id: object) -> None:
    """Count opening a link with its password, right or not: checking one takes work."""
    _take("locked", _at(request, link_id), settings.SHARED_LIMITS["locked"])


def password_was_right(request: HttpRequest, link_id: object) -> None:
    """Give the try back: only guesses count, or an office opening one link would run out."""
    started = _began(timezone.now(), settings.SHARED_PASSWORD_WINDOW_SECONDS)
    keys = [f"password:{_at(request, link_id)}", f"password:link:{link_id}"]
    for key in keys:
        SharedRequestCount.objects.filter(key=key, started=started, count__gt=0).update(count=F("count") - 1)


def _at(request: HttpRequest, link_id: object) -> str:
    return f"link:{link_id}:{client_address(request)}"
