"""The Google accounts an organization or a workspace reads Search Console and Google Analytics
with. See docs/decisions/0070 and 0140.

A connection is Google's refresh token and nothing else that is secret. The token is kept
sealed (`token_sealed`) and is unsealed in one place, `connections._token`.
"""

from __future__ import annotations

import hashlib
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from accounts.models import Organisation
from briefs.models import WorkspaceOwned
from sites.models import Site

from .google import ANALYTICS, SEARCH_CONSOLE

ORGANISATION, WORKSPACE = "organisation", "workspace"


class Product(models.TextChoices):
    """What an account is connected for. Each is asked for and ended by itself."""

    SEARCH_CONSOLE = SEARCH_CONSOLE, "Search Console"
    ANALYTICS = ANALYTICS, "Google Analytics"


class Connection(models.Model):
    class Problem(models.TextChoices):
        NONE = ""
        # Google no longer takes the grant, or its sealed token can't be read here.
        RECONNECT = "reconnect"
        # Google refused this install's own client ID and secret.
        KEYS = "keys"

    product = models.CharField(max_length=16, choices=Product.choices, default=Product.SEARCH_CONSOLE)
    # Which Google account it is, by Google's own name for it, and its email address. Both are empty
    # for one connected before they were asked for, until it is reconnected.
    subject = models.CharField(max_length=255, blank=True, default="")
    email = models.CharField(max_length=320, blank=True, default="")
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
    """An account every workspace of the organization can use."""

    level = ORGANISATION

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organisation", "product", "subject"],
                condition=~models.Q(subject=""),
                name="google_account_once_per_org",
            )
        ]


class WorkspaceConnection(Connection, WorkspaceOwned):
    """An account one workspace has to itself, such as a client's."""

    level = WORKSPACE

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "product", "subject"],
                condition=~models.Q(subject=""),
                name="google_account_once_per_workspace",
            )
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
    product = models.CharField(max_length=16, choices=Product.choices, default=Product.SEARCH_CONSOLE)
    level = models.CharField(max_length=12)
    # The connection it was started to renew, and which grant that had (`connections.revision`).
    # Neither for one more account. If someone else has renewed it since, theirs stays.
    account = models.UUIDField(null=True, blank=True)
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

    class Stage(models.TextChoices):
        # `PageDay` and `QueryDay`, which everything shown so far is made of.
        WEB = "web"
        # What `SearchPart` lists.
        REST = "rest"

    # As Google names it: https://www.example.com/ or sc-domain:example.com.
    site_url = models.CharField(max_length=2000)
    # Which connection reads it.
    level = models.CharField(
        max_length=12, choices=[(ORGANISATION, "Organisation"), (WORKSPACE, "Workspace")]
    )
    # Which of that level's accounts, by its id. One that is gone, or none, leaves it to the first
    # account that can read the property.
    account = models.UUIDField(null=True, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IDLE)
    error = models.CharField(max_length=500, blank=True, default="")
    # The furthest back anyone has asked for, which is how far back an automatic import looks for days
    # it hasn't got. And when anyone first did.
    since = models.DateField(null=True, blank=True)
    first_asked_at = models.DateTimeField(null=True, blank=True)
    # The furthest back an import that finished has looked. `since` moves as soon as someone asks.
    looked_since = models.DateField(null=True, blank=True)
    # From when imports have looked at every day up to `imported_at`, with no gap between them.
    unbroken_since = models.DateField(null=True, blank=True)
    # Whether the import under way is an automatic one, or somebody's.
    by_itself = models.BooleanField(default=False)
    # The import now under way. Stopping clears it, so a job for an older one ends unheard.
    run = models.UUIDField(null=True, blank=True)
    # What the import is on: web search first, then everything else. Empty before the first one.
    stage = models.CharField(max_length=4, choices=Stage.choices, blank=True, default="")
    # Days that stage still had to fetch when it last looked, and how many it has since.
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
    # When someone asked for all of it to be deleted, by name. The job that deletes obeys only
    # this: a property no site uses is kept (docs/decisions/0086).
    deleting = models.DateTimeField(null=True, blank=True)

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
    """A day whose `PageDay` and `QueryDay` rows were imported whole. A day with no row here was
    never finished, and has none of them. Everything else has its days in `SearchPart`."""

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+")
    day = models.DateField()
    imported = models.DateTimeField()
    # Google had more rows than it gives out for one day, so its smallest are missing.
    capped = models.BooleanField(default=False)
    # Whether `PageDay` was asked for by page alone. Older days were asked for by country too, which
    # leaves out rare searches, so an import reads them again (docs/decisions/0088).
    by_page = models.BooleanField(default=False)
    # How many times in a row its pages came far short: of Google's own total for the day, or of
    # what was held already.
    short = models.PositiveSmallIntegerField(default=0)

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


