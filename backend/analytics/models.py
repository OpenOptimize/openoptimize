"""What Google Analytics says of a workspace's sites. See docs/decisions/0141.

People are counted for a day and a place, and the same person can be in the next one too. So
`people` is never added up, over days, pages or hosts.
"""

from __future__ import annotations

from django.db import models

from briefs.models import WorkspaceOwned
from sites.models import Site


class AnalyticsProperty(WorkspaceOwned):
    """A Google Analytics property the workspace imports: once, however many of its sites use it."""

    class Status(models.TextChoices):
        IDLE = "idle"
        QUEUED = "queued"
        IMPORTING = "importing"
        # Google's allowance is used up, or it didn't answer. The job is queued for `waiting_until`.
        WAITING = "waiting"
        DONE = "done"
        STOPPED = "stopped"
        FAILED = "failed"

    # For `connections.pick`: an Analytics property goes by its account alone.
    level = ""

    # As Google numbers it, without `properties/`.
    number = models.CharField(max_length=20)
    name = models.CharField(max_length=300)
    # Its days are days there. Empty until it is first read.
    zone = models.CharField(max_length=64, blank=True, default="")
    # What its revenue is in now. Each day says what it was in then (`AnalyticsPart.currency`).
    currency = models.CharField(max_length=3, blank=True, default="")
    # When it was made: nothing is older.
    made = models.DateField(null=True, blank=True)
    # Google allows a paid property ten times as much.
    paid = models.BooleanField(default=False)
    # The account it was last read with, by its id, and the grants that weren't shown revenue, as
    # `connections.revision` names them.
    account = models.UUIDField(null=True, blank=True)
    blind = models.JSONField(default=list, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IDLE)
    error = models.CharField(max_length=500, blank=True, default="")
    # The import now under way. Stopping clears it, so a job for an older one ends unheard.
    run = models.UUIDField(null=True, blank=True)
    # Whether that one is automatic, or somebody's.
    by_itself = models.BooleanField(default=False)
    first_asked_at = models.DateTimeField(null=True, blank=True)
    days_total = models.IntegerField(default=0)
    days_done = models.IntegerField(default=0)
    # Pauses in a row with nothing imported between them, and those because Google didn't answer.
    pauses = models.IntegerField(default=0)
    misses = models.IntegerField(default=0)
    waiting_until = models.DateTimeField(null=True, blank=True)
    imported_at = models.DateTimeField(null=True, blank=True)
    # The first day Google has anything for, when last asked.
    since = models.DateField(null=True, blank=True)
    # The words in a title that `NotFoundDay` was asked for by.
    not_found_titles = models.JSONField(default=list, blank=True)
    # When someone asked for all of it to be deleted, by name. Only this deletes it.
    deleting = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "number"], name="analytics_property_unique")
        ]


class SiteAnalytics(WorkspaceOwned):
    """A property a site takes its figures from. One property can feed several sites."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    property = models.ForeignKey(AnalyticsProperty, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "property"], name="analytics_siteanalytics_unique")
        ]


class NotFoundTitles(WorkspaceOwned):
    """The words that say, in a page's title, that the site has no such page. No row, the usual ones
    (`notfound.TITLES`)."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    titles = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site"], name="analytics_notfoundtitles_unique")]


class Kind(models.TextChoices):
    """One way a day's figures are split. Each is asked for, finished and counted alone."""

    TOTAL = "total", "Daily totals"
    HOST = "host", "Hosts"
    LANDING = "landing", "Landing pages"
    CHANNEL = "landing-channel", "Landing pages by channel"
    SOURCE = "landing-source", "Landing pages by source"
    COUNTRY = "landing-country", "Landing pages by country"
    DEVICE = "landing-device", "Landing pages by device"
    PAGE = "page", "Pages viewed"
    EVENT = "event", "Key events"
    NOT_FOUND = "not-found", "Pages not found"


class AnalyticsPart(WorkspaceOwned):
    """A day of one kind of figures imported whole. No row, nothing known."""

    property = models.ForeignKey(AnalyticsProperty, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    day = models.DateField()
    imported = models.DateTimeField()
    # When Google was last asked for it, whatever became of the answer.
    asked = models.DateTimeField()
    # What it adds up to: visits, views or key events. To tell a fuller answer from a shorter one,
    # and how far a split falls short of the day's own totals.
    adds_up = models.FloatField(default=0)
    # How many times in a row Google has given less than is held.
    fewer = models.PositiveSmallIntegerField(default=0)
    # Google worked it out from part of the visits, kept small rows back so nobody can be told
    # apart, or put rows together as "(other)".
    sampled = models.BooleanField(default=False)
    held_back = models.BooleanField(default=False)
    rolled_up = models.BooleanField(default=False)
    # The account wasn't allowed to see revenue, so each row's is unknown.
    revenue_hidden = models.BooleanField(default=False)
    currency = models.CharField(max_length=3, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["property", "kind", "day"], name="analytics_part_unique")
        ]


class AnalyticsGap(WorkspaceOwned):
    """A kind of figures Google won't give, left alone until then."""

    class Why(models.TextChoices):
        REFUSED = "refused"
        NO_ANSWER = "no-answer"

    property = models.ForeignKey(AnalyticsProperty, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    why = models.CharField(max_length=16, choices=Why.choices)
    until = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["property", "kind"], name="analytics_gap_unique")]


# Figures run to millions of rows, so a page or a source is written once per property and pointed at
# by a short number, as for Search Console.


