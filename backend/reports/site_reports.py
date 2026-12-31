"""The reports made of Search Console figures. See `registry.py`."""

from . import close_to_top, competing, losing_clicks, low_ctr, new_and_lost, registry, rising, steady

for report in (
    close_to_top.REPORT,
    low_ctr.REPORT,
    losing_clicks.REPORT,
    competing.REPORT,
    rising.REPORT,
    steady.REPORT,
    new_and_lost.SEARCHES,
    new_and_lost.PAGES,
):
    registry.add(report)
