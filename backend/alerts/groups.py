"""One alert for all that began together, for a check that can find hundreds of pages or searches."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta

from .models import Alert
from .registry import Look

TOGETHER = timedelta(days=7)


def grouped(look: Look, keys: Iterable[str]) -> dict[str, list[str]]:
    """What the check finds now, by the subject of the alert each belongs in. Give each `Found` its keys
    as `members`. Only for a check that waits for a day of data.

    One found before stays in its alert until it is over, and goes back to it if it returns within
    7 days. New ones join the alert opened within the last 7 days, or start another. So there is one
    new alert a week at most, and one someone dismissed says nothing of what comes after it."""
    if look.day is None:
        raise ValueError("Grouping needs a day of data")
    known = {**look.ended, **look.going}
    home: dict[str, str] = {}
    # Where it is now counts for more than where it was, and a live alert for more than one over.
    for alerts in (look.ended, look.going):
        for subject, alert in alerts.items():
            home.update(dict.fromkeys(alert.left, subject))
        for subject, alert in alerts.items():
            home.update(dict.fromkeys(alert.members, subject))
    found: dict[str, list[str]] = {}
    new = []
    for key in dict.fromkeys(keys):
        if key in home:
            found.setdefault(home[key], []).append(key)
        else:
            new.append(key)
    if new:
        joined = [
            (alert.since, subject)
            for subject, alert in look.going.items()
            if alert.status == Alert.Status.OPEN and alert.since and look.day - alert.since < TOGETHER
        ]
        subject = max(joined)[1] if joined else str(look.day)
        n = 1
        while not joined and subject in known:
            n += 1
            subject = f"{look.day}.{n}"
        found.setdefault(subject, []).extend(new)
    return found