class AnalyticsPlace(WorkspaceOwned):
    """A page of a property, as a host and a path."""

    id = models.BigAutoField(primary_key=True)
    property = models.ForeignKey(AnalyticsProperty, on_delete=models.CASCADE, related_name="+")
    digest = models.CharField(max_length=64)
    # Exactly as Google gave them, `(not set)` and `(other)` included.
    said_host = models.TextField(blank=True)
    said_path = models.TextField(blank=True)
    # In the page index's spelling (`sites.addresses.page_key`). An address that names no page has an
    # empty key and path, and one on no website an empty host too.
    key = models.CharField(max_length=2000, blank=True, default="")
    host = models.CharField(max_length=253, blank=True, default="")
    path = models.CharField(max_length=2000, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["property", "digest"], name="analytics_place_unique")]
        indexes = [models.Index(fields=["workspace", "key"], name="analytics_place_key")]


class AnalyticsSource(WorkspaceOwned):
    """Where visits came from: a source, such as a website, and a medium."""

    id = models.BigAutoField(primary_key=True)
    property = models.ForeignKey(AnalyticsProperty, on_delete=models.CASCADE, related_name="+")
    digest = models.CharField(max_length=64)
    source = models.TextField(blank=True)
    medium = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["property", "digest"], name="analytics_source_unique")]


class DayFigures(WorkspaceOwned):
    id = models.BigAutoField(primary_key=True)
    # The first column of an index in each table.
    property = models.ForeignKey(
        AnalyticsProperty, on_delete=models.CASCADE, related_name="+", db_index=False
    )
    day = models.DateField()

    class Meta:
        abstract = True


class SessionFigures(DayFigures):
    sessions = models.IntegerField()
    # Longer than ten seconds, with a key event, or with two pages.
    engaged = models.IntegerField()
    # How long the site was in front of people, in seconds.
    seconds = models.BigIntegerField()
    new_people = models.IntegerField()
    # Google can share one key event between several visits.
    key_events = models.FloatField()
    # In the day's currency. Empty when the account wasn't allowed to see it, and never 0 for that.
    revenue = models.FloatField(null=True)

    class Meta:
        abstract = True


def _by_day(name: str) -> list[models.Index]:
    return [models.Index(fields=["property", "day"], name=f"analytics_{name}_day")]


def _by_place(name: str) -> list[models.Index]:
    """For one page over time, and for Postgres, which looks here before a place can go."""
    return [*_by_day(name), models.Index(fields=["place", "day"], name=f"analytics_{name}_place")]


class WholeFigures(SessionFigures):
    """Everything there is for a day, whichever page a visit began on."""

    people = models.IntegerField()
    # Those who did more than load a page, which Google Analytics itself shows as its users.
    active = models.IntegerField()
    views = models.IntegerField()
    scrolled = models.IntegerField()

    class Meta:
        abstract = True


class TotalDay(WholeFigures):
    class Meta:
        indexes = _by_day("total")


class HostDay(WholeFigures):
    host = models.CharField(max_length=253, blank=True)

    class Meta:
        indexes = _by_day("host")


class LandingFigures(SessionFigures):
    """Visits by the page they began on."""

    place = models.ForeignKey(AnalyticsPlace, on_delete=models.CASCADE, related_name="+", db_index=False)

    class Meta:
        abstract = True


class LandingDay(LandingFigures):
    class Meta:
        indexes = _by_place("landing")


class LandingChannelDay(LandingFigures):
    channel = models.CharField(max_length=100)

    class Meta:
        indexes = _by_place("channel")


class LandingSourceDay(LandingFigures):
    source = models.ForeignKey(AnalyticsSource, on_delete=models.CASCADE, related_name="+", db_index=False)

    class Meta:
        indexes = [
            *_by_place("source"),
            models.Index(fields=["source", "day"], name="analytics_source_source"),
        ]


class LandingCountryDay(LandingFigures):
    # Two letters, or empty when Google doesn't know.
    country = models.CharField(max_length=2, blank=True)

    class Meta:
        indexes = _by_place("country")


class LandingDeviceDay(LandingFigures):
    device = models.CharField(max_length=20)

    class Meta:
        indexes = _by_place("device")


class PageViewDay(DayFigures):
    """What was looked at, on whichever page the visit began."""

    place = models.ForeignKey(AnalyticsPlace, on_delete=models.CASCADE, related_name="+", db_index=False)
    views = models.IntegerField()
    people = models.IntegerField()
    seconds = models.BigIntegerField()
    # How many of them got to the end of the page.
    scrolled = models.IntegerField()
    key_events = models.FloatField()

    class Meta:
        indexes = _by_place("page")


class KeyEventDay(DayFigures):
    """Key events by name, on the page the visit began on."""

    place = models.ForeignKey(AnalyticsPlace, on_delete=models.CASCADE, related_name="+", db_index=False)
    event = models.CharField(max_length=100)
    key_events = models.FloatField()

    class Meta:
        indexes = _by_place("event")


class NotFoundDay(DayFigures):
    """Views of addresses the site has no page at, by where people came from."""

    place = models.ForeignKey(AnalyticsPlace, on_delete=models.CASCADE, related_name="+", db_index=False)
    title = models.CharField(max_length=300)
    # The page before, as a host and a path. What came after a `?` can be somebody's, and is left out.
    came = models.CharField(max_length=500, blank=True, default="")
    views = models.IntegerField()
    people = models.IntegerField()

    class Meta:
        indexes = _by_place("notfound")


# Every table of figures, for deleting and exporting them all.
FIGURES: tuple[type[DayFigures], ...] = (
    TotalDay,
    HostDay,
    LandingDay,
    LandingChannelDay,
    LandingSourceDay,
    LandingCountryDay,
    LandingDeviceDay,
    PageViewDay,
    KeyEventDay,
    NotFoundDay,
)
