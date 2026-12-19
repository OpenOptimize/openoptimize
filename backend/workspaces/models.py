"""A workspace export waiting to be downloaded. See docs/decisions/0040.

The archive is kept in Postgres, like uploads (decision 0023), split into parts so
neither building it nor sending it holds the whole file in memory.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from briefs.models import WorkspaceOwned


class WorkspaceExport(WorkspaceOwned):
    class Status(models.TextChoices):
        QUEUED = "queued"
        BUILDING = "building"
        READY = "ready"
        FAILED = "failed"

    # Only this person can download it, and only while they are an owner.
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    error = models.CharField(max_length=300, blank=True)
    file_name = models.CharField(max_length=200, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)
    # Set when the archive is ready. After this it cannot be downloaded and is deleted.
    expires = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]
        indexes = [models.Index(fields=["workspace", "requested_by", "-created"])]
        constraints = [
            # One export being made per person at a time, even if two requests race.
            models.UniqueConstraint(
                fields=["workspace", "requested_by"],
                condition=models.Q(status__in=["queued", "building"]),
                name="one_export_in_progress",
            )
        ]


class ExportPart(WorkspaceOwned):
    """One piece of an archive, in order."""

    export = models.ForeignKey(WorkspaceExport, on_delete=models.CASCADE, related_name="parts")
    number = models.PositiveIntegerField()
    data = models.BinaryField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["export", "number"], name="export_part_number")]
