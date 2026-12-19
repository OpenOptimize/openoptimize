"""What each paid call cost, and the workspace's monthly budget (decision 0050)."""

from __future__ import annotations

from django.db import models
from django.utils import timezone

from briefs.models import WorkspaceOwned


class CostRecord(WorkspaceOwned):
    """One call to an outside service, or one the cache answered instead for nothing.

    The brief, person and token are kept as plain ids, not foreign keys: what was spent
    stays in the month's total after the brief is deleted or the person leaves, and a
    record never waits on a lock of the brief or account it names.
    """

    class Kind(models.TextChoices):
        SEARCH = "search"
        ANSWERS = "answers"
        PAGES = "pages"

    at = models.DateTimeField(default=timezone.now)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    provider = models.CharField(max_length=40)
    # US dollars, as the service reported it. Nothing for a call the cache answered.
    usd = models.DecimalField(max_digits=12, decimal_places=6)
    cached = models.BooleanField(default=False)
    # What the service counts, such as page-fetch credits.
    units = models.FloatField(default=1)
    what = models.CharField(max_length=300)
    brief_id = models.UUIDField(null=True, blank=True)
    # The brief's keyword when the call was made, for a brief deleted since.
    brief_keyword = models.CharField(max_length=120, blank=True)
    # Who started the work: the person signed in, or an API token's maker and the token.
    user_id = models.UUIDField(null=True, blank=True)
    token_id = models.UUIDField(null=True, blank=True)
    # The job that made the call: a build, a page search or a page import.
    job_kind = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["at"]
        indexes = [
            models.Index(fields=["workspace", "at"], name="cost_record_workspace_at"),
            models.Index(fields=["workspace", "brief_id"], name="cost_record_workspace_brief"),
        ]


class Budget(WorkspaceOwned):
    """A workspace's monthly budget in US dollars. No row, or no amount, means none is set."""

    usd = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace"], name="one_budget_per_workspace")]
