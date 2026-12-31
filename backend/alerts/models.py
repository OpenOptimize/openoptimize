"""What the checks of a site found, and which of them are on. See docs/decisions/0210."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from briefs.models import WorkspaceOwned
from sites.models import Site

CHECK_MAX = 60
SUBJECT_MAX = 200
OWN_NAME_MAX = 120


class SiteCheck(WorkspaceOwned):
    """How one check stands for one site. No row means it has never run and nobody changed it."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    check_name = models.CharField(max_length=CHECK_MAX)
    # None until someone chooses, so a check that starts on for new sites does for this one too.
    on = models.BooleanField(null=True, blank=True)
    # Only the limits someone changed, so a better starting one reaches every other site.
    limits = models.JSONField(default=dict, blank=True)
    # The newest day of data it has answered for. Emptied to have it answer again.
    day = models.DateField(null=True, blank=True)
    ran = models.DateTimeField(null=True, blank=True)
    # Why it had no answer the last time it was asked. Empty when it had one.
    unsure = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site", "check_name"], name="alerts_sitecheck_unique")]


class Alert(WorkspaceOwned):
    """One problem, or one piece of good news, for as long as it lasts.

    Two things are kept apart: `status` is what people see and change, and `over` is what the
    check says. Until `over`, the same problem always comes back to this row."""

    class Severity(models.TextChoices):
        LOOK = "look", "Needs a look"
        WATCH = "watch", "Watch"
        GOOD = "good", "Good news"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Dismissed"
        SNOOZED = "snoozed", "Snoozed"

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    check_name = models.CharField(max_length=CHECK_MAX)
    # What tells this problem from the check's others, such as a page's id. Empty for a check that
    # only ever finds one.
    subject = models.CharField(max_length=SUBJECT_MAX, blank=True, default="")
    severity = models.CharField(max_length=8, choices=Severity.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)

    title = models.CharField(max_length=300)
    # What changed, in a sentence or two.
    what = models.TextField(blank=True, default="")
    # As `registry.Figure`, `Item` and `Point` say, and as last found.
    figures = models.JSONField(default=list, blank=True)
    items = models.JSONField(default=list, blank=True)
    # How many there are, when more than are kept.
    items_total = models.IntegerField(default=0)
    # What tells each of them apart, for an alert about several that began together.
    members = models.JSONField(default=list, blank=True)
    # Those over in the last few days, with the day: one that comes back belongs here still.
    left = models.JSONField(default=dict, blank=True)
    # Its name, its unit and its points.
    series = models.JSONField(default=dict, blank=True)
    # What the figures leave out.
    notes = models.JSONField(default=list, blank=True)

    # The day it began in the data, and the first and newest day of data it was found in.
    began = models.DateField(null=True, blank=True)
    since = models.DateField(null=True, blank=True)
    day = models.DateField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField()
    # When the check found it was over, or was turned off.
    over = models.DateTimeField(null=True, blank=True)
    # How many times it came back soon after it was over.
    returned = models.PositiveIntegerField(default=0)

    # When the status last changed, and who changed it. Nobody when it changed by itself.
    changed = models.DateTimeField()
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    snoozed_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["site", "check_name", "subject"], condition=Q(over=None), name="alerts_alert_one_live"
            )
        ]
        indexes = [models.Index(fields=["workspace", "status", "-updated"], name="alerts_alert_listed")]


class OwnAlert(WorkspaceOwned):
    """An alert someone set up for a site. See docs/decisions/0213."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # Empty to be called what the rule says.
    name = models.CharField(max_length=OWN_NAME_MAX, blank=True, default="")
    severity = models.CharField(max_length=8, choices=Alert.Severity.choices, default=Alert.Severity.LOOK)
    on = models.BooleanField(default=True)
    # As `googledata.ownalerts.Rule` says.
    rule = models.JSONField()
    # Goes up when the rule changes, which makes it another problem.
    version = models.PositiveIntegerField(default=1)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["site", "created"], name="alerts_ownalert_listed")]
