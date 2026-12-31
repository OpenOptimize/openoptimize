"""How visits are written out, for every screen that shows them."""

from __future__ import annotations

from datetime import date
from typing import Literal

from ninja import Schema

Measure = Literal["sessions", "new_people", "engagement", "key_events", "revenue"]


class FiguresOut(Schema):
    """Each is None when Google can't say, which is never 0."""

    sessions: int | None
    new_people: int | None
    # Of the visits, how many were engaged: from 0 to 1.
    engagement: float | None
    # Seconds the site was in front of someone, for each visit.
    time: float | None
    key_events: float | None
    revenue: float | None


class PointOut(Schema):
    start: date
    end: date
    now: FiguresOut | None
    before: FiguresOut | None
    before_start: date | None
    before_end: date | None
    part: bool


class DayOut(FiguresOut):
    day: date
    # Not in, though a later one is, or another chart beside this one has it.
    missing: bool


class ChartOut(Schema):
    now: FiguresOut
    before: FiguresOut | None
    points: list[PointOut]
    # Days Google may still change. In none of the figures.
    changing: list[DayOut]
    # These figures aren't in yet, or Google has none.
    absent: bool
