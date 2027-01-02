"""What crawlers asked a site for. See docs/decisions/0185.

Everything hangs off the site's `CrawlerLog`, not the site: a deleted site lets go of its log at
once, and the worker then clears out what may be millions of rows.

Nothing here says anything about a person. A request that isn't a crawler's is dropped before
anything is stored, and no table has a user agent. An IP address is never kept.
"""

from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone

from briefs import linktokens
from briefs.models import WorkspaceOwned
from sites.models import ADDRESS_MAX, HOST_MAX, Site

CRAWLER_MAX = 40


def _sealed(log_id: uuid.UUID, secret: str) -> str:
    """The row's id goes inside, so a sealed copy moved to another row is no use there."""
    return linktokens.seal(f"{log_id}:{secret}", purpose=linktokens.CRAWLER_PURPOSE)


class CrawlerLog(WorkspaceOwned):
    """Where one site's requests are sent, and how that is going."""

    # Empty once the site is deleted, while what it left is cleared out.
    site = models.OneToOneField(Site, null=True, on_delete=models.SET_NULL, related_name="+")
    # Empty while nothing may be sent. Files can still be added by hand.
    token_hash = models.CharField(max_length=64, blank=True, default="", editable=False)
    # Shown again on the setup screen, so it can't be a hash alone.
    token_sealed = models.CharField(max_length=400, blank=True, default="", editable=False)
    created = models.DateTimeField(auto_now_add=True)
    # The last batch sent to the address, whatever was in it, and what became of its lines.
    received_at = models.DateTimeField(null=True, blank=True)
    received = models.JSONField(default=dict, blank=True)
    # When the first and the newest of the requests kept were stored.
    first_kept_at = models.DateTimeField(null=True, blank=True)
    kept_at = models.DateTimeField(null=True, blank=True)
    # Requests that came in and could never be counted, so the figures can say so.
    lost = models.PositiveBigIntegerField(default=0)
    # The last day, in UTC, its alerts were looked at.
    looked = models.DateField(null=True, blank=True, editable=False)
    # Our Worker in the site's Cloudflare account, when it was put there from here (decision 0240). The token
    # that did it is never kept. Empty with none.
    cloudflare_zone = models.CharField(max_length=HOST_MAX, blank=True, default="")
    cloudflare_worker = models.CharField(max_length=100, blank=True, default="")
    cloudflare_routes = models.JSONField(default=list, blank=True)
    # Whether Cloudflare said its routes carry on without it past the plan's daily limit.
    cloudflare_fail_open = models.BooleanField(default=False)
    cloudflare_connected_at = models.DateTimeField(null=True, blank=True)
    # Until when someone is changing that, so two can't at once.
    cloudflare_busy = models.DateTimeField(null=True, blank=True, editable=False)

    def give(self, secret: str) -> None:
        self.token_hash = linktokens.hash_token(secret)
        self.token_sealed = _sealed(self.id, secret)

    def secret(self) -> str | None:
        """The secret, or None with none, or when the server's link key has changed since."""
        opened = linktokens.unseal(self.token_sealed, purpose=linktokens.CRAWLER_PURPOSE)
        owner, _, secret = (opened or "").partition(":")
        return secret if secret and owner == str(self.id) else None


class LogUpload(WorkspaceOwned):
    """A log file someone added, and what was in it. The file itself is never kept."""

    class Status(models.TextChoices):
        READING = "reading"
        # Read, with some of it still to be counted.
        COUNTING = "counting"
        DONE = "done"
        FAILED = "failed"

    log = models.ForeignKey(CrawlerLog, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=200, blank=True, default="")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.READING)
    error = models.CharField(max_length=500, blank=True, default="")
    # How many lines there were, and what became of them on reading, as `taking.Counts` has it.
    counts = models.JSONField(default=dict, blank=True)
    # What was then found on counting the ones kept: `counting._count`.
    found = models.JSONField(default=dict, blank=True)
    started = models.DateTimeField(auto_now_add=True)
    # Moves while it is read, so one whose reader died can be told apart.
    touched = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["log", "-started"], name="crawlers_upload_recent")]


class LogBatch(WorkspaceOwned):
    """Requests from crawlers that are still to be counted. Gone within a minute or so."""

    id = models.BigAutoField(primary_key=True)
    log = models.ForeignKey(CrawlerLog, on_delete=models.CASCADE, related_name="+")
    upload = models.ForeignKey(LogUpload, null=True, on_delete=models.CASCADE, related_name="+")
    # A list for each request, as `taking.Request` orders it.
    rows = models.JSONField()
    received = models.DateTimeField()
    # Whether any row still has the IP address its crawler is to be checked by.
    addressed = models.BooleanField(default=False)
    # How often counting it has failed, and when it is next tried. The others don't wait for it.
    tries = models.PositiveSmallIntegerField(default=0)
    due = models.DateTimeField(default=timezone.now)


