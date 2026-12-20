"""Sites: the websites a workspace writes for. See docs/decisions/0053.

A site is a name and the parts of the web it covers (its scopes), with the countries and
languages it is written for (its markets). It is not a domain, a Search Console property
or a CMS: those attach to it as sources and connections. Two sites may overlap, such as a
whole domain and its `/au/` section. A site is never a permission boundary: everyone who
can see the workspace sees all of its sites.
"""

from __future__ import annotations

from django.db import models
from django.db.models.functions import Lower

from briefs.models import WorkspaceOwned

SITE_NAME_MAX = 120
HOST_MAX = 253
PATH_MAX = 500
ADDRESS_MAX = 2000
# The section paths that are usually lists of other pages rather than pages to link to.
DEFAULT_EXCLUDE = ["/tag/", "/author/", "/page/", "/category/"]
DEFAULT_RATE = 2.0


def default_exclude() -> list[str]:
    return list(DEFAULT_EXCLUDE)


class Site(WorkspaceOwned):
    name = models.CharField(max_length=SITE_NAME_MAX)
    home = models.CharField(max_length=ADDRESS_MAX)
    # The site new briefs use when none is chosen. Exactly one once a workspace has any.
    is_default = models.BooleanField(default=False)
    # How its pages are read, once reading exists: whether robots.txt is obeyed, how many
    # requests a second at most, and which paths are left in or out.
    respect_robots = models.BooleanField(default=True)
    rate = models.FloatField(default=DEFAULT_RATE)
    include = models.JSONField(default=list, blank=True)
    exclude = models.JSONField(default=default_exclude, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class FindStatus(models.TextChoices):
        IDLE = "idle"
        QUEUED = "queued"
        FINDING = "finding"
        DONE = "done"
        FAILED = "failed"

    # Finding its pages from its sitemaps (decision 0053): where the last run stands, when it
    # finished, and what it could not read.
    find_status = models.CharField(max_length=10, choices=FindStatus.choices, default=FindStatus.IDLE)
    find_error = models.CharField(max_length=500, blank=True, default="")
    find_problems = models.JSONField(default=list, blank=True)
    found_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), "workspace", name="sites_site_name_unique"),
            models.UniqueConstraint(
                fields=["workspace"], condition=models.Q(is_default=True), name="sites_one_default"
            ),
        ]


class SiteScope(WorkspaceOwned):
    """A part of the web the site covers: a host, and the path under it. An exclude scope
    takes a part back out, such as `/au/blog/` from `/au/`."""

    class Kind(models.TextChoices):
        INCLUDE = "include"
        EXCLUDE = "exclude"

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="scopes")
    host = models.CharField(max_length=HOST_MAX)
    path = models.CharField(max_length=PATH_MAX, default="/")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.INCLUDE)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "host", "path"], name="sites_scope_unique"),
        ]


class SiteMarket(WorkspaceOwned):
    """A country and language the site is written for. One is the primary market."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="markets")
    country = models.CharField(max_length=2)
    language = models.CharField(max_length=8)
    is_primary = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "country", "language"], name="sites_market_unique"),
            models.UniqueConstraint(
                fields=["site"], condition=models.Q(is_primary=True), name="sites_one_primary_market"
            ),
        ]


class SiteSource(WorkspaceOwned):
    """Where the site's pages are found: one row per address. Later kinds (a crawl, Search
    Console, analytics) are more rows, never more columns on the site."""

    class Kind(models.TextChoices):
        SITEMAP = "sitemap"  # a sitemap's address
        LIST = "list"  # a page address someone pasted in

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="sources")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    value = models.CharField(max_length=ADDRESS_MAX)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "kind", "value"], name="sites_source_unique"),
        ]


class Page(WorkspaceOwned):
    """A page on the web, as seen from outside: owned by the workspace, not by a site. It
    belongs to every site whose scopes cover one of its addresses, so two overlapping sites
    share one row. It never holds what a writer intends: that stays on the draft."""

    class Status(models.TextChoices):
        FOUND = "found"
        READ = "read"
        FAILED = "failed"
        EXCLUDED = "excluded"

    address = models.CharField(max_length=ADDRESS_MAX)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.FOUND)
    # Left out by the owner, whatever the sitemaps say.
    excluded = models.BooleanField(default=False)
    # Kept when no site lists it any more: its history may still matter. Which sites list it
    # is in `SitePage`.
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()


class PageUrl(WorkspaceOwned):
    """An address a page has been known by. Search Console, analytics and publishing each
    find their page through these. `key` is the address in one spelling (see
    `sites.addresses.page_key`); host and path are kept apart so the pages inside a site are
    a prefix query, never a stored list."""

    class Kind(models.TextChoices):
        CURRENT = "current"
        FORMER = "former"
        REDIRECT = "redirect"
        VARIANT = "variant"

    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="urls")
    key = models.CharField(max_length=ADDRESS_MAX)
    host = models.CharField(max_length=HOST_MAX)
    path = models.CharField(max_length=ADDRESS_MAX)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CURRENT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "key"], name="sites_pageurl_key_unique"),
        ]
        indexes = [
            models.Index(
                fields=["workspace", "host", "path"],
                name="sites_pageurl_prefix",
                opclasses=["uuid_ops", "varchar_pattern_ops", "varchar_pattern_ops"],
            ),
        ]


class SitePage(WorkspaceOwned):
    """A page a site lists, in its sitemaps or its pasted addresses, as its last run found.
    Kept apart from the page because two sites that overlap can disagree: one site's run
    only ever adds or removes its own rows."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "page"], name="sites_sitepage_unique"),
        ]
