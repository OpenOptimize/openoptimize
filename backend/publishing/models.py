"""Sending drafts to a website's CMS: connections, publications and attempts. See decision 0068.

The names are neutral, but WordPress is the only kind there is. A connection holds a site's
address and its sealed password. A publication ties one brief to one connection, from the
moment the connection is chosen. Each try at sending is an attempt, kept as history. Nothing
here is ever deleted because of something that happened in WordPress, or the other way round.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from briefs import linktokens
from briefs.models import SLUG_MAX, Brief, Upload, WorkspaceOwned
from sites.models import ADDRESS_MAX, Page, Site

TERM_NAME_MAX = 200
NAME_MAX = 120


def _id(row_id) -> str:
    """One spelling of an id, whether it is a UUID or text in any case, with or without hyphens."""
    return str(uuid.UUID(str(row_id)))


def seal_password(connection_id, password: str) -> str:
    """Seal a password for one connection. The row's id goes inside, so a sealed copy moved to
    another row is not read as that row's password (as for webhook secrets, decision 0044)."""
    return linktokens.seal(f"{_id(connection_id)}:{password}", purpose=linktokens.PUBLISH_PURPOSE)


def read_password(connection_id, sealed: str) -> str | None:
    try:
        wanted = _id(connection_id)
    except ValueError:
        return None
    opened = linktokens.unseal(sealed, purpose=linktokens.PUBLISH_PURPOSE)
    if opened is None:
        return None
    owner, _, password = opened.partition(":")
    return password if owner == wanted else None


class SeoPlugin(models.TextChoices):
    """The WordPress SEO plugins whose title and description fields are known (decision 0055)."""

    NONE = "none"
    YOAST = "yoast"
    RANK_MATH = "rank_math"
    AIOSEO = "aioseo"
    SEOPRESS = "seopress"
    SEO_FRAMEWORK = "seo_framework"


def disconnect_with_its_site(collector, field, sub_objs, using):
    """A site's connections are removed with it, passwords and all, however it is deleted.
    The app does this itself first (`holds.remove_for_site`)."""
    # A list, not the query: once `site` is null the query would no longer find them.
    # The password goes before `removed` is set: Postgres refuses the two together.
    if rows := list(sub_objs):
        now = timezone.now()
        collector.add_field_update(field, None, rows)
        collector.add_field_update(field.model._meta.get_field("password_sealed"), "", rows)
        live = [row for row in rows if row.removed is None]
        if live:
            collector.add_field_update(field.model._meta.get_field("removed"), now, live)