class LogDay(WorkspaceOwned):
    """A day, in UTC, there are requests for. Once its single requests are cleared out it is closed:
    a repeat could no longer be told from a new request, so nothing more is added to it."""

    class State(models.TextChoices):
        OPEN = "open"
        CLOSED = "closed"  # and still being cleared out
        CLEARED = "cleared"

    log = models.ForeignKey(CrawlerLog, on_delete=models.CASCADE, related_name="+")
    day = models.DateField()
    state = models.CharField(max_length=8, choices=State.choices, default=State.OPEN)
    # When something was last added to it.
    added = models.DateTimeField()
    # Whether any of it was sent to the address, and not only in a file added by hand.
    sent = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["log", "day"], name="crawlers_logday_unique")]


class CrawledAddress(WorkspaceOwned):
    """An address crawlers asked for, spelled as `sites.addresses.page_key` spells a page's."""

    id = models.BigAutoField(primary_key=True)
    log = models.ForeignKey(CrawlerLog, on_delete=models.CASCADE, related_name="+", db_index=False)
    # Made from the host and path, which are too long to be unique themselves.
    digest = models.UUIDField()
    host = models.CharField(max_length=HOST_MAX)
    path = models.CharField(max_length=ADDRESS_MAX)
    # A page someone could read, rather than a picture, script or feed: `taking.is_page`.
    page = models.BooleanField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["log", "digest"], name="crawlers_address_unique")]


class Check(models.TextChoices):
    """Whether a request came from the crawler it names. Three different things, never two."""

    VERIFIED = "verified"
    FAILED = "failed"
    # Its maker gives no way to check, the log had no IP address, or the check could not be done.
    NONE = "none"


class RangeList(models.Model):
    """A list of addresses a crawler's maker publishes, as `data/checks.json` names it. The same for
    every workspace."""

    name = models.CharField(primary_key=True, max_length=CRAWLER_MAX)
    # Each range, and the last day it was in the list.
    entries = models.JSONField(default=dict)
    first_read_at = models.DateTimeField(null=True)
    read_at = models.DateTimeField(null=True)
    tried_at = models.DateTimeField(null=True)


class CrawlerRows(WorkspaceOwned):
    """What every table of requests has."""

    id = models.BigAutoField(primary_key=True)
    # The first column of an index in each table.
    log = models.ForeignKey(CrawlerLog, on_delete=models.CASCADE, related_name="+", db_index=False)
    # As `known.json` names it.
    crawler = models.CharField(max_length=CRAWLER_MAX)
    check_state = models.CharField(max_length=8, choices=Check.choices, default=Check.NONE)
    status = models.PositiveSmallIntegerField()

    class Meta:
        abstract = True


class CrawlerRequest(CrawlerRows):
    """One request, kept for a set time."""

    address = models.ForeignKey(CrawledAddress, on_delete=models.CASCADE, related_name="+")
    at = models.DateTimeField()
    # Empty when the log didn't say. Never 0 for that.
    size = models.BigIntegerField(null=True)
    # Tells a repeat from a new request: `taking.Sieve`.
    digest = models.UUIDField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["log", "digest"], name="crawlers_request_unique")]
        indexes = [models.Index(fields=["log", "at"], name="crawlers_request_at")]


class Totals(CrawlerRows):
    """Requests on one day, in UTC, kept for good."""

    day = models.DateField()
    requests = models.PositiveIntegerField()
    # The bytes sent for those that said, and how many said.
    size = models.BigIntegerField(default=0)
    sized = models.PositiveIntegerField(default=0)
    last_at = models.DateTimeField()

    class Meta:
        abstract = True


class CrawlerDay(Totals):
    """A crawler's requests across the whole site."""

    page = models.BooleanField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["log", "day", "crawler", "check_state", "status", "page"], name="crawlers_day_unique"
            )
        ]


class CrawlerPageDay(Totals):
    """The same for each address."""

    address = models.ForeignKey(CrawledAddress, on_delete=models.CASCADE, related_name="+", db_index=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["address", "day", "crawler", "check_state", "status"], name="crawlers_pageday_unique"
            )
        ]
        indexes = [models.Index(fields=["log", "day"], name="crawlers_pageday_day")]


# Every table that can hold a great many rows, children first.
MANY = (CrawlerRequest, CrawlerPageDay, CrawlerDay, CrawledAddress, LogBatch, LogUpload, LogDay)
