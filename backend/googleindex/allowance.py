"""Staying under Google's limits on inspections, and sharing them out. See docs/decisions/0195.

Google allows 2,000 a day and 600 a minute for each property, and 10 million a day and 15,000 a
minute for each Google project: https://developers.google.com/webmaster-tools/limits (read in
December 2026).
"""

from __future__ import annotations

import hashlib
from collections.abc import Hashable, Mapping
from datetime import date, datetime, timedelta
from math import ceil

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from googledata.properties import google_today

from .models import Allowance

# Google's own limit for a property in a day.
A_DAY = 2_000
# What is checked by itself, so that some are always left for a person who presses Check now.
BY_ITSELF = 1_800
# Half of Google's limit: a minute of ours starts at any moment, so two can fall in one of Google's.
A_MINUTE = 300
MINUTE = timedelta(minutes=1)


class UsedUp(Exception):
    """There are no more of these today."""


class Paused(Exception):
    """Google said its limit was reached, to whichever site asked last."""

    def __init__(self, until: datetime) -> None:
        super().__init__()
        self.until = until


def key_of(site_url: str) -> str:
    return hashlib.sha256(site_url.encode()).hexdigest()


def take(site_url: str, most: int, now: datetime | None = None) -> float:
    """Count one inspection before it is made. 0 when it may go now, or how many seconds to wait
    and ask again. Raises `UsedUp` once `most` were made today, whoever made them, and `Paused`."""
    now, today = now or timezone.now(), google_today()
    key = key_of(site_url)
    with transaction.atomic():
        Allowance.objects.get_or_create(key=key, defaults={"day": today, "minute": now})
        row = Allowance.objects.select_for_update().get(key=key)
        if row.paused_until is not None and row.paused_until > now:
            raise Paused(row.paused_until)
        if row.day != today:
            row.day, row.used = today, 0
        if row.used >= most:
            raise UsedUp
        if not timedelta(0) <= now - row.minute < MINUTE:
            row.minute, row.in_minute = now, 0
        if row.in_minute >= A_MINUTE:
            return (row.minute + MINUTE - now).total_seconds()
        row.used += 1
        row.in_minute += 1
        row.save()
    return 0.0


def pause(site_url: str, until: datetime) -> None:
    """Leave the property alone, whichever site's checks are next."""
    rows = Allowance.objects.filter(key=key_of(site_url))
    # Never a shorter one than another site was told.
    rows.filter(Q(paused_until=None) | Q(paused_until__lt=until)).update(paused_until=until)


def used(site_urls: list[str]) -> dict[str, int]:
    """How many of each property's were used today."""
    rows = Allowance.objects.filter(key__in=[key_of(s) for s in site_urls], day=google_today())
    counts = dict(rows.values_list("key", "used"))
    return {s: counts.get(key_of(s), 0) for s in site_urls}


def split[T: Hashable](wanted: Mapping[T, int], most: int) -> dict[T, int]:
    """Share `most` out as evenly as it goes: nobody gets more than they want, and what the small
    ones leave goes to the others."""
    given: dict[T, int] = {}
    left = most
    ordered = sorted(wanted.items(), key=lambda item: (item[1], str(item[0])))
    for n, (who, pages) in enumerate(ordered):
        given[who] = min(pages, left // (len(ordered) - n))
        left -= given[who]
    return given


def round_days(first: int, rest: int, share: int) -> int | None:
    """How many days until every page has been checked once more. Those that go `first` and the
    `rest` take turns when a day can't hold them all. None with no share at all."""
    if first + rest == 0:
        return 0
    if share <= 0:
        return None
    if first + rest <= share:
        return 1
    half = share / 2
    for few, many in ((first, rest), (rest, first)):
        if few <= half:
            return ceil(many / (share - few))
    return ceil(max(first, rest) / half)


def since(today: date) -> date:
    """Shares looked at before this belong to sites no longer being checked."""
    return today - timedelta(days=1)
