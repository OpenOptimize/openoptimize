"""How the reports say things, so they all say them alike."""

from __future__ import annotations

from datetime import date


def counted(count: int, one: str, many: str = "") -> str:
    """`1 click`, `1,200 clicks`."""
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def spelled(day: date) -> str:
    """`3 March 2026`."""
    return f"{day.day} {day:%B %Y}"
