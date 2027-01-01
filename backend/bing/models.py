"""What Bing Webmaster Tools said about a workspace's sites. See docs/decisions/0180.

Bing takes no dates in a request: every answer is all it holds at that moment. So figures are
written over by key and date as they are read, and never deleted because an answer left them
out. Positions are kept as the whole numbers Bing sends and read through `figures.position`.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from briefs.models import WorkspaceOwned
from sites.models import Site


class BingKey(WorkspaceOwned):
    """One person's Bing Webmaster Tools API key, which covers every site they verified."""

    class Problem(models.TextChoices):
        NONE = ""
        # Bing no longer takes it, or its sealed copy can't be read here.
        REFUSED = "refused"

    name = models.CharField(max_length=80)
    # Bound to the row's id, so a sealed copy moved to another row reads as nothing.
    key_sealed = models.TextField(editable=False)
    added = models.DateTimeField()
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    problem = models.CharField(max_length=16, choices=Problem.choices, blank=True, default=Problem.NONE)


class BingSite(WorkspaceOwned):
    """A site as Bing names it, imported once however many of the workspace's sites use it."""

    class Status(models.TextChoices):
        IDLE = "idle"
        QUEUED = "queued"
        IMPORTING = "importing"
        # Bing asked for a pause, or didn't answer. The job is queued for `waiting_until`.
        WAITING = "waiting"
        DONE = "done"
        STOPPED = "stopped"
        FAILED = "failed"

    url = models.CharField(max_length=2000)
    key = models.ForeignKey(BingKey, null=True, on_delete=models.SET_NULL, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IDLE)
    error = models.CharField(max_length=500, blank=True, default="")
    # The import under way. Stopping clears it, so a job for an older one ends unheard.
    run = models.UUIDField(null=True, blank=True)
    # Requests the import under way knows it has to make, and has made.
    total = models.IntegerField(default=0)
    done = models.IntegerField(default=0)
    pauses = models.IntegerField(default=0)
    misses = models.IntegerField(default=0)
    waiting_until = models.DateTimeField(null=True, blank=True)
    # When the import now under way, or last left unfinished, started. Nothing it has already
    # asked for is asked again. With it, how far it is through the list of linked pages.
    began = models.DateTimeField(null=True, blank=True)
    links_listed = models.IntegerField(default=0)
    first_asked_at = models.DateTimeField(null=True, blank=True)
    imported_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace", "url"], name="bing_site_unique")]


class BingLink(WorkspaceOwned):
    """The Bing site a site takes its figures from: one, so nothing counts twice."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    bing_site = models.ForeignKey(BingSite, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site"], name="bing_link_one_per_site")]


class Figures(WorkspaceOwned):
    id = models.BigAutoField(primary_key=True)
    bing_site = models.ForeignKey(BingSite, on_delete=models.CASCADE, related_name="+")

    class Meta:
        abstract = True


class Answer(Figures):
    """When each of Bing's lists was last read for the site, and what came of it."""

    method = models.CharField(max_length=32)
    asked = models.DateTimeField()
    rows = models.IntegerField(default=0)
    # Why Bing gave nothing, in words for a person. Empty when it answered.
    error = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bing_site", "method"], name="bing_answer_unique")]


class Skipped(Figures):
    """A request for one search, page or address that Bing wouldn't answer, so it is a gap."""

    method = models.CharField(max_length=32)
    digest = models.CharField(max_length=64)
    what = models.TextField()
    asked = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["bing_site", "method", "digest"], name="bing_skipped_unique")
        ]


class TotalDay(Figures):
    """The site's own total for a day, across every kind of Bing result."""

    day = models.DateField()
    clicks = models.BigIntegerField()
    impressions = models.BigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bing_site", "day"], name="bing_totalday_unique")]


class BingQuery(Figures):
    digest = models.CharField(max_length=64)
    query = models.TextField()
    # When the list of searches last had it, and when its days were last asked for.
    listed = models.DateTimeField(null=True, blank=True)
    daily_asked = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bing_site", "digest"], name="bing_query_unique")]


class Address(Figures):
    digest = models.CharField(max_length=64)
    # Exactly as Bing gave it.
    address = models.TextField()
    # The same address in the page index's spelling (`sites.addresses.page_key`), or empty.
    key = models.CharField(max_length=2000, blank=True, default="")
    host = models.CharField(max_length=253, blank=True, default="")
    path = models.CharField(max_length=2000, blank=True, default="")

    class Meta:
        abstract = True


class BingPage(Address):
    """A page Bing has shown in search."""

    listed = models.DateTimeField(null=True, blank=True)
    queries_asked = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bing_site", "digest"], name="bing_page_unique")]
        indexes = [models.Index(fields=["workspace", "key"], name="bing_page_key")]