class PublishConnection(WorkspaceOwned):
    """A site's CMS, signed in to as one of its users. A site can have several, such as a live
    copy and a staging one."""

    class Kind(models.TextChoices):
        WORDPRESS = "wordpress"

    class LivePublishers(models.TextChoices):
        MEMBERS = "members"  # owners, admins and members
        ADMINS = "admins"  # owners and admins

    # Null once its site is deleted, which also removes the connection (`removed`).
    site = models.ForeignKey(Site, null=True, on_delete=disconnect_with_its_site, related_name="connections")
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.WORDPRESS)
    name = models.CharField(max_length=NAME_MAX)
    # The REST root as found when it was connected: not always `<address>/wp-json/`.
    rest_root = models.CharField(max_length=ADDRESS_MAX)
    # Where WordPress is installed, which is where its admin area is, and what the site is called.
    address = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    # The site's home page, which its posts' addresses start with. Not always the same. Both this and
    # `searched` are empty for one connected before 1.9, until they are first needed.
    home = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    site_title = models.CharField(max_length=200, blank=True, default="")
    remote_user_id = models.BigIntegerField(null=True, blank=True)
    login = models.CharField(max_length=200, blank=True, default="")
    role = models.CharField(max_length=60, blank=True, default="")
    # The names of what that user may do, such as "publish_posts".
    capabilities = models.JSONField(default=list, blank=True)
    # The types a draft can become: `type`, `rest_base`, `name` and `taxonomies` of each.
    post_types = models.JSONField(default=list, blank=True)
    # Every type a post there can have, to look for one that is there already: `type` and `path`.
    searched = models.JSONField(default=list, blank=True)
    # A named zone ("Australia/Sydney") or, where the site has none, its offset ("+10:00").
    time_zone = models.CharField(max_length=60, blank=True, default="")
    seo_plugin = models.CharField(max_length=16, choices=SeoPlugin.choices, default=SeoPlugin.NONE)
    # Set by a person when what was found is wrong. Empty means use what was found.
    seo_plugin_override = models.CharField(max_length=16, choices=SeoPlugin.choices, blank=True, default="")
    # The application password, sealed with the link key: `password` below seals and unseals
    # it. Empty once the connection is removed.
    password_sealed = models.CharField(max_length=600, blank=True, default="", editable=False)
    connected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    # When its password was last set. `created` stays the first time.
    connected_at = models.DateTimeField(default=timezone.now)
    # The person who connected it lost access. It sends nothing until someone reconnects it.
    suspended = models.BooleanField(default=False)
    # WordPress stopped accepting its password. The same: nothing is sent until it is reconnected.
    refused = models.BooleanField(default=False)
    # Disconnected. The row stays, without its password, so what was sent can still be read.
    removed = models.DateTimeField(null=True, blank=True)

    who_publishes_live = models.CharField(
        max_length=8, choices=LivePublishers.choices, default=LivePublishers.MEMBERS
    )
    tokens_publish_live = models.BooleanField(default=False)
    description_as_excerpt = models.BooleanField(default=False)

    class Meta:
        constraints = [
            # What the workspace keys of publications, attempts and sent images point at.
            models.UniqueConstraint(fields=["workspace", "id"], name="publishing_connection_workspace_id"),
            # Whatever saves it, a removed connection can't keep a password or be given one again.
            models.CheckConstraint(
                condition=models.Q(removed__isnull=True) | models.Q(password_sealed=""),
                name="publishing_removed_has_no_password",
            ),
        ]
        indexes = [models.Index(fields=["workspace", "site"], name="publishing_connection_site")]

    def save(self, *args, **kwargs):
        if not self.password_sealed and self.removed is None:
            raise ValueError("A connection needs a password")
        super().save(*args, **kwargs)

    # Setting `password` seals it. Reading it unseals: do that only where the server signs in to
    # the site, and where an export takes it out of what people wrote. It is bound to the id the
    # row has now: set `id` before `password`. Outside tests, set it on the row rather than
    # passing it to `create`, whose arguments a report of a failed insert can show.
    @property
    def password(self) -> str | None:
        """The application password, or None when it can't be read and the site has to be
        reconnected: it was sealed with a link key this server no longer has, or for another row."""
        return read_password(self.id, self.password_sealed)

    @password.setter
    def password(self, value: str) -> None:
        if self.id is None:
            raise ValueError("Set the connection's id before its password")
        if not value:
            raise ValueError("A connection needs a password")
        self.password_sealed = seal_password(self.id, value)

    @property
    def seo_plugin_used(self) -> str:
        return self.seo_plugin_override or self.seo_plugin


def default_settings() -> dict:
    """How a post is filed when it is sent. `None` means leave it to WordPress. A category or tag
    is `{"id": 3, "name": "Gutters"}`: the name is for saying which one is gone."""
    return {
        "post_type": "post",
        "categories": [],
        "tags": [],
        "author": None,
        "status": "draft",
        # By the site's own clock: "2027-01-05T09:00". Used only when the status is "future".
        "date": None,
    }


class Publication(WorkspaceOwned):
    """One brief on one connection: one post at most. Made when the connection is chosen, so
    it can exist with nothing sent yet. The slug, featured image and excerpt are the draft's
    (decision 0054) and are not repeated here."""

    brief = models.ForeignKey(Brief, on_delete=models.CASCADE, related_name="publications")
    # Protected: a connection is removed by marking it, never by deleting its history.
    connection = models.ForeignKey(PublishConnection, on_delete=models.PROTECT, related_name="publications")
    page = models.ForeignKey(Page, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    settings = models.JSONField(default=default_settings)
    created = models.DateTimeField(auto_now_add=True)
    # When it was last the connection picked for the brief. The latest is the one shown.
    chosen = models.DateTimeField(default=timezone.now)
    # A send is under way: queued, running or waiting to try again. One at a time.
    sending = models.BooleanField(default=False)
    # What that send is doing now, in words for the person waiting.
    progress = models.CharField(max_length=200, blank=True, default="")

    # The post as WordPress last reported it. All empty until the first send, or until it is linked.
    post_id = models.BigIntegerField(null=True, blank=True)
    post_link = models.CharField(max_length=ADDRESS_MAX, null=True, blank=True)
    post_type = models.CharField(max_length=60, null=True, blank=True)
    post_status = models.CharField(max_length=20, null=True, blank=True)
    # The slug WordPress gave it, which can differ from the one asked for.
    post_slug = models.CharField(max_length=SLUG_MAX * 2, null=True, blank=True)
    # When it goes live, if it is scheduled.
    post_date = models.DateTimeField(null=True, blank=True)
    # `modified_gmt`, in whole seconds: a later one means someone edited the post there. None if unknown.
    post_modified = models.DateTimeField(null=True, blank=True)

    # The post was there already and this was pointed at it, instead of making one. Its address stays
    # as it is while the draft has no slug of its own.
    linked = models.BooleanField(default=False)

    # What the post held when a send last wrote to it (`posts.as_it_is`). If it holds anything else,
    # someone has edited it. Empty when that isn't known, and then an update has to ask.
    left = models.JSONField(default=dict, blank=True)
    # The fields we have filled in there. One of these that is emptied here is emptied there too.
    filled = models.JSONField(default=list, blank=True)

    # What the last send stopped to ask, if it did: `why`, and the post as it was found. Kept
    # until something is sent, so a choice that then fails can be made again.
    asks = models.JSONField(default=dict, blank=True)

    # What was last sent, to tell whether the draft has moved on since.
    sent_revision = models.IntegerField(null=True, blank=True)
    sent_hash = models.CharField(max_length=64, blank=True, default="")
    sent_score = models.FloatField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["brief", "connection"], name="publishing_one_per_brief"),
            models.UniqueConstraint(fields=["workspace", "id"], name="publishing_publication_workspace_id"),
        ]

    @property
    def sent(self) -> bool:
        return self.post_id is not None