def digest_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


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
    """A page's figures for a day, as Google totals them, rare searches included. Never asked for with
    anything beside the page: Google then leaves those out, and pages with nothing else. A
    country here means the day was imported before that was known (`SearchDay.by_page`)."""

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


# --- everything else Search Console has (docs/decisions/0081) -----------------------------


class Source(models.TextChoices):
    """A set of figures Google keeps apart. No two are ever added together: `-ai` is a part of
    the one it is named for, and an address can be shown in several at once."""

    WEB = "web", "Web search"
    WEB_AI = "web-ai", "Web search, generative AI only"
    MULTIMODAL = "multimodal", "Multimodal search"
    MULTIMODAL_AI = "multimodal-ai", "Multimodal search, generative AI only"
    IMAGE = "image", "Image search"
    VIDEO = "video", "Video search"
    NEWS = "news", "News tab"
    DISCOVER = "discover", "Discover"
    DISCOVER_AI = "discover-ai", "Discover, generative AI only"
    GOOGLE_NEWS = "google-news", "Google News"


class Kind(models.TextChoices):
    """One way a source's figures are split. Each is asked for, finished and counted alone."""

    # The property's own total, which comes with the list of days the source has. So its days are
    # the ones the other kinds could have.
    TOTAL = "total", "Daily totals"
    PROPERTY = "property", "Totals by country and device"
    PAGE_TOTAL = "page-total", "Pages"
    # Without rare searches, so only ever a split and never a total (docs/decisions/0088).
    PAGE = "page", "Pages by country and device"
    # No page named: a search that shows two of the property's pages counts once.
    OWN_QUERY = "own-query", "Searches of the whole property by country"
    OWN_QUERY_DEVICE = "own-query-device", "Searches of the whole property by device"
    QUERY = "query", "Searches by country"
    QUERY_DEVICE = "query-device", "Searches by device"
    # Everything at once, so any question about a search can be answered. The most rows of all, so
    # Google cuts these short first: the coarser kinds above stay for that.
    QUERY_SPLIT = "query-split", "Searches by page, country and device"
    OWN_QUERY_SPLIT = "own-query-split", "Searches of the whole property by country and device"
    APPEARANCE = "appearance", "Search appearance"
    APPEARANCE_TOTAL = "appearance-total", "Search appearance totals"
    APPEARANCE_SPLIT = "appearance-split", "Search appearance by country and device"
    APPEARANCE_QUERY = "appearance-query", "Search appearance by search"
    BRAND = "brand", "Branded and other searches by country and device"
    BRAND_PAGE = "brand-page", "Branded and other searches by page"
    BRAND_QUERY = "brand-query", "Which searches are branded"
    HOUR = "hour", "Totals by hour"
    HOUR_PAGE = "hour-page", "Pages by hour"


class SearchPart(WorkspaceOwned):
    """A day of one kind of figures imported whole. No row, no figures. A kind added later has
    no rows for the days already held, so an import fills in just that."""

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+")
    source = models.CharField(max_length=16, choices=Source.choices)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    day = models.DateField()
    imported = models.DateTimeField()
    # Google had more rows than it gives out.
    capped = models.BooleanField(default=False)
    # Whether it adds up to far less than Google's own total, for pages and for hours.
    short = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["property", "source", "kind", "day"], name="google_searchpart_unique"
            )
        ]


class SearchGap(WorkspaceOwned):
    """A kind of figures Google refused, or didn't answer for, and why days of it are missing."""

    class Why(models.TextChoices):
        REFUSED = "refused"
        NO_ANSWER = "no-answer"

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+")
    source = models.CharField(max_length=16, choices=Source.choices)
    # Empty when Google wouldn't even say which days the source has.
    kind = models.CharField(max_length=16, choices=Kind.choices, blank=True, default="")
    why = models.CharField(max_length=16, choices=Why.choices)
    # How many times in a row: 0 once it has given a day again.
    times = models.IntegerField(default=1)
    # Not asked for again before then, once it has happened too often.
    until = models.DateTimeField(null=True, blank=True)
    # When it was asked for: what Google said before the connection was made anew no longer counts.
    asked = models.DateTimeField(default=timezone.now)
    # The very connection it was said to, as `connections.revision` names it. A property can go
    # on through another that is older than this.
    grant = models.CharField(max_length=32, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["property", "source", "kind"], name="google_searchgap_unique")
        ]


