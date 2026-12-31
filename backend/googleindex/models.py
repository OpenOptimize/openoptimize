"""What Google says about each page in its index: the last answer, and every change since the
first. See docs/decisions/0195.

Not to be confused with `sites.indexing`, which reads a site's pages for ourselves.
"""

from __future__ import annotations

from django.db import models

from briefs.models import WorkspaceOwned
from sites.models import ADDRESS_MAX, Page, Site

# What makes two answers differ. A new crawl alone is not a change.
STATE = (
    "verdict",
    "coverage",
    "indexed",
    "robots",
    "indexing",
    "fetch",
    "google_canonical",
    "user_canonical",
    "rich",
)


class IndexState(WorkspaceOwned):
    """How a page stood, in Google's own words and names (`IndexStatusInspectionResult`)."""

    verdict = models.CharField(max_length=40, blank=True, default="")
    # Google's sentence for it in English, such as "Crawled - currently not indexed".
    coverage = models.CharField(max_length=300, blank=True, default="")
    # Worked out from those two. Empty when Google gave neither.
    indexed = models.BooleanField(null=True)
    robots = models.CharField(max_length=40, blank=True, default="")
    indexing = models.CharField(max_length=60, blank=True, default="")
    fetch = models.CharField(max_length=40, blank=True, default="")
    google_canonical = models.TextField(blank=True, default="")
    user_canonical = models.TextField(blank=True, default="")
    # The verdict on its rich results. Empty when Google found none.
    rich = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        abstract = True


class PageIndex(IndexState):
    """A page as Google last answered for it. The page's, not a site's: Google has one answer for
    an address, whichever of its properties it is asked through."""

    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")
    # The address asked about, as a page's own can change.
    address = models.CharField(max_length=ADDRESS_MAX)
    # When Google last answered, and first did. Empty until it has.
    checked = models.DateTimeField(null=True, blank=True)
    first_checked = models.DateTimeField(null=True, blank=True)
    # When its state last became what it is.
    changed = models.DateTimeField(null=True, blank=True)
    crawled = models.DateTimeField(null=True, blank=True)
    crawled_as = models.CharField(max_length=40, blank=True, default="")
    # Google's whole answer (`UrlInspectionResult`).
    answer = models.JSONField(default=dict, blank=True)
    # When it was last asked, and why that gave no answer, if it didn't.
    tried = models.DateTimeField()
    error = models.CharField(max_length=300, blank=True, default="")
    # The hash of the property that gave no answer: another may.
    through = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["page"], name="googleindex_pageindex_unique")]


class IndexChange(IndexState):
    """A state a page came to have, and when we first saw it. The first one is there too, so the
    state before a change is the row before it."""

    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+", db_index=False)
    seen = models.DateTimeField()
    # The address it is about, as a page's own can change.
    address = models.CharField(max_length=ADDRESS_MAX)
    # Whether it was indexed before. Empty for the first, or when that wasn't known.
    was_indexed = models.BooleanField(null=True)

    class Meta:
        indexes = [models.Index(fields=["page", "seen"], name="googleindex_change_page")]


class IndexDay(WorkspaceOwned):
    """A site's pages at the end of a day on which any were checked. Kept, as its list of pages
    changes and could not say later how things stood."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # Google's day, as its allowance is counted.
    day = models.DateField()
    pages = models.IntegerField()
    # Those Google has answered for at least once. The rest are unknown, not left out.
    checked = models.IntegerField()
    indexed = models.IntegerField()
    # How many pages Google gives each reason for, in its words.
    reasons = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site", "day"], name="googleindex_day_unique")]


class Problem(models.TextChoices):
    """Why Google can't be asked, or doesn't answer."""

    NONE = ""
    CONNECT = "connect"
    RECONNECT = "reconnect"
    KEYS = "keys"
    API_OFF = "api-off"
    NO_ACCESS = "no-access"
    QUOTA = "quota"
    UNREACHABLE = "unreachable"


class SiteShare(WorkspaceOwned):
    """What a site has to check through one Search Console property, and how that goes. The sites
    using a property share its allowance by these rows."""

    Problem = Problem

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # As Google names it, and its hash. No foreign key: a property can be deleted on its own.
    site_url = models.CharField(max_length=2000)
    key = models.CharField(max_length=64, db_index=True)
    # Pages to check, and how many of those go first.
    pages = models.IntegerField(default=0)
    first = models.IntegerField(default=0)
    # The day this was last looked at, the checks it wanted that day in all, and those made by
    # themselves so far.
    day = models.DateField()
    wanted = models.IntegerField(default=0)
    used = models.IntegerField(default=0)
    problem = models.CharField(max_length=12, choices=Problem.choices, blank=True, default="")
    # Google asked for a pause, or didn't answer: how many times in a row, and until when.
    pauses = models.IntegerField(default=0)
    paused_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "key"], name="googleindex_share_unique"),
        ]


class Allowance(models.Model):
    """How many of Google's inspections of one property this install has used today, and this
    minute. Google counts them by property, whoever asks, so this belongs to no workspace. It holds
    only the hash of the property's name, and says nothing of who uses it."""

    key = models.CharField(max_length=64, primary_key=True)
    day = models.DateField()
    used = models.IntegerField(default=0)
    minute = models.DateTimeField()
    in_minute = models.IntegerField(default=0)
    # Until when Google wants no more, as it said its own limit was reached.
    paused_until = models.DateTimeField(null=True, blank=True)


class Sitemap(WorkspaceOwned):
    """A sitemap Search Console knows of, and what we last read of its file (docs/decisions/0198)."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # The property it was found through, as Google names it.
    site_url = models.CharField(max_length=2000)
    address = models.CharField(max_length=ADDRESS_MAX)
    # The hash of its address, and of the index it is in. Empty for one submitted on its own.
    key = models.CharField(max_length=64)
    within = models.CharField(max_length=64, blank=True, default="")
    # Google's name for what it is, and whether it lists other sitemaps.
    kind = models.CharField(max_length=40, blank=True, default="")
    index = models.BooleanField(default=False)
    pending = models.BooleanField(default=False)
    submitted = models.DateTimeField(null=True, blank=True)
    downloaded = models.DateTimeField(null=True, blank=True)
    warnings = models.BigIntegerField(default=0)
    errors = models.BigIntegerField(default=0)
    # How many web pages Google found in it.
    pages = models.BigIntegerField(null=True, blank=True)
    # When we last tried its file and last read it, how many addresses it had then and how many of
    # those are no page of ours, and what went wrong the last time, if anything.
    tried = models.DateTimeField(null=True, blank=True)
    read = models.DateTimeField(null=True, blank=True)
    holds = models.IntegerField(null=True, blank=True)
    away = models.IntegerField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "key", "within"], name="googleindex_sitemap_unique"),
        ]


class SitemapPage(WorkspaceOwned):
    """One of our pages that a sitemap has."""

    sitemap = models.ForeignKey(Sitemap, on_delete=models.CASCADE, related_name="+", db_index=False)
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["sitemap", "page"], name="googleindex_sitemap_page_unique"),
        ]


class SitemapCheck(WorkspaceOwned):
    """When Google was last asked for a site's sitemaps, and what was in the way."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    tried = models.DateTimeField()
    # The last time every property of the site answered.
    checked = models.DateTimeField(null=True, blank=True)
    problem = models.CharField(max_length=12, choices=Problem.choices, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site"], name="googleindex_sitemap_check_unique")]
