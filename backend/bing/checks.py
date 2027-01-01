"""What alerts say about a site's Bing figures. See docs/decisions/0184.

Fixed rules over stored figures. A missing day is unknown, so nothing is said of it.
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db.models import Max, Sum
from ninja import Field, Schema

from alerts.registry import LOOK, CannotSay, Figure, Found, Look, Point

from . import linking, state
from .models import Answer, TotalDay

SOURCE = "bing"
# Bing dates its days in this zone, so the day still running there is not the day in UTC.
ZONE = ZoneInfo("America/Los_Angeles")
HALF = timedelta(days=14)
# One already found is over at half the limits, so it doesn't come and go every day.
EASIER = 0.5


def newest(workspace, site_id: UUID) -> date | None:
    """The newest day of totals that was over when Bing last gave them."""
    row = linking.linked(workspace, site_id)
    if row is None:
        return None
    if row.imported_at is None:
        raise CannotSay("Bing's figures haven't finished importing.")
    # Not `imported_at`: an import can finish days after the totals were read.
    read = (
        Answer.objects.in_workspace(workspace).filter(bing_site=row, method="GetRankAndTrafficStats").first()
    )
    if read is None or read.error:
        raise CannotSay("Bing gave no totals at the last import.")
    over = read.asked.astimezone(ZONE).date()
    totals = TotalDay.objects.in_workspace(workspace).filter(bing_site=row, day__lt=over)
    day = totals.aggregate(d=Max("day"))["d"]
    if day is None:
        raise CannotSay("Bing has given no totals yet.")
    return day


class ClicksFell(Schema):
    percent: float = Field(default=20, gt=0, le=100, title="Fell by at least (%)")
    least: int = Field(default=20, ge=1, title="Fewest clicks lost")


def clicks_fell(look: Look) -> list[Found]:
    row = linking.linked(look.workspace, look.site.id)
    if row is None:
        return []
    days = TotalDay.objects.in_workspace(look.workspace).filter(
        bing_site=row, day__gt=look.day - 2 * HALF, day__lte=look.day
    )
    held = days.order_by("day")
    if held.count() < 2 * HALF.days:
        raise CannotSay("Bing gave no total for some of the last 28 days.")
    split = look.day - HALF
    now = held.filter(day__gt=split).aggregate(n=Sum("clicks"))["n"]
    before = held.filter(day__lte=split).aggregate(n=Sum("clicks"))["n"]
    lost = before - now
    easier = EASIER if look.was("") else 1
    if lost < look.settings.least * easier or lost * 100 < before * look.settings.percent * easier:
        return []
    return [
        Found(
            title="Clicks from Bing fell",
            severity=LOOK,
            what="Fewer clicks in the last 14 days than in the 14 before.",
            figures=[Figure("Clicks", now, before, better="more")],
            series=[Point(day, clicks) for day, clicks in held.values_list("day", "clicks")],
            series_name="Clicks",
            notes=["All of Bing: web, chat, news, images and video."],
            began=split + timedelta(days=1),
        )
    ]


class Stopped(Schema):
    pass


def import_stopped(look: Look) -> list[Found]:
    row = linking.linked(look.workspace, look.site.id)
    said = state.warning(look.workspace, row) if row else ""
    if not said:
        return []
    return [Found(title="Bing figures have stopped coming in", severity=LOOK, what=said)]
