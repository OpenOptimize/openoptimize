"""Filters a person saved, and those too long for an address. See docs/decisions/0161."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from briefs.models import WorkspaceOwned
from sites.models import Site

NAME_MAX = 80


class SavedFilter(WorkspaceOwned):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=NAME_MAX)
    # As `filters.tree` reads them.
    conditions = models.JSONField()
    # For everyone who sees the site's pages, or only for whoever made it.
    shared = models.BooleanField(default=False)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "made_by", "name"], name="filters_savedfilter_name"),
        ]


class KeptFilter(WorkspaceOwned):
    """Conditions an address names by id, as a pasted list can be longer than an address may be. Never
    changed, so a link always opens what it did."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # Of the conditions, so the same ones are kept once.
    digest = models.CharField(max_length=64)
    conditions = models.JSONField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "digest"], name="filters_keptfilter_unique"),
        ]


class BrandWords(WorkspaceOwned):
    """What people call the site, by which its searches are told apart (docs/decisions/0162)."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    words = models.JSONField(default=list)
    # Searches with one of these aren't branded, whatever else they have.
    never = models.JSONField(default=list, blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site"], name="filters_brandwords_unique")]


class SiteGroup(WorkspaceOwned):
    """Pages or searches looked at together, by rules, by hand or both. Who is in it is never kept: it
    is worked out when asked for, so it is always up to date (docs/decisions/0164)."""

    class Kind(models.TextChoices):
        PAGE = "page"
        QUERY = "query"

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    name = models.CharField(max_length=NAME_MAX)
    # As `filters.tree` reads them. Empty for one chosen by hand alone.
    rules = models.JSONField(default=list, blank=True)
    # Addresses or searches as text, in whatever the rules say. A search's row in the database is
    # another one for each property, and comes and goes with it.
    added = models.JSONField(default=list, blank=True)
    removed = models.JSONField(default=list, blank=True)
    priority = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint("site", "kind", Lower("name"), name="filters_sitegroup_name"),
        ]
