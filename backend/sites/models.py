"""Sites: the websites a workspace writes for. See docs/decisions/0053.

A site is a name and the parts of the web it covers (its scopes), with the countries and
languages it is written for (its markets). It is not a domain, a Search Console property
or a CMS: those attach to it as sources and connections. Two sites may overlap, such as a
whole domain and its `/au/` section. A site is never a permission boundary: everyone who
can see the workspace sees all of its sites.
"""

from __future__ import annotations

import uuid

from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from briefs.models import WorkspaceOwned

# As long as a brief's.
KEYWORD_MAX = 120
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

    # Reading its pages and profiling them (issue #259). `index_started` marks the run: a
    # page read since then is not read again when a stopped run continues.
    index_status = models.CharField(max_length=10, choices=FindStatus.choices, default=FindStatus.IDLE)
    index_error = models.CharField(max_length=500, blank=True, default="")
    index_started = models.DateTimeField(null=True, blank=True)
    indexed_at = models.DateTimeField(null=True, blank=True)
    index_total = models.IntegerField(default=0)
    index_read = models.IntegerField(default=0)
    index_failed = models.IntegerField(default=0)
    index_excluded = models.IntegerField(default=0)
    index_refused = models.IntegerField(default=0)
    # What the last run paid, in US dollars.
    index_cost = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    # The end every page title shares, such as " | Example": found across the site unless
    # the owner set one. Stripped before a title becomes an anchor phrase.
    title_suffix = models.CharField(max_length=200, blank=True, default="")
    title_suffix_set = models.BooleanField(default=False)
    # Those of `limits.Limits` someone changed (docs/decisions/0114).
    limits = models.JSONField(default=dict, blank=True)
    # When the last request to the site went, or a paid read's answer came, in seconds on the
    # database's clock: every worker thread reading the site keeps one pace (issue #303).
    sent_at = models.FloatField(null=True, blank=True)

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

    class Mark(models.TextChoices):
        NONE = ""
        NOINDEX = "noindex"
        NOT_OK = "not_ok"
        CANONICAL = "canonical"
        REDIRECTED = "redirected"
        ROBOTS = "robots"
        REFUSED = "refused"
        FAILED = "failed"

    # The last read (issue #259). A marked page is kept but has no profile: it asks not to be
    # indexed, did not answer 200, names another address as canonical, or could not be read.
    read_at = models.DateTimeField(null=True, blank=True)
    read_via = models.CharField(max_length=10, blank=True, default="")
    mark = models.CharField(max_length=10, choices=Mark.choices, blank=True, default="")
    read_error = models.CharField(max_length=300, blank=True, default="")
    status_code = models.IntegerField(null=True, blank=True)
    final_address = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    canonical = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    noindex = models.BooleanField(default=False)
    etag = models.CharField(max_length=300, blank=True, default="")
    last_modified = models.CharField(max_length=100, blank=True, default="")
    title = models.TextField(blank=True, default="")
    h1 = models.TextField(blank=True, default="")
    # [{"level": 2, "text": "..."}], in page order.
    headings = models.JSONField(default=list, blank=True)
    words = models.IntegerField(default=0)
    text = models.TextField(blank=True, default="")
    text_hash = models.CharField(max_length=64, blank=True, default="")
    # Built in `engine/profile.py`: anchor phrases and distinctive terms, with its version.
    profile = models.JSONField(default=dict, blank=True)
    profile_version = models.IntegerField(null=True, blank=True)
    # The rules its `PageLink` rows were read under (`pagefacts.LINKS_VERSION`). Empty: not
    # known what it links to, or where on the page.
    links_version = models.PositiveSmallIntegerField(null=True, blank=True)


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
    # When this site's reading run last dealt with the page, read or left out. The site's own
    # mark of progress: another site reading the same page does not move it.
    read_at = models.DateTimeField(null=True, blank=True)
    # The last day another page of this site linked to it in its text, so losing every link can be
    # told (decision 0209).
    linked_on = models.DateField(null=True)
    # Whether one of the site's sitemaps has it (docs/decisions/0197). Empty when that isn't known:
    # its sitemaps have not been read since this was kept, or it has none.
    in_sitemap = models.BooleanField(null=True)
    # When the site came to list the page. Empty for those listed before this was kept.
    listed = models.DateTimeField(null=True, default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "page"], name="sites_sitepage_unique"),
        ]


