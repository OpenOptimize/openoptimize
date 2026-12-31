"""What changed on a site, and when. See docs/decisions/0170."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from briefs.models import WorkspaceOwned
from sites.models import ADDRESS_MAX, Site

NOTE_MAX = 500


class Note(WorkspaceOwned):
    """What someone wrote about a day or a span of days, for the whole site or some of its pages."""

    class About(models.TextChoices):
        SITE = "site"
        # Said outright: a note with no pages left would otherwise pass for one about the site.
        PAGES = "pages"

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    about = models.CharField(max_length=5, choices=About.choices, default=About.SITE)
    # As Google counts days, so a note sits on the day its figures are for.
    start = models.DateField()
    end = models.DateField()
    text = models.CharField(max_length=NOTE_MAX)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end__gte=models.F("start")), name="changes_note_ends_after"
            )
        ]
        indexes = [models.Index(fields=["site", "start"], name="changes_note_start")]


class NotePage(WorkspaceOwned):
    """An address a note is about. Not a page: the address leads to whichever page has it now, so
    a note stays right when a page moves, and when that is undone."""

    note = models.ForeignKey(Note, on_delete=models.CASCADE, related_name="+")
    # As `sites.addresses.page_key` spells it, like `PageUrl.key`.
    key = models.CharField(max_length=ADDRESS_MAX)
    address = models.CharField(max_length=ADDRESS_MAX)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["note", "key"], name="changes_notepage_unique")]
