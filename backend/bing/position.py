"""The one place a position Bing sent becomes a position shown (docs/decisions/0180)."""

from __future__ import annotations

# Microsoft's reference says only that a position is a whole number. Until it has been compared
# with what Bing's own screen shows, it is taken as written. Change this and nothing has to be
# imported again: what Bing sent is what is kept.
SCALE = 1


def shown(raw: int | None) -> float | None:
    """A position, or None where Bing gave none. It sends a number below 1 for that."""
    if raw is None or raw < 1:
        return None
    return raw / SCALE


def average(weighted: int | None, weight: int | None) -> float | None:
    """A position averaged over rows that have one, weighted by how often each was shown.
    `weighted` is the sum of what Bing sent times impressions, `weight` of those impressions."""
    return weighted / weight / SCALE if weight else None
