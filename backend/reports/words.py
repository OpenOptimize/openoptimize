"""How the reports say things, so they all say them alike."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal


def counted(count: int, one: str, many: str = "") -> str:
    """`1 click`, `1,200 clicks`."""
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def spelled(day: date) -> str:
    """`3 March 2026`."""
    return f"{day.day} {day:%B %Y}"


def tenth(value: float) -> str:
    """A position as the table has it, which goes by two decimals and rounds a half up."""
    return f"{Decimal(round(value, 2)).quantize(Decimal('0.1'), ROUND_HALF_UP)}"


def percent(rate: float) -> str:
    """A share as the table has it, which goes by four decimals and rounds a half up."""
    return f"{Decimal(round(rate, 4) * 100).quantize(Decimal('0.1'), ROUND_HALF_UP)}%"
