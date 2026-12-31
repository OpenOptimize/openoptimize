"""A site's own figures from Google Analytics, with nothing counted twice. Everything that shows
them reads them here. See docs/decisions/0141.

Never add up what two of these tables give: each is the same visits split in another way. And
never add up people, over days, pages or hosts: the same person can be in the next one too.
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID

from django.db.models import Count, Exists, F, Max, OuterRef, Q, QuerySet, Subquery, Sum
from django.db.models.functions import Coalesce

from googledata.figures import in_scopes
from sites.models import SiteScope

from . import kinds
from .models import (
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    HostDay,
    KeyEventDay,
    Kind,
    LandingDay,
    LandingFigures,
    PageViewDay,
)
from .properties import of_site

Placed = type[LandingFigures] | type[PageViewDay] | type[KeyEventDay]
SUMMARY_DAYS = 28


def scopes_of(workspace, site_id) -> list[SiteScope]:
    return list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id))


def _hosts(workspace, found: list[AnalyticsProperty]) -> dict[UUID, set[str]]:
    places = AnalyticsPlace.objects.in_workspace(workspace).filter(property__in=found).exclude(host="")
    hosts: dict[UUID, set[str]] = {p.id: set() for p in found}
    for property_id, host in places.values_list("property_id", "host").distinct():
        hosts[property_id].add(host)
    return hosts


def _once(rows: QuerySet, model: Placed, workspace, found: list[AnalyticsProperty]) -> QuerySet:
    """Two properties can count the same website. A host's day is then taken from the one that
    counted the most visits on it, so a site that moved from one to the other has both. One whose
    figures of this kind aren't in for the day never hides another's."""
    on = _hosts(workspace, found) if len(found) > 1 else {}
    both = {(a, b): on[a] & on[b] for a in on for b in on if a < b and on[a] & on[b]}
    if not both:
        return rows
    kind = next(kind for kind, spec in kinds.SPECS.items() if spec.model is model)
    came = AnalyticsPart.objects.in_workspace(workspace).filter(kind=kind, day=OuterRef("day"))
    hosts = HostDay.objects.in_workspace(workspace).filter(
        Exists(came.filter(property=OuterRef("property"))),
        property__in=found,
        host=OuterRef("place__host"),
        day=OuterRef("day"),
    )
    # Google can refuse visits by host, or hold them back. The first of the two that has anything
    # for the day is then the one to count.
    for (first, second), shared in both.items():
        rows = rows.exclude(
            Exists(came.filter(property=first, adds_up__gt=0)),
            ~Exists(hosts),
            property=second,
            place__host__in=shared,
        )
    mine = hosts.filter(property=OuterRef("property"))
    rows = rows.annotate(_visits=Coalesce(Subquery(mine.values("sessions")[:1]), 0))
    more = hosts.exclude(property=OuterRef("property")).filter(
        Q(sessions__gt=OuterRef("_visits"))
        | Q(sessions=OuterRef("_visits"), property__lt=OuterRef("property"))
    )
    return rows.filter(~Exists(more))


def of(model: Placed, workspace, found: list[AnalyticsProperty], where: Q) -> QuerySet:
    """The properties' figures of one kind on the pages `where` picks, each counted once."""
    # The foreign key doesn't hold a figure's page to its workspace: this does.
    rows = model.objects.in_workspace(workspace).filter(where, property__in=found, place__workspace=workspace)
    return _once(rows, model, workspace, found)


def site_days(model: Placed, workspace, site_id) -> QuerySet:
    """The site's figures of one kind: those on pages inside its scopes."""
    where = in_scopes(scopes_of(workspace, site_id), at="place__")
    return of(model, workspace, of_site(workspace, site_id), where)


def nowhere(model: Placed, workspace, site_id) -> QuerySet:
    """Figures on the site's hosts for which Google names no page, so no site can count them."""
    hosts = {s.host for s in scopes_of(workspace, site_id) if s.kind == SiteScope.Kind.INCLUDE}
    where = Q(place__host__in=hosts, place__path="")
    return of(model, workspace, of_site(workspace, site_id), where)


def add_up(rows: QuerySet) -> dict:
    """What visits add up to. Revenue is None, never 0, when any of it is unknown."""
    said = rows.aggregate(
        # First, as the name is the sum's from then on.
        unknown=Count("id", filter=Q(revenue=None)),
        sessions=Coalesce(Sum("sessions"), 0),
        engaged=Coalesce(Sum("engaged"), 0),
        seconds=Coalesce(Sum("seconds"), 0),
        new_people=Coalesce(Sum("new_people"), 0),
        key_events=Coalesce(Sum("key_events"), 0.0),
        revenue=Coalesce(Sum("revenue"), 0.0),
    )
    if said.pop("unknown"):
        said["revenue"] = None
    return said


def days_held(workspace, found: list[AnalyticsProperty], kind: Kind = Kind.LANDING) -> QuerySet:
    return AnalyticsPart.objects.in_workspace(workspace).filter(property__in=found, kind=kind)


def summary(workspace, site_id) -> dict | None:
    """The site's visits over the newest 28 days held, and those that began on no known page."""
    found = of_site(workspace, site_id)
    last = days_held(workspace, found).aggregate(last=Max(F("day")))["last"]
    if last is None:
        return None
    first: date = last - timedelta(days=SUMMARY_DAYS - 1)
    within = {"day__gte": first, "day__lte": last}
    said = add_up(site_days(LandingDay, workspace, site_id).filter(**within))
    lost = nowhere(LandingDay, workspace, site_id).filter(**within)
    lost = lost.aggregate(n=Coalesce(Sum("sessions"), 0))["n"]
    return {"first": first, "last": last, **said, "nowhere": lost}