class SourceFigures(WorkspaceOwned):
    """Figures of any source. Read them for one source at a time, through `figures.py`."""

    id = models.BigAutoField(primary_key=True)
    # As in `Figures`: the first column of an index in each table.
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="+", db_index=False)
    day = models.DateField()
    source = models.CharField(max_length=16, choices=Source.choices)
    clicks = models.IntegerField()
    impressions = models.IntegerField()
    # Empty where Google gives none: Discover, Google News and generative AI. Never 0.
    position = models.FloatField(null=True)

    class Meta:
        abstract = True


class PropertyTotal(SourceFigures):
    """The property's own figures for a day, as in Search Console's chart. Google counts a
    search that shows two of its pages once here, and once for each page elsewhere."""

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["property", "day", "source"], name="google_propertytotal_unique")
        ]


class PropertyDay(SourceFigures):
    """The same by country and device."""

    country = models.CharField(max_length=3)
    # Empty where Google doesn't split by device.
    device = models.CharField(max_length=8, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["property", "day", "source", "country", "device"], name="google_propertyday_unique"
            )
        ]


class OwnQueryDay(SourceFigures):
    """The property's own figures for a search, as Search Console's list of queries shows them.
    `QueryDay` counts it once for each page shown, and reaches Google's limit on rows sooner."""

    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")
    country = models.CharField(max_length=3)

    class Meta:
        indexes = [models.Index(fields=["property", "day", "source"], name="google_ownquery_day")]


class OwnQueryDeviceDay(SourceFigures):
    """The same by device, never added to it."""

    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")
    device = models.CharField(max_length=8)

    class Meta:
        indexes = [models.Index(fields=["property", "day", "source"], name="google_ownquerydevice_day")]


class SourcePageDay(SourceFigures):
    """`PageDay` for every source but web search: what a site's totals are made of."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_sourcepage_day"),
            models.Index(fields=["address", "day", "source"], name="google_sourcepage_address"),
        ]


class PageDeviceDay(SourceFigures):
    """A page's figures by country and device. Only part of them: Google leaves rare searches out,
    so they never add up to `PageDay` or `SourcePageDay` and are never used for a total."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    country = models.CharField(max_length=3)
    # Empty where Google doesn't split by device.
    device = models.CharField(max_length=8, blank=True, default="")

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_pagedevice_day"),
            models.Index(fields=["address", "day", "source"], name="google_pagedevice_address"),
        ]


class SourceQueryDay(SourceFigures):
    """`QueryDay` for every source but web search."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")
    country = models.CharField(max_length=3)

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_sourcequery_day"),
            models.Index(fields=["address", "day", "source"], name="google_sourcequery_address"),
        ]


class QueryDeviceDay(SourceFigures):
    """A page and search by device: the same figures as by country, split the other way, so
    never added to them."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")
    device = models.CharField(max_length=8)

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_querydevice_day"),
            models.Index(fields=["address", "day", "source"], name="google_querydevice_address"),
        ]


class AppearanceDay(SourceFigures):
    """A page's figures in one kind of search result, such as a video or a review snippet. A
    result can be of several kinds at once, so they are never added up. Google says it leaves rare
    searches out of anything filtered, so they can be only part."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    # As Google names it, such as REVIEW_SNIPPET.
    appearance = models.CharField(max_length=100)

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_appearance_day"),
            models.Index(fields=["address", "day", "source"], name="google_appearance_address"),
        ]


class QuerySplitDay(SourceFigures):
    """A page and search by country and device at once. The same figures as `QueryDay`,
    `SourceQueryDay` and `QueryDeviceDay`, split finer, so never added to them."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")
    country = models.CharField(max_length=3)
    device = models.CharField(max_length=8)

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_querysplit_day"),
            models.Index(fields=["address", "day", "source"], name="google_querysplit_address"),
        ]


class OwnQuerySplitDay(SourceFigures):
    """The property's own figures for a search by country and device at once."""

    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")
    country = models.CharField(max_length=3)
    device = models.CharField(max_length=8)

    class Meta:
        indexes = [models.Index(fields=["property", "day", "source"], name="google_ownquerysplit_day")]


