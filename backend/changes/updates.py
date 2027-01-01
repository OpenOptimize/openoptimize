"""Google's updates to how it ranks pages, from its public Search Status Dashboard. See
docs/decisions/0171.

They are the same for everyone, so they belong to no workspace and are read once for the install.
"""

from __future__ import annotations

import json
import logging
import re
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from django.conf import settings
from django.db import DatabaseError, transaction
from django.utils import timezone

from engine import fetch
from googledata import sitepages
from googledata.properties import GOOGLE_ZONE
from sites.models import Site

from .marks import Asked, Mark
from .models import GoogleUpdate, UpdateFeed

log = logging.getLogger(__name__)

FEED = "https://status.search.google.com/incidents.json"
# Google's id for ranking. Its schema says a product's name can change and its id doesn't.
RANKING = "rGHU1u87FJnkP6W2GwMi"
# An update, and not something of Google's that broke.
UPDATE = "SERVICE_INFORMATION"
EVERY = timedelta(hours=6)
AGAIN = timedelta(hours=1)
SECONDS = 10
FEED_MAX_BYTES = 2_000_000
NAME_MAX = 200
# As far back as Search Console goes, for a site with no figures yet.
KEPT_BY_GOOGLE = timedelta(days=487)
# An update announced this long ago that never began was called off, or Google stopped saying.
ANNOUNCED_FOR = timedelta(days=90)
# A date in California and one in UTC.
A_DAY_OUT = timedelta(days=1)

# The feed goes back about a year. These are from the dashboard's own pages, on Pacific days, for
# an install set up later or one that doesn't read the feed. The feed's own row comes first.
KNOWN: tuple[tuple[str, str, date, date], ...] = (
    ("heo3hA3QQ3rnMjqxFW5z", "December 2026 spam update", date(2026, 12, 8), date(2026, 12, 9)),
    ("AXrqxXXdtSjj3672ux7X", "December 2026 core update", date(2026, 12, 2), date(2026, 12, 18)),
    ("WLxcJyC6jMWMfryxsKMc", "November 2026 core update", date(2026, 11, 10), date(2026, 11, 24)),
    ("XhUDXP7A67iHCD2kmbVu", "September 2026 spam update", date(2026, 9, 24), date(2026, 10, 8)),
    ("LEubPCm2octf2uMqCFKE", "August 2026 spam update", date(2026, 8, 18), date(2026, 8, 21)),
    ("YUX1peHev5a4fkxLDiUQ", "June 2026 spam update", date(2026, 6, 24), date(2026, 6, 26)),
    ("wdAXJk6LRRihEjpzEeWE", "May 2026 core update", date(2026, 5, 21), date(2026, 6, 2)),
    ("7eTbAa2jWdToLkraZj5y", "March 2026 core update", date(2026, 3, 27), date(2026, 4, 8)),
    ("VbnSXAH4SmEcxPtx4YSD", "March 2026 spam update", date(2026, 3, 24), date(2026, 3, 25)),
    ("mYbNTqV1ytDc2fA8hUz4", "February 2026 Discover update", date(2026, 2, 5), date(2026, 2, 27)),
    ("DsirqJ1gpPRgVQeccPRv", "December 2025 core update", date(2025, 12, 11), date(2025, 12, 29)),
    ("a7Aainy6E9rZsmfq82xt", "August 2025 spam update", date(2025, 8, 26), date(2025, 9, 22)),
    ("riq1AuqETW46NfBCe5NT", "June 2025 core update", date(2025, 6, 30), date(2025, 7, 17)),
    ("zpmwuSwifjDjfrVdaZUx", "March 2025 core update", date(2025, 3, 13), date(2025, 3, 27)),
    ("UUq2WSouY7PhSm8zvtD1", "December 2024 spam update", date(2024, 12, 19), date(2024, 12, 26)),
    ("V9nDKuo6nWKh2ThBALgA", "December 2024 core update", date(2024, 12, 12), date(2024, 12, 18)),
    ("G7rp11wqTaTGn6JjiPF3", "November 2024 core update", date(2024, 11, 11), date(2024, 12, 5)),
    ("gVx6b2o78zke7GrMidGy", "August 2024 core update", date(2024, 8, 15), date(2024, 9, 3)),
    ("QdUeCQx3LRVbzQ3E7FiD", "June 2024 spam update", date(2024, 6, 20), date(2024, 6, 27)),
    ("iXz2PJfodvyjaVUeqxZE", "March 2024 spam update", date(2024, 3, 5), date(2024, 3, 20)),
    ("1jW2F89qC2NxJBWGiKxE", "March 2024 core update", date(2024, 3, 5), date(2024, 4, 19)),
    ("VqRTcmyQCwfpuYeaVNfn", "November 2023 reviews update", date(2023, 11, 8), date(2023, 12, 7)),
    ("WtY1CQgfqrr2cjxKbyUk", "November 2023 core update", date(2023, 11, 2), date(2023, 11, 28)),
    ("VKyoS53ULWzSp8BoDxqk", "October 2023 core update", date(2023, 10, 5), date(2023, 10, 19)),
    ("NzcEhGMDhbQEdXCS35xL", "October 2023 spam update", date(2023, 10, 4), date(2023, 10, 19)),
    ("53diuQvcEsgzqXTPBb8p", "September 2023 helpful content update", date(2023, 9, 14), date(2023, 9, 28)),
    ("nBtYtBeex4GYBbdDS2LX", "August 2023 core update", date(2023, 8, 22), date(2023, 9, 7)),
    ("5XRfC46rorevFt8yN8iR", "April 2023 reviews update", date(2023, 4, 12), date(2023, 4, 25)),
    ("Cou8Tr74r7EXNthuEsaG", "March 2023 core update", date(2023, 3, 15), date(2023, 3, 28)),
    ("NDjZ11MEUJb5i62hy5aN", "February 2023 product reviews update", date(2023, 2, 21), date(2023, 3, 7)),
    ("CxXUEK28vCKqkNocPhKR", "December 2022 link spam update", date(2022, 12, 14), date(2023, 1, 12)),
    ("XMdX5PmbMvKW4fv3CRvn", "December 2022 helpful content update", date(2022, 12, 5), date(2023, 1, 12)),
    ("SAeYuxVSo39HHotQNXHr", "October 2022 spam update", date(2022, 10, 19), date(2022, 10, 21)),
    ("ZYwuBXDhkwaoop2V5epM", "September 2022 product reviews update", date(2022, 9, 20), date(2022, 9, 26)),
    ("Y2Cg5k2xLJvfNqR58kEt", "September 2022 core update", date(2022, 9, 12), date(2022, 9, 26)),
    ("sbKc4YSptrSxcUZFDKwU", "August 2022 helpful content update", date(2022, 8, 25), date(2022, 9, 9)),
    ("Xiid524od7fpCak86sNS", "July 2022 product reviews update", date(2022, 7, 27), date(2022, 8, 2)),
    ("GHwLLtDS64a7nDng8xhD", "May 2022 core update", date(2022, 5, 25), date(2022, 6, 9)),
    ("iYWoNu4QXRsQUrzxrbLv", "March 2022 product reviews update", date(2022, 3, 23), date(2022, 4, 6)),
    ("zDCQR5mxLU3ZrQeQvwqN", "Page experience update for desktop", date(2022, 2, 22), date(2022, 3, 3)),
)


