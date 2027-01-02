"""What is shared from a site. See docs/decisions/0232."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import models

from briefs.models import TokenLink, WorkspaceOwned
from sites.models import Site


class SiteReport(WorkspaceOwned):
    """A report on one site, put together from sections. See docs/decisions/0233."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=120)
    # `shows.About`: which figures, for which dates. Then a list of `sections.Section`.
    about = models.JSONField()
    sections = models.JSONField()
    # Whether its figures stay as they were. They are in `kept`, as they are sent, and nowhere else.
    fixed = models.BooleanField(default=False)
    kept = models.JSONField(default=dict, blank=True)
    kept_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated"]


class SiteLink(TokenLink):
    """A link that opens some of one site's figures, or a report on it, without an account, until it
    is ended or runs out. What it shows is `shows.Shows` or the report, and nothing else is ever
    sent through it."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # Who it is for, for the people here. Never sent through the link.
    name = models.CharField(max_length=120, blank=True)
    # Empty for a link to a report.
    shows = models.JSONField(default=dict, blank=True)
    report = models.ForeignKey(SiteReport, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    # Hashed, as an account's is. Empty for a link that opens without one.
    password = models.CharField(max_length=128, blank=True, default="")
    ends = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    revoked = models.DateTimeField(null=True, blank=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def lock_with(self, password: str) -> None:
        self.password = make_password(password) if password else ""

    def opens_with(self, password: str) -> bool:
        return check_password(password, self.password)


class LinkEmail(WorkspaceOwned):
    """Who a link to a report is emailed to, and on which days. See docs/decisions/0234."""

    class Every(models.TextChoices):
        WEEK = "week"
        MONTH = "month"

    link = models.OneToOneField(SiteLink, on_delete=models.CASCADE, related_name="email")
    to = models.JSONField()
    # Those who asked not to get them, in lower case. They can't be put back.
    stopped = models.JSONField(default=list, blank=True)
    every = models.CharField(max_length=8, choices=Every.choices)
    # Monday is 1, or the day of the month.
    day = models.PositiveSmallIntegerField()
    next_on = models.DateField()
    sent_at = models.DateTimeField(null=True, blank=True)
    # Why the last one wasn't sent, for the people here.
    trouble = models.CharField(max_length=200, blank=True)


class Brand(WorkspaceOwned):
    """The workspace's name, logo and color on what it shares. See docs/decisions/0235."""

    name = models.CharField(max_length=60, blank=True)
    # As #rrggbb.
    accent = models.CharField(max_length=7, blank=True)
    # A small PNG, as a data address.
    logo = models.TextField(blank=True)
    logo_light = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workspace"], name="one_brand_a_workspace")]
