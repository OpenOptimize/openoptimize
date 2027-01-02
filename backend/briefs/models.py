"""Briefs, drafts, share links and the job queue. Every row belongs to a workspace,
except the short-lived request counts on shared links."""

from __future__ import annotations

import secrets
import uuid

from django.conf import settings
from django.db import models, transaction
from django.db.models.functions import Lower

from accounts.models import Workspace

from . import linktokens

# Far longer than any search result shows: a guard against pasting a page in, not a target.
SEO_TITLE_MAX = 300
DESCRIPTION_MAX = 1000
# Page properties kept with the draft (decision 0054).
SLUG_MAX = 200
EXCERPT_MAX = 1000
ALT_MAX = 300
FEATURED_FIRST = "first"
FEATURED_NONE = "none"
FEATURED_CHOSEN = "chosen"
FEATURED_MODES = (FEATURED_FIRST, FEATURED_NONE, FEATURED_CHOSEN)
SOCIAL_FEATURED = "featured"
SOCIAL_CHOSEN = "chosen"
SOCIAL_MODES = (SOCIAL_FEATURED, SOCIAL_CHOSEN)


def empty_doc() -> dict:
    return {"type": "doc", "content": [{"type": "paragraph"}]}


def new_token() -> str:
    return secrets.token_urlsafe(24)


def new_image_key() -> str:
    return secrets.token_urlsafe(24)


class WorkspaceQuerySet(models.QuerySet):
    def in_workspace(self, workspace: Workspace) -> WorkspaceQuerySet:
        return self.filter(workspace=workspace)


class OneMomentQuerySet(WorkspaceQuerySet):
    def delete(self):
        # A brief's cascade locks its images in its collection phase, and an upload's resets a
        # deleted featured image there. One transaction keeps that and the delete together, as
        # for a single row's own `delete()`.
        with transaction.atomic():
            return super().delete()

    delete.queryset_only = True


