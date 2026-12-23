"""A site's own time. People choose and read times as the site's clock shows them, and the site
is sent the moment that is, so its answer never depends on this server's time zone."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# As a date and time box gives it: 2027-01-05T09:00.
WALL = "%Y-%m-%dT%H:%M"
WALL_PATTERN = r"^20\d\d-\d\d-\d\dT\d\d:\d\d$"


class NoSuchTime(ValueError):
    """The message is for the person."""


def zone(name: str) -> tzinfo:
    """A connection's `time_zone`: a named zone, or a fixed offset such as "+10:00"."""
    if found := re.fullmatch(r"([+-])([01]\d):([0-5]\d)", name):
        minutes = int(found[2]) * 60 + int(found[3])
        return timezone(timedelta(minutes=-minutes if found[1] == "-" else minutes))
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as e:
        raise NoSuchTime(
            "OpenOptimize doesn't know this site's time zone. Send it as a draft, then schedule it "
            "in WordPress."
        ) from e


def moment(wall: str, name: str) -> datetime:
    """When the site's clock shows this."""
    there = zone(name)
    try:
        shown = datetime.strptime(wall, WALL)
    except ValueError as e:
        raise NoSuchTime("That isn't a date and time. Choose another.") from e
    # Of a time that comes twice as clocks go back, the first.
    found = shown.replace(tzinfo=there).astimezone(UTC)
    if found.astimezone(there).replace(tzinfo=None) != shown:
        raise NoSuchTime("The site's clock skips that time as it goes forward. Choose another.")
    return found


def wall(when: datetime, name: str) -> str:
    """What the site's clock shows then, or shows in UTC where its zone isn't known."""
    try:
        there = zone(name)
    except NoSuchTime:
        there = UTC
    return when.astimezone(there).strftime(WALL)