class PageKeyword(WorkspaceOwned):
    """The target keyword a person chose for a page (docs/decisions/0111). For the page in one
    site: two sites that overlap can write for different countries. Kept when the page drops
    out of the site's sitemaps, as it may only be for a day. No row, no choice: what is
    suggested instead is worked out when asked for."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")
    keyword = models.CharField(max_length=KEYWORD_MAX)
    chosen = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "page"], name="sites_pagekeyword_unique"),
        ]


class DismissedPage(WorkspaceOwned):
    """A page someone took off the site's Opportunities, until it is brought back. It stays in
    the list of pages (docs/decisions/0114)."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")
    dismissed = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "page"], name="sites_dismissedpage_unique"),
        ]


class DismissedIdea(WorkspaceOwned):
    """A search someone took off the site's Content ideas, until it is brought back
    (docs/decisions/0115)."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # As `keywords.spelled` gives it.
    keyword = models.CharField(max_length=120)
    dismissed = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "keyword"], name="sites_dismissedidea_unique"),
        ]


class KeywordBrief(WorkspaceOwned):
    """What the builder made for a keyword so pages could be scored against it, kept out of
    Briefs (docs/decisions/0112). One for each keyword and market, shared by every page scored
    for it. A brief made for the keyword later starts from this, as it is already paid for."""

    # As `googledata.keywords.spelled` gives it.
    keyword = models.CharField(max_length=KEYWORD_MAX)
    country = models.CharField(max_length=2)
    language = models.CharField(max_length=8)
    # Always for desktop, as a new brief is.
    data = models.JSONField()
    builder = models.CharField(max_length=16)
    built = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "keyword", "country", "language"], name="sites_keywordbrief_unique"
            ),
        ]


class PageScore(WorkspaceOwned):
    """The content score of a live page in one site, as last measured (docs/decisions/0112).
    A page that could not be scored keeps the score it had, and says why."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")
    # What it was scored for. Its target keyword may have changed since.
    keyword = models.CharField(max_length=KEYWORD_MAX, blank=True, default="")
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    words = models.PositiveIntegerField(default=0)
    scorer = models.CharField(max_length=16, blank=True, default="")
    measured = models.DateTimeField(null=True, blank=True)
    # The last try, and what stopped it.
    tried = models.DateTimeField()
    error = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "page"], name="sites_pagescore_unique"),
        ]


class PageLink(WorkspaceOwned):
    """A link on a page, as last read: where it goes, its anchor text, where on the page it is,
    and whether it stayed inside the site that read it. Replaced whole each time the page is
    read. Where it really leads is worked out when asked for (`sites.linkgraph`)."""

    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")
    position = models.IntegerField()
    address = models.CharField(max_length=ADDRESS_MAX)
    key = models.CharField(max_length=ADDRESS_MAX)
    anchor = models.CharField(max_length=500, blank=True, default="")
    internal = models.BooleanField(default=False)
    nofollow = models.BooleanField(default=False)
    # "text", "nav", "header", "footer", "aside" or "other" (`pagefacts._place`).
    place = models.CharField(max_length=8, blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=["workspace", "key"], name="sites_pagelink_key")]


class LinkCheck(WorkspaceOwned):
    """What an address some page links to answered when it was last asked for, where no page
    read by the site says so (docs/decisions/0205)."""

    address = models.CharField(max_length=ADDRESS_MAX)
    # The last answer's code. None when no answer came, or the redirect was not followed.
    status = models.PositiveSmallIntegerField(null=True, blank=True)
    final_address = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    redirected = models.BooleanField(default=False)
    checked_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "address"], name="sites_linkcheck_unique"),
        ]


class SiteIcon(models.Model):
    """The icon of one website, or that it has none. Looked up once for the whole install.

    Rows belong to no workspace: an icon is public and the same for everyone. Nothing here says who
    asked, and an icon is only named to someone whose own brief or site lists the website. See
    docs/decisions/0098.
    """

    host = models.CharField(max_length=HOST_MAX, primary_key=True)
    # Its address. New whenever the picture changes, as browsers keep one for a year.
    key = models.UUIDField(default=uuid.uuid4, unique=True)
    found = models.BooleanField(default=False)
    # A PNG we drew ourselves, never the bytes that came from outside.
    data = models.BinaryField(null=True)
    # When a lookup was last sent to the worker, and when one last gave an answer.
    asked = models.DateTimeField()
    answered = models.DateTimeField(null=True)