class WorkspaceOwned(models.Model):
    """Base for tenant-owned rows. Read them through `.in_workspace()`, never around it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="+")

    objects = WorkspaceQuerySet.as_manager()

    class Meta:
        abstract = True


GROUP_NAME_MAX = 60


class Folder(WorkspaceOwned):
    """A group of briefs, such as a client or a site. A brief sits in at most one
    (docs/decisions/0046). Deleting a folder takes its briefs out of it and keeps them."""

    name = models.CharField(max_length=GROUP_NAME_MAX)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), "workspace", name="briefs_folder_name_unique"),
        ]


class Tag(WorkspaceOwned):
    """A label a brief can carry, such as a campaign. A brief can carry several
    (docs/decisions/0046). Deleting a tag takes it off its briefs and keeps them."""

    name = models.CharField(max_length=GROUP_NAME_MAX)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), "workspace", name="briefs_tag_name_unique"),
        ]


IMPORTED_FROM_MAX = 2000


class Brief(WorkspaceOwned):
    class Status(models.TextChoices):
        QUEUED = "queued"
        BUILDING = "building"
        # The search is done and the person is picking which results to read.
        CHOOSING = "choosing"
        READY = "ready"
        FAILED = "failed"

    keyword = models.CharField(max_length=120)
    # A name the person gave it. Display only: the keyword it was built from never changes.
    title = models.CharField(max_length=120, blank=True)
    country = models.CharField(max_length=2)
    language = models.CharField(max_length=8, default="en")
    device = models.CharField(max_length=8, default="desktop")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    progress = models.CharField(max_length=200, blank=True)
    error = models.CharField(max_length=500, blank=True)
    # The brief exactly as the builder produced it; the scorer reads this and nothing else.
    data = models.JSONField(null=True, blank=True)
    # The ranking pages' parts of the AI search score, `{"for": ..., "pages": [...]}`, worked out with
    # the first check. `for` names the facts and pages it was made from: after a rebuild it may not match.
    ai_pages = models.JSONField(null=True, blank=True)
    builder = models.CharField(max_length=16, blank=True)
    # Extra keywords to cover. Each gets its own search, and is kept as a term.
    also = models.JSONField(default=list, blank=True)
    # When set, the build stops after the search so the person can pick the pages.
    choose_pages = models.BooleanField(default=False)
    # The search results offered for picking, and the addresses picked.
    found = models.JSONField(default=list, blank=True)
    # Addresses people added to that list themselves, whether or not `pages` has them now.
    pages_added = models.JSONField(default=list, blank=True)
    # The main keyword's related searches, offered beside those results as more to cover.
    related = models.JSONField(default=list, blank=True)
    pages = models.JSONField(default=list, blank=True)
    # Changes the person made to the terms: ones they typed in, and ones they left out.
    terms_added = models.JSONField(default=list, blank=True)
    terms_off = models.JSONField(default=list, blank=True)
    # The score a draft should reach before it is published. A goal for people, not part of the score.
    target = models.PositiveSmallIntegerField(default=80)
    # Grouping only: never part of the brief, its build or its score. Always one of the
    # brief's own workspace's folders and tags.
    folder = models.ForeignKey(Folder, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    tags = models.ManyToManyField(Tag, through="BriefTag", related_name="+")
    # The site the brief is written for, if one is chosen (decision 0053). Never part of the
    # brief's build or its score. Always one of the brief's own workspace's sites.
    site = models.ForeignKey("sites.Site", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # The live page this brief is for, once published or refreshed. Cleared if the page goes.
    page = models.ForeignKey("sites.Page", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    # The page its draft was last brought in from, on whatever site. Sending offers to update it.
    imported_from = models.CharField(max_length=IMPORTED_FROM_MAX, blank=True, default="")
    # Instructions for the writer, kept beside the draft and never in it: never scored, never exported.
    writer_brief = models.JSONField(default=empty_doc)
    # Goes up by one on every save, like the draft's, so a stale tab cannot overwrite newer instructions.
    writer_brief_revision = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    objects = OneMomentQuerySet.as_manager()

    class Meta:
        ordering = ["-created"]
        indexes = [models.Index(fields=["workspace", "-created"])]
        constraints = [
            # What each child's (workspace, brief) key points at, so Postgres itself refuses a
            # draft, upload, link, tag or assignment filed under another workspace than its
            # brief. The keys are raw SQL in migration 0020 (decision 0060).
            models.UniqueConstraint(fields=["workspace", "id"], name="briefs_brief_workspace_id")
        ]

    def delete(self, *args, **kwargs):
        # As for an upload: the cascade locks its images as it finds them.
        with transaction.atomic():
            return super().delete(*args, **kwargs)


class BriefTag(WorkspaceOwned):
    """One tag on one brief. It carries the workspace like every other row, so export,
    delete and every query reach it through the workspace."""

    brief = models.ForeignKey(Brief, on_delete=models.CASCADE, related_name="+")
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["brief", "tag"], name="briefs_brieftag_unique")]
        indexes = [models.Index(fields=["workspace", "tag"])]


def reset_featured(collector, field, sub_objs, using):
    """When the upload a draft chose as its featured image is deleted, the draft goes back to
    "first image in the draft", in the same cascade that clears the key (decision 0054).

    One conditional UPDATE per draft, in the database: a draft that switched to another image
    since the collector read it matches nothing and keeps its new choice. A draft filed under
    another workspace than its upload is left alone, so the delete is refused by the key
    instead of one tenant's delete rewriting another's draft."""
    for draft in sub_objs:
        Draft._base_manager.using(using).filter(
            id=draft.pk,
            featured_upload_id=draft.featured_upload_id,
            featured_upload__workspace_id=models.F("workspace_id"),
        ).update(featured_upload=None, featured_mode=FEATURED_FIRST)


def reset_social(collector, field, sub_objs, using):
    """The same for the image a draft chose for social sharing: it goes back to the featured image
    (decision 0120)."""
    for draft in sub_objs:
        Draft._base_manager.using(using).filter(
            id=draft.pk,
            social_upload_id=draft.social_upload_id,
            social_upload__workspace_id=models.F("workspace_id"),
        ).update(social_upload=None, social_mode=SOCIAL_FEATURED)


class Draft(WorkspaceOwned):
    brief = models.OneToOneField(Brief, on_delete=models.CASCADE, related_name="draft")
    doc = models.JSONField(default=empty_doc)
    # The page's SEO title and meta description, written beside the draft and scored with it.
    seo_title = models.CharField(max_length=SEO_TITLE_MAX, blank=True)
    description = models.CharField(max_length=DESCRIPTION_MAX, blank=True)
    # The rest of what the page says wherever it goes: its address, a short summary and its
    # featured image. Saved with the doc, in the same revision, and never read by the scorer
    # (decision 0054). An empty slug means "none yet": the keyword's slug is only offered.
    slug = models.CharField(max_length=SLUG_MAX, blank=True)
    excerpt = models.CharField(max_length=EXCERPT_MAX, blank=True)
    # "first" takes the first image in the draft, "none" has no image, "chosen" uses `featured_upload`.
    featured_mode = models.CharField(max_length=8, default=FEATURED_FIRST)
    featured_upload = models.ForeignKey(
        "Upload", null=True, blank=True, on_delete=reset_featured, related_name="+"
    )
    featured_alt = models.CharField(max_length=ALT_MAX, blank=True)
    # How the page looks when its address is shared. Blank uses the SEO title and the meta
    # description, and "featured" the featured image; "chosen" uses `social_upload` (decision 0120).
    social_title = models.CharField(max_length=SEO_TITLE_MAX, blank=True)
    social_description = models.CharField(max_length=DESCRIPTION_MAX, blank=True)
    social_mode = models.CharField(max_length=8, default=SOCIAL_FEATURED)
    social_upload = models.ForeignKey(
        "Upload", null=True, blank=True, on_delete=reset_social, related_name="+"
    )
    # Goes up by one on every save, so a stale tab cannot overwrite newer work.
    revision = models.PositiveIntegerField(default=0)
    # The server's own score of the stored draft, and the scorer version that made it.
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    words = models.PositiveIntegerField(default=0)
    scorer = models.CharField(max_length=16, blank=True)
    # The brief's AI answer facts the writer says the draft covers, by their text (decision 0049).
    # With `facts_missing`, the writer's own say on each fact. It beats the model's label in the AI
    # search score (decision 0074) and is never part of the content score.
    facts_ticked = models.JSONField(default=list, blank=True)
    # The facts the writer says the draft does not cover, whatever the model said.
    facts_missing = models.JSONField(default=list, blank=True)
    # The facts set aside as not for this draft. They leave the writer's list and nothing else: they
    # still count as not covered, so the scorer is never told of them (decision 0090).
    facts_ignored = models.JSONField(default=list, blank=True)
    # Addresses of the site's pages set aside, so they are not suggested as links (decision 0122).
    links_skipped = models.JSONField(default=list, blank=True)
    # The last AI check: `{"ticks": {fact: {"label", "quotes"}}, "model", "revision", "at"}`.
    ai_check = models.JSONField(null=True, blank=True)
    updated = models.DateTimeField(auto_now=True)
    # Marked done when the writing is finished (decision 0052). The revision it was marked at
    # tells a later edit apart without a clock. Never read by the scorer.
    done_at = models.DateTimeField(null=True, blank=True)
    done_revision = models.PositiveIntegerField(null=True, blank=True)
    # Who marked it is kept as text, never a foreign key: a key to the user or the link would write
    # to this row, without its lock, when either is deleted (decision 0040). Null when a person
    # did, a label (maybe empty) when a share link did.
    done_by_name = models.CharField(max_length=254, blank=True, default="")
    done_by_link_label = models.CharField(max_length=120, null=True, blank=True)
    # Who last saved it and how, as text and plain ids for the same reason (decision 0128).
    saved_at = models.DateTimeField(null=True, blank=True)
    saved_by = models.UUIDField(null=True, blank=True)
    saved_by_name = models.CharField(max_length=254, blank=True, default="")
    saved_link = models.UUIDField(null=True, blank=True)
    saved_via = models.CharField(max_length=8, blank=True, default="")
    # When a version was last kept, or the first save if none was, and the new words lost since.
    # Null on a draft saved before there was history.
    history_since = models.DateTimeField(null=True, blank=True)
    history_lost = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(featured_mode__in=FEATURED_MODES), name="briefs_draft_featured_mode"
            ),
            models.CheckConstraint(
                condition=models.Q(social_mode__in=SOCIAL_MODES), name="briefs_draft_social_mode"
            ),
        ]


class DraftVersion(WorkspaceOwned):
    """An earlier draft, kept when a save replaced it or at a moment worth coming back to (decision
    0128). Written only with its brief held. People, links and images are plain ids: a version
    outlives them, and deleting one never writes here."""

    class Via(models.TextChoices):
        APP = "app"
        LINK = "link"
        DOCS = "docs"
        API = "api"

    class Label(models.TextChoices):
        IMPORTED = "imported"
        DONE = "done"
        BEFORE_DOCS = "before_docs"
        BEFORE_API = "before_api"
        BEFORE_RESTORE = "before_restore"
        NAMED = "named"
        UNSAVED = "unsaved"
        SENT = "sent"

    brief = models.ForeignKey(Brief, on_delete=models.CASCADE, related_name="+")
    created = models.DateTimeField()
    # Text a refused save would have written (decision 0130). It was never the draft, so it is left out
    # wherever the draft's own versions are compared.
    unsaved = models.BooleanField(default=False)
    # The draft's revision this is, and the last one that was word for word the same.
    revision = models.PositiveIntegerField()
    last_revision = models.PositiveIntegerField()
    # `[{"what": Label, "by": name, "link": through a share link, "at"}]`, with "name" on a named one.
    labels = models.JSONField(default=list, blank=True)
    # Of everything a restore puts back, to tell a repeat.
    fingerprint = models.CharField(max_length=64)
    # Everything kept, as JSON, before the database packs it.
    size = models.PositiveIntegerField()

    doc = models.JSONField()
    seo_title = models.CharField(max_length=SEO_TITLE_MAX, blank=True)
    description = models.CharField(max_length=DESCRIPTION_MAX, blank=True)
    slug = models.CharField(max_length=SLUG_MAX, blank=True)
    excerpt = models.CharField(max_length=EXCERPT_MAX, blank=True)
    featured_mode = models.CharField(max_length=8)
    featured_upload_id = models.UUIDField(null=True, blank=True)
    featured_alt = models.CharField(max_length=ALT_MAX, blank=True)
    social_title = models.CharField(max_length=SEO_TITLE_MAX, blank=True)
    social_description = models.CharField(max_length=DESCRIPTION_MAX, blank=True)
    social_mode = models.CharField(max_length=8)
    social_upload_id = models.UUIDField(null=True, blank=True)
    facts_ticked = models.JSONField(default=list, blank=True)
    facts_missing = models.JSONField(default=list, blank=True)

    # As they were at the time, to show and never to restore.
    facts_ignored = models.JSONField(default=list, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    words = models.PositiveIntegerField(default=0)
    scorer = models.CharField(max_length=16, blank=True)
    builder = models.CharField(max_length=32, blank=True)
    # A digest of what the score was worked out from, to tell when the brief has changed since.
    brief_digest = models.CharField(max_length=64, blank=True)
    saved_at = models.DateTimeField(null=True, blank=True)
    saved_by = models.UUIDField(null=True, blank=True)
    saved_by_name = models.CharField(max_length=254, blank=True)
    saved_link = models.UUIDField(null=True, blank=True)
    saved_via = models.CharField(max_length=8, blank=True)

    class Meta:
        indexes = [models.Index(fields=["brief", "-created"], name="briefs_draftversion_newest")]


class LinkTargets(WorkspaceOwned):
    """The pages of the brief's site a draft could link to, as the scorer ranked them (decision 0122).
    Worked out when asked for, and again once anything it was made from has changed. It can always be
    made afresh, so an export leaves it out."""

    brief = models.OneToOneField(Brief, on_delete=models.CASCADE, related_name="+")
    # A digest of everything the list was made from.
    made_from = models.CharField(max_length=64)
    # The best of them, as the scorer gave them. It holds Search Console figures: `links.shown` leaves
    # those out for anyone who may not see them.
    targets = models.JSONField(default=list)
    # How many pages share a term with the brief, those not kept included.
    related = models.PositiveIntegerField(default=0)


class Upload(WorkspaceOwned):
    """An image uploaded into a brief's draft. The file itself is kept in the row (decision 0023)."""

    brief = models.ForeignKey(Brief, on_delete=models.CASCADE, related_name="uploads")
    name = models.CharField(max_length=120, blank=True)
    # The content type, decided from the file's own bytes and never from its name.
    kind = models.CharField(max_length=32)
    size = models.PositiveIntegerField()
    data = models.BinaryField()
    # The secret half of the image's address outside the app (decision 0041). Unguessable,
    # and gone with the row when the brief is deleted.
    key = models.CharField(max_length=64, default=new_image_key)
    # Empty when it came through a share link.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    objects = OneMomentQuerySet.as_manager()

    class Meta:
        indexes = [models.Index(fields=["workspace", "brief"])]

    def delete(self, *args, **kwargs):
        # One transaction from the collector's first read to the delete, so the reset of a
        # draft's featured image can never commit without the delete it belongs to.
        with transaction.atomic():
            return super().delete(*args, **kwargs)


