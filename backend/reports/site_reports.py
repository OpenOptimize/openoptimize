"""The reports made of Search Console figures. See `registry.py`."""

from . import (
    by_position,
    close_to_top,
    competing,
    days,
    losing_clicks,
    low_ctr,
    new_and_lost,
    pages_by_month,
    rank_tracking,
    registry,
    rising,
    steady,
)

for report in (
    close_to_top.REPORT,
    low_ctr.REPORT,
    losing_clicks.REPORT,
    competing.REPORT,
    rising.REPORT,
    steady.REPORT,
    new_and_lost.SEARCHES,
    new_and_lost.PAGES,
    by_position.REPORT,
    days.REPORT,
    pages_by_month.REPORT,
    rank_tracking.REPORT,
):
    registry.add(report)