@dataclass(frozen=True)
class Update:
    """`start` is None while it is only announced, and `end` while it is rolling out."""

    id: str
    name: str
    start: date | None
    end: date | None
    announced: date | None = None

    @property
    def discover(self) -> bool:
        """About Google Discover alone, whose clicks are kept apart from Search's."""
        return "discover" in self.name.lower()


# --- reading what Google says ---------------------------------------------------------------

_LINK = re.compile(r"<[^>]*>")
_RELEASED = re.compile(r"(?<!be )\breleased\b", re.I)
_RELEASED_ON = re.compile(r"\breleased\b[^.,]*?\bon ([A-Z][a-z]+ \d{1,2}, \d{4})", re.I)
_ANNOUNCED = re.compile(r"\bpre-?announced\b", re.I)
_TO_COME = re.compile(r"\b(?:to|will) be released\b", re.I)
_COMPLETE = re.compile(r"\brollout (?:was|is) complete\b", re.I)


def _day(moment: str) -> date:
    at = datetime.fromisoformat(moment)
    return (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(GOOGLE_ZONE).date()


def _started(incident: dict[str, Any]) -> date | None:
    """The day it began to roll out. Google's own `begin` can be the day it was announced, weeks sooner,
    so what each notice says comes first."""
    early = complete = False
    for notice in sorted(incident.get("updates") or [], key=lambda n: datetime.fromisoformat(n["when"])):
        text = _LINK.sub("", notice["text"])
        released = _RELEASED.search(text) and not _ANNOUNCED.search(text)
        # A notice of one that is out can go on to say what will be released next.
        if announcing := not released and bool(_ANNOUNCED.search(text) or _TO_COME.search(text)):
            early = True
        elif released:
            begin, posted = _day(incident["begin"]), _day(notice["when"])
            on = _said_day(text)
            # A date that can't be right is a slip of the pen, so the day it was posted stands in.
            if on and begin - A_DAY_OUT <= on <= posted:
                return on
            return posted if early else begin
        complete = complete or (not announcing and bool(_COMPLETE.search(text)))
    return None if early and not complete and not incident.get("end") else _day(incident["begin"])


def _said_day(text: str) -> date | None:
    if on := _RELEASED_ON.search(text):
        for month in ("%B", "%b"):
            with suppress(ValueError):
                return datetime.strptime(on[1], f"{month} %d, %Y").date()
    return None


def parse(body: bytes) -> list[Update]:
    """The ranking updates in the feed. One that can't be read is left out and the rest are kept."""
    listed = json.loads(body)
    if not isinstance(listed, list):
        raise ValueError("The feed is not a list")
    found: dict[str, Update] = {}
    for incident in listed:
        try:
            products = {p["id"] for p in incident["affected_products"]}
            if RANKING not in products or incident["status_impact"] != UPDATE:
                continue
            start = _started(incident)
            end = _day(incident["end"]) if start and incident.get("end") else None
            uid, name = str(incident["id"]), " ".join(str(incident["external_desc"]).split())[:NAME_MAX]
            name.encode()  # Half a character can't be saved.
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", uid) or not name or "\x00" in name:
                raise ValueError("no usable id or name")
            # By id, as the same one twice can't be saved at once.
            found[uid] = Update(
                uid, name, start, max(start, end) if start and end else None, _day(incident["created"])
            )
        except (KeyError, TypeError, ValueError, OverflowError) as e:
            log.warning("Left out one of Google's search updates: %s", type(e).__name__)
    return list(found.values())


def read() -> bool:
    """Look for news when it is time to. One of the worker's housekeeping tasks."""
    if not settings.SEARCH_UPDATES or not Site.objects.exists():
        return False
    now = timezone.now()
    UpdateFeed.objects.get_or_create(id=1, defaults={"due": now})
    with transaction.atomic():
        # Another worker that is reading it has moved this on.
        if not UpdateFeed.objects.select_for_update(skip_locked=True).filter(id=1, due__lte=now).exists():
            return False
        UpdateFeed.objects.filter(id=1).update(due=now + AGAIN)
    try:
        body, _, _ = fetch.read_site_file(
            FEED, accept="application/json", limit=FEED_MAX_BYTES, seconds=SECONDS
        )
        found = parse(body)
        _save(found)
    except (httpx.HTTPError, fetch.Blocked, ValueError, RecursionError, DatabaseError) as e:
        log.warning("Could not read Google's search updates: %s", type(e).__name__)
        UpdateFeed.objects.filter(id=1).update(failed=True)
        return False
    UpdateFeed.objects.filter(id=1).update(due=now + EVERY, read=now, failed=False)
    return True


def _save(found: list[Update]) -> None:
    """None is ever deleted: one that has dropped off the end of the feed still happened."""
    GoogleUpdate.objects.bulk_create(
        [GoogleUpdate(id=u.id, name=u.name, start=u.start, end=u.end, announced=u.announced) for u in found],
        update_conflicts=True,
        unique_fields=["id"],
        update_fields=["name", "start", "end", "announced"],
    )


# --- what is known --------------------------------------------------------------------------


def known() -> list[Update]:
    """Every update, the newest first. One only announced comes before all that have begun."""
    held = {u.id: Update(u.id, u.name, u.start, u.end, u.announced) for u in GoogleUpdate.objects.all()}
    for uid, name, start, end in KNOWN:
        # One last read while it was rolling out, on an install that then stopped reading.
        if uid not in held or held[uid].end is None:
            held[uid] = Update(uid, name, start, end)
    return sorted(
        held.values(), key=lambda u: (u.start or date.max, u.announced or date.min, u.id), reverse=True
    )


def of_site(workspace, site_id) -> list[Update]:
    """Those since the site's figures begin. One from before says nothing about anything shown."""
    first = sitepages.standing(workspace, site_id).first
    since = first or datetime.now(GOOGLE_ZONE).date() - KEPT_BY_GOOGLE
    lately = timezone.now().date() - ANNOUNCED_FOR
    return [
        u
        for u in known()
        if (u.end is None or u.end >= since) and (u.start or u.announced is None or u.announced >= lately)
    ]


def marks(asked: Asked) -> list[Mark]:
    return [
        Mark(kind="update", id=u.id, start=u.start, end=u.end, title=u.name)
        for u in of_site(asked.workspace, asked.site.id)
        if u.start is not None and asked.covers(u.start, u.end)
    ]