class TokenLink(WorkspaceOwned):
    """A row whose secret address opens something without an account.

    The token is never stored readable: its hash finds the link, and a copy sealed with
    the link key lets the owner copy the link again (docs/decisions/0042).
    """

    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    token_sealed = models.CharField(max_length=255, editable=False)

    class Meta:
        abstract = True

    @property
    def token(self) -> str | None:
        """The token, or None when it was sealed with a link key this server no longer has.

        Also None when the sealed copy is not this link's: a row whose copy came from another
        link (a bad repair or import) would otherwise hand out that other link, perhaps another
        workspace's.
        """
        if "_token" not in self.__dict__:
            token = linktokens.unseal(self.token_sealed) if self.token_sealed else None
            if token is not None and linktokens.hash_token(token) != self.token_hash:
                token = None
            self.__dict__["_token"] = token
        return self.__dict__["_token"]

    def save(self, *args, **kwargs) -> None:
        if not self.token_hash:
            token = new_token()
            self.token_hash = linktokens.hash_token(token)
            self.token_sealed = linktokens.seal(token)
            self.__dict__["_token"] = token
        super().save(*args, **kwargs)


class ShareLink(TokenLink):
    """A link that opens one brief without an account, until it is revoked."""

    brief = models.ForeignKey(Brief, on_delete=models.CASCADE, related_name="links")
    label = models.CharField(max_length=120, blank=True)
    can_edit = models.BooleanField(default=True)
    # Lets the writer change the writer's brief as well as the draft. Only with `can_edit`.
    can_edit_brief = models.BooleanField(default=False)
    # The draft's revision when the link was made: what was taken out before then is not its to read.
    history_from = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    revoked = models.DateTimeField(null=True, blank=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]


