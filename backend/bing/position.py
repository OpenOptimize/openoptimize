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