class Stat(Figures):
    """Figures for one of the dates Bing gives in its lists of searches and pages. Web results
    only, so they never add up to `TotalDay`."""

    day = models.DateField()
    clicks = models.BigIntegerField()
    impressions = models.BigIntegerField()
    # As Bing sends them. Empty when it sends none.
    position_raw = models.IntegerField(null=True)
    click_position_raw = models.IntegerField(null=True)

    class Meta:
        abstract = True


class QueryStat(Stat):
    query = models.ForeignKey(BingQuery, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["query", "day"], name="bing_querystat_unique")]
        indexes = [models.Index(fields=["bing_site", "day"], name="bing_querystat_day")]


class PageStat(Stat):
    page = models.ForeignKey(BingPage, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "day"], name="bing_pagestat_unique")]
        indexes = [models.Index(fields=["bing_site", "day"], name="bing_pagestat_day")]


class PageQueryStat(Stat):
    page = models.ForeignKey(BingPage, on_delete=models.CASCADE, related_name="+")
    query = models.ForeignKey(BingQuery, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["page", "query", "day"], name="bing_pagequerystat_unique")
        ]
        indexes = [
            models.Index(fields=["bing_site", "day"], name="bing_pagequerystat_day"),
            models.Index(fields=["query", "day"], name="bing_pagequerystat_query"),
        ]


class QueryTrafficDay(Figures):
    """One search's figures by day, which Bing keeps only for the top ones."""

    query = models.ForeignKey(BingQuery, on_delete=models.CASCADE, related_name="+")
    day = models.DateField()
    clicks = models.BigIntegerField()
    impressions = models.BigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["query", "day"], name="bing_querytraffic_unique")]
        indexes = [models.Index(fields=["bing_site", "day"], name="bing_querytraffic_day")]


class CrawlDay(Figures):
    """Bing's crawling on a day. Empty where Bing left a figure out."""

    day = models.DateField()
    in_index = models.BigIntegerField(null=True)
    in_links = models.BigIntegerField(null=True)
    crawled = models.BigIntegerField(null=True)
    errors = models.BigIntegerField(null=True)
    code_2xx = models.BigIntegerField(null=True)
    code_301 = models.BigIntegerField(null=True)
    code_302 = models.BigIntegerField(null=True)
    code_4xx = models.BigIntegerField(null=True)
    code_5xx = models.BigIntegerField(null=True)
    other_codes = models.BigIntegerField(null=True)
    blocked_by_robots = models.BigIntegerField(null=True)
    dns_failures = models.BigIntegerField(null=True)
    timeouts = models.BigIntegerField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bing_site", "day"], name="bing_crawlday_unique")]


class CrawlIssue(Address):
    """An address Bing had trouble with. `open` while its latest list still names it."""

    http_code = models.IntegerField(null=True)
    # Bing's flags, added together.
    issues = models.IntegerField(default=0)
    in_links = models.BigIntegerField(null=True)
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    open = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bing_site", "digest"], name="bing_crawlissue_unique")]


class LinkedPage(Address):
    """A page other sites link to, with how many links Bing counts."""

    count = models.BigIntegerField()
    listed = models.DateTimeField()
    links_asked = models.DateTimeField(null=True, blank=True)
    # The next page of its links to ask for, in the import under way.
    links_page = models.IntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bing_site", "digest"], name="bing_linkedpage_unique")]


class InboundLink(Figures):
    page = models.ForeignKey(LinkedPage, on_delete=models.CASCADE, related_name="+")
    # Of the source and the words.
    digest = models.CharField(max_length=64)
    source = models.TextField()
    anchor = models.TextField(blank=True, default="")
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "digest"], name="bing_inboundlink_unique")]


class Sitemap(Figures):
    """A sitemap or feed Bing has, and for one that lists others, those."""

    digest = models.CharField(max_length=64)
    url = models.TextField()
    # The one that lists it, or empty.
    parent = models.TextField(blank=True, default="")
    type = models.CharField(max_length=50, blank=True, default="")
    status = models.CharField(max_length=50, blank=True, default="")
    url_count = models.BigIntegerField(null=True)
    file_size = models.BigIntegerField(null=True)
    submitted = models.DateField(null=True)
    last_crawled = models.DateField(null=True)
    listed = models.DateTimeField()
    details_asked = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["bing_site", "digest"], name="bing_sitemap_unique")]


# Every table of what Bing said, children before the rows they point at.
FIGURES = (
    InboundLink,
    QueryStat,
    PageStat,
    PageQueryStat,
    QueryTrafficDay,
    TotalDay,
    CrawlDay,
    CrawlIssue,
    Sitemap,
    Answer,
    Skipped,
    LinkedPage,
    BingQuery,
    BingPage,
)
