"""Reports someone saved with their own settings (docs/decisions/0150), and counts kept because they take
long to make (docs/decisions/0154)."""

from __future__ import annotations

from django.db import models

from briefs.models import WorkspaceOwned
from sites.models import Site

NAME_MAX = 80


class SavedReport(WorkspaceOwned):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # Its key in `reports.registry`. A report since taken out leaves its rows, which aren't shown.
    report = models.CharField(max_length=40)
    name = models.CharField(max_length=NAME_MAX)
    # Every setting as it was when saved, so a better default later doesn't change what it says.
    settings = models.JSONField(default=dict)
    # As `sitepages.dates` takes it: a length that moves with the newest day, or two days that don't.
    range = models.CharField(max_length=24, default="28")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "name"], name="reports_savedreport_unique"),
        ]


class SearchCount(WorkspaceOwned):
    """How many searches a site had in each group of positions, in one period. Made from the figures, so it
    can always be made again."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    start = models.DateField()
    end = models.DateField()
    # What it was made from (`appearances.in_bands`). With another mark by now, it is made again.
    mark = models.CharField(max_length=64)
    counts = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "start", "end"], name="reports_searchcount_unique"),
        ]