class AppearanceTotal(SourceFigures):
    """All of a property's figures in one kind of search result. No page is named or asked for, so
    this is the most of it Google gives. Never added up: a result can be of several kinds."""

    appearance = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["property", "day", "source", "appearance"], name="google_appearancetotal_unique"
            )
        ]


class AppearanceSplitDay(SourceFigures):
    """`AppearanceDay` by country and device."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    appearance = models.CharField(max_length=100)
    country = models.CharField(max_length=3)
    # Empty where Google doesn't split by device.
    device = models.CharField(max_length=8, blank=True, default="")

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_appearancesplit_day"),
            models.Index(fields=["address", "day", "source"], name="google_appearancesplit_address"),
        ]


class AppearanceQueryDay(SourceFigures):
    """The same by search as well."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")
    appearance = models.CharField(max_length=100)
    country = models.CharField(max_length=3)
    device = models.CharField(max_length=8)

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_appearancequery_day"),
            models.Index(fields=["address", "day", "source"], name="google_appearancequery_address"),
        ]


class BrandDay(SourceFigures):
    """The property's own figures for searches Google takes to be for its brand, and for the rest.
    Google only tells them apart for whole sites with enough searches."""

    # Google's word for it: `branded` or `non_branded`.
    brand = models.CharField(max_length=20)
    country = models.CharField(max_length=3)
    device = models.CharField(max_length=8)

    class Meta:
        indexes = [models.Index(fields=["property", "day", "source"], name="google_brand_day")]


class BrandPageDay(SourceFigures):
    """The same for each page."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    brand = models.CharField(max_length=20)
    country = models.CharField(max_length=3)
    device = models.CharField(max_length=8)

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_brandpage_day"),
            models.Index(fields=["address", "day", "source"], name="google_brandpage_address"),
        ]


class BrandQueryDay(SourceFigures):
    """Which side of that each of the property's searches is on."""

    query = models.ForeignKey(SearchQuery, on_delete=models.CASCADE, related_name="+")
    brand = models.CharField(max_length=20)

    class Meta:
        indexes = [models.Index(fields=["property", "day", "source"], name="google_brandquery_day")]


class HourTotal(SourceFigures):
    """The property's own figures for an hour. `day` is Google's, which follows Pacific time."""

    hour = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["property", "source", "hour"], name="google_hourtotal_unique")
        ]
        indexes = [models.Index(fields=["property", "day", "source"], name="google_hourtotal_day")]


class HourPage(SourceFigures):
    """A page's figures for an hour."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+", db_index=False)
    hour = models.DateTimeField()

    class Meta:
        indexes = [
            models.Index(fields=["property", "day", "source"], name="google_hourpage_day"),
            models.Index(fields=["address", "day", "source"], name="google_hourpage_address"),
        ]


class Provisional(SourceFigures):
    """Figures Google may still change (docs/decisions/0085). Never days held: they are only for
    a reader that asks for them by name, and gone once the day is final or the copy is old."""

    read = models.DateTimeField()

    class Meta:
        abstract = True


class ProvisionalDay(Provisional):
    """`PropertyTotal` for a day that isn't final."""

    # Whether Google says it is still counting. If not, it has yet to make the day final.
    changing = models.BooleanField()
    # Whether Google had more pages than it would give.
    capped = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["property", "day", "source"], name="google_provisionalday_unique")
        ]


class ProvisionalPage(Provisional):
    """A page's figures for a day that isn't final."""

    address = models.ForeignKey(SearchAddress, on_delete=models.CASCADE, related_name="+")

    class Meta:
        indexes = [models.Index(fields=["property", "day", "source"], name="google_provisionalpage_day")]


# Every table of final figures by source.
SOURCE_FIGURES = (
    PropertyTotal,
    PropertyDay,
    OwnQueryDay,
    OwnQueryDeviceDay,
    SourcePageDay,
    PageDeviceDay,
    SourceQueryDay,
    QueryDeviceDay,
    AppearanceDay,
    QuerySplitDay,
    OwnQuerySplitDay,
    AppearanceTotal,
    AppearanceSplitDay,
    AppearanceQueryDay,
    BrandDay,
    BrandPageDay,
    BrandQueryDay,
    HourTotal,
    HourPage,
)
