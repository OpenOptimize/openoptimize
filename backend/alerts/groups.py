"""One alert for all that began together, for a check that can find hundreds of pages or searches."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta

from .models import Alert
from .registry import Look

TOGETHER = timedelta(days=7)


def grouped(look: Look, keys: Iterable[str]) -> dict[str, list[str]]:
    """What the check finds now, by the subject of the alert each belongs in. Give each `Found` its keys
    as `members`.

    One found before stays in its alert until it is over. New ones join the alert opened within the
    last 7 days, or start another. So there is one new alert a week at most, and one someone
    dismissed says nothing of what comes after it."""
    left = dict.fromkeys(keys)
    found: dict[str, list[str]] = {}
    for subject, going in look.going.items():
        if held := [key for key in going.members if key in left]:
            found[subject] = held
            for key in held:
                del left[key]
    if left:
        joined = [
            subject
            for subject, going in look.going.items()
            if going.status == Alert.Status.OPEN and going.since and look.day - going.since < TOGETHER
        ]
        subject = max(joined, default="", key=lambda s: (look.going[s].since, s))
        if not subject:
            subject, n = str(look.day), 1
            while subject in look.going:
                n += 1
                subject = f"{look.day}.{n}"
        found.setdefault(subject, []).extend(left)
    return found
