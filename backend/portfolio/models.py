"""Every site of a workspace beside the others. See docs/decisions/0220."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from briefs.models import GROUP_NAME_MAX, WorkspaceOwned
from googledata.models import Property
from sites.models import Site


class SiteCount(WorkspaceOwned):
    """How far a site's `CountedDay` rows go. No row, not counted yet."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # What the site covers and its properties, as they were then (`counting.shapes`). Figures
    # counted for another shape are of another site, so they are never shown.
    shape = models.CharField(max_length=64)
    # Everything imported by then is in it.
    counted = models.DateTimeField()
    # The first and last day with figures, or none.
    first = models.DateField(null=True, blank=True)
    last = models.DateField(null=True, blank=True)
    # The last day all of is known of: with figures, or asked for once final and found quiet.
    reach = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site"], name="portfolio_sitecount_unique")]


class CountedDay(WorkspaceOwned):
    """A site's web search on one day, worked out ahead by the rules of `googledata.figures`: by
    page, and beside it as each property that could stand for the whole site counts it. There is
    a row for every day from the site's first to the last anything is known of."""

    id = models.BigAutoField(primary_key=True)
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+", db_index=False)
    # None when added up from pages.
    property = models.ForeignKey(Property, null=True, on_delete=models.CASCADE, related_name="+")
    day = models.DateField()
    clicks = models.BigIntegerField(default=0)
    impressions = models.BigIntegerField(default=0)
    # The impressions that came with a position, and the sum of each position times its impressions.
    placed = models.BigIntegerField(default=0)
    weighted = models.FloatField(default=0)
    # Whether it, or any of the site's properties when by page, has figures for the day, and
    # whether they say all there is to say of the site then.
    held = models.BooleanField(default=True)
    fits = models.BooleanField(default=True)
    # False when some or all of the day never came in, so zero here says nothing.
    known = models.BooleanField(default=True)
    # False when Google gave less than there was.
    whole = models.BooleanField(default=True)
    # When the newest of the figures it was counted from came in.
    mark = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["site", "day", "property"], name="portfolio_countedday_unique", nulls_distinct=False
            )
        ]


class SiteChoice(WorkspaceOwned):
    """How one person wants a site on their All sites. Nobody else's screen changes."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    pinned = models.BooleanField(default=False)
    hidden = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "site"], name="portfolio_sitechoice_unique")]


class SiteGroup(WorkspaceOwned):
    """Some of the workspace's sites, by client, brand or anything else. A site can be in several.
    See docs/decisions/0221."""

    name = models.CharField(max_length=GROUP_NAME_MAX)
    # Whose it is. Only a shared group can be without, once that person's login is gone.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Seen by everyone who sees the workspace's sites, or only by its owner.
    shared = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)


class GroupedSite(WorkspaceOwned):
    """A site in a group."""

    group = models.ForeignKey(SiteGroup, on_delete=models.CASCADE, related_name="+")
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "site"], name="portfolio_groupedsite_unique")]


class SiteMove(WorkspaceOwned):
    """One site that took over from another, and when. See docs/decisions/0224."""

    old = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    new = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    moved_on = models.DateField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["old", "new"], name="portfolio_sitemove_unique")]


class OverviewLayout(WorkspaceOwned):
    """Which boxes one person sees on a site's Overview, and in what order. The same for every site.
    None until they choose. See docs/decisions/0226."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    # Each box's name and whether it shows, in order. The screen knows what the names are.
    boxes = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "workspace"], name="portfolio_overview_unique")
        ]