class Job(WorkspaceOwned):
    class Status(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"

    kind = models.CharField(max_length=40)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    run_after = models.DateTimeField(auto_now_add=True)
    locked = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=500, blank=True)
    # What a job the person is waiting on is doing now, and what it made. Imports use these.
    progress = models.CharField(max_length=200, blank=True)
    result = models.JSONField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["status", "run_after"])]


class Schedule(WorkspaceOwned):
    """Something to be done again and again, and when it is next due (docs/decisions/0082)."""

    # The job queued each time, and what it is about: the id of a row of whatever kind it is.
    kind = models.CharField(max_length=40)
    subject = models.UUIDField()
    on = models.BooleanField(default=True)
    due = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "kind", "subject"], name="schedule_unique")
        ]
        indexes = [models.Index(fields=["due"], condition=models.Q(on=True), name="schedule_due")]


class SharedRequestCount(models.Model):
    """How many requests one share link, or one address, made in one short window.

    Rows are keyed by link id or by address and belong to no workspace: the address
    count is taken before the link is looked up. Old windows are deleted as new ones
    start. See docs/decisions/0031.
    """

    key = models.CharField(max_length=80)
    started = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key", "started"], name="shared_request_count_key_started")
        ]
        indexes = [models.Index(fields=["started"], name="shared_request_count_started")]
