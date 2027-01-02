"""A site's own figures from Google Analytics, with nothing counted twice. Everything that shows
them reads them here. See docs/decisions/0141.

Never add up what two of these tables give: each is the same visits split in another way. And
never add up people, over days, pages or hosts: the same person can be in the next one too.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from uuid import UUID

from django.db.models import Count, F, Max, Q, QuerySet, Sum
from django.db.models.functions import Coalesce

from googledata.figures import in_scopes
from sites.models import SiteScope

from . import kinds
from .models import (
    AnalyticsPart,
    AnalyticsProperty,
    HostDay,
    KeyEventDay,
    Kind,
    LandingDay,
    LandingFigures,
    NotFoundDay,
    PageViewDay,
)
from .properties import of_site

Placed = type[LandingFigures] | type[PageViewDay] | type[KeyEventDay] | type[NotFoundDay]
# The first and last day, both included.
Span = tuple[date, date]
SUMMARY_DAYS = 28


def scopes_of(workspace, site_id) -> list[SiteScope]:
    return list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id))


def hosts_of(scopes: list[SiteScope]) -> set[str]:
    return {scope.host for scope in scopes if scope.kind == SiteScope.Kind.INCLUDE}


def _once(
    rows: QuerySet, model: Placed, workspace, found: list[AnalyticsProperty], hosts: set[str], span: Span
) -> QuerySet:
    """Two properties can count the same website. A host's day is then taken from the one that
    counted the most visits on it, so a site that moved from one to the other has both. One whose
    figures of this kind aren't in for the day never hides another's."""
    if len(found) < 2:
        return rows
    kind = next(kind for kind, spec in kinds.SPECS.items() if spec.model is model)
    first, last = span
    within = {"property__in": found, "day__gte": first, "day__lte": last}
    parts = AnalyticsPart.objects.in_workspace(workspace).filter(**within)
    came = set(parts.filter(kind=kind).values_list("property_id", "day"))
    visits: dict[tuple[str, date], dict[UUID, int]] = defaultdict(dict)
    by_host = HostDay.objects.in_workspace(workspace).filter(host__in=hosts, **within)
    for property_id, host, day, sessions in by_host.values_list("property_id", "host", "day", "sessions"):
        if (property_id, day) in came:
            # Google can give a host under two spellings, which are one here.
            visits[host, day][property_id] = visits[host, day].get(property_id, 0) + sessions
    # Google can refuse visits by host, or hold some back. Its pages then say which hosts it counted.
    whole = set(parts.filter(kind=Kind.HOST, held_back=False).values_list("property_id", "day"))
    unsure = {day for _property_id, day in came - whole}
    if unsure:
        pages = model.objects.in_workspace(workspace).filter(
            property__in=found, day__in=unsure, place__host__in=hosts
        )
        for property_id, host, day in pages.values_list("property_id", "place__host", "day").distinct():
            visits[host, day].setdefault(property_id, 0)
    lost: dict[tuple[UUID, str], list[date]] = defaultdict(list)
    for (host, day), counted in visits.items():
        best = min(counted, key=lambda p: (-counted[p], p))
        for property_id in counted.keys() - {best}:
            lost[property_id, host].append(day)
    # Hosts that lose the same days are left out together.
    alike: dict[tuple[UUID, tuple[date, ...]], list[str]] = defaultdict(list)
    for (property_id, host), days in lost.items():
        alike[property_id, tuple(sorted(days))].append(host)
    for (property_id, days), others in alike.items():
        rows = rows.exclude(property=property_id, place__host__in=others, day__in=days)
    return rows


def of(
    model: Placed, workspace, found: list[AnalyticsProperty], where: Q, hosts: set[str], span: Span
) -> QuerySet:
    """The properties' figures of one kind on the pages `where` picks, all on these hosts, each counted
    once."""
    # The foreign key doesn't hold a figure's page to its workspace: this does.
    rows = model.objects.in_workspace(workspace).filter(
        where, property__in=found, place__workspace=workspace, day__gte=span[0], day__lte=span[1]
    )
    return _once(rows, model, workspace, found, hosts, span)


def site_days(model: Placed, workspace, site_id, span: Span) -> QuerySet:
    """The site's figures of one kind: those on pages inside its scopes."""
    scopes = scopes_of(workspace, site_id)
    where = in_scopes(scopes, at="place__")
    return of(model, workspace, of_site(workspace, site_id), where, hosts_of(scopes), span)


def nowhere(model: Placed, workspace, site_id, span: Span) -> QuerySet:
    """Figures on the site's hosts for which Google names no page, so no site can count them."""
    hosts = hosts_of(scopes_of(workspace, site_id))
    where = Q(place__host__in=hosts, place__path="")
    return of(model, workspace, of_site(workspace, site_id), where, hosts, span)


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
    """The site's visits over the newest 28 days held, those that began on no known page, and how many
    of the days aren't in for every property."""
    found = of_site(workspace, site_id)
    last = days_held(workspace, found).aggregate(last=Max(F("day")))["last"]
    if last is None:
        return None
    first: date = last - timedelta(days=SUMMARY_DAYS - 1)
    # Before a property was set up it has nothing to give. One never asked yet may have anything.
    since = {p.id: p.since or first for p in found if p.since or p.imported_at is None}
    first = max(first, min(since.values(), default=first))
    held = set(days_held(workspace, found).filter(day__gte=first).values_list("property_id", "day"))
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    missing = sum(
        any(began <= day and (id_, day) not in held for id_, began in since.items()) for day in days
    )
    span = (first, last)
    said = add_up(site_days(LandingDay, workspace, site_id, span))
    lost = nowhere(LandingDay, workspace, site_id, span)
    lost = lost.aggregate(n=Coalesce(Sum("sessions"), 0))["n"]
    return {"first": first, "last": last, **said, "nowhere": lost, "missing": missing}