class PublishAttempt(WorkspaceOwned):
    """One try at sending, kept as history. Never holds a credential."""

    class Action(models.TextChoices):
        CREATE = "create"
        UPDATE = "update"

    publication = models.ForeignKey(Publication, on_delete=models.CASCADE, related_name="attempts")
    connection = models.ForeignKey(PublishConnection, on_delete=models.PROTECT, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    # How many times the job has run for it, and when it ended, well or not.
    tries = models.PositiveSmallIntegerField(default=0)
    finished = models.DateTimeField(null=True, blank=True)
    # Set, by WordPress's clock, just before it is asked for a new post, and cleared when it
    # certainly made none. While it is set and the publication has no post, one may exist that
    # nobody heard about, so it is looked for before another is asked for.
    create_began = models.DateTimeField(null=True, blank=True)
    # The same for an update: a post that then holds what was sent is as we left it, not edited.
    update_began = models.DateTimeField(null=True, blank=True)
    action = models.CharField(max_length=8, choices=Action.choices)
    # The status asked for. WordPress may give another (`post_status`).
    status = models.CharField(max_length=20)
    # Exactly what was sent: title, slug, terms, featured image, SEO fields, the rendered
    # content with its hash, and media ids.
    sent = models.JSONField(default=dict)
    # What could not be sent, though the rest was: `seo` lists the fields to copy by hand.
    left_out = models.JSONField(default=dict, blank=True)
    # What came back: the HTTP status, then the post as read back, or the error.
    response_code = models.PositiveSmallIntegerField(null=True, blank=True)
    post_id = models.BigIntegerField(null=True, blank=True)
    post_link = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    post_status = models.CharField(max_length=20, blank=True, default="")
    # What the post was before an update. Empty for a new one, and for sends from before this was kept.
    post_was = models.CharField(max_length=20, blank=True, default="")
    # Of one left scheduled: when it goes live, and the address it has then.
    post_due = models.DateTimeField(null=True, blank=True)
    post_address = models.CharField(max_length=ADDRESS_MAX, blank=True, default="")
    error = models.CharField(max_length=500, blank=True, default="")
    # Why it stopped to ask the person, having written nothing. See `send.Ask`.
    asked = models.CharField(max_length=10, blank=True, default="")

    class Meta:
        ordering = ["-created"]
        indexes = [models.Index(fields=["publication", "-created"], name="publishing_attempt_newest")]


def with_its_upload(collector, field, sub_objs, using):
    """Cascade from an upload, taking the locks in order first: the uploads, then these rows
    (decision 0068). Django's own cascade deletes the rows and only then the upload.

    A brief's or an upload's delete opens its transaction before this looks. One made another
    way outside a transaction can hold nothing yet, so it takes Django's order."""
    if not transaction.get_connection(using).in_atomic_block:
        return models.CASCADE(collector, field, sub_objs, using)
    for model, ids in (
        (Upload, {row.upload_id for row in sub_objs}),
        (PublishedMedia, {row.pk for row in sub_objs}),
    ):
        rows = model._base_manager.using(using).filter(id__in=ids).order_by("id")
        list(rows.select_for_update().values_list("id", flat=True))
    models.CASCADE(collector, field, sub_objs, using)


class PublishedMedia(WorkspaceOwned):
    """An uploaded image already in a connection's media library, so it is never sent twice."""

    upload = models.ForeignKey(Upload, on_delete=with_its_upload, related_name="+")
    connection = models.ForeignKey(PublishConnection, on_delete=models.PROTECT, related_name="+")
    media_id = models.BigIntegerField()
    address = models.CharField(max_length=ADDRESS_MAX)
    # SHA-256 of the bytes sent.
    bytes_hash = models.CharField(max_length=64)
    # The `alt` text and `caption` last sent. Only a change to one is sent again, so words
    # written in the library stay.
    words = models.JSONField(default=dict, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["upload", "connection"], name="publishing_one_media_each"),
        ]
