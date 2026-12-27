"""The Google accounts an organisation or a workspace reads Search Console with. See
docs/decisions/0070.

A connection is Google's refresh token and nothing else that is secret. The token is kept
sealed (`token_sealed`) and is unsealed in one place, `connections._token`.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models

from accounts.models import Organisation
from briefs.models import WorkspaceOwned
from sites.models import Site

ORGANISATION, WORKSPACE = "organisation", "workspace"


class Connection(models.Model):
    class Problem(models.TextChoices):
        NONE = ""
        # Google no longer takes the grant, or its sealed token can't be read here.
        RECONNECT = "reconnect"
        # Google refused this install's own client ID and secret.
        KEYS = "keys"

    # Bound to the row's id, so a sealed copy moved to another row reads as nothing.
    token_sealed = models.TextField(editable=False)
    connected = models.DateTimeField()
    connected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    problem = models.CharField(max_length=16, choices=Problem.choices, blank=True, default=Problem.NONE)
    # When Google last answered for this connection, whatever it said.
    checked = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True


class OrganisationConnection(Connection):
    """One every workspace of the organisation can use."""

    level = ORGANISATION

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organisation"], name="one_google_connection_per_org")]


class WorkspaceConnection(Connection, WorkspaceOwned):
    """One workspace's own, such as a client's Google account."""

    level = WORKSPACE

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace"], name="one_google_connection_per_workspace")
        ]


class Ending(models.Model):
    """A grant this install is ending at Google, or has just ended. Google ends every grant of that
    account at once, and which account it is isn't known, so nothing new is connected anywhere
    on the install meanwhile. It says nothing about whose it is."""

    started = models.DateTimeField()
    # When Google said it was done. A grant given before then may have ended with it.
    finished = models.DateTimeField(null=True, blank=True)


class ConnectAttempt(WorkspaceOwned):
    """Someone sent to Google who isn't back yet. A row, not part of the session: it is taken
    by deleting it, so only one answer can use it, and the session is never saved from an
    old copy when they come back."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    # Hashes of the `state` sent to Google and of the session that started this.
    state_hash = models.CharField(max_length=64, unique=True)
    session_hash = models.CharField(max_length=64)
    verifier = models.CharField(max_length=128)
    redirect_uri = models.CharField(max_length=500)
    level = models.CharField(max_length=12)
    # The connection it was started to replace (`connections.revision`), or empty for none. If
    # someone else has connected since, theirs stays.
    replaces = models.CharField(max_length=64, blank=True, default="")
    started = models.DateTimeField()


# --- what Search Console said (docs/decisions/0071) ---------------------------------------


class Property(WorkspaceOwned):
    """A Search Console property the workspace imports: once, however many of its sites use it.
    With no `SiteProperty` left it is on its way out: a job is deleting its figures."""

    class Status(models.TextChoices):
        IDLE = "idle"
        QUEUED = "queued"
        IMPORTING = "importing"
        # Google asked for a pause, or didn't answer. The job is queued for `waiting_until`.
        WAITING = "waiting"
        DONE = "done"
        STOPPED = "stopped"
        FAILED = "failed"

    # As Google names it: https://www.example.com/ or sc-domain:example.com.
    site_url = models.CharField(max_length=2000)
    # Which connection reads it.
    level = models.CharField(
        max_length=12, choices=[(ORGANISATION, "Organisation"), (WORKSPACE, "Workspace")]
    )

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IDLE)
    error = models.CharField(max_length=500, blank=True, default="")
    # The import now under way. Stopping clears it, so a job for an older one ends unheard.
    run = models.UUIDField(null=True, blank=True)
    # Days the import still had to fetch when it last looked, and how many it has since.
    days_total = models.IntegerField(default=0)
    days_done = models.IntegerField(default=0)
    # Pauses in a row without a day imported between them.
    pauses = models.IntegerField(default=0)
    # How many times in a row Google gave no answer at all.
    misses = models.IntegerField(default=0)
    waiting_until = models.DateTimeField(null=True, blank=True)
    # The newest day Google had final figures for, when last asked.
    final_until = models.DateField(null=True, blank=True)
    imported_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "site_url"], name="google_property_unique")
        ]


class SiteProperty(WorkspaceOwned):
    """A property a site takes its figures from. One property can feed several sites."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "property"], name="google_siteproperty_unique")
        ]


class SearchDay(WorkspaceOwned):
    """A day imported whole. A day with no row here was never finished, and has no figures."""

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+")
    day = models.DateField()
    imported = models.DateTimeField()
    # Google had more rows than it gives out for one day, so its smallest are missing.
    capped = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["property", "day"], name="google_searchday_unique")]


# Figures run to millions of rows, so an address or a query is written once per property and
# pointed at by a short number. `digest` finds it again: the text can be longer than an
# index entry may be.


class SearchAddress(WorkspaceOwned):
    id = models.BigAutoField(primary_key=True)
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+")
    digest = models.CharField(max_length=64)
    # Exactly as Google gave it, so matching can be improved without importing again.
    address = models.TextField()
    # The same address in the page index's spelling (`sites.addresses.page_key`). Empty when
    # it isn't an address a site could hold.
    key = models.CharField(max_length=2000, blank=True, default="")
    host = models.CharField(max_length=253, blank=True, default="")
    path = models.CharField(max_length=2000, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["property", "digest"], name="google_searchaddress_unique")
        ]
        indexes = [models.Index(fields=["workspace", "key"], name="google_searchaddress_key")]


class SearchQuery(WorkspaceOwned):
    id = models.BigAutoField(primary_key=True)
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+")
    digest = models.CharField(max_length=64)
    query = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["property", "digest"], name="google_searchquery_unique")
        ]


class Figures(WorkspaceOwned):
    id = models.BigAutoField(primary_key=True)
    # Each is the first column of an index below, and a second one would double these tables.
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+", db_index=False)
    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    day = models.DateField()
    # Google's three-letter code in lower case; zzz when it doesn't know. Empty in `PageDay`.
    country = models.CharField(max_length=3)
    clicks = models.IntegerField()
    impressions = models.IntegerField()
    # Average position. Weigh by impressions when adding rows up.
    position = models.FloatField()

    class Meta:
        abstract = True


class PageDay(Figures):
    """A page's figures for a day, as Google totals them: rare searches included, which it leaves
    out as soon as anything is named beside the page. So `country` is empty. A row with one is
    from a day imported before that was known, which the next import reads again."""

    class Meta:
        indexes = [
            models.Index(fields=["property", "day"], name="google_pageday_day"),
            models.Index(fields=["address", "day"], name="google_pageday_address"),
        ]


class QueryDay(Figures):
    """The same for one query and country. Google leaves rare queries out, so these never add up to
    `PageDay` and are never used for a page's totals."""

    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")

    class Meta:
        indexes = [
            models.Index(fields=["property", "day"], name="google_queryday_day"),
            models.Index(fields=["address", "day"], name="google_queryday_address"),
        ]
