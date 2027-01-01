"""Reports someone saved with their own settings (docs/decisions/0150), counts kept because they take long to
make (docs/decisions/0154), and the searches someone chose to follow (docs/decisions/0157)."""

from __future__ import annotations

from django.db import models

from briefs.models import WorkspaceOwned
from sites.models import Page, Site

NAME_MAX = 80
SEARCH_MAX = 300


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


class FollowedSearch(WorkspaceOwned):
    """A search to follow for the whole site, or for one page. Target keywords are followed without a row, so
    one here says what someone decided: to follow another, or to stop following one of those."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # As `googledata.tracked.asked` gives it.
    search = models.CharField(max_length=SEARCH_MAX)
    # None for the whole site.
    page = models.ForeignKey(Page, on_delete=models.CASCADE, null=True, related_name="+")
    followed = models.BooleanField()
    # It is only stopped as a suggested target keyword, so it is followed if someone chooses it.
    only_suggested = models.BooleanField(default=False)
    decided = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["site", "search", "page"], name="reports_followedsearch_unique", nulls_distinct=False
            ),
        ]
