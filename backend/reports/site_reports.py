"""The reports made of Search Console figures. See `registry.py`."""

from . import close_to_top, competing, losing_clicks, low_ctr, registry

for report in (close_to_top, low_ctr, losing_clicks, competing):
    registry.add(report.REPORT)
