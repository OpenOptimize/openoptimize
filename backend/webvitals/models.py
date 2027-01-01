"""Core Web Vitals: how fast real people's Chrome found a site's pages, as Google publishes it.
See docs/decisions/0199.
"""

from __future__ import annotations

from django.db import models

from briefs.models import WorkspaceOwned
from sites.models import ADDRESS_MAX, Page, Site


class Form(models.TextChoices):
    PHONE = "phone"
    DESKTOP = "desktop"


class Measured(WorkspaceOwned):
    """What Google last answered about one address on one kind of device. Each figure is the 75th
    percentile, and empty when Google gives none."""

    form = models.CharField(max_length=7, choices=Form.choices)
    # The page or the whole host asked about, as either can change.
    address = models.CharField(max_length=ADDRESS_MAX)
    # The address Google's figures are for, when it isn't that one.
    measured = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    # When it was last asked about, and when Google last answered, even if only that it has no data.
    tried = models.DateTimeField()
    checked = models.DateTimeField(null=True, blank=True)
    # Largest Contentful Paint and Interaction to Next Paint in milliseconds, and Cumulative
    # Layout Shift.
    lcp = models.IntegerField(null=True, blank=True)
    inp = models.IntegerField(null=True, blank=True)
    cls = models.FloatField(null=True, blank=True)
    # The part of visits that were good, needed improving and were poor, for each of the three.
    spread = models.JSONField(default=dict, blank=True)
    # The 28 days the figures are for.
    first_day = models.DateField(null=True, blank=True)
    last_day = models.DateField(null=True, blank=True)
    # The three figures for each week Google gave, by its last day. Those it no longer gives stay.
    history = models.JSONField(default=list, blank=True)
    # Why there was no answer the last time. Empty when there was one.
    error = models.CharField(max_length=20, blank=True, default="")

    class Meta:
        abstract = True


class PageVitals(Measured):
    """One page's. The page's and not a site's, as Google has one answer for an address."""

    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "form"], name="webvitals_page_unique")]


class SiteVitals(Measured):
    """All of the host a site is on, every page of it together."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site", "form"], name="webvitals_site_unique")]


class Problem(models.TextChoices):
    NONE = ""
    KEY = "key"
    API_OFF = "api-off"
    QUOTA = "quota"
    UNREACHABLE = "unreachable"


class VitalsCheck(WorkspaceOwned):
    """How the last round of a site's went."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    tried = models.DateTimeField()
    problem = models.CharField(max_length=12, choices=Problem.choices, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site"], name="webvitals_check_unique")]


class Pace(models.Model):
    """How many requests the install's key made lately. One row: the key is everyone's here."""

    minute = models.DateTimeField()
    in_minute = models.IntegerField(default=0)
