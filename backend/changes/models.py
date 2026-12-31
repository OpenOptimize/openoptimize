"""What changed on a site, and when. See docs/decisions/0170."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from briefs.models import WorkspaceOwned
from sites.models import ADDRESS_MAX, Page, Site

NOTE_MAX = 500
TEST_NAME_MAX = 120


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


class GoogleUpdate(models.Model):
    """An update to how Google ranks pages, as its status dashboard has it. The same for everyone,
    so it has no workspace. Days are Google's own."""

    id = models.CharField(primary_key=True, max_length=64)
    name = models.CharField(max_length=200)
    announced = models.DateField(null=True)
    # None while it is only announced.
    start = models.DateField(null=True)
    # None while it is rolling out.
    end = models.DateField(null=True)


class UpdateFeed(models.Model):
    """The one row that says when the dashboard is next read, and how the last time went."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    due = models.DateTimeField()
    read = models.DateTimeField(null=True)
    failed = models.BooleanField(default=False)


class PageVersion(WorkspaceOwned):
    """What a page said from one read to another. A new one is kept only when something is
    different (docs/decisions/0172). None is what wasn't learned, never what wasn't there."""

    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="+")
    # The site whose reading found it. A page that moved is in no site's list any more.
    site = models.ForeignKey(Site, null=True, on_delete=models.SET_NULL, related_name="+")
    # First and last read as this.
    found = models.DateTimeField()
    seen = models.DateTimeField()
    # When the one before was last seen, so it changed between then and `found`. None for the first.
    since = models.DateTimeField(null=True)
    # What is different from the one before. Empty when there was nothing to compare with.
    changed = models.JSONField(default=list)
    words_before = models.IntegerField(null=True)
    # How it was read and by which rules: two reads that differ in these can't be compared.
    via = models.CharField(max_length=10, blank=True, default="")
    rules = models.SmallIntegerField(null=True)

    address = models.CharField(max_length=ADDRESS_MAX)
    # robots.txt says not to read it, so nothing else is known.
    blocked = models.BooleanField(default=False)
    status = models.IntegerField(null=True)
    # Where it sent readers instead, when it did.
    redirect = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    title = models.TextField(null=True)
    description = models.TextField(null=True)
    # [level, words], the H1 first.
    headings = models.JSONField(null=True)
    words = models.IntegerField(null=True)
    text = models.TextField(null=True)
    # [address, words] of the links in the text.
    links = models.JSONField(null=True)
    canonical = models.CharField(max_length=ADDRESS_MAX, null=True)
    robots = models.CharField(max_length=500, null=True)

    class Meta:
        indexes = [
            models.Index(fields=["page", "-found"], name="changes_pageversion_page"),
            models.Index(fields=["workspace", "-found"], name="changes_pageversion_found"),
        ]


class SeoTest(WorkspaceOwned):
    """A change to some pages whose effect on clicks is measured (docs/decisions/0173). What it found
    isn't kept: it is worked out from the figures each time, the same way."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=TEST_NAME_MAX)
    # As Google counts days.
    changed = models.DateField()
    # How long it waits. Fixed when it starts.
    weeks = models.PositiveSmallIntegerField()
    # The send from this app that made the change, and the draft's revision and content score then. Plain
    # values: a test outlives its brief.
    send = models.UUIDField(null=True)
    brief = models.UUIDField(null=True)
    revision = models.PositiveIntegerField(null=True)
    score = models.FloatField(null=True)
    # The score of what was there before, when it is known.
    score_before = models.FloatField(null=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["site", "-changed"], name="changes_seotest_changed")]
        constraints = [
            # Two people can press the button at once.
            models.UniqueConstraint(fields=["workspace", "send"], name="changes_one_test_per_send")
        ]


class SeoTestPage(WorkspaceOwned):
    """An address a test is of. Not a page, for the reason `NotePage` isn't."""

    test = models.ForeignKey(SeoTest, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=ADDRESS_MAX)
    address = models.CharField(max_length=ADDRESS_MAX)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["test", "key"], name="changes_testpage_unique")]


class Move(WorkspaceOwned):
    """An old address whose page is at a new one, so the two are one page with one history. The join
    itself is `sites.PageUrl`: this says how it came about and how to undo it (docs/decisions/0174)."""

    class How(models.TextChoices):
        REDIRECT = "redirect"
        PERSON = "person"

    old = models.CharField(max_length=ADDRESS_MAX)
    old_key = models.CharField(max_length=ADDRESS_MAX)
    new = models.CharField(max_length=ADDRESS_MAX)
    new_key = models.CharField(max_length=ADDRESS_MAX)
    # The page the old address had to itself. None when it had none, or it was the same one all along.
    was = models.ForeignKey(Page, null=True, on_delete=models.SET_NULL, related_name="+")
    # [key, kind] of every address that came with it, as they were. A kind of "" is one no page had. What goes
    # when this is undone is worked out then: these only say how it stood, and what an alias belongs to.
    keys = models.JSONField(default=list)
    # The IDs of the sites that listed the old page. None when that isn't known.
    lists = models.JSONField(null=True)
    how = models.CharField(max_length=10, choices=How.choices)
    # As Google counts days: when it moved, or when a read first saw it. None for one from before this
    # was recorded.
    day = models.DateField(null=True)
    # Someone said they are two pages. Kept, or the next read would join them again.
    apart = models.BooleanField(default=False)
    # Each time they were taken apart: the addresses taken back, and those left on the page.
    split = models.JSONField(default=list)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["workspace", "old_key"], name="changes_move_old"),
            models.Index(fields=["workspace", "new_key"], name="changes_move_new"),
        ]
