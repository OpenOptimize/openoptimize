"""How the reports say things, so they all say them alike."""

from __future__ import annotations


def counted(count: int, one: str, many: str = "") -> str:
    """`1 click`, `1,200 clicks`."""
    return f"{count:,} {one if count == 1 else many or one + 's'}"
